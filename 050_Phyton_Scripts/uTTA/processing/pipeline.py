#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    pipeline.py
Description:    Orchestrates uTTA measurement import, cooling curve evaluation,
                legacy Bayes deconvolution, file exports, and plot configurations.

Author:         wtronics
Date:           13.12.2026
Version:        $VERSION$
"""

import logging
from pathlib import Path
from typing import Any
import numpy as np

from in_out.cal_files import UTTAMetaData
import in_out.exporters as data_export
from in_out.settings import ProcessingSettings, load_processing_settings, save_processing_settings
from in_out.umf_reader import read_measurement_file
from core.calibration import TspCalibrationInterpData, interpolate_to_common_timebase
from core.measurement import MeasurementData, ZthResult
from plotting.plot_engine import UttaPlotConfiguration
from plotting import zth_plots
from processing.pyrth_adapter import DeconvolutionResult, run_deconvolution_with_pyrth
from processing.cooling import (calculate_cooling_curve, calculate_tsp_start_voltages, interpolate_zth_curve_start, )
from processing.signal_quality import evaluate_measurement_signal_quality, SignalQualityReport


class UttaZthProcessing:
    """Facade orchestrating data import, Zth processing, export, and plotting."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        """Initializes the Zth processing pipeline.

        Args:
            logger (logging.Logger | None): Common logging handle. Defaults to None.
        """
        if logger is None:
            self.logger = logging.getLogger("dummy")
            self.logger.addHandler(logging.NullHandler())
            self.logger.propagate = False
        else:
            self.logger = logger

        # Single source of truth for processing, cooling, material, export, and deconvolution settings
        self.settings = ProcessingSettings()

        # Core data and result containers
        self.meta_data = UTTAMetaData()
        self.measurement = MeasurementData()
        self.zth_result = ZthResult()
        self.cal_interp_data = TspCalibrationInterpData()

        # PyRth deconvolution & structure function outputs
        self.pyrth_deconv_result: DeconvolutionResult | None = None
        self.rth_stat = 0.0
        self.z = np.array([])
        self.a_z = np.array([])
        self.deconvolved_spectrum = np.array([])
        self.zth_deconvolved = np.array([])
        self.zth_reconstructed_padded = np.array([])
        self.rth_struc = np.array([])
        self.cth_cum = np.array([])
        self.diff_struc = np.array([])
        self.cauer_r = np.array([])
        self.cauer_c = np.array([])

        self.signal_quality: SignalQualityReport | None = None

        # Processing state flags
        self.flag_heating_calculated = False
        self.flag_zero_current_unfeasible = False
        self.flag_cooling_curve_calculated = False

    # ------------------------------------------------------------------
    # Settings I/O
    # ------------------------------------------------------------------

    def load_settings(self, gui_name: str | Path) -> None:
        """Loads processing settings from the matching INI file into `self.settings`.

        Args:
            gui_name (str | Path): Path or name used to resolve the `.ini` file.
        """
        load_processing_settings(self.settings, gui_name)

    def save_settings(self, gui_name: str | Path) -> None:
        """Saves current `self.settings` values into the matching INI file.

        Args:
            gui_name (str | Path): Path or name used to resolve the `.ini` file.
        """
        save_processing_settings(self.settings, gui_name)

    # ------------------------------------------------------------------
    # Measurement Import & Calibration Interpolation
    # ------------------------------------------------------------------

    def import_data(self, file_nam: str, raw_mode: int = 0) -> bool:
        """Imports a uTTA measurement file (*.umf) into `self.measurement` and `self.meta_data`.

        Args:
            file_nam (str): Path to the measurement file.
            raw_mode (int): Set to 1 to output unscaled ADC values instead. Defaults to 0.

        Returns:
            bool: True when import was completed without errors.
        """
        self.meta_data.FlagImportSucessful = False
        if len(file_nam) <= 1:
            self.logger.error("No proper file selected")
            return False

        time_full, adc, tc, meta_data = read_measurement_file(
            file_nam, raw_mode, logger=self.logger
        )
        if len(time_full) == 0:
            self.logger.error("File import failed due to an unknown reason")
            return False

        self.meta_data = meta_data
        self.measurement = MeasurementData(
            time_full=time_full,
            udiode_full=adc[0:3, :],
            current_full=adc[3, :],
            tc=tc,
        )
        self.zth_result = ZthResult()
        self.cal_interp_data = TspCalibrationInterpData()

        self.meta_data.FlagImportSucessful = True
        self.logger.info(f"SUCCESS: File import <{file_nam}> completed")

        tsp0 = self.meta_data.Channels.get("TSP0")
        k_factor = float(tsp0.coeffs[1]) if (tsp0 is not None and len(getattr(tsp0, "coeffs", [])) > 1) else None
        p_heat = float(getattr(self.zth_result, "p_heat", 0.0) or 0.0)
        udiode_ch0 = np.asarray(self.measurement.udiode_full, dtype=np.float64)
        if udiode_ch0.ndim > 1:
            udiode_ch0 = udiode_ch0[0, :]
        self.signal_quality = evaluate_measurement_signal_quality(time_full=self.measurement.time_full,
                                                            udiode_ch0=udiode_ch0,
                                                            t_preheat=self.meta_data.TPreheat,
                                                            t_heating=self.meta_data.THeating,
                                                            t_cooling=self.meta_data.TCooling,
                                                            channel_name=getattr(tsp0, "channel_name", "TSP0"),
                                                            k_factor_v_per_k=k_factor,
                                                            p_heat_w=p_heat if p_heat > 0.0 else None, )
        return True

    def interpolate_to_common_timebase(self) -> TspCalibrationInterpData:
        """Interpolates ADC and thermocouple channels onto a common timebase for calibration.

        Returns:
            TspCalibrationInterpData: Container holding interpolated timebase, ADC, and TC data.
        """
        self.cal_interp_data = interpolate_to_common_timebase(
            time_full=self.measurement.time_full,
            udiode_full=self.measurement.udiode_full,
            tc=self.measurement.tc,
            flag_import_successful=self.meta_data.FlagImportSucessful,
            logger=self.logger,
        )
        return self.cal_interp_data

    # ------------------------------------------------------------------
    # Cooling Curve & Transient Zth Processing
    # ------------------------------------------------------------------

    def calculate_cooling_curve(self) -> None:
        """Extracts the cooling curve, detects zero-current start, and calculates heating power."""
        (
            self.flag_zero_current_unfeasible,
            self.flag_cooling_curve_calculated,
            self.flag_heating_calculated,
        ) = calculate_cooling_curve(
            measurement=self.measurement,
            result=self.zth_result,
            meta_data=self.meta_data,
            settings=self.settings.cooling,
            logger=self.logger,
        )

    def calculate_tsp_start_voltages(self) -> None:
        """Calculates start/end diode voltages and raw cooling temperatures for active TSP channels."""
        calculate_tsp_start_voltages(
            measurement=self.measurement,
            result=self.zth_result,
            meta_data=self.meta_data,
            logger=self.logger,
        )

    def interpolate_zth_curve_start(self) -> None:
        """Runs the single central PyRth-backed start extrapolation and Zth calculation."""
        interpolate_zth_curve_start(
            measurement=self.measurement,
            result=self.zth_result,
            meta_data=self.meta_data,
            settings=self.settings.cooling,
            logger=self.logger,
        )

    def run_pipeline(self, complete: bool = True, include_deconvolution: bool = True, 
                     deconvolution_method: str | None = None, ) -> None:
        """Executes the processing pipeline up to the requested stage.

        Args:
            complete (bool): If True, recomputes cooling extraction and TSP start voltages first.
            include_deconvolution (bool): If True, runs PyRth deconvolution after extrapolation.
            deconvolution_method (str | None): Optional override for the deconvolution algorithm.
                Defaults to None.
        """
        if complete:
            self.calculate_cooling_curve()
            self.calculate_tsp_start_voltages()

        self.interpolate_zth_curve_start()

        if include_deconvolution:
            self.deconvolve_zth(method=deconvolution_method)

    def deconvolve_zth(self, method: str | None = None, 
                       extra_params: dict[str, Any] | None = None, ) -> DeconvolutionResult:
        """Runs PyRth deconvolution and structure function calculation using current settings.

        Args:
            method (str | None): Algorithm name (``"bayesian"``, ``"fourier"``/``"fft"``,
                ``"lasso"``, or ``"adaptive"``). Falls back to settings or ``"bayesian"``.
            extra_params (dict[str, Any] | None): Optional PyRth parameter overrides. Defaults to None.

        Returns:
            DeconvolutionResult: Result container with spectrum, reconstructed Zth, and structure function.
        """
        # Resolve algorithm from explicit argument, optional setting attribute, or default
        selected_method = (
            method
            or getattr(self.settings, "pyrth_deconv_mode", None)
            or "bayesian"
        )

        merged_params: dict[str, Any] = {
            "log_time_size": self.settings.pyrth_log_time_size,
            "bay_steps": self.settings.pyrth_bay_steps,
            "filter_name": self.settings.pyrth_filter_name,
            "filter_range": self.settings.pyrth_filter_range,
            "lasso_alpha": self.settings.pyrth_lasso_alpha,
            "lasso_cv_folds": self.settings.pyrth_lasso_cv_folds,
            "calc_struc": True,
            "struc_method": self.settings.pyrth_struc_method,
            "ng_fos": self.settings.pyrth_struc_stages,
            "ng_cau": self.settings.pyrth_struc_stages,
        }
        if extra_params:
            merged_params.update(extra_params)

        zth_primary = np.asarray(self.zth_result.zth[0, :], dtype=np.float64)
        time_cooling = np.asarray(self.measurement.time_cooling, dtype=np.float64)

        deconv_res = run_deconvolution_with_pyrth(
            time_cooling=time_cooling,
            zth_cooling=zth_primary,
            method=selected_method,
            extra_params=merged_params,
        )

        self.pyrth_deconv_result = deconv_res
        self.rth_stat = deconv_res.rth_static
        self.z = deconv_res.log_time
        self.a_z = deconv_res.zth_input
        self.deconvolved_spectrum = deconv_res.time_spec
        self.zth_deconvolved = deconv_res.zth_reconstructed
        self.zth_reconstructed_padded = deconv_res.sum_time_spec
        self.rth_struc = deconv_res.rth_struc
        self.cth_cum = deconv_res.cth_cum
        self.diff_struc = deconv_res.diff_struc
        self.cauer_r = deconv_res.cauer_r
        self.cauer_c = deconv_res.cauer_c

        self.logger.info(
            "PyRth evaluation (%s / %s) finished: static Rth=%.4f K/W, spectrum sum=%.4f K/W, struc points=%d",
            deconv_res.method,
            deconv_res.struc_method,
            self.rth_stat,
            float(np.sum(self.deconvolved_spectrum)),
            int(self.rth_struc.size),
        )

        self.logger.debug(
                    f"PyRth rth_struc[0]: {self.rth_struc[0]}, rth_struc[-1]: {self.rth_struc[-1]}\n"
                    f"Total Cauer_R: {float(np.sum(self.cauer_r))}, Total Deconvolved: {float(np.sum(self.deconvolved_spectrum))}\n"
                    f"Rth_static: {np.max(zth_primary)}"
                )
        return deconv_res

    # ------------------------------------------------------------------
    # Data Export Facade
    # ------------------------------------------------------------------

    def export_diode_voltages(self, filename: str) -> None:
        """Exports a text file with cooling time and diode voltage series."""
        data_export.export_diode_voltages(
            self.measurement.time_cooling,
            self.measurement.udiode_cooling,
            "Voltage",
            filename,
        )

    def export_t3i_file(self, filename: str) -> None:
        """Exports post-processed Zth curves as an intermediate *.t3i file."""
        if not self.flag_zero_current_unfeasible:
            header = "\t".join(
                self.meta_data.Channels[f"TSP{ch}"].channel_name
                for ch in range(self.meta_data.UseableChannels)
            )
            data_export.export_t3i_file(
                self.measurement.time_cooling,
                self.zth_result.zth,
                headername=header,
                filename=filename,
            )

    def export_tdim_master(self, fname: str) -> None:
        """Exports a text file compatible with the JESD51-14 TDIM Master software."""
        data_export.export_tdim_master_file(
            self.measurement.time_cooling,
            self.measurement.udiode_cooling,
            self.meta_data,
            self.zth_result.p_heat,
            fname,
            tdim_data_limit=self.settings.export_tdim_max_points,
            t_reduce_data=self.settings.export_tdim_reduce_time,
        )

    def export_zth_curve(self, fname: str) -> None:
        """Exports the post-processed Zth measurement as a text file with metadata header."""
        data_export.export_zth_curve(
            self.measurement.time_cooling,
            self.zth_result.zth,
            self.meta_data,
            self.settings.export_zth_samples_decade,
            self.zth_result.p_heat,
            fname,
        )

    # ------------------------------------------------------------------
    # Plot Configuration Facade
    # ------------------------------------------------------------------

    def add_cooling_curve_start_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the heating switch-off and cooling start."""
        return zth_plots.make_cooling_curve_start_plot(
            self.measurement, self.zth_result, self.meta_data
        )

    def add_input_tsp_measure_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for full-measurement diode voltages."""
        return zth_plots.make_input_tsp_measure_curve_plot(self.measurement, self.meta_data)

    def add_tsp_measure_cooling_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for cooling-phase diode voltages."""
        return zth_plots.make_tsp_measure_cooling_curve_plot(self.measurement, self.meta_data)

    def add_input_current_measure_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for full-measurement drive current."""
        return zth_plots.make_input_current_measure_curve_plot(self.measurement)

    def add_current_measure_cooling_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for cooling-phase drive current."""
        return zth_plots.make_current_measure_cooling_curve_plot(self.measurement)

    def add_diode_dt_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for interpolated diode temperature curves."""
        return zth_plots.make_diode_dt_curve_plot(
            self.measurement, self.zth_result, self.meta_data
        )

    def add_thermocouple_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for measured thermocouple temperatures."""
        return zth_plots.make_thermocouple_plot(self.measurement)

    def add_zth_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the primary channel Zth curve."""
        return zth_plots.make_zth_curve_plot(
            self.measurement, self.zth_result, self.meta_data
        )

    def add_zth_coupling_curve_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for monitor channel coupling Zth curves."""
        return zth_plots.make_zth_coupling_curve_plot(
            self.measurement, self.zth_result, self.meta_data
        )

    def _build_deconv_plot_data(self) -> zth_plots.DeconvolutionPlotData:
        """Packages deconvolution arrays for `zth_plots` helpers."""
        active_method = (
            self.pyrth_deconv_result.method
            if self.pyrth_deconv_result is not None
            else self.settings.pyrth_deconv_mode
        )
        return zth_plots.DeconvolutionPlotData(
            z=self.z,
            a_z=self.a_z,
            deconvolved_spectrum=self.deconvolved_spectrum,
            zth_deconvolved=self.zth_deconvolved,
            method=active_method,
        )

    def add_deconv_tau_output_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the deconvolved spectrum."""
        return zth_plots.make_deconv_tau_output_plot(self._build_deconv_plot_data())

    def add_zth_deconvolution_error_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the deconvolution residual error."""
        return zth_plots.make_zth_deconvolution_error_plot(self._build_deconv_plot_data())

    def add_deconv_zth_output_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the reconstructed vs. input Zth curve."""
        return zth_plots.make_deconv_zth_output_plot(self._build_deconv_plot_data())

    def _build_structure_function_plot_data(self) -> zth_plots.StructureFunctionPlotData:
        """Packages structure function arrays for `zth_plots` helpers."""
        active_struc_method = (
            self.pyrth_deconv_result.struc_method
            if self.pyrth_deconv_result is not None
            else self.settings.pyrth_struc_method
        )
        total_cauer_rth = (
            float(np.sum(self.cauer_r))
            if self.cauer_r.size > 0
            else self.rth_stat
        )
        return zth_plots.StructureFunctionPlotData(
            rth_struc=self.rth_struc,
            cth_cum=self.cth_cum,
            diff_struc=self.diff_struc,
            struc_method=active_struc_method,
            total_cauer_rth=total_cauer_rth,
        )


    def add_cumulative_structure_function_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the cumulative structure function."""
        return zth_plots.make_cumulative_structure_function_plot(
            self._build_structure_function_plot_data()
        )

    def add_differential_structure_function_plot(self) -> UttaPlotConfiguration:
        """Builds plot configuration for the differential structure function."""
        return zth_plots.make_differential_structure_function_plot(
            self._build_structure_function_plot_data()
        )
