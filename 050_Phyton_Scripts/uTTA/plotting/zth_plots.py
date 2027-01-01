#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    zth_plots.py
Description:    Plot configuration builders for uTTA measurement, cooling,
                thermal impedance (Zth), deconvolution, and structure function curves.

Author:         wtronics
Date:           12.12.2026
Version:        $VERSION$
"""

from dataclasses import dataclass
import matplotlib.ticker as ticker
import numpy as np
from in_out.cal_files import UTTAMetaData
from core.measurement import MeasurementData, ZthResult
from plotting.plot_engine import UttaPlotConfiguration
from utils.array_helpers import as_2d_channel_array


@dataclass
class DeconvolutionPlotData:
    """Input arrays and parameters required for deconvolution plots.

    Attributes:
        z (np.ndarray): Log-time grid `ln(t)` used during deconvolution.
        a_z (np.ndarray): Resampled input Zth curve on grid `z`.
        deconvolved_spectrum (np.ndarray): Deconvolved time-constant spectrum.
        zth_deconvolved (np.ndarray): Reconstructed Zth curve after deconvolution.
        method (str): Name of the PyRth deconvolution algorithm used.
    """
    z: np.ndarray
    a_z: np.ndarray
    deconvolved_spectrum: np.ndarray
    zth_deconvolved: np.ndarray
    method: str = "bayesian"


@dataclass
class StructureFunctionPlotData:
    """Input arrays and metadata required for thermal structure function plots.

    Attributes:
        rth_struc (np.ndarray): Cumulative thermal resistance axis in K/W.
        cth_cum (np.ndarray): Cumulative thermal capacitance in J/K.
        diff_struc (np.ndarray): Differential structure function dCth/dRth in J/(K*W).
        struc_method (str): Cauer transformation algorithm name.
        total_cauer_rth (float | None): Total Cauer chain thermal resistance in K/W.
    """
    rth_struc: np.ndarray
    cth_cum: np.ndarray
    diff_struc: np.ndarray
    struc_method: str = "sobhy"
    total_cauer_rth: float | None = None



def make_cooling_curve_start_plot(measurement: MeasurementData, result: ZthResult, meta_data: UTTAMetaData, addon_samples: int = 100, ) -> UttaPlotConfiguration:
    """Creates a dual-axis plot showing the heating switch-off and cooling start.

    Args:
        measurement (MeasurementData): Measurement time-series container.
        result (ZthResult): Cooling evaluation results containing `cooling_start_idx`.
        meta_data (UTTAMetaData): Metadata containing block counts and channel names.
        addon_samples (int): Number of samples plotted after cooling start. Defaults to 100.

    Returns:
        UttaPlotConfiguration: Dual Y-axis plot configuration for diode voltage and current.
    """
    pre_cooling_samples = meta_data.CoolingStartBlock * meta_data.SamplesPerDecade
    start = min(measurement.cooling_start_idx + pre_cooling_samples, len(measurement.time_full) - 1)
    start_time = measurement.time_full[start]
    before_start = max(0, min(pre_cooling_samples, start))
    after_start = min(len(measurement.time_full), start + addon_samples)

    tsp0_name = meta_data.Channels["TSP0"].channel_name

    prim_lines = [
        {
            "x_data": measurement.time_full[before_start:start] - start_time,
            "y_data": as_2d_channel_array(measurement.udiode_full, meta_data.UseableChannels)[0, before_start:start],
            "label": f"{tsp0_name} before Zero-Current",
            "axis": 0,
            "style": {"color": "red", "marker": "x"},
        },
        {
            "x_data": measurement.time_full[start:after_start] - start_time,
            "y_data": as_2d_channel_array(measurement.udiode_full, meta_data.UseableChannels)[0, start:after_start],
            "label": f"{tsp0_name} after Zero-Current",
            "axis": 0,
            "style": {"color": "red"},
        },
    ]

    sec_lines = [
        {
            "x_data": measurement.time_full[before_start:start] - start_time,
            "y_data": measurement.current_full[before_start:start],
            "label": "Current before",
            "axis": 1,
            "style": {"color": "blue", "marker": "x"},
        },
        {
            "x_data": measurement.time_full[start:after_start] - start_time,
            "y_data": measurement.current_full[start:after_start],
            "label": "Current after",
            "axis": 1,
            "style": {"color": "blue"},
        },
    ]

    formatter = ticker.EngFormatter(unit="s")

    return UttaPlotConfiguration(
        plot_type="dual_y_axis",
        data=prim_lines,
        secondary_data=sec_lines,
        x_label="Time / [s]",
        x_scale_formatter=formatter,
        y_label="Diode Voltage / [V]",
        secondary_y_label="Heating Current  / [A]",
        title="Cooling Curve Start section",
    )


def make_input_tsp_measure_curve_plot(measurement: MeasurementData, meta_data: UTTAMetaData, ) -> UttaPlotConfiguration:
    """Creates a linear plot of diode voltages across the full measurement duration.

    Args:
        measurement (MeasurementData): Measurement time-series container.
        meta_data (UTTAMetaData): Metadata containing active TSP channel names and count.

    Returns:
        UttaPlotConfiguration: Line plot configuration for full diode voltages.
    """
    lines = []
    for ch_idx in range(meta_data.UseableChannels):
        ch_tsp = f"TSP{ch_idx}"
        if meta_data.Channels[ch_tsp].channel_name != "OFF":
            lines.append(
                {
                    "x_data": measurement.time_full,
                    "y_data": as_2d_channel_array(measurement.udiode_full, meta_data.UseableChannels)[ch_idx, :],
                    "label": meta_data.Channels[ch_tsp].channel_name,
                    "axis": 0,
                }
            )

    return UttaPlotConfiguration(
        plot_type="line",
        data=lines,
        x_label="Time / [s]",
        y_label="Diode Voltage / [V]",
        title="Diode Voltages of the full measurement",
    )


def make_tsp_measure_cooling_curve_plot(measurement: MeasurementData, meta_data: UTTAMetaData, ) -> UttaPlotConfiguration:
    """Creates a semi-log plot of diode voltages during the cooling section.

    Args:
        measurement (MeasurementData): Measurement time-series container.
        meta_data (UTTAMetaData): Metadata containing active TSP channel names and count.

    Returns:
        UttaPlotConfiguration: Log-X line plot configuration for cooling diode voltages.
    """
    prim_lines = []
    for ch_idx in range(meta_data.UseableChannels):
        ch_tsp = f"TSP{ch_idx}"
        if meta_data.Channels[ch_tsp].channel_name != "OFF":
            prim_lines.append(
                {
                    "x_data": measurement.time_cooling,
                    "y_data": as_2d_channel_array(measurement.udiode_cooling, meta_data.UseableChannels)[ch_idx, :],
                    "label": meta_data.Channels[ch_tsp].channel_name,
                    "axis": 0,
                }
            )

    return UttaPlotConfiguration(
        plot_type="line",
        x_scale="log",
        data=prim_lines,
        x_label="Time / [s]",
        y_label="Diode Voltage / [V]",
        title="Diode Voltages of the cooling section",
    )


def make_input_current_measure_curve_plot(measurement: MeasurementData, ) -> UttaPlotConfiguration:
    """Creates a linear plot of drive current over the full measurement duration.

    Args:
        measurement (MeasurementData): Measurement time-series container.

    Returns:
        UttaPlotConfiguration: Line plot configuration for full drive current.
    """
    lines = [
        {
            "x_data": measurement.time_full,
            "y_data": measurement.current_full,
            "label": "Current",
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        data=lines,
        x_label="Time / [s]",
        y_label="Current / [A]",
        title="Drive current",
    )


def make_current_measure_cooling_curve_plot(measurement: MeasurementData, ) -> UttaPlotConfiguration:
    """Creates a plot of drive current during the cooling section.

    Args:
        measurement (MeasurementData): Measurement time-series container.

    Returns:
        UttaPlotConfiguration: Line plot configuration for cooling drive current.
    """
    lines = [
        {
            "x_data": measurement.time_cooling,
            "y_data": measurement.current_cooling,
            "label": "Current",
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        data=lines,
        x_label="Time / [s]",
        y_label="Current / [A]",
        title="Drive current in the cooling section",
    )


def make_diode_dt_curve_plot(measurement: MeasurementData, result: ZthResult, meta_data: UTTAMetaData, ) -> UttaPlotConfiguration:
    """Creates a semi-log plot of interpolated diode temperature curves during cooling.

    Args:
        measurement (MeasurementData): Measurement time-series container.
        result (ZthResult): Zth result container holding `t_dio_extrapolated`.
        meta_data (UTTAMetaData): Metadata containing active TSP channel names and count.

    Returns:
        UttaPlotConfiguration: Log-X line plot configuration for diode temperature curves.
    """
    lines = []
    for ch_idx in range(meta_data.UseableChannels):
        ch_tsp = f"TSP{ch_idx}"
        if meta_data.Channels[ch_tsp].channel_name != "OFF":
            lines.append(
                {
                    "x_data": measurement.time_cooling,
                    "y_data": as_2d_channel_array(result.t_dio_extrapolated, meta_data.UseableChannels)[ch_idx, :],
                    "label": meta_data.Channels[ch_tsp].channel_name,
                    "axis": 0,
                }
            )

    return UttaPlotConfiguration(
        plot_type="line",
        x_scale="log",
        data=lines,
        x_label="Time / [s]",
        y_label=r"$\Delta$T Diode / [K]",
        title=r"Calculated Diode $\Delta$T of the cooling section",
    )


def make_thermocouple_plot(measurement: MeasurementData, ) -> UttaPlotConfiguration:
    """Creates a plot of measured thermocouple temperatures over sample index.

    Args:
        measurement (MeasurementData): Measurement time-series container holding `tc`.

    Returns:
        UttaPlotConfiguration: Line plot configuration for thermocouple channels.
    """
    lines = []
    if len(measurement.tc) > 0 and len(measurement.tc[0]) > 0:
        n_samples = len(measurement.tc[0])
        num_tc = min(4, len(measurement.tc))
        for ch_idx in range(num_tc):
            lines.append(
                {
                    "x_data": np.arange(0, n_samples),
                    "y_data": measurement.tc[ch_idx],
                    "label": f"Sensor {ch_idx}",
                    "axis": 0,
                }
            )

    return UttaPlotConfiguration(
        plot_type="line",
        data=lines,
        x_label="Sample / [N]",
        y_label="Temperature / [°C]",
        title=r"Measured thermocouple temperatures during the full measurement",
    )


def make_zth_curve_plot(measurement: MeasurementData, result: ZthResult, meta_data: UTTAMetaData, ) -> UttaPlotConfiguration:
    """Creates a log-log plot of the thermal impedance Zth curve for channel 0.

    Args:
        measurement (MeasurementData): Measurement time-series container.
        result (ZthResult): Zth result container holding `zth`.
        meta_data (UTTAMetaData): Metadata containing TSP0 channel name.

    Returns:
        UttaPlotConfiguration: Log-log plot configuration for Zth of the driven channel.
    """
    lines = [
        {
            "x_data": measurement.time_cooling,
            "y_data": as_2d_channel_array(result.zth, meta_data.UseableChannels)[0, :],
            "label": meta_data.Channels["TSP0"].channel_name,
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        x_scale="log",
        y_scale="log",
        data=lines,
        x_label="Time / [s]",
        y_label="Thermal Impedance / [K/W]",
        title=r"Thermal Impedance of the driven JUT",
    )


def make_zth_coupling_curve_plot(measurement: MeasurementData, result: ZthResult, meta_data: UTTAMetaData, ) -> UttaPlotConfiguration:
    """Creates a log-log plot of thermal coupling impedance curves for monitor channels.

    Args:
        measurement (MeasurementData): Measurement time-series container.
        result (ZthResult): Zth result container holding `zth`.
        meta_data (UTTAMetaData): Metadata containing active TSP channel names and count.

    Returns:
        UttaPlotConfiguration: Log-log plot configuration for coupling Zth curves.
    """
    lines = []
    for ch_idx in range(1, meta_data.UseableChannels):
        ch_tsp = f"TSP{ch_idx}"
        if meta_data.Channels[ch_tsp].channel_name != "OFF":
            lines.append(
                {
                    "x_data": measurement.time_cooling,
                    "y_data": as_2d_channel_array(result.zth, meta_data.UseableChannels)[ch_idx, :],
                    "label": meta_data.Channels[ch_tsp].channel_name,
                    "axis": 0,
                }
            )

    return UttaPlotConfiguration(
        plot_type="line",
        x_scale="log",
        y_scale="log",
        data=lines,
        x_label="Time / [s]",
        y_label="Thermal Impedance / [K/W]",
        title=r"Thermal Impedance of the monitored JUT",
    )


# ---------------------------------------------------------------------------
# Deconvolution plots (PyRth backend)
# ---------------------------------------------------------------------------

def make_deconv_tau_output_plot(deconv_data: DeconvolutionPlotData) -> UttaPlotConfiguration:
    """Creates a plot of the deconvolved spectrum over log-time `z = ln(t)`.

    Args:
        deconv_data (DeconvolutionPlotData): Deconvolution output arrays.

    Returns:
        UttaPlotConfiguration: Plot configuration for the deconvolved spectrum.
    """
    lines = [
        {
            "x_data": deconv_data.z,
            "y_data": deconv_data.deconvolved_spectrum,
            "label": f"Deconvolved ({deconv_data.method})",
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        data=lines,
        x_label="ln(Tau / [s])",
        y_label="Zth / [K/W]",
        title="Deconvolved Time-Constant Spectrum",
    )


def make_zth_deconvolution_error_plot(deconv_data: DeconvolutionPlotData) -> UttaPlotConfiguration:
    """Creates a plot of the residual difference between reconstructed and input Zth.

    Args:
        deconv_data (DeconvolutionPlotData): Deconvolution output arrays.

    Returns:
        UttaPlotConfiguration: Plot configuration for the deconvolution error.
    """
    lines = [
        {
            "x_data": deconv_data.z,
            "y_data": deconv_data.zth_deconvolved - deconv_data.a_z,
            "label": f"Delta Zth ({deconv_data.method})",
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        data=lines,
        x_label="ln(Tau / [s])",
        y_label="Thermal Impedance / [K/W]",
        title="Deconvolved Thermal Impedance Error",
    )


def make_deconv_zth_output_plot(deconv_data: DeconvolutionPlotData) -> UttaPlotConfiguration:
    """Creates a semi-log plot comparing reconstructed Zth against the input curve.

    Args:
        deconv_data (DeconvolutionPlotData): Deconvolution output arrays.

    Returns:
        UttaPlotConfiguration: Log-X plot configuration for reconstructed vs. input Zth.
    """
    time_axis = np.exp(deconv_data.z)
    lines = [
        {
            "x_data": time_axis,
            "y_data": deconv_data.zth_deconvolved,
            "label": f"Reconstructed Zth ({deconv_data.method})",
            "axis": 0,
        },
        {
            "x_data": time_axis,
            "y_data": deconv_data.a_z,
            "label": "Input Zth Curve",
            "axis": 0,
        },
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        x_scale="log",
        data=lines,
        x_label="Time / [s]",
        y_label="Thermal Impedance / [K/W]",
        title="Thermal Impedance",
    )


# ---------------------------------------------------------------------------
# Structure Function plots (PyRth backend)
# ---------------------------------------------------------------------------

def make_cumulative_structure_function_plot(struc_data: StructureFunctionPlotData) -> UttaPlotConfiguration:
    """Creates a semi-log-Y plot of the cumulative thermal structure function Cth(Rth)."""
    # Cap extreme asymptotic Cth spikes near static Rth (typical assemblies stay well below 1e3 J/K)
    rth_plot, cth_plot = _limit_structure_y_values(
        struc_data.rth_struc,
        struc_data.cth_cum,
        max_y_cap=1e5,
        upper_percentile=99.5,
    )
    lines = [
        {
            "x_data": rth_plot,
            "y_data": cth_plot,
            "label": f"Cumulative Structure Function ({struc_data.struc_method})",
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        y_scale="log",
        data=lines,
        x_label="Cumulative Thermal Resistance Rth / [K/W]",
        y_label="Cumulative Thermal Capacitance Cth / [J/K]",
        title="Cumulative Structure Function",
        vertical_lines=_build_total_cauer_rth_vlines(struc_data.total_cauer_rth)
    )


def make_differential_structure_function_plot(struc_data: StructureFunctionPlotData) -> UttaPlotConfiguration:
    """Creates a semi-log-Y plot of the differential thermal structure function dCth/dRth."""
    # Cap extreme differential spikes caused by tiny dRth steps in flat cooling regions
    rth_plot, diff_plot = _limit_structure_y_values(
        struc_data.rth_struc,
        struc_data.diff_struc,
        max_y_cap=1e6,
        upper_percentile=99.5,
    )
    lines = [
        {
            "x_data": rth_plot,
            "y_data": diff_plot,
            "label": f"Differential Structure Function ({struc_data.struc_method})",
            "axis": 0,
        }
    ]

    return UttaPlotConfiguration(
        plot_type="line",
        y_scale="log",
        data=lines,
        x_label="Cumulative Thermal Resistance Rth / [K/W]",
        y_label=r"Differential Structure Function dCth/dRth / [J/(K$\cdot$W)]",
        title="Differential Structure Function",
        vertical_lines=_build_total_cauer_rth_vlines(struc_data.total_cauer_rth)
    )



def _limit_structure_y_values(rth: np.ndarray, y_vals: np.ndarray, max_y_cap: float, 
                              upper_percentile: float = 99.0, ) -> tuple[np.ndarray, np.ndarray]:
    """Filters positive finite structure values and caps extreme asymptotic spikes.

    Args:
        rth (np.ndarray): Cumulative thermal resistance values in K/W.
        y_vals (np.ndarray): Structure function values (Cth or dCth/dRth).
        max_y_cap (float): Hard upper ceiling to prevent extreme asymptotic outliers.
        upper_percentile (float): Upper percentile used to trim high-end spikes.

    Returns:
        tuple[np.ndarray, np.ndarray]: Filtered ``(rth, y_limited)`` arrays.
    """
    r_arr = np.asarray(rth, dtype=np.float64)
    y_arr = np.asarray(y_vals, dtype=np.float64)
    n_pts = min(r_arr.size, y_arr.size)
    r_arr = r_arr[:n_pts]
    y_arr = y_arr[:n_pts]

    valid = np.isfinite(r_arr) & np.isfinite(y_arr) & (y_arr > 0.0)
    if not np.any(valid):
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    r_valid = r_arr[valid]
    y_valid = y_arr[valid]

    pct_val = float(np.percentile(y_valid, upper_percentile))
    effective_upper = min(max_y_cap, max(pct_val, float(np.min(y_valid))))
    y_capped = np.minimum(y_valid, effective_upper)
    return r_valid, y_capped

def _build_total_cauer_rth_vlines(total_cauer_rth: float | None) -> list[dict]:
    """Builds the vertical reference line configuration for the total Cauer resistance.

    Args:
        total_cauer_rth (float | None): Total Cauer thermal resistance in K/W.

    Returns:
        list[dict]: Vertical line configuration list for `UttaPlotConfiguration`.
    """
    if total_cauer_rth is None or not np.isfinite(total_cauer_rth) or total_cauer_rth <= 0.0:
        return []

    return [
        {
            "x": float(total_cauer_rth),
            "label": f"Total Cauer Rth ({total_cauer_rth:.4g} K/W)",
            "color": "crimson",
            "linestyle": "--",
            "linewidth": 1.2,
        }
    ]



