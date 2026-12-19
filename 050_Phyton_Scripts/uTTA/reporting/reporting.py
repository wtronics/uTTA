#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    uTTA_Reporting.py
Description:    An HTML report generation service for uTTA Measurements.
                This module uses jinja2 and plotly to generate HTML reports with
                interactive graphs the user can zoom in and use cursors to extract measurement data.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           04.10.2025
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

import base64
from io import BytesIO
import os
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader
import matplotlib.pyplot as plt
import numpy as np
import plotly.graph_objects as go
from quantiphy import Quantity
from tkinter import filedialog as fd, messagebox as mb
import ttkbootstrap as ttk

from plotting.rc_circuit_representation import draw_cauer_rc_network, draw_foster_rc_network
from processing.pipeline import UttaZthProcessing
from thermal_network.impedance import foster_impedance_time_domain
from thermal_network.networks import FosterNetwork
from reporting.reporting_annotations import AnnotationLayoutDialog
from utils.array_helpers import compress_curve, find_nearest, as_2d_channel_array


def _resolve_total_cauer_rth(utta_data: UttaZthProcessing) -> float:
    """Returns the total thermal resistance of the Cauer chain with fallback to static Zth.

    Args:
        utta_data (UttaZthProcessing): uTTA measurement processing pipeline object.

    Returns:
        float: Total Cauer chain thermal resistance in K/W.
    """
    cauer_r = np.asarray(getattr(utta_data, "cauer_r", np.array([])), dtype=np.float64)
    if cauer_r.size > 0 and np.any(np.isfinite(cauer_r)):
        return float(np.nansum(cauer_r))

    deconv_res = getattr(utta_data, "pyrth_deconv_result", None)
    if deconv_res is not None:
        res_cauer_r = np.asarray(getattr(deconv_res, "cauer_r", np.array([])), dtype=np.float64)
        if res_cauer_r.size > 0 and np.any(np.isfinite(res_cauer_r)):
            return float(np.nansum(res_cauer_r))

    rth_stat = float(getattr(utta_data, "rth_stat", 0.0))
    if np.isfinite(rth_stat) and rth_stat > 0.0:
        return rth_stat

    zth_2d = as_2d_channel_array(utta_data.zth_result.zth, max(1, utta_data.meta_data.UseableChannels))
    return float(np.nanmax(zth_2d[0, :])) if zth_2d.size > 0 else 0.0


def _figure_to_base64_img_tag(fig: Any, alt_text: str) -> str:
    """Renders a Matplotlib figure to a Base64-encoded PNG HTML img tag and closes it.

    Args:
        fig (Any): Matplotlib Figure instance.
        alt_text (str): Alternative text for the HTML image tag.

    Returns:
        str: Embedded HTML img tag containing the rendered figure.
    """
    buf = BytesIO()
    try:
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
        encoded = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f'<img src="data:image/png;base64,{encoded}" alt="{alt_text}" class="full-width-image">'
    finally:
        buf.close()
        plt.close(fig)


def _build_rc_fitting_report_data(fitted_rc_results: dict[str, Any] | None, time_cooling: np.ndarray, zth_measured: np.ndarray, ) -> dict[str, Any]:
    """Builds tables, schematics, overlay plot, and error plot for fitted Foster and Cauer networks.

    Args:
        fitted_rc_results (dict[str, Any] | None): Fitting result dictionary emitted by ThermalFittingWindow.
        time_cooling (np.ndarray): Cooling time vector in seconds.
        zth_measured (np.ndarray): Measured primary Zth curve in K/W.

    Returns:
        dict[str, Any]: Dictionary containing availability flag, row tables, schematics, and comparison plots.
    """
    if not fitted_rc_results or not isinstance(fitted_rc_results, dict):
        return {"Available": False}

    foster_data = fitted_rc_results.get("foster")
    if not foster_data or not isinstance(foster_data, dict):
        return {"Available": False}

    foster_r = [float(r) for r in foster_data.get("r", [])]
    foster_c = [float(c) for c in foster_data.get("c", [])]
    if not foster_r or len(foster_r) != len(foster_c):
        return {"Available": False}

    foster_rows: list[dict[str, Any]] = []
    for idx, (r_val, c_val) in enumerate(zip(foster_r, foster_c), 1):
        tau_val = r_val * c_val
        foster_rows.append({
            "element": f"RC_{idx}",
            "r_raw": r_val,
            "c_raw": c_val,
            "tau_raw": tau_val,
            "r_fmt": str(Quantity(r_val, "K/W")),
            "c_fmt": str(Quantity(c_val, "Ws/K")),
            "tau_fmt": str(Quantity(tau_val, "s")),
        })

    foster_fig = draw_foster_rc_network(len(foster_r), RValues=foster_r, CValues=foster_c)
    foster_schematic_html = _figure_to_base64_img_tag(foster_fig, "Fitted Foster RC Network")

    cauer_data = fitted_rc_results.get("cauer")
    cauer_available = False
    cauer_rows: list[dict[str, Any]] = []
    cauer_schematic_html = ""
    cauer_order = 0
    cauer_total_r = 0.0
    cauer_total_c = 0.0
    cauer_r: list[float] = []
    cauer_c: list[float] = []

    if isinstance(cauer_data, dict):
        cauer_r = [float(r) for r in cauer_data.get("r", [])]
        cauer_c = [float(c) for c in cauer_data.get("c", [])]
        if cauer_r and len(cauer_r) == len(cauer_c):
            cauer_available = True
            cauer_order = int(cauer_data.get("order", len(cauer_r)))
            cauer_total_r = float(np.sum(cauer_r))
            cauer_total_c = float(np.sum(cauer_c))
            for idx, (r_val, c_val) in enumerate(zip(cauer_r, cauer_c), 1):
                tau_val = r_val * c_val
                cauer_rows.append({
                    "element": f"RC_{idx}",
                    "r_raw": r_val,
                    "c_raw": c_val,
                    "tau_raw": tau_val,
                    "r_fmt": str(Quantity(r_val, "K/W")),
                    "c_fmt": str(Quantity(c_val, "Ws/K")),
                    "tau_fmt": str(Quantity(tau_val, "s")),
                })
            cauer_fig = draw_cauer_rc_network(len(cauer_r), RValues=cauer_r, CValues=cauer_c)
            cauer_schematic_html = _figure_to_base64_img_tag(cauer_fig, "Fitted Cauer RC Network")

    # Build Overlay and Residual Error plots comparing measured Zth against fitted networks
    t_arr = np.asarray(time_cooling, dtype=np.float64)
    z_meas_arr = np.asarray(zth_measured, dtype=np.float64)
    n_len = min(t_arr.size, z_meas_arr.size)
    t_plot = t_arr[:n_len]
    z_plot = z_meas_arr[:n_len]

    fig_overlay = go.Figure()
    fig_error = go.Figure()
    foster_rmse = 0.0

    if n_len > 0:
        fig_overlay.add_trace(go.Scatter(x=t_plot, y=z_plot, name="Measured Zth"))

        foster_net = FosterNetwork(r=np.asarray(foster_r, dtype=np.float64), c=np.asarray(foster_c, dtype=np.float64))
        z_foster_fit = foster_impedance_time_domain(foster_net, t_plot)
        foster_err = z_foster_fit - z_plot
        foster_rmse = float(np.sqrt(np.mean(foster_err**2)))
        fig_overlay.add_trace(
            go.Scatter(x=t_plot, y=z_foster_fit, name="Foster Fit", line=dict(dash="dash"))
        )
        fig_error.add_trace(go.Scatter(x=t_plot, y=foster_err, name="Foster Error (Fit - Meas)"))

    fig_overlay.update_xaxes(type="log", exponentformat="SI")
    fig_overlay.update_yaxes(type="log")
    fig_overlay.update_layout(
        width=1100,
        height=500,
        xaxis_title="Time / [s]",
        yaxis_title=r"Z<sub>th</sub> / [K/W]",
    )

    fig_error.update_xaxes(type="log", exponentformat="SI")
    fig_error.update_layout(
        width=1100,
        height=420,
        xaxis_title="Time / [s]",
        yaxis_title="ΔZ<sub>th</sub> / [K/W]",
    )

    return {
        "Available": True,
        "OverlayPlotHTML": fig_overlay.to_html(full_html=False, include_plotlyjs=False),
        "ErrorPlotHTML": fig_error.to_html(full_html=False, include_plotlyjs=False),
        "FosterRMSE": foster_rmse,
        "Foster": {
            "Order": int(foster_data.get("order", len(foster_r))),
            "TotalRth": float(np.sum(foster_r)),
            "TotalCth": float(np.sum(foster_c)),
            "Rows": foster_rows,
            "SchematicHTML": foster_schematic_html,
        },
        "Cauer": {
            "Available": cauer_available,
            "Order": cauer_order,
            "TotalRth": cauer_total_r,
            "TotalCth": cauer_total_c,
            "Rows": cauer_rows,
            "SchematicHTML": cauer_schematic_html,
        },
    }


def _build_deconvolution_plots(utta_data: UttaZthProcessing) -> tuple[str, str, str, dict[str, Any]]:
    """Builds Plotly HTML figures and summary metrics for PyRth deconvolution results.

    Args:
        utta_data (UttaZthProcessing): uTTA measurement processing pipeline object.

    Returns:
        tuple[str, str, str, dict[str, Any]]: HTML snippets for reconstructed Zth,
            time-constant spectrum, residual error, and summary metadata dictionary.
    """
    z_grid = np.asarray(getattr(utta_data, "z", np.array([])), dtype=np.float64)
    a_z = np.asarray(getattr(utta_data, "a_z", np.array([])), dtype=np.float64)
    spectrum = np.asarray(getattr(utta_data, "deconvolved_spectrum", np.array([])), dtype=np.float64)
    zth_reconstructed = np.asarray(getattr(utta_data, "zth_deconvolved", np.array([])), dtype=np.float64)

    deconv_res = getattr(utta_data, "pyrth_deconv_result", None)
    method_name = (
        deconv_res.method
        if deconv_res is not None
        else str(getattr(utta_data.settings, "pyrth_deconv_mode", "bayesian"))
    )

    if z_grid.size == 0 or spectrum.size == 0:
        empty_msg = "<p>No deconvolution data available.</p>"
        return empty_msg, empty_msg, empty_msg, {"Available": False}

    time_axis = np.exp(z_grid)

    # 1. Reconstructed vs. Input Zth curve
    fig_zth = go.Figure()
    if zth_reconstructed.size == time_axis.size:
        fig_zth.add_trace(go.Scatter(x=time_axis, y=zth_reconstructed, name=f"Reconstructed Zth ({method_name})"))
    if a_z.size == time_axis.size:
        fig_zth.add_trace(go.Scatter(x=time_axis, y=a_z, name="Input Zth Curve"))
    fig_zth.update_xaxes(type="log", exponentformat="SI")
    fig_zth.update_layout(
        width=1100,
        height=500,
        xaxis_title="Time / [s]",
        yaxis_title=r"Z<sub>th</sub> / [K/W]",
    )

    # 2. Deconvolved Time-Constant Spectrum
    fig_spec = go.Figure()
    fig_spec.add_trace(go.Scatter(x=z_grid, y=spectrum, name=f"Spectrum ({method_name})"))
    fig_spec.update_layout(
        width=1100,
        height=500,
        xaxis_title="ln(τ / [s])",
        yaxis_title=r"Z<sub>th</sub> / [K/W]",
    )

    # 3. Residual Error (Reconstructed - Input)
    fig_err = go.Figure()
    if zth_reconstructed.size == z_grid.size and a_z.size == z_grid.size:
        residual = zth_reconstructed - a_z
        rmse = float(np.sqrt(np.mean(residual**2)))
        max_abs_err = float(np.max(np.abs(residual)))
        fig_err.add_trace(go.Scatter(x=z_grid, y=residual, name=f"Delta Zth ({method_name})"))
    else:
        rmse = 0.0
        max_abs_err = 0.0
    fig_err.update_layout(
        width=1100,
        height=450,
        xaxis_title="ln(τ / [s])",
        yaxis_title="ΔZ<sub>th</sub> / [K/W]",
    )

    summary_info = {
        "Available": True,
        "Method": method_name,
        "LogTimePoints": int(z_grid.size),
        "SpectrumSum": float(np.nansum(spectrum)),
        "RMSE": rmse,
        "MaxAbsError": max_abs_err,
    }

    return (
        fig_zth.to_html(full_html=False, include_plotlyjs=False),
        fig_spec.to_html(full_html=False, include_plotlyjs=False),
        fig_err.to_html(full_html=False, include_plotlyjs=False),
        summary_info,
    )


def _limit_structure_y_values(
    rth: np.ndarray,
    y_vals: np.ndarray,
    max_y_cap: float,
    upper_percentile: float = 98.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Filters positive finite structure function values and caps extreme asymptotic spikes.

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
    return r_valid, np.minimum(y_valid, effective_upper)


def _build_structure_function_plots(
    utta_data: UttaZthProcessing,
    total_cauer_rth: float,
) -> tuple[str, str, dict[str, Any]]:
    """Builds Plotly HTML figures and summary metrics for cumulative and differential structure functions.

    Args:
        utta_data (UttaZthProcessing): uTTA measurement processing pipeline object.
        total_cauer_rth (float): Total Cauer chain thermal resistance in K/W.

    Returns:
        tuple[str, str, dict[str, Any]]: HTML snippets for cumulative structure function,
            differential structure function, and summary metadata dictionary.
    """
    rth_struc = np.asarray(getattr(utta_data, "rth_struc", np.array([])), dtype=np.float64)
    cth_cum = np.asarray(getattr(utta_data, "cth_cum", np.array([])), dtype=np.float64)
    diff_struc = np.asarray(getattr(utta_data, "diff_struc", np.array([])), dtype=np.float64)
    cauer_r = np.asarray(getattr(utta_data, "cauer_r", np.array([])), dtype=np.float64)
    cauer_c = np.asarray(getattr(utta_data, "cauer_c", np.array([])), dtype=np.float64)

    deconv_res = getattr(utta_data, "pyrth_deconv_result", None)
    struc_method = (
        deconv_res.struc_method
        if deconv_res is not None
        else str(getattr(utta_data.settings, "pyrth_struc_method", "sobhy"))
    )

    if rth_struc.size == 0 or cth_cum.size == 0:
        empty_msg = "<p>No structure function data available.</p>"
        return empty_msg, empty_msg, {"Available": False}

    # 1. Cumulative Structure Function Cth(Rth)
    rth_cum_plot, cth_cum_plot = _limit_structure_y_values(rth_struc, cth_cum, max_y_cap=1e3, upper_percentile=98.0)
    fig_cum = go.Figure()
    fig_cum.add_trace(
        go.Scatter(
            x=rth_cum_plot,
            y=cth_cum_plot,
            name=f"Cumulative Structure Function ({struc_method})",
        )
    )
    if np.isfinite(total_cauer_rth) and total_cauer_rth > 0.0:
        fig_cum.add_vline(
            x=total_cauer_rth,
            line_dash="dash",
            line_color="crimson",
            annotation_text=f"Total Cauer Rth ({total_cauer_rth:.4g} K/W)",
            annotation_position="top left",
        )
    fig_cum.update_yaxes(type="log")
    fig_cum.update_layout(
        width=1100,
        height=550,
        xaxis_title=r"Cumulative Thermal Resistance R<sub>th</sub> / [K/W]",
        yaxis_title=r"Cumulative Thermal Capacitance C<sub>th</sub> / [J/K]",
    )

    # 2. Differential Structure Function dCth/dRth
    rth_diff_plot, diff_plot = _limit_structure_y_values(rth_struc, diff_struc, max_y_cap=1e5, upper_percentile=98.0)
    fig_diff = go.Figure()
    fig_diff.add_trace(
        go.Scatter(
            x=rth_diff_plot,
            y=diff_plot,
            name=f"Differential Structure Function ({struc_method})",
        )
    )
    if np.isfinite(total_cauer_rth) and total_cauer_rth > 0.0:
        fig_diff.add_vline(
            x=total_cauer_rth,
            line_dash="dash",
            line_color="crimson",
            annotation_text=f"Total Cauer Rth ({total_cauer_rth:.4g} K/W)",
            annotation_position="top left",
        )
    fig_diff.update_yaxes(type="log")
    fig_diff.update_layout(
        width=1100,
        height=550,
        xaxis_title=r"Cumulative Thermal Resistance R<sub>th</sub> / [K/W]",
        yaxis_title="Differential Structure Function dC<sub>th</sub>/dR<sub>th</sub> / [J/(K·W)]",
    )

    summary_info = {
        "Available": True,
        "StrucMethod": struc_method,
        "CauerStages": int(cauer_r.size),
        "TotalCauerRth": total_cauer_rth,
        "TotalCauerCth": float(np.nansum(cauer_c)) if cauer_c.size > 0 else 0.0,
    }

    return (
        fig_cum.to_html(full_html=False, include_plotlyjs=False),
        fig_diff.to_html(full_html=False, include_plotlyjs=False),
        summary_info,
    )


def create_measurement_report(
    utta_data: UttaZthProcessing,
    outfilename: str,
    root_window: ttk.Window,
    fitted_rc_results: dict[str, Any] | None = None,
) -> None:
    """Generates an HTML measurement report for a Zth measurement.

    The report contains all measurement relevant information, including interactive plots
    as plotly graph objects, optional fitted RC network models, deconvolution results,
    structure functions, and reduced Zth tables.

    Args:
        utta_data (UttaZthProcessing): uTTA measurement processing pipeline object.
        outfilename (str): Target file path for the generated HTML report.
        root_window (ttk.Window): Parent Tkinter window for dialog displays.
        fitted_rc_results (dict[str, Any] | None): Optional Foster/Cauer network parameters from ThermalFittingWindow.
    """
    environment = Environment(loader=FileSystemLoader("Report_Templates/"))
    template = environment.get_template("Master_Template.html")
    filename = outfilename

    meas = utta_data.measurement
    zth_res = utta_data.zth_result
    meta = utta_data.meta_data
    cooling_cfg = utta_data.settings.cooling

    num_channels = max(1, meta.UseableChannels)
    udiode_full_2d = as_2d_channel_array(meas.udiode_full, num_channels)
    udiode_cooling_2d = as_2d_channel_array(meas.udiode_cooling, num_channels)
    zth_2d = as_2d_channel_array(zth_res.zth, num_channels)

    total_cauer_rth = _resolve_total_cauer_rth(utta_data)

    utta_dict: dict[str, Any] = {}

    add_img = mb.askquestion("Add Image of Test Setup",
                             "Do you want to add some images of your test setup to the report?")
    if add_img == "yes":

        photo_pathes = fd.askopenfilenames(filetypes=(("JPEG-Images", "*.jpg"),
                                                      ("PNG-Images", "*.png"),
                                                      ("All files", "*.*")))

        utta_dict["Test_Setup_Photo"] = False

        if photo_pathes:
            # Open the Report Image Annotation Dialog
            dialog = AnnotationLayoutDialog(root_window, list(photo_pathes))
            root_window.wait_window(dialog)  # Wait until dialog is closed

            if dialog.confirmed:
                utta_dict["Test_Setup_Layout"] = dialog.result_layout
                utta_dict["Test_Setup_HTML"] = "".join(dialog.processed_images_html)
                utta_dict["Test_Setup_Photo"] = True

    # Entries to style the report
    utta_dict["TitleImageLeft"] = encode_png2html_string(os.path.abspath(r"Report_Templates/uTTA_Logo.png"))
    utta_dict["TitleImageRight"] = encode_png2html_string(os.path.abspath(r"Report_Templates/Your_Logo.png"))
    utta_dict["PDF_Printable_Report"] = False

    # Transfer of information inside utta_data into the jinja2 information dict
    utta_dict["adc_timebase"] = meas.time_full
    utta_dict["adc"] = udiode_full_2d
    utta_dict["cooling_start_index"] = meas.cooling_start_idx
    num_ch = max(1, meta.UseableChannels)
    utta_dict["Channels"] = {
        f"TSP{i}": meta.Channels[f"TSP{i}"]
        for i in range(num_ch)
        if f"TSP{i}" in meta.Channels
    }
    utta_dict["Zth_Table"] = compress_curve(meas.time_cooling, zth_2d, 6)
    utta_dict["TotalCauerRth"] = total_cauer_rth

    utta_dict["Measurement_Info"] = meta.Measurement
    utta_dict["Cal_Data"] = meta.CalData

    utta_dict["I_Heat"] = zth_res.i_heat
    utta_dict["I_Sense"] = meta.Isense
    utta_dict["P_Heat"] = zth_res.p_heat
    utta_dict["T_Preheat"] = meta.TPreheat
    utta_dict["T_Heating"] = meta.THeating
    utta_dict["T_Cooling"] = meta.TCooling

    utta_dict["InterpolTStart"] = f'{Quantity(cooling_cfg.interp_t_start, "s")}'
    utta_dict["InterpolTEnd"] = f'{Quantity(cooling_cfg.interp_t_end, "s")}'
    utta_dict["InterpolFactor"] = zth_res.extrapolation_factor_m
    utta_dict["InterpolOffset"] = zth_res.extrapolation_offset
    utta_dict["InterpolDieSize"] = zth_res.estimated_die_size_mm2

    sq = getattr(utta_data, "signal_quality", None)
    utta_dict["Signal_Quality"] = sq.to_dict() if sq is not None else None

    # Primary Zth curve with horizontal reference line for total_cauer_rth
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=meas.time_cooling, y=zth_2d[0, :], name=utta_dict["Channels"]["TSP0"].channel_name))
    if np.isfinite(total_cauer_rth) and total_cauer_rth > 0.0:
        fig.add_hline(
            y=total_cauer_rth,
            line_dash="dash",
            line_color="crimson",
            annotation_text=f"Total Cauer Rth ({total_cauer_rth:.4g} K/W)",
            annotation_position="bottom right",
        )
    fig.update_xaxes(type="log", exponentformat="SI")
    fig.update_yaxes(type="log")
    fig.update_layout(width=1100, height=600, xaxis_title=r"Time / [s]", yaxis_title=r"Z<sub>th</sub> / [K/W]")

    utta_dict["PlotFullMeasurement"] = fig.to_html(full_html=False, include_plotlyjs=False)

    active_monitor_indices: list[int] = []
    for ch_idx in range(1, meta.UseableChannels):
        tsp_name = f"TSP{ch_idx}"
        if utta_dict["Channels"][tsp_name].channel_name != "OFF":
            active_monitor_indices.append(ch_idx)

    if active_monitor_indices:
        fig = go.Figure()

        for ch_idx in active_monitor_indices:
            tsp_name = f"TSP{ch_idx}"
            fig.add_trace(go.Scatter(x=meas.time_cooling, y=zth_2d[ch_idx, :], name=utta_dict["Channels"][tsp_name].channel_name))

        fig.update_xaxes(type="log", exponentformat="SI")
        monitor_slice = zth_2d[active_monitor_indices, :]
        if np.nanmin(monitor_slice) > 0.0:
            fig.update_yaxes(type="log")
        fig.update_layout(width=1100, height=600, xaxis_title=r"Time / [s]", yaxis_title=r"Z<sub>th</sub> / [K/W]")
        utta_dict["PlotZthCouplingCurves"] = fig.to_html(full_html=False, include_plotlyjs=False)

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=meas.time_full, y=udiode_full_2d[0, :], name=utta_dict["Channels"]["TSP0"].channel_name, yaxis="y1"))
    for ch_idx in range(1, meta.UseableChannels):
        tsp_name = f"TSP{ch_idx}"
        if utta_dict["Channels"][tsp_name].channel_name != "OFF":
            fig.add_trace(go.Scatter(x=meas.time_full, y=udiode_full_2d[ch_idx, :], name=utta_dict["Channels"][tsp_name].channel_name, yaxis="y1"))

    fig.add_trace(go.Scatter(x=meas.time_full, y=meas.current_full, name="Current", yaxis="y2"))
    fig.update_xaxes(exponentformat="SI")
    fig.update_layout(width=1100, height=600,
                      xaxis_title="Time / [s]",
                      yaxis_title="Diode Voltage / [V]",
                      yaxis2=dict(title="Current / [A]",
                                  overlaying="y", side="right"), )
    utta_dict["PlotFullMeasDiode"] = fig.to_html(full_html=False, include_plotlyjs=False)

    fig = go.Figure()
    for ch_idx in range(0, meta.UseableChannels):
        tsp_name = f"TSP{ch_idx}"
        if utta_dict["Channels"][tsp_name].channel_name != "OFF" or ch_idx == 0:
            fig.add_trace(go.Scatter(x=meas.time_cooling, y=udiode_cooling_2d[ch_idx, :], name=utta_dict["Channels"][tsp_name].channel_name))

    fig.update_xaxes(type="log", exponentformat="SI")
    fig.update_layout(width=1100, height=600, xaxis_title="Time / [s]", yaxis_title="Diode Voltage / [V]")
    utta_dict["PlotCoolingMeasDiode"] = fig.to_html(full_html=False, include_plotlyjs=False)

    utta_dict["PlotStartInterpolation"] = _extrapol_plot(utta_data, utta_dict)

    # Fitted RC Network Models (placed prior to Deconvolution in report)
    effective_fit_results = (
        fitted_rc_results
        if fitted_rc_results is not None
        else getattr(utta_data, "fitted_rc_results", None)
    )
    utta_dict["RC_Fit_Info"] = _build_rc_fitting_report_data(
        effective_fit_results,
        time_cooling=meas.time_cooling,
        zth_measured=zth_2d[0, :],
    )

    # Deconvolution plots & summary metrics
    (
        utta_dict["PlotDeconvZth"],
        utta_dict["PlotDeconvSpectrum"],
        utta_dict["PlotDeconvError"],
        utta_dict["Deconv_Info"],
    ) = _build_deconvolution_plots(utta_data)

    # Structure function plots & summary metrics
    (
        utta_dict["PlotCumulativeStrucFunc"],
        utta_dict["PlotDifferentialStrucFunc"],
        utta_dict["StrucFunc_Info"],
    ) = _build_structure_function_plots(utta_data, total_cauer_rth)

    report = template.render(utta_dict)
    with open(filename, mode="w", encoding="utf-8") as output:
        output.write(report)

    print("\033[94mReport written\033[0m")

    if hasattr(os, "startfile"):
        os.startfile(filename)


def create_calibration_report(utta_data: UttaZthProcessing, outfilename: str, root_window: ttk.Window, cal_results: dict[str, Any], ) -> None:
    """Generates an HTML calibration report for TSP sensor calibration.

    Args:
        utta_data (UttaZthProcessing): uTTA calibration measurement processing object.
        outfilename (str): Target file path for the generated HTML report.
        root_window (ttk.Window): Parent Tkinter window for dialog displays.
        cal_results (dict[str, Any]): Dictionary containing processed calibration evaluation data.
    """
    print("starting calibration report")
    environment = Environment(loader=FileSystemLoader("Report_Templates/"))
    template = environment.get_template("Calibration_Template.html")
    filename = outfilename

    meta = utta_data.meta_data
    interp = utta_data.cal_interp_data

    report_dict: dict[str, Any] = {}

    # Entries to style the report
    report_dict["TitleImageLeft"] = encode_png2html_string(os.path.abspath(r"Report_Templates/uTTA_Logo.png"))
    report_dict["TitleImageRight"] = encode_png2html_string(os.path.abspath(r"Report_Templates/Your_Logo.png"))
    report_dict["PDF_Printable_Report"] = False
    report_dict["Channels"] = cal_results["Interpolation_Results"]

    # Transfer of information inside utta_data into the jinja2 information dict
    report_dict["Measurement_Info"] = meta.Measurement
    report_dict["FileVersion"] = meta.FileVersion
    report_dict["DeviceVersion"] = meta.DeviceInfo

    report_dict["I_Sense"] = meta.Isense
    report_dict["T_Preheat"] = meta.TPreheat
    report_dict["T_Heating"] = meta.THeating
    report_dict["T_Cooling"] = meta.TCooling

    report_dict["Step_Table_Header"] = cal_results["Step_Table_Header"]
    report_dict["Step_Table"] = cal_results["Step_Table"]

    colstep_steptemp = cal_results["Col_Temp"]
    colstep_stablestart = cal_results["Col_Start"]
    colstep_stableend = cal_results["Col_End"]

    step_data = np.array(cal_results["Step_Data"])

    # Generate the plot with the raw measurement data of the TSPs
    fig_tsp = go.Figure()
    for ch_idx in range(0, meta.UseableChannels):
        ch_key = f"TSP{ch_idx}"
        if ch_key not in report_dict["Channels"]:
            continue
        ch_info = report_dict["Channels"][ch_key]
        ch_name = ch_info["Name"] if isinstance(ch_info, dict) else getattr(ch_info, "channel_name", "OFF")
        if ch_name != "OFF":
            fig_tsp.add_trace(go.Scatter(x=interp.time_interp, y=interp.udiode_interp[ch_idx], name=ch_name))

            # Generate the interpolation plot for each active channel
            fig_interpol = go.Figure()
            fig_interpol.add_trace(go.Scatter(x=step_data[:, 0], y=step_data[:, 1 + ch_idx], name=ch_name))
            fig_interpol.update_layout(width=1100, height=600,
                                       xaxis_title=r"Ambient Temperature / [°C]",
                                       yaxis_title=r"V<sub>TSP</sub> / [V]", )
            if isinstance(ch_info, dict):
                report_dict["Channels"][ch_key]["Temp_Plot"] = fig_interpol.to_html(full_html=False, include_plotlyjs=False)

    fig_tsp.update_layout(width=1100, height=600, xaxis_title=r"Time / [s]", yaxis_title=r"V<sub>TSP</sub> / [V]")

    # Generate the second plot with the raw measurement data of the Thermocouples
    fig_tck = go.Figure()
    fig_tck.add_trace(go.Scatter(x=interp.time_interp, y=interp.tc_interp[0], name="TC0"))
    fig_tck.update_layout(width=1100, height=600,
                          xaxis_title=r"Time / [s]",
                          yaxis_title=r"T<sub>Thermocouple</sub> / [°C]", )

    # Add highlighting to the marked "stable" regions to both diagrams
    for t_step in step_data:
        fig_tsp.add_vrect(x0=t_step[colstep_stablestart], x1=t_step[colstep_stableend], line_width=0, fillcolor="MediumTurquoise", opacity=0.5,
                          label=dict(text=f"{t_step[colstep_steptemp]:.1f}°C", textangle=-90), )
        fig_tck.add_vrect(x0=t_step[colstep_stablestart], x1=t_step[colstep_stableend], line_width=0, fillcolor="MediumTurquoise", opacity=0.5,
                          label=dict(text=f"{t_step[colstep_steptemp]:.1f}°C", textangle=-90),)

    report_dict["U_Diode_Plot"] = fig_tsp.to_html(full_html=False, include_plotlyjs=False)
    report_dict["Temperature_Plot"] = fig_tck.to_html(full_html=False, include_plotlyjs=False)
    # TODO: Add graph lines for interpolated curves

    report = template.render(report_dict)
    with open(filename, mode="w", encoding="utf-8") as output:
        output.write(report)

    print("\033[94mReport written\033[0m")

    if hasattr(os, "startfile"):
        os.startfile(filename)


def encode_png2html_string(imagepath: str) -> str:
    """Encodes a given PNG or JPEG file into a Base64 encoded HTML image element.

    Args:
        imagepath (str): Path to the image file to be encoded.

    Returns:
        str: HTML img tag string containing embedded Base64 data or error string.
    """
    path = Path(imagepath)
    if not path.exists():
        return "<p> No Image found! </p>"

    suffix = path.suffix.lower()
    if suffix in [".png", ".jpg", ".jpeg"]:
        with open(path, "rb") as img_file:
            img_base64 = base64.b64encode(img_file.read()).decode("utf-8")

        if suffix == ".png":
            return f'<img src="data:image/png;base64,{img_base64}" height="70"></img>'
        return f'<img src="data:image/jpeg;base64,{img_base64}"></img>'

    return "<p> Unsupported image format! </p>"


def _extrapol_plot(utta_data: UttaZthProcessing, utta_dict: dict[str, Any]) -> str:
    """Generates an interactive Plotly plot showing early-time square-root-of-time extrapolation.

    Args:
        utta_data (UttaZthProcessing): uTTA measurement processing pipeline object.
        utta_dict (dict[str, Any]): Dictionary containing report metadata and channel settings.

    Returns:
        str: Rendered HTML snippet for the Plotly extrapolation graph.
    """
    meas = utta_data.measurement
    zth_res = utta_data.zth_result
    cooling_cfg = utta_data.settings.cooling

    fig = go.Figure()

    extrapol_plot_cutoff_idx = find_nearest(meas.time_cooling, 0.1)
    tb_show = np.sqrt(meas.time_cooling[0:extrapol_plot_cutoff_idx])

    t_dio_raw_2d = as_2d_channel_array(zth_res.t_dio_raw, max(1, utta_data.meta_data.UseableChannels))
    diode_temp_values = t_dio_raw_2d[0, :]

    fig.add_trace(go.Scatter(x=tb_show, y=diode_temp_values[0:extrapol_plot_cutoff_idx], name=utta_dict["Channels"]["TSP0"].channel_name, ))

    min_y = np.min(diode_temp_values[0:extrapol_plot_cutoff_idx])

    extrap_start = (np.sqrt(meas.time_cooling[0:extrapol_plot_cutoff_idx]) * zth_res.extrapolation_factor_m + zth_res.extrapolation_offset)

    extrap_cutoff_idx = find_nearest(extrap_start, min_y)
    extrap_cutoff_idx = int(np.min([extrap_cutoff_idx, extrapol_plot_cutoff_idx]))

    fig.add_trace(go.Scatter(x=tb_show[0:extrap_cutoff_idx], y=extrap_start[0:extrap_cutoff_idx], name="Extrapolated"))

    fig.update_xaxes(exponentformat="SI")
    fig.update_layout(width=1100, height=600,
                      xaxis_title="√Time / [√s]",
                      yaxis_title="ΔTemperature / [°C]", )
    fig.add_vline(x=np.sqrt(cooling_cfg.interp_t_start), annotation_text="t<sub>cut</sub>", annotation_position="top", )
    fig.add_vline(x=np.sqrt(cooling_cfg.interp_t_end), annotation_text="t<sub>end</sub>", annotation_position="bottom", )
    return str(fig.to_html(full_html=False, include_plotlyjs=False))
