#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    postprocessing_widgets.py
Description:    Holds all widgets needed within the measurement postprocessing GUI.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           30.11.2026
Version:        $VERSION$

--------------------------------------------------------------------------
License:
Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International
(CC BY-NC-SA 4.0)

You are free to share and adapt this material under the following terms:
- Attribution: You must give appropriate credit.
- NonCommercial: You may not use the material for commercial purposes.
- ShareAlike: You must distribute your contributions under the same license.

The full license text can be found at:
https://creativecommons.org/licenses/by-nc-sa/4.0/
--------------------------------------------------------------------------
"""

import logging
import tkinter as tk
from typing import Any

from ttkbootstrap.constants import E, NSEW, W
from ttkbootstrap.widgets import ToolTip
import ttkbootstrap as ttk

from plotting.plot_engine import UttaPlotData
from processing.pipeline import UttaZthProcessing
from ui.signal_quality_panel import SignalQualityPanel

class MeasurementPlotsWidget(ttk.Frame):
    """Widget displaying primary measurement, cooling, and thermocouple plots."""

    def __init__(self, parent: ttk.Frame, data: UttaZthProcessing, figwidth: int, figheight: int, screen_dpi: float, ) -> None:
        """Initializes measurement plot grid and binds pipeline plot builders.

        Args:
            parent (ttk.Frame): Parent container frame.
            data (UttaZthProcessing): Processing pipeline instance.
            figwidth (int): Plot figure width in pixels.
            figheight (int): Plot figure height in pixels.
            screen_dpi (float): Display DPI scaling factor.
        """
        super().__init__(parent)
        self.parent = parent
        self.data: UttaZthProcessing = data

        self.plots = UttaPlotData(self.parent, (figwidth, figheight), 3, 2, dpi=screen_dpi)
        self._setup_plot_mapping()

    def _setup_plot_mapping(self) -> None:
        """Maps pipeline plot builders to the 3x2 subplot grid."""
        self.plots.add_plot_mapping(row=0, col=0, config_func=self.data.add_input_tsp_measure_curve_plot)
        self.plots.add_plot_mapping(row=0, col=1, config_func=self.data.add_input_current_measure_curve_plot)
        self.plots.add_plot_mapping(row=1, col=0, config_func=self.data.add_tsp_measure_cooling_curve_plot)
        self.plots.add_plot_mapping(row=1, col=1, config_func=self.data.add_diode_dt_curve_plot)
        self.plots.add_plot_mapping(row=2, col=0, config_func=self.data.add_cooling_curve_start_plot)
        self.plots.add_plot_mapping(row=2, col=1, config_func=self.data.add_thermocouple_plot)


class MeasurementInfoWidget(ttk.Frame):
    """Widget presenting measurement timing, metadata, TSP calibrations, and heating results."""

    def __init__(self, parent: ttk.Frame) -> None:
        """Builds metadata, channel calibration, and heating value panels.

        Args:
            parent (ttk.Frame): Parent container frame.
        """
        super().__init__(parent)
        self.parent = parent
        self.parent.grid_columnconfigure([0, 1, 2, 3], minsize=250)

        self.frm_timing = ttk.Labelframe(self.parent, text="Measurement Timing")
        self.frm_timing.grid(row=0, column=0, rowspan=3, padx=10, pady=10, sticky="nwe")
        ttk.Label(master=self.frm_timing, text="Preheating").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.out_tpreheat = ttk.Label(master=self.frm_timing, text="")
        self.out_tpreheat.grid(row=0, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_timing, text="Heating").grid(row=1, column=0, padx=10, pady=10, sticky=W)
        self.out_theating = ttk.Label(master=self.frm_timing, text="")
        self.out_theating.grid(row=1, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_timing, text="Cooling").grid(row=2, column=0, padx=10, pady=10, sticky=W)
        self.out_tcooling = ttk.Label(master=self.frm_timing, text="")
        self.out_tcooling.grid(row=2, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_timing, text="Start Date").grid(row=3, column=0, padx=10, pady=10, sticky=W)
        self.out_dstart = ttk.Label(master=self.frm_timing, text="")
        self.out_dstart.grid(row=3, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_timing, text="Start Time").grid(row=4, column=0, padx=10, pady=10, sticky=W)
        self.out_tstart = ttk.Label(master=self.frm_timing, text="")
        self.out_tstart.grid(row=4, column=1, padx=10, pady=10, sticky=W)

        # Info section about the measurement file and its file version
        self.frm_device = ttk.Labelframe(self.parent, text="Device Information")
        self.frm_device.grid(row=4, column=0, padx=10, pady=10, sticky="nwe")
        ttk.Label(master=self.frm_device, text="Device").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.out_device = ttk.Label(master=self.frm_device, text="")
        self.out_device.grid(row=0, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_device, text="File Version").grid(row=1, column=0, padx=10, pady=10, sticky=W)
        self.out_fileversion = ttk.Label(master=self.frm_device, text="")
        self.out_fileversion.grid(row=1, column=1, padx=10, pady=10, sticky=W)

        # Info section for Offset Values of Channel 0
        self.frm_ch0set = ttk.Labelframe(self.parent, text="CH0 Settings")
        self.frm_ch0set.grid(row=0, column=1, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_ch0set, text="Offset").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.out_ch0offset = ttk.Label(master=self.frm_ch0set, text="")
        self.out_ch0offset.grid(row=0, column=1, padx=10, pady=10, sticky=W)

        # Info section for Offset Values of Channel 1-3
        self.frm_ch13set = ttk.Labelframe(self.parent, text="CH1-3 Settings")
        self.frm_ch13set.grid(row=1, column=1, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_ch13set, text="Offset").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.out_ch13offset = ttk.Label(master=self.frm_ch13set, text="")
        self.out_ch13offset.grid(row=0, column=1, padx=10, pady=10, sticky=W)

        # Info section for sense current
        self.frm_sense = ttk.Labelframe(self.parent, text="Sense Current")
        self.frm_sense.grid(row=2, column=1, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_sense, text="I_Sense").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.out_isense = ttk.Label(master=self.frm_sense, text="")
        self.out_isense.grid(row=0, column=1, padx=10, pady=10, sticky=W)

        ####################################################################
        #### Info Sections with calibration values of each junction ########
        ####################################################################

        self.frm_dut_calibration = ttk.Labelframe(self.parent, text="DUT Calibration Values")
        self.frm_dut_calibration.grid(row=0, column=2, rowspan=4, columnspan=3, padx=10, pady=10, sticky="nwe")

        self.out_ch_cal_name: list[ttk.Label | None] = [None] * 3
        self.out_ch_cal_offs: list[ttk.Label | None] = [None] * 3
        self.out_ch_cal_lin: list[ttk.Label | None] = [None] * 3
        self.out_ch_cal_quad: list[ttk.Label | None] = [None] * 3

        for idx in range(0, 3):      # TODO: Add scalability to this

            self.frm_dut_cal_ch = ttk.Labelframe(self.frm_dut_calibration, text=f"Channel CH{idx}")
            self.frm_dut_cal_ch.grid(row=0, column=idx, padx=5, pady=5, sticky=NSEW)

            ttk.Label(master=self.frm_dut_cal_ch, text="Name").grid(row=0, column=0, padx=10, pady=10, sticky=W)
            self.out_ch_cal_name[idx] = ttk.Label(master=self.frm_dut_cal_ch, text="")
            self.out_ch_cal_name[idx].grid(row=0, column=1, padx=10, pady=10, sticky=W)  # type: ignore

            ttk.Label(master=self.frm_dut_cal_ch, text="Offset").grid(row=1, column=0, padx=10, pady=10, sticky=W)
            self.out_ch_cal_offs[idx] = ttk.Label(master=self.frm_dut_cal_ch, text="")
            self.out_ch_cal_offs[idx].grid(row=1, column=1, padx=10, pady=10, sticky=W)  # type: ignore

            ttk.Label(master=self.frm_dut_cal_ch, text="Lin. Gain").grid(row=2, column=0, padx=10, pady=10, sticky=W)
            self.out_ch_cal_lin[idx] = ttk.Label(master=self.frm_dut_cal_ch, text="")
            self.out_ch_cal_lin[idx].grid(row=2, column=1, padx=10, pady=10, sticky=W)  # type: ignore

            ttk.Label(master=self.frm_dut_cal_ch, text="Quad. Gain").grid(row=3, column=0, padx=10, pady=10, sticky=W)
            self.out_ch_cal_quad[idx] = ttk.Label(master=self.frm_dut_cal_ch, text="")
            self.out_ch_cal_quad[idx].grid(row=3, column=1, padx=10, pady=10, sticky=W)  # type: ignore

        ####################################################################
        #### Info sections with values calculated from the measurements ####
        ####################################################################
        self.frm_heating_info = ttk.Labelframe(self.parent, text="Heating Values")
        self.frm_heating_info.grid(row=4, column=1, rowspan=3, padx=10, pady=10, sticky="nwe")
        ttk.Label(master=self.frm_heating_info, text="Current").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.out_i_heat = ttk.Label(master=self.frm_heating_info, text="")
        self.out_i_heat.grid(row=0, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_heating_info, text="Voltage").grid(row=1, column=0, padx=10, pady=10, sticky=W)
        self.out_u_heat = ttk.Label(master=self.frm_heating_info, text="")
        self.out_u_heat.grid(row=1, column=1, padx=10, pady=10, sticky=W)

        ttk.Label(master=self.frm_heating_info, text="Power").grid(row=2, column=0, padx=10, pady=10, sticky=W)
        self.out_p_heat = ttk.Label(master=self.frm_heating_info, text="")
        self.out_p_heat.grid(row=2, column=1, padx=10, pady=10, sticky=W)

        self.signal_quality_panel = SignalQualityPanel(self.parent)
        self.signal_quality_panel.grid(row=4, column=2, columnspan=3, rowspan=5, sticky="ew", padx=4, pady=(6, 4))

    def update_widget(self, data: UttaZthProcessing) -> None:
        """Refreshes displayed metadata, calibration coefficients, and heating values.

        Args:
            data (UttaZthProcessing): Processing pipeline holding metadata and Zth results.
        """
        meta = data.meta_data
        zth_res = data.zth_result

        if hasattr(self, "signal_quality_panel"):
            # print(data.signal_quality)
            self.signal_quality_panel.update_from_utta_data(data)

        self.out_tpreheat.configure(text=f"{meta.TPreheat:,} s")
        self.out_theating.configure(text=f"{meta.THeating:,} s")
        self.out_tcooling.configure(text=f"{meta.TCooling:,} s")
        self.out_isense.configure(text=f"{meta.Isense * 1000:,} mA")
        self.out_ch0offset.configure(text=f"{meta.Voffset[0] * 1000:.4} mV")
        self.out_ch13offset.configure(text=f"{meta.Voffset[1] * 1000:.4} mV")
        self.out_dstart.configure(text=meta.Measurement["StartDate"])
        self.out_tstart.configure(text=meta.Measurement["StartTime"])

        self.out_fileversion.configure(text=meta.Measurement.get("FileVersion", "unknown"))
        self.out_device.configure(text=meta.Measurement.get("DeviceVersion", "unknown"))

        for idx in range(0, data.meta_data.UseableChannels):
            ch = f"TSP{idx}"
            coeffs = meta.Channels[ch].coeffs
            coeff_units = meta.Channels[ch].coeff_units

            self.out_ch_cal_name[idx].configure(text=meta.Channels[ch].channel_name)  # type: ignore
            self.out_ch_cal_offs[idx].configure(text=f"{coeffs[0]:.5} {coeff_units[0]}")  # type: ignore
            self.out_ch_cal_lin[idx].configure(text=f"{coeffs[1]:.5} {coeff_units[1]}")  # type: ignore
            self.out_ch_cal_quad[idx].configure(text=f"{coeffs[2]:.5} {coeff_units[1]}")  # type: ignore

        self.out_i_heat.configure(text=f"{zth_res.i_heat:.4} A")
        self.out_u_heat.configure(text=f"{zth_res.u_heat:.4} V")
        self.out_p_heat.configure(text=f"{zth_res.p_heat:.4} W")


class ZthPlotsWidget(ttk.Frame):
    """Widget displaying primary and coupling Zth curves."""

    def __init__(self, parent: ttk.Frame, data: UttaZthProcessing, figwidth: int, figheight: int, screen_dpi: float, ) -> None:
        """Initializes Zth subplot grid.

        Args:
            parent (ttk.Frame): Parent container frame.
            data (UttaZthProcessing): Processing pipeline instance.
            figwidth (int): Plot figure width in pixels.
            figheight (int): Plot figure height in pixels.
            screen_dpi (float): Display DPI scaling factor.
        """
        super().__init__(parent)
        self.parent = parent
        self.data = data

        self.plots = UttaPlotData(self.parent, (figwidth, figheight), 2, 1, dpi=screen_dpi)
        self._setup_plot_mapping()

    def _setup_plot_mapping(self) -> None:
        """Maps Zth curve builders to the 2x1 subplot grid."""
        self.plots.add_plot_mapping(row=0, col=0, config_func=self.data.add_zth_curve_plot)
        self.plots.add_plot_mapping(row=1, col=0, config_func=self.data.add_zth_coupling_curve_plot)


class StructureFunctionPlotsWidget(ttk.Frame):
    """Widget displaying cumulative and differential thermal structure function curves."""

    def __init__(self, parent: ttk.Frame, data: UttaZthProcessing, figwidth: int, figheight: int, screen_dpi: float, ) -> None:
        """Initializes structure function subplot grid.

        Args:
            parent (ttk.Frame): Parent container frame.
            data (UttaZthProcessing): Processing pipeline instance.
            figwidth (int): Plot figure width in pixels.
            figheight (int): Plot figure height in pixels.
            screen_dpi (float): Display DPI scaling factor.
        """
        super().__init__(parent)
        self.parent = parent
        self.data = data

        self.plots = UttaPlotData(self.parent, (figwidth, figheight), 2, 1, dpi=screen_dpi)
        self._setup_plot_mapping()

    def _setup_plot_mapping(self) -> None:
        """Maps cumulative and differential structure function builders to the 2x1 subplot grid."""
        self.plots.add_plot_mapping(row=0, col=0, config_func=self.data.add_cumulative_structure_function_plot)
        self.plots.add_plot_mapping(row=1, col=0, config_func=self.data.add_differential_structure_function_plot)


class SettingsWidget(ttk.Frame):
    """Widget for editing cooling, material, export, deconvolution, and structure function settings."""

    def __init__(self, parent_frm: ttk.Frame, parent_app: Any, data: UttaZthProcessing, logger: logging.Logger | None, ) -> None:
        """Builds settings controls populated from `data.settings`.

        Args:
            parent_frm (ttk.Frame): Parent container frame.
            parent_app (Any): Main application controller providing `update_calculations`.
            data (UttaZthProcessing): Processing pipeline instance.
            logger (logging.Logger | None): Optional logger handle.
        """
        super().__init__(parent_frm)

        if logger is None:
            self.logger = logging.getLogger("dummy")
            self.logger.addHandler(logging.NullHandler())
            self.logger.propagate = False # Important: prevents forwarding to the root logger
        else:
            self.logger = logger

        self._parent = parent_frm
        self._parent_app = parent_app
        self._data = data
        self._parent.grid_columnconfigure([0, 1, 2, 3], minsize=250)

        cfg = self._data.settings
        cool_cfg = cfg.cooling

        # Zero Current Detection
        self.frm_zero_curr = ttk.Labelframe(self._parent, text="Zero Current Detection")
        self.frm_zero_curr.grid(row=0, column=0, padx=10, pady=10, sticky="nwe")

        self.frm_zero_curr_method = ttk.Labelframe(self.frm_zero_curr, text="Detection Method")
        self.frm_zero_curr_method.grid(row=0, column=0, columnspan=2, padx=10, pady=10, sticky="nwe")

        self.ctrl_zero_curr_method_set = tk.StringVar(self)
        self.ctrl_zero_curr_method_set.set(cool_cfg.zero_current_detection_mode)

        self.ctrl_zero_curr_method_min = ttk.Radiobutton(master=self.frm_zero_curr_method,
                                                         text="Minimum Current",
                                                         variable=self.ctrl_zero_curr_method_set,
                                                         value="Minimum", )
        self.ctrl_zero_curr_method_min.grid(row=0, column=0, padx=10, pady=10, sticky="nwe")
        self.ctrl_zero_curr_method_rat = ttk.Radiobutton(master=self.frm_zero_curr_method,
                                                         text="Current Ratio",
                                                         variable=self.ctrl_zero_curr_method_set,
                                                         value="Ratio", )
        self.ctrl_zero_curr_method_rat.grid(row=1, column=0, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_zero_curr, text="Current Ratio", anchor=W).grid(row=1, column=0, padx=10, pady=10, sticky=W)

        self.spinb_zero_curr_ratio = ttk.Spinbox(master=self.frm_zero_curr, width=5,
                                                 from_=0.0, to=1.00, increment=0.01,
                                                 state="readonly", )
        self.spinb_zero_curr_ratio.grid(row=1, column=1, padx=10, pady=10, sticky=E)
        self.spinb_zero_curr_ratio.set(value=cool_cfg.zero_current_detection_ratio)
        ToolTip(self.spinb_zero_curr_ratio,
                text="Defines the ratio of the current step\n"
                     "(heating current - no current) where the\n"
                     "postprocessing algorithm considers the\n"
                     "heating current as switched off.\n"
                     "e.g. 0.3 = 30% of the heating current.", )

        # Semiconductor Parameters
        self.frm_material_const = ttk.Labelframe(self._parent, text="Semiconductor Parameters")
        self.frm_material_const.grid(row=0, column=1, padx=10, pady=10, sticky="nwe")

        ttk.Label(self.frm_material_const, text="C_th").grid(row=0, column=0, padx=10, pady=10, sticky=W)
        ttk.Label(self.frm_material_const, text=u"J/(kg\u2219K)").grid(row=0, column=2, padx=1, pady=10, sticky=W)
        ttk.Label(self.frm_material_const, text=u"\u03C1").grid(row=1, column=0, padx=10, pady=10, sticky=W)
        ttk.Label(self.frm_material_const, text=u"kg/\u33A5").grid(row=1, column=2, padx=1, pady=10, sticky=W)
        ttk.Label(self.frm_material_const, text=u"\u03BA").grid(row=2, column=0, padx=10, pady=10, sticky=W)
        ttk.Label(self.frm_material_const, text=u"W/(m\u2219K)").grid(row=2, column=2, padx=1, pady=10, sticky=W)

        self.spinb_material_cth = ttk.Spinbox(master=self.frm_material_const,
                                              width=8,
                                              from_=0.0, to=10000.00, increment=0.01,
                                              state="readonly", )
        self.spinb_material_cth.grid(row=0, column=1, padx=1, pady=10, sticky=W)
        self.spinb_material_cth.set(value=cool_cfg.cth_si)
        ToolTip(self.spinb_material_cth,
                text="Thermal specific heat capacitance\nof the semiconductor in the active area.", )

        self.spinb_material_rho = ttk.Spinbox(master=self.frm_material_const,
                                              width=8,
                                              from_=0.0, to=10000.00, increment=0.01,
                                              state="readonly", )
        self.spinb_material_rho.grid(row=1, column=1, padx=1, pady=10, sticky=W)
        self.spinb_material_rho.set(value=cool_cfg.rho_si)
        ToolTip(self.spinb_material_rho, text="Specific density of the semiconductor")

        self.spinb_material_kappa = ttk.Spinbox(master=self.frm_material_const,
                                                width=8,
                                                from_=0.0, to=10000.00, increment=0.01,
                                                state="readonly", )
        self.spinb_material_kappa.grid(row=2, column=1, padx=1, pady=10, sticky=W)
        self.spinb_material_kappa.set(value=cool_cfg.kappa_si)
        ToolTip(self.spinb_material_kappa, text="Specific heat transmissivity\n of the semiconductor")

        # Zth Export Settings
        self.frm_zth_export = ttk.Labelframe(self._parent, text="Zth Export Settings")
        self.frm_zth_export.grid(row=0, column=2, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_zth_export, text="Samples/Decade", anchor=W).grid(row=0, column=0, padx=10, pady=10, sticky=W)

        self.spinb_zth_export_samp_dec = ttk.Spinbox(master=self.frm_zth_export,
                                                     width=5,
                                                     from_=1, to=100, increment=1,
                                                     state="readonly", )
        self.spinb_zth_export_samp_dec.grid(row=0, column=1, padx=10, pady=10, sticky=W)
        self.spinb_zth_export_samp_dec.set(value=cfg.export_zth_samples_decade)

        # TDIM Export Settings
        self.frm_tdim_export = ttk.Labelframe(self._parent, text="TDIM Export Settings")
        self.frm_tdim_export.grid(row=0, column=3, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_tdim_export, text="Max. Points", anchor=W).grid(row=0, column=0, padx=10, pady=10, sticky=W)
        self.spinb_max_points = ttk.Spinbox(master=self.frm_tdim_export,
                                            width=7,
                                            from_=10000, to=1000000, increment=1, )
        self.spinb_max_points.grid(row=0, column=1, padx=10, pady=10, sticky=W)
        self.spinb_max_points.set(value=cfg.export_tdim_max_points)
        ToolTip(self.spinb_max_points,
                text="The maximum number of samples the\nTDIM-Export file shall contain.", )

        ttk.Label(master=self.frm_tdim_export, text="Reduce above", anchor=W).grid(row=1, column=0, padx=10, pady=10, sticky=W)
        ttk.Label(master=self.frm_tdim_export, text="s", anchor=W).grid(row=1, column=2, padx=1, pady=10, sticky=W)
        self.spinb_reduce = ttk.Spinbox(master=self.frm_tdim_export,
                                        width=7,
                                        from_=10.0, to=1000.0, increment=1, )
        self.spinb_reduce.set(value=cfg.export_tdim_reduce_time)
        self.spinb_reduce.grid(row=1, column=1, padx=10, pady=10, sticky=W)

        # PyRth Deconvolution Settings
        self.frm_pyrth_deconv = ttk.Labelframe(self._parent, text="PyRth Deconvolution")
        self.frm_pyrth_deconv.grid(row=5, column=0, rowspan=4, columnspan=2, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_pyrth_deconv, text="Algorithm", anchor=W).grid(row=0, column=0, padx=5, pady=5, sticky=W)
        self.pyrth_mode_var = tk.StringVar(self, value=cfg.pyrth_deconv_mode)
        self.cmb_pyrth_mode = ttk.Combobox(master=self.frm_pyrth_deconv, textvariable=self.pyrth_mode_var,
                                           values=["bayesian", "fourier", "lasso", "adaptive"], state="readonly", width=12, )
        self.cmb_pyrth_mode.grid(row=0, column=1, padx=5, pady=5, sticky=W)

        ttk.Label(master=self.frm_pyrth_deconv, text="Log Time Points", anchor=W).grid(row=1, column=0, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_log_time_size = ttk.Spinbox(master=self.frm_pyrth_deconv, width=10,
                                                     from_=50, to=2000, increment=10, )
        self.spinb_pyrth_log_time_size.grid(row=1, column=1, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_log_time_size.set(value=cfg.pyrth_log_time_size)

        ttk.Label(master=self.frm_pyrth_deconv, text="Bayesian Steps", anchor=W).grid(row=2, column=0, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_bay_steps = ttk.Spinbox(master=self.frm_pyrth_deconv, width=10,
                                                 from_=10, to=10000, increment=50, )
        self.spinb_pyrth_bay_steps.grid(row=2, column=1, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_bay_steps.set(value=cfg.pyrth_bay_steps)

        ttk.Label(master=self.frm_pyrth_deconv, text="FFT Filter", anchor=W).grid(row=3, column=0, padx=5, pady=5, sticky=W)
        self.pyrth_filter_var = tk.StringVar(self, value=cfg.pyrth_filter_name)
        self.cmb_pyrth_filter = ttk.Combobox(master=self.frm_pyrth_deconv, textvariable=self.pyrth_filter_var,
                                             values=["hann", "gauss", "fermi", "nuttall", "blackman_nuttall", "blackman_harris", "rectangular"],
                                             state="readonly", width=14, )
        self.cmb_pyrth_filter.grid(row=3, column=1, padx=5, pady=5, sticky=W)

        ttk.Label(master=self.frm_pyrth_deconv, text="FFT Filter Range", anchor=W).grid(row=4, column=0, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_filter_range = ttk.Spinbox(master=self.frm_pyrth_deconv, width=10,
                                                    from_=0.05, to=1.0, increment=0.05, )
        self.spinb_pyrth_filter_range.grid(row=4, column=1, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_filter_range.set(value=cfg.pyrth_filter_range)

        ttk.Label(master=self.frm_pyrth_deconv, text="LASSO Alpha", anchor=W).grid(row=5, column=0, padx=5, pady=5, sticky=W)
        self.entry_pyrth_lasso_alpha = ttk.Entry(master=self.frm_pyrth_deconv, width=12)
        self.entry_pyrth_lasso_alpha.grid(row=5, column=1, padx=5, pady=5, sticky=W)
        self.entry_pyrth_lasso_alpha.insert(0, str(cfg.pyrth_lasso_alpha))

        ttk.Label(master=self.frm_pyrth_deconv, text="LASSO CV Folds", anchor=W).grid(row=6, column=0, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_lasso_cv = ttk.Spinbox(master=self.frm_pyrth_deconv, width=10,
                                                from_=1, to=20, increment=1, )
        self.spinb_pyrth_lasso_cv.grid(row=6, column=1, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_lasso_cv.set(value=cfg.pyrth_lasso_cv_folds)

        # PyRth Structure Function Settings
        self.frm_pyrth_struc = ttk.Labelframe(self._parent, text="PyRth Structure Function")
        self.frm_pyrth_struc.grid(row=5, column=2, rowspan=4, columnspan=2, padx=10, pady=10, sticky="nwe")

        ttk.Label(master=self.frm_pyrth_struc, text="Cauer Method", anchor=W).grid(row=0, column=0, padx=5, pady=5, sticky=W)
        self.pyrth_struc_method_var = tk.StringVar(self, value=cfg.pyrth_struc_method)
        self.cmb_pyrth_struc_method = ttk.Combobox(master=self.frm_pyrth_struc,
                                                   textvariable=self.pyrth_struc_method_var,
                                                   values=["sobhy", "lanczos", "boor_golub", "khatwani", "polylong"],
                                                   state="readonly", width=14, )
        self.cmb_pyrth_struc_method.grid(row=0, column=1, padx=5, pady=5, sticky=W)

        ttk.Label(master=self.frm_pyrth_struc, text="Network Stages", anchor=W).grid(row=1, column=0, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_struc_stages = ttk.Spinbox(master=self.frm_pyrth_struc, width=10,
                                                    from_=10, to=500, increment=10, )
        self.spinb_pyrth_struc_stages.grid(row=1, column=1, padx=5, pady=5, sticky=W)
        self.spinb_pyrth_struc_stages.set(value=cfg.pyrth_struc_stages)

        # APPLY SETTINGS Button
        self.btn_apply_settings = ttk.Button(master=self._parent,
                                             text="Apply Settings",
                                             command=self.apply_settings,
                                             style="dark", )
        self.btn_apply_settings.grid(row=5, column=4, padx=10, pady=10, sticky="se")

    def apply_settings(self) -> None:
        """Writes modified GUI settings back to `self._data.settings`, saves INI, and recalculates."""
        self.logger.info("GUI Settings changed")

        cfg = self._data.settings
        cool_cfg = cfg.cooling

        cool_cfg.zero_current_detection_mode = self.ctrl_zero_curr_method_set.get()
        cool_cfg.zero_current_detection_ratio = float(self.spinb_zero_curr_ratio.get())
        cfg.export_zth_samples_decade = int(self.spinb_zth_export_samp_dec.get())

        cool_cfg.cth_si = float(self.spinb_material_cth.get())
        cool_cfg.rho_si = float(self.spinb_material_rho.get())
        cool_cfg.kappa_si = float(self.spinb_material_kappa.get())

        cfg.export_tdim_max_points = int(self.spinb_max_points.get())
        cfg.export_tdim_reduce_time = float(self.spinb_reduce.get())

        cfg.pyrth_deconv_mode = self.pyrth_mode_var.get()
        cfg.pyrth_log_time_size = int(float(self.spinb_pyrth_log_time_size.get()))
        cfg.pyrth_bay_steps = int(float(self.spinb_pyrth_bay_steps.get()))
        cfg.pyrth_filter_name = self.pyrth_filter_var.get()
        cfg.pyrth_filter_range = float(self.spinb_pyrth_filter_range.get())
        cfg.pyrth_lasso_alpha = float(self.entry_pyrth_lasso_alpha.get())
        cfg.pyrth_lasso_cv_folds = int(float(self.spinb_pyrth_lasso_cv.get()))

        cfg.pyrth_struc_method = self.pyrth_struc_method_var.get()
        cfg.pyrth_struc_stages = int(float(self.spinb_pyrth_struc_stages.get()))

        # Save updated settings to INI file via main app or pipeline helper
        if hasattr(self._parent_app, "save_settings"):
            self._parent_app.save_settings()
        elif hasattr(self._parent_app, "config_dir"):
            self._data.save_settings(self._parent_app.config_dir)
        elif hasattr(self._parent_app, "gui_name"):
            self._data.save_settings(self._parent_app.gui_name)

        self._parent_app.update_calculations()


class DeconvPlotsWidget(ttk.Frame):
    """Widget displaying deconvolution Zth, tau spectrum, and error plots."""

    def __init__(self, parent: ttk.Frame, data: UttaZthProcessing, figwidth: int, figheight: int, screen_dpi: float, ) -> None:
        """Initializes deconvolution subplot grid.

        Args:
            parent (ttk.Frame): Parent container frame.
            data (UttaZthProcessing): Processing pipeline instance.
            figwidth (int): Plot figure width in pixels.
            figheight (int): Plot figure height in pixels.
            screen_dpi (float): Display DPI scaling factor.
        """
        super().__init__(parent)
        self.parent = parent
        self.data = data

        self.plots = UttaPlotData(self.parent, (figwidth, figheight), 3, 1, dpi=screen_dpi)
        self._setup_plot_mapping()

    def _setup_plot_mapping(self) -> None:
        """Maps deconvolution plot builders to the 3x1 subplot grid."""
        self.plots.add_plot_mapping(row=0, col=0, config_func=self.data.add_deconv_zth_output_plot)
        self.plots.add_plot_mapping(row=1, col=0, config_func=self.data.add_deconv_tau_output_plot)
        self.plots.add_plot_mapping(row=2, col=0, config_func=self.data.add_zth_deconvolution_error_plot)
