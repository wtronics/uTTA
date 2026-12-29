#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    uTTA_Postprocess_Calibration_GUI.pyw
Description:    GUI for postprocessing TSP calibration measurements.
                Features:
                - Import of uTTA measurement files including automatic scaling
                - Interpolation of thermocouples and TSPs to a common time base
                - Automatic detection of steady state regions for identification of valid points for TSP parameter interpolation
                - Manual identification of steady state regions for TSP parameter interpolation
                - TSP parameter interpolation. User selectable as auto (AIC/BIC), linear, or quadratic
                - Save calibration results to existing calibration file
                - Load and Save last GUI settings when the application is opened/closed
                - ChannelConfig-driven layout, fit validation, and calibration curve plot

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           28.09.2025 (moved)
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

from datetime import datetime as dt
from pathlib import Path
import argparse
import sys
from typing import Any
import tkinter as tk
import tkinter.filedialog as fd
from tkinter import messagebox
import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # type: ignore
from matplotlib.figure import Figure
import numpy as np
from quantiphy import Quantity
from tksheet import Sheet, formatter, num2alpha
import ttkbootstrap as ttk

import in_out.cal_files as cal_files
from core.calibration import TspCalibrationInterpData, find_static_states
from core.models import ChannelConfig, TspCalStatus, TspSensorCalibration, _default_tsp_channels
from core.tsp_fitting import (
    DEG_TO_INTERP_MODE,
    INTERP_MODE_LABELS,
    INTERP_MODE_TO_DEG,
    append_low_r2_note,
    append_selection_note,
    select_best_tsp_fit,
    validate_tsp_fit,
)
from processing.pipeline import UttaZthProcessing
from reporting.reporting import create_calibration_report
from utils.ConfigManager import ConfigManager
from utils.file_helpers import select_file, split_file_path

matplotlib.use("TkAgg")

CHANNELS = ChannelConfig()

# Global definitions of column numbers derived from ChannelConfig.
# ["Step Temp", "CH0 Avg.", ..., "Temp Avg.", "Start", "End"]
ColStep_StepTemp = 0
ColStep_TSP_Voltages = range(1, 1 + CHANNELS.diode_count)
ColStep_TempAvg = 1 + CHANNELS.diode_count
ColStep_StableStart = ColStep_TempAvg + 1
ColStep_StableEnd = ColStep_StableStart + 1

# ["Channel", "Offset", "Lin.", "Quad.", "R²"]
ColInterp_ChName = 0
ColInterp_Offset = ColInterp_ChName + 1
ColInterp_Lin = ColInterp_Offset + 1
ColInterp_Quad = ColInterp_Lin + 1
ColInterp_R2 = ColInterp_Quad + 1

WINDOW_WIDTH = 1580
WINDOW_HEIGHT = 960


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse optional command-line arguments for the postprocessing GUI.

    Args:
        argv (list[str] | None): Optional argument list override for testing.

    Returns:
        argparse.Namespace: Parsed arguments containing the optional input file path.
    """
    parser = argparse.ArgumentParser(description="uTTA Postprocessing GUI")
    parser.add_argument(
        "file_path",
        nargs="?",
        default=None,
        help="Optional path to a measurement file to load on startup.",
    )
    parser.add_argument(
        "--file",
        dest="file_opt",
        default=None,
        help="Optional path to a measurement file to load on startup.",
    )
    return parser.parse_args(argv)

TksheetFormatterInstance = Any

# ==============================================================================
# Quantiphy Formatting Logic
# ==============================================================================
def convert_SI_to_float(val: Any, **kwargs: Any) -> float:
    """Cleans German local decimal commas and converts the value to a standard float.

    Args:
        val (Any): Raw cell value to convert.
        **kwargs (Any): Additional formatter keyword arguments.

    Returns:
        float: Parsed floating-point value.
    """
    _ = kwargs
    if isinstance(val, (int, float)):
        return float(val)

    if val is None or str(val).strip() == "":
        raise ValueError("Empty cell")

    val_str = str(val).strip()

    # Case 1: Thousands separator as "." and "," as decimal point (e.g. 1.500,50)
    if "." in val_str and "," in val_str:
        val_str = val_str.replace(".", "")  # Remove thousands separators.
        val_str = val_str.replace(",", ".")  # Convert comma to decimal point.
    # Case 2: Only decimal comma (e.g. 12,34)
    elif "," in val_str:
        val_str = val_str.replace(",", ".")

    return float(val_str)


def create_quantiphy_to_str(unit: str = "") -> Any:
    """Factory that returns a string-formatting function bound to a specific unit.

    Args:
        unit (str): Physical unit string passed to Quantiphy.

    Returns:
        Any: Formatter callback converting numeric values to unit strings.
    """
    def to_str_function(val: Any, **kwargs: Any) -> str:
        _ = kwargs
        if val is None or val == "":
            return ""
        try:
            # Create the pyhsical object
            q = Quantity(float(val), unit)
            # prec=3 -> 3 decimal digits
            return q.render(prec=3)
        except (ValueError, TypeError):
            return str(val)

    return to_str_function


def create_si_formatter(unit: str = "") -> TksheetFormatterInstance:
    """Creates a tksheet generic formatter instance configured for SI units.

    Args:
        unit (str): Physical unit string for display formatting.

    Returns:
        TksheetFormatterInstance: Configured tksheet formatter instance.
    """
    return formatter(
        datatypes=(int, float),
        format_function=convert_SI_to_float,
        to_str_function=create_quantiphy_to_str(unit),
        nullable=True,
        invalid_value="NaN",
    )


class CalApp(ttk.Window):
    """Main window for TSP calibration postprocessing."""

    def __init__(self) -> None:
        """Initializes the application, loads settings, and builds the GUI."""
        super().__init__()

        # Resolve directory containing the main GUI script and point to <main_dir>/config/<name>.ini
        ui_dir = Path(__file__).resolve().parent
        config_dir = ui_dir / "config" / "Postprocess_Calibration_Measurement.ini"

        self.ini_filename = str(config_dir)
        self.utta_data = UttaZthProcessing()
        self.interp_data = TspCalibrationInterpData()

        # Central configuration schema for GUI settings
        cal_settings_scheme: list[tuple[str, str, type, str, Any]] = [
            ("Settings", "Interpolation_Degrees", tk.IntVar, "interpolation_degrees", 0),
            ("Steady_State_Detection", "Min_Duration", tk.DoubleVar, "min_duration", 500.0),
            ("Steady_State_Detection", "Max_PP_Diode", tk.DoubleVar, "max_pp_diode", 0.0008),
            ("Steady_State_Detection", "Max_PP_TCK", tk.DoubleVar, "max_pp_tck", 1.55),
        ]

        # Initialize ConfigManager and load existing INI values if available
        self.cfg = ConfigManager(filepath=config_dir, scheme=cal_settings_scheme)
        self.cfg.load()

        self.meas_file_path: str = ""
        self.meas_file_name: str = ""
        self.meas_file_dirname: str = ""
        self.g_plots: list = []
        self.detected_static_states = []
        self.highlight_static_state: int = -1

        self.ch_fit_results: dict[str, TspSensorCalibration] = _default_tsp_channels()

        self.title("uTTA Calibration Factor Calculation Tool")
        self.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.minsize(WINDOW_WIDTH, WINDOW_HEIGHT)

        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.__build_ui()
        self.update_plots()
        self.update_calibration_fit_plot()
        self.update()

    def __build_ui(self) -> None:
        """Builds left control panels and right plot panels."""
        screen_dpi = self.winfo_fpixels("1i")
        geometry = self.winfo_geometry()
        print(f"DPI: {screen_dpi} Geometry: {geometry}")

        self.paned = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        self.paned.pack(fill=tk.BOTH, expand=True)

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # LEFT GUI COLUMN
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_left = ttk.Frame(self.paned)
        self.frm_left.pack(fill=tk.X, padx=5, pady=5)

        self.tabs = ttk.Notebook(master=self.frm_left)
        self.tabs.pack(fill=tk.BOTH, padx=5, pady=5)

        # 1st Page: Calibration
        self.frm_calibration = ttk.Frame(master=self)
        self.frm_calibration.pack(fill=tk.BOTH, padx=10, pady=10)
        self.tabs.add(self.frm_calibration, text="Calibration")

        self.frm_file_btns = ttk.Frame(master=self.frm_calibration)
        self.frm_file_btns.pack(fill=tk.X, padx=5, pady=5)

        self.btn_measure_file = ttk.Button(master=self.frm_file_btns, text="Measurement File",
                                           command=self.read_measurement_file_callback, width=14, )
        self.btn_measure_file.pack(fill=tk.X, padx=5, pady=5)

        frm_step_table = ttk.Labelframe(master=self.frm_calibration, text="Calibration Temperature Steps")
        frm_step_table.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=frm_step_table, text="Step Temp:", justify="right").grid(row=0, column=0, sticky="e")

        self.ent_step_temp = ttk.Entry(master=frm_step_table, justify="right", width=8)
        self.ent_step_temp.insert(-1, "°C")
        self.ent_step_temp.grid(row=0, column=1, sticky="ew", padx=5, pady=5)

        self.btn_add_steps = ttk.Button(master=frm_step_table, text="Add Step", width=12,
                                        command=self.add_calibration_step, state="disabled", )
        self.btn_add_steps.grid(row=1, column=0, sticky="ew", padx=5, pady=5)

        self.btn_rem_steps = ttk.Button(master=frm_step_table, text="Remove Step", width=12,
                                        command=self.remove_calibration_step, state="disabled", )
        self.btn_rem_steps.grid(row=1, column=1, sticky="ew", padx=5, pady=5)

        self.btn_calc_steps = ttk.Button(master=frm_step_table, text="Recalculate",
                                         command=self.fit_temp_steps, state="disabled", )
        self.btn_calc_steps.grid(row=2, column=0, sticky="ew", padx=5, pady=5)

        self.btn_auto_detects = ttk.Button(master=frm_step_table, text="Auto-Detect",
                                         command=self.auto_detect_steady_states, state="disabled", )
        self.btn_auto_detects.grid(row=2, column=1, sticky="ew", padx=5, pady=5)

        tab_heading = ["Step Temp",
                       *[f"CH{idx} Avg." for idx in CHANNELS.diode_indices],
                       "Temp Avg.",
                       "Start",
                       "End",
                       ]
        self.t_step_sheet = Sheet(frm_step_table, startup_select=(0, 1, "rows"),
                                  page_up_down_select_row=True, )

        self.t_step_sheet[num2alpha(ColStep_StepTemp)].format(create_si_formatter("°C"))
        first_v_col = num2alpha(ColStep_TSP_Voltages.start)
        last_v_col = num2alpha(ColStep_TSP_Voltages.stop - 1)
        self.t_step_sheet[f"{first_v_col}:{last_v_col}"].format(create_si_formatter("V"))
        self.t_step_sheet[num2alpha(ColStep_TempAvg)].format(create_si_formatter("°C"))

        self.t_step_sheet.grid(row=3, column=0, columnspan=2)
        self.t_step_sheet.enable_bindings(("single_select", "edit_cell"))  # type: ignore
        self.t_step_sheet.extra_bindings("cell_select", self.on_cell_select)
        self.t_step_sheet.headers(tab_heading)
        self.t_step_sheet.set_all_column_widths(55)

        frm_result_table = ttk.Labelframe(master=self.frm_calibration, text="Linearization Results")
        frm_result_table.pack(fill=tk.BOTH, padx=5, pady=5)

        tab_result_heading = ["Channel", "Offset", "Lin.", "Quad.", "R²"]
        self.t_result_sheet = Sheet(frm_result_table, show_y_scrollbar=False, row_index_width=30)
        self.t_result_sheet.grid(row=2, rowspan=3, column=0, columnspan=2, sticky="nsew", padx=5, pady=5)
        self.t_result_sheet.insert_columns(columns=4)
        self.t_result_sheet.insert_rows(rows=max(1, CHANNELS.diode_count - 1))
        self.t_result_sheet.enable_bindings()
        self.t_result_sheet.sheet_data_dimensions(total_rows=CHANNELS.diode_count, total_columns=5)
        self.t_result_sheet[num2alpha(ColInterp_Offset)].format(create_si_formatter("K"))
        self.t_result_sheet[num2alpha(ColInterp_Lin)].format(create_si_formatter("K/V"))
        self.t_result_sheet[num2alpha(ColInterp_Quad)].format(create_si_formatter("K/V²"))
        self.t_result_sheet[num2alpha(ColInterp_R2)].format(create_si_formatter(""))

        self.t_result_sheet.headers(tab_result_heading)
        self.t_result_sheet.set_all_column_widths(70)

        self.btn_save_result = ttk.Button(master=frm_result_table, text="Save Calibration", width=12,
                                          command=self.save_calibration_results, state="disabled", )
        self.btn_save_result.grid(row=0, column=0, columnspan=2, sticky="ew", padx=5, pady=5)

        self.btn_generate_report = ttk.Button(master=frm_result_table, text="Report", width=12,
                                          command=self.save_calibration_report, state="disabled", )
        self.btn_generate_report.grid(row=1, column=0, columnspan=2, sticky="ew", padx=5, pady=5)

        # 2nd Page: Settings
        self.frm_settings = ttk.Frame(master=self)
        self.frm_settings.pack(fill=tk.BOTH, padx=5, pady=5)
        self.tabs.add(self.frm_settings, text="Settings")

        self.frm_set_interp = ttk.Labelframe(master=self.frm_settings, text="Interpolation")
        self.frm_set_interp.pack(fill=tk.X, padx=5, pady=5)
        ttk.Label(master=self.frm_set_interp, text="Fit Model", anchor="e", width=20).grid(row=0, column=0, padx=5, pady=5)
        self.cmb_interp_mode = ttk.Combobox(master=self.frm_set_interp, values=INTERP_MODE_LABELS, state="readonly", width=20, )
        initial_deg = int(self.cfg.Settings.interpolation_degrees.get())
        self.cmb_interp_mode.set(DEG_TO_INTERP_MODE.get(initial_deg, INTERP_MODE_LABELS[0]))
        self.cmb_interp_mode.grid(row=0, column=1, sticky="ew", padx=5, pady=5)
        self.cmb_interp_mode.bind("<<ComboboxSelected>>", self._on_interp_mode_changed)

        self.frm_steady_state = ttk.Labelframe(master=self.frm_settings, text="Steady State Detection")
        self.frm_steady_state.pack(fill=tk.X, padx=5, pady=5)
        ttk.Label(master=self.frm_steady_state, text="Minimum Steady Time", anchor="e", width=26).grid(row=0, column=0, padx=5, pady=5)
        self.sb_min_steady_time = ttk.Spinbox(master=self.frm_steady_state,
                                              from_=30.0, to=1000.0, increment=0.5,
                                              textvariable=self.cfg.Steady_State_Detection.min_duration,
                                              width=7, justify="right", )
        self.sb_min_steady_time.grid(row=0, column=1, sticky="ew", padx=5, pady=5)
        ttk.Label(master=self.frm_steady_state, text="s", anchor="w", width=3).grid(row=0, column=2, padx=2, pady=5)

        ttk.Label(master=self.frm_steady_state, text="Max. Voltage P-P Deviation", anchor="e", width=26).grid(row=1, column=0, padx=5, pady=5)
        self.sb_max_diode_pp = ttk.Spinbox(master=self.frm_steady_state, from_=0.01, to=10.0, increment=0.01, textvariable=self.cfg.Steady_State_Detection.max_pp_diode, width=7, justify="right", )
        self.sb_max_diode_pp.grid(row=1, column=1, sticky="ew", padx=5, pady=5)
        ttk.Label(master=self.frm_steady_state, text="mV", anchor="w", width=3).grid(row=1, column=2, padx=2, pady=5)

        ttk.Label(master=self.frm_steady_state, text="Max. Temperature Deviation", anchor="e", width=26).grid(row=2, column=0, padx=5, pady=5)
        self.sb_max_tck_pp = ttk.Spinbox(master=self.frm_steady_state, from_=0.05, to=5.0, increment=0.05, 
                                         textvariable=self.cfg.Steady_State_Detection.max_pp_tck, 
                                         width=7, justify="right", )
        self.sb_max_tck_pp.grid(row=2, column=1, sticky="ew", padx=5, pady=5)
        ttk.Label(master=self.frm_steady_state, text="°C", anchor="w", width=3).grid(row=2, column=2, padx=2, pady=5)

        self.paned.add(self.frm_left)

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # RIGHT GUI COLUMN
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_right = ttk.Frame(self.paned)
        self.frm_right.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        self.lbl_helpbar = ttk.Label(master=self.frm_right, style="info.Inverse.TLabel", wraplength=1080)
        self.lbl_helpbar.pack(fill=tk.X, padx=5, pady=5)
        self.lbl_helpbar.configure(text="Welcome to the TSP Calibration Postprocessing GUI. Click 'Measurement File' and import a calibration measurement")

        matplotlib.rcParams["axes.labelsize"] = 7
        matplotlib.rcParams["legend.fontsize"] = 7
        matplotlib.rcParams["font.size"] = 11
        matplotlib.rcParams["xtick.labelsize"] = 7
        matplotlib.rcParams["ytick.labelsize"] = 7

        # Plot Area with Time Series and Calibration Fit tabs
        self.plot_tabs = ttk.Notebook(master=self.frm_right)
        self.plot_tabs.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        self.frm_plot_area = ttk.Frame(master=self.plot_tabs)
        self.plot_tabs.add(self.frm_plot_area, text="Time Series")

        self.fig = Figure(figsize=(1430 / screen_dpi, 770 / screen_dpi), dpi=96, tight_layout=True)
        self.g_plots = self.fig.subplots(2, 1)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.frm_plot_area)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.canvas.draw()

        toolbar_frame = ttk.Frame(master=self.frm_plot_area, style="secondary.TFrame")
        toolbar_frame.pack(fill=tk.X, padx=5, pady=5)
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.toolbar.update()

        self.frm_fit_plot_area = ttk.Frame(master=self.plot_tabs)
        self.plot_tabs.add(self.frm_fit_plot_area, text="Calibration Fit")

        self.fig_fit = Figure(figsize=(1430 / screen_dpi, 770 / screen_dpi), dpi=96, tight_layout=True)
        self.ax_fit = self.fig_fit.add_subplot(111)
        self.canvas_fit = FigureCanvasTkAgg(self.fig_fit, master=self.frm_fit_plot_area)
        self.canvas_fit.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.canvas_fit.draw()

        fit_toolbar_frame = ttk.Frame(master=self.frm_fit_plot_area, style="secondary.TFrame")
        fit_toolbar_frame.pack(fill=tk.X, padx=5, pady=5)
        self.toolbar_fit = NavigationToolbar2Tk(self.canvas_fit, fit_toolbar_frame)
        self.toolbar_fit.update()

        self.paned.add(self.frm_right)

    def _on_interp_mode_changed(self, _event: Any = None) -> None:
        """Synchronizes the selected fit model label with the INI degree setting.

        Args:
            _event (Any): Optional Tk virtual event payload.
        """
        deg = INTERP_MODE_TO_DEG.get(self.cmb_interp_mode.get(), 0)
        self.cfg.Settings.interpolation_degrees.set(deg)

    def _reset_calibration_state(self) -> None:
        """Clears detected steady states, step table, and fit results."""
        self.detected_static_states = []
        self.highlight_static_state = -1
        self.ch_fit_results = _default_tsp_channels()

        self.t_step_sheet.set_sheet_data(data=[], redraw=True)
        self.t_step_sheet.set_sheet_data_and_display_dimensions(total_rows=0)
        self.t_step_sheet.refresh()

        empty_results = [[None] * 5 for _ in range(CHANNELS.diode_count)]
        self.t_result_sheet.set_sheet_data(data=empty_results, redraw=True)
        self.t_result_sheet.set_sheet_data_and_display_dimensions(total_rows=CHANNELS.diode_count)
        self.t_result_sheet.refresh()

        self.btn_rem_steps.configure(state="disabled")
        self.btn_calc_steps.configure(state="disabled")
        self.btn_save_result.configure(state="disabled")
        self.btn_generate_report.configure(state="disabled")

        self.update_plots()
        self.update_calibration_fit_plot()

    def _has_interp_data(self) -> bool:
        """Checks whether interpolated TSP and TC arrays are populated.

        Returns:
            bool: True when interpolated timebase, TSP, and TC data exist.
        """
        return (
            len(self.interp_data.time_interp) > 0
            and len(self.interp_data.udiode_interp) > 0
            and len(self.interp_data.tc_interp) > 0
        )

    def update_plots(self) -> None:
        """Updates all plots with fresh data and highlighted steady state intervals."""
        if len(self.g_plots) == 0:
            return

        self.g_plots[0].clear()

        lines = []
        ymin = 10.0
        ymax = 0.0
        max_ch = (
            min(CHANNELS.diode_count, self.utta_data.meta_data.UseableChannels)
            if self.utta_data.meta_data.UseableChannels > 0
            else CHANNELS.diode_count
        )

        for plot_idx in range(max_ch):
            ch_tsp = f"TSP{plot_idx}"
            if ch_tsp in self.utta_data.meta_data.Channels and self._has_interp_data():
                if self.utta_data.meta_data.Channels[ch_tsp].channel_name != "OFF":
                    line, = self.g_plots[0].plot(
                        self.interp_data.time_interp,
                        self.interp_data.udiode_interp[plot_idx, :],
                        label=self.utta_data.meta_data.Channels[ch_tsp].channel_name,
                    )
                    lines.append(line)
                    ymin = float(np.min([ymin, np.min(self.interp_data.udiode_interp[plot_idx, :])]))
                    ymax = float(np.max([ymax, np.max(self.interp_data.udiode_interp[plot_idx, :])]))

        self.g_plots[0].set_xlabel("Time / [s]")
        self.g_plots[0].set_ylabel("Diode Voltage / [V]")
        self.g_plots[0].set_xlim(left=0)
        self.g_plots[0].callbacks.connect("xlim_changed", self.on_xlims_change)
        self.g_plots[0].grid(True)

        if self._has_interp_data():
            self.g_plots[0].legend(loc="lower left")
            self.g_plots[0].set_ylim([ymin - (ymax - ymin) * 0.05, ymax + (ymax - ymin) * 0.05])

        self.g_plots[1].clear()

        ymin_tc = 100.0
        ymax_tc = -100.0

        if self._has_interp_data():
            for plot_idx in range(1):
                self.g_plots[1].plot(
                    self.interp_data.time_interp,
                    self.interp_data.tc_interp[plot_idx, :],
                    label="TC " + str(plot_idx),
                )
                ymin_tc = float(np.min([ymin_tc, np.min(self.interp_data.tc_interp[plot_idx, :])]))
                ymax_tc = float(np.max([ymax_tc, np.max(self.interp_data.tc_interp[plot_idx, :])]))

            self.g_plots[1].set_xlim(left=0)
            self.g_plots[1].legend(loc="lower left")
            self.g_plots[1].set_ylim([ymin_tc - (ymax_tc - ymin_tc) * 0.05, ymax_tc + (ymax_tc - ymin_tc) * 0.05])
            self.g_plots[1].grid(True)

        self.g_plots[1].set_xlabel("Time / [s]")
        self.g_plots[1].set_ylabel("Temperature / [°C]")
        tbl = self.t_step_sheet.data
        self.canvas.draw()

        if len(tbl) >= 1 and self._has_interp_data():
            self.btn_rem_steps.configure(state="normal")

            times = np.transpose([
                np.array(self.t_step_sheet.get_column_data(ColStep_StableStart), dtype=np.float32),
                np.array(self.t_step_sheet.get_column_data(ColStep_StableEnd), dtype=np.float32),
                np.array(self.t_step_sheet.get_column_data(ColStep_StepTemp), dtype=np.float32),
            ])

            ylims = self.g_plots[0].axes.get_ylim()
            ypos = ylims[0] + (ylims[1] - ylims[0]) * 0.05
            for idx, stat_state in enumerate(times):
                bar_color = "orange" if idx == self.highlight_static_state else "green"

                self.g_plots[1].fill_between(
                    self.interp_data.time_interp,
                    0,
                    1,
                    where=np.logical_and((stat_state[0] <= self.interp_data.time_interp), (stat_state[1] >= self.interp_data.time_interp)),
                    color=bar_color,
                    alpha=0.5,
                    transform=self.g_plots[1].get_xaxis_transform(),
                )
                self.g_plots[0].fill_between(
                    self.interp_data.time_interp,
                    0,
                    1,
                    where=np.logical_and((stat_state[0] <= self.interp_data.time_interp), (stat_state[1] >= self.interp_data.time_interp)),
                    color=bar_color,
                    alpha=0.5,
                    transform=self.g_plots[0].get_xaxis_transform(),
                )

                self.g_plots[0].text((stat_state[0] + stat_state[1]) / 2, ypos, f"{stat_state[2]:.1f}°C", ha="center", va="center", size=7)
        else:
            self.btn_rem_steps.configure(state="disabled")

        if len(tbl) >= 2:
            self.btn_calc_steps.configure(state="normal")
        else:
            self.btn_calc_steps.configure(state="disabled")

        self.canvas.draw()

    def update_calibration_fit_plot(self) -> None:
        """Plots measured TSP step points and fitted curves against temperature."""
        self.ax_fit.clear()
        tbl = self.t_step_sheet.data
        if len(tbl) < 2 or not self.ch_fit_results:
            self.ax_fit.set_title("No calibration fit available")
            self.ax_fit.set_xlabel("Temperature [°C]")
            self.ax_fit.set_ylabel("Diode Voltage [V]")
            self.ax_fit.grid(True, alpha=0.3)
            self.canvas_fit.draw()
            return

        temp_data = np.array(self.t_step_sheet.get_column_data(ColStep_StepTemp), dtype=np.float64)
        for ch_idx in CHANNELS.diode_indices:
            ch_tsp = f"TSP{ch_idx}"
            fit = self.ch_fit_results.get(ch_tsp)
            if fit is None or fit.channel_name == "OFF":
                continue

            v_data = np.array(self.t_step_sheet.get_column_data(ColStep_TSP_Voltages.start + ch_idx), dtype=np.float64)
            scatter = self.ax_fit.scatter(temp_data, v_data, label=f"{fit.channel_name} (data)")
            color = scatter.get_facecolor()[0]

            if fit.calibration_status.value >= TspCalStatus.CALIBRATED_RECIP.value:
                v_grid = np.linspace(float(np.min(v_data)), float(np.max(v_data)), 200)
                t_fit = fit.coeffs[0] + fit.coeffs[1] * v_grid + fit.coeffs[2] * (v_grid ** 2)
                self.ax_fit.plot(t_fit, v_grid, color=color, linestyle="-", label=f"{fit.channel_name} fit (R²={fit.r2:.4f})")
            else:
                t_grid = np.linspace(float(np.min(temp_data)), float(np.max(temp_data)), 200)
                v_fit = fit.coeffs[0] + fit.coeffs[1] * t_grid + fit.coeffs[2] * (t_grid ** 2)
                self.ax_fit.plot(t_grid, v_fit, color=color, linestyle="-", label=f"{fit.channel_name} fit (R²={fit.r2:.4f})")

        self.ax_fit.set_xlabel("Temperature [°C]")
        self.ax_fit.set_ylabel("Diode Voltage [V]")
        self.ax_fit.grid(True, alpha=0.3)
        self.ax_fit.legend(loc="best")
        self.canvas_fit.draw()

    def save_calibration_report(self) -> None:
        """Exports an HTML calibration report from current sheet and fit results."""
        report_file_name = fd.asksaveasfilename(
            initialdir=self.meas_file_dirname,
            initialfile=f"{dt.now().strftime('%Y%m%d_%H%M%S')}_{self.meas_file_name}.html",
            defaultextension="*.html",
            filetypes=(("HTML-Files", "*.html"), ("All files", "*.*")),
        )

        print(report_file_name)
        if report_file_name:
            tsp_cal_results = {}
            cal_data: dict[str, Any] = {}

            for idx, row in enumerate(self.t_result_sheet.data):
                if all(v is not None for v in row):
                    if not str(row[0]).startswith("TC"):
                        tsp_cal_results[f"TSP{idx}"] = {
                            "Name": row[ColInterp_ChName],
                            "Offset": row[ColInterp_Offset],
                            "LinGain": row[ColInterp_Lin],
                            "QuadGain": row[ColInterp_Quad],
                            "R2": row[ColInterp_R2],
                        }
            cal_data["Interpolation_Results"] = tsp_cal_results
            cal_data["Col_Temp"] = ColStep_StepTemp
            cal_data["Col_Start"] = ColStep_StableStart
            cal_data["Col_End"] = ColStep_StableEnd
            cal_data["Step_Data"] = self.t_step_sheet.get_sheet_data(get_displayed=False)
            cal_data["Step_Table"] = self.t_step_sheet.get_sheet_data(get_displayed=True)
            cal_data["Step_Table_Header"] = self.t_step_sheet.headers()
            create_calibration_report(self.utta_data, report_file_name, self, cal_data)
        else:
            self.lbl_helpbar.configure(text="File: " + self.meas_file_path + " was not imported.", style="warning.Inverse.TLabel")

    def save_calibration_results(self) -> None:
        """Saves calibration results to an existing *.ucf calibration file."""
        cal_file_name = select_file(
            "Select the measurement file",
            (("uTTA Calibration Files", "*.ucf"), ("Text-Files", "*.txt"), ("All files", "*.*")),
        )
        _, data_file_no_ext, _ = split_file_path(cal_file_name)
        if len(cal_file_name) > 0:
            tsp_cal_value: dict[str, TspSensorCalibration] = {}

            for tsp_name, tsp in self.ch_fit_results.items():
                if tsp.channel_name != "OFF":
                    issues = validate_tsp_fit(tsp)
                    if issues:
                        msg_box = messagebox.askquestion("Fit validation warning",
                                                         f"Channel '{tsp.channel_name}' has validation issues:\n"
                                                         + ", ".join(issues) + "\nDo you wish to continue anyway?", icon="warning", )
                        if msg_box != "yes":
                            continue

                    tsp_to_save = append_low_r2_note(tsp)
                    self.ch_fit_results[tsp_name] = tsp_to_save
                    tsp_cal_value[tsp_to_save.channel_name] = tsp_to_save

            cal_files.write_tsp_cal_to_file(cal_file_name, tsp_cal_value)
            self.lbl_helpbar.configure(text="Successfully saved calibration of channel to file: " 
                                       + data_file_no_ext, style="success.Inverse.TLabel", )
        else:
            self.lbl_helpbar.configure(text="File: " + self.meas_file_path 
                                       + " was not imported.", style="warning.Inverse.TLabel", )

    def read_measurement_file_callback(self, file_path: str | None = None) -> None:
        """Loads a calibration measurement file, interpolates channels, and finds steady states.

        Args:
            file_path (str | None): Optional measurement file path provided via CLI or caller.
        """

        if file_path is not None:
            resolved = Path(file_path).expanduser()
            if not resolved.is_file():
                self.lbl_helpbar.configure(text=f"File not found: {resolved}", style="danger.Inverse.TLabel")
                return
            measfilename = str(resolved.resolve())
        else: 
            measfilename = select_file("Select the measurement file", (("uTTA Measurement Files", "*.umf"), ("Text-Files", "*.txt"), ("All files", "*.*")),)

        if len(measfilename) > 0:
            self.meas_file_path, self.meas_file_name, self.meas_file_dirname = split_file_path(measfilename)
            self.utta_data = UttaZthProcessing()
            self.interp_data = TspCalibrationInterpData()
            self._reset_calibration_state()
            self.utta_data.import_data(measfilename)

            if self.utta_data.meta_data.FlagTSPCalibrationFile and self.utta_data.meta_data.FlagImportSucessful:
                self.interp_data = self.utta_data.interpolate_to_common_timebase()
                self.auto_detect_steady_states()

                self.btn_add_steps.configure(state="normal")
                self.btn_auto_detects.configure(state="normal")
                self.lbl_helpbar.configure(text=f"File: {self.meas_file_path} was successfully imported.\n"
                                           + "Now click on the magnifying glass below the plot and select "
                                           + "the first horizontal section in the upper plot.",
                                           style="info.Inverse.TLabel", )
            else:
                self.lbl_helpbar.configure(text=f"Seems like : {self.meas_file_path} is not a calibration measurement. "
                                           +"Therefore the measurement was not imported.",
                                           style="warning.Inverse.TLabel", )
                self.btn_add_steps.configure(state="disabled")
                self.btn_auto_detects.configure(state="disabled")
        else:
            self.lbl_helpbar.configure(text=f"File: {self.meas_file_path} was not imported.", style="danger.Inverse.TLabel")

    def auto_detect_steady_states(self) -> None:
        """Automatically detects overlapping steady state regions in TSP and TC data."""
        if self.utta_data.meta_data.FlagImportSucessful and self._has_interp_data():
            max_dev = float(self.cfg.Steady_State_Detection.max_pp_diode.get()) / 1000.0
            max_tc_dev = float(self.cfg.Steady_State_Detection.max_pp_tck.get())
            t_steady = int(self.cfg.Steady_State_Detection.min_duration.get())

            self.detected_static_states = find_static_states(self.interp_data.udiode_interp[0, :], max_dev, t_steady)
            tc_static_states = find_static_states(self.interp_data.tc_interp[0, :], max_tc_dev, t_steady)

            if self.detected_static_states:
                for stat_state in self.detected_static_states:
                    idx_center = int(sum(stat_state) / 2) - 30
                    for tc_static in tc_static_states:
                        if tc_static[0] < idx_center and tc_static[1] > idx_center + 60:
                            t_avg = np.mean(self.interp_data.tc_interp[0, idx_center : idx_center + 60])
                            self.add_cal_step_entry(idx_center, idx_center + 60, float(t_avg))
                            break

            self.update_plots()

    def add_calibration_step(self) -> None:
        """Adds a new calibration step from current plot x-limits and step temperature entry."""
        cal_range = self.g_plots[0].get_xlim()
        t_step = self.ent_step_temp.get()

        if len(t_step) > 2:
            t_step_val = float(t_step.replace(",", "."))
            xstart = int(cal_range[0])
            xend = int(cal_range[1])

            self.add_cal_step_entry(xstart, xend, t_step_val)
            self.ent_step_temp.delete(0, "end")
            self.update_plots()

            tbl = self.t_step_sheet.data
            if len(tbl) >= 2:  # above two selected points the interpolation calculation ca begin
                self.lbl_helpbar.configure(text="Repeat the selection process with the next temperature step, "
                                           + "or press 'Save Calibration' to complete the process.")
            else:
                self.lbl_helpbar.configure(text="Repeat the selection process with the next temperature step")

    def add_cal_step_entry(self, starttime: int, endtime: int, temp_step: float) -> None:
        """Adds a new calibration step row to the step table and consolidates overlaps.

        Args:
            starttime (int): Start sample index of the steady state interval.
            endtime (int): End sample index of the steady state interval.
            temp_step (float): Step temperature value in °C.
        """
        self.t_step_sheet.insert_row(idx=0)
        self.t_step_sheet[f"{num2alpha(ColStep_StepTemp)}1"].data = float(temp_step)
        for ch_idx in CHANNELS.diode_indices:
            col_letter = num2alpha(ColStep_TSP_Voltages.start + ch_idx)
            self.t_step_sheet[f"{col_letter}1"].data = float(
                np.mean(self.interp_data.udiode_interp[ch_idx, starttime:endtime])
            )
        self.t_step_sheet[f"{num2alpha(ColStep_TempAvg)}1"].data = float(
            np.mean(self.interp_data.tc_interp[0, starttime:endtime])
        )
        self.t_step_sheet[f"{num2alpha(ColStep_StableStart)}1"].data = starttime
        self.t_step_sheet[f"{num2alpha(ColStep_StableEnd)}1"].data = endtime

        self.consolidate_cal_step_entries()

    def consolidate_cal_step_entries(self) -> None:
        """Removes duplicate entries and merges overlapping calibration intervals."""
        tbl = self.t_step_sheet.data
        if not tbl:
            return

        sorted_data = sorted(tbl, key=lambda x: x[ColStep_StableStart])

        # Initialisation with the first intervall
        # Saved values: [[Summe_der_Werte], Start, End, , Number of values]
        current_start = sorted_data[0][ColStep_StableStart]
        current_end = sorted_data[0][ColStep_StableEnd]
        current_value_sum = sorted_data[0][ColStep_StepTemp : ColStep_TempAvg + 1]
        current_count = 1
        merged = []

        for i in range(1, len(sorted_data)):
            next_start = sorted_data[i][ColStep_StableStart]
            next_end = sorted_data[i][ColStep_StableEnd]
            next_value = sorted_data[i][ColStep_StepTemp : ColStep_TempAvg + 1]

            # Check if the next intervall overlaps the the current one
            if next_start <= current_end:

                # Update the enttime (in case the new intervall reaches further than the old one)
                current_end = max(current_end, next_end)
                # Sum the values for each column for the later averaging
                current_value_sum = [sum(x) for x in zip(current_value_sum, next_value)]
                current_count += 1
            else:
                # No overlap -> close the old intervall and calculate the average
                mean_value = [x / current_count for x in current_value_sum]
                mean_value.extend([current_start, current_end])
                merged.append(mean_value)
                # Get the next intervall as basis for the next step
                current_start = next_start
                current_end = next_end
                current_value_sum = next_value
                current_count = 1

        # # Add the last remaining intervall
        mean_value = [x / current_count for x in current_value_sum]
        mean_value.extend([current_start, current_end])
        merged.append(mean_value)

        self.t_step_sheet.set_sheet_data(data=merged, redraw=True)
        self.t_step_sheet.set_sheet_data_and_display_dimensions(total_rows=len(merged))
        self.t_step_sheet.refresh()
        self.update()

    def remove_calibration_step(self) -> None:
        """Removes the currently selected calibration step from the table and plots."""
        row_number = None
        tbl = self.t_step_sheet
        for box in tbl.get_all_selection_boxes():
            row_number = tbl.datarn(box.from_r)  # type: ignore
        if row_number is not None:
            tbl.delete_row(row_number)
        self.update_plots()

    def on_cell_select(self, event: dict[str, Any]) -> None:
        """Highlights the row selected in the calibration step table.

        Args:
            event (dict[str, Any]): Tksheet selection event payload.
        """
        content = event["selected"]
        self.highlight_static_state = content.row
        self.update_plots()

    def fit_temp_steps(self) -> None:
        """Calculates polynomial calibration fits for each TSP channel."""
        tbl = self.t_step_sheet.data
        if len(tbl) < 2:   # above two selected points the interpolation calculation ca begin
            return

        self.ch_fit_results.clear()
        warnings_all: list[str] = []
        selection_summary: list[str] = []
        interp_degree = int(self.cfg.Settings.interpolation_degrees.get())

        for ch_idx in CHANNELS.diode_indices:
            ch_tsp = f"TSP{ch_idx}"
            temp_data = np.array(self.t_step_sheet.get_column_data(ColStep_StepTemp), dtype=np.float32)
            voltage_data = np.array(
                self.t_step_sheet.get_column_data(ColStep_TSP_Voltages.start + ch_idx),
                dtype=np.float32,
            )

            selection = select_best_tsp_fit(
                channel_name=self.utta_data.meta_data.Channels[ch_tsp].channel_name,
                temperature=temp_data,
                voltage=voltage_data,
                sense_current_ma=self.utta_data.meta_data.Isense * 1000,
                calibration_date=self.utta_data.meta_data.Measurement["StartDate"],
                requested_degree=interp_degree,
            )
            fit = append_selection_note(selection.calibration, selection.selection_note)

            self.ch_fit_results[ch_tsp] = fit
            if fit.channel_name != "OFF":
                selection_summary.append(f"{fit.channel_name}: {selection.selection_note}")
                if selection.warnings:
                    warnings_all.append(f"{fit.channel_name}: {', '.join(selection.warnings)}")

            self.t_result_sheet.set_cell_data(r=ch_idx, c=ColInterp_ChName, value=fit.channel_name)
            self.t_result_sheet.set_cell_data(r=ch_idx, c=ColInterp_Offset, value=fit.coeffs[0])
            self.t_result_sheet.set_cell_data(r=ch_idx, c=ColInterp_Lin, value=fit.coeffs[1])
            self.t_result_sheet.set_cell_data(r=ch_idx, c=ColInterp_Quad, value=fit.coeffs[2])
            self.t_result_sheet.set_cell_data(r=ch_idx, c=ColInterp_R2, value=fit.r2)

        self.update_calibration_fit_plot()
        self.btn_save_result.configure(state="normal")
        self.btn_generate_report.configure(state="normal")

        summary_text = " | ".join(selection_summary)
        if warnings_all:
            self.lbl_helpbar.configure(
                text=f"Fit: {summary_text} || Warnings: {' | '.join(warnings_all)}",
                style="warning.Inverse.TLabel",
            )
        else:
            self.lbl_helpbar.configure(
                text=f"Calibration fits calculated and validated. {summary_text}",
                style="success.Inverse.TLabel",
            )

    def on_closing(self) -> None:
        """Persists GUI settings and closes the window."""
        self.cfg.save()
        self.destroy()

    def on_xlims_change(self, event_ax: Any) -> None:
        """Updates secondary TC limits, step temperature entry, and peak-to-peak spread on zoom.

        Args:
            event_ax (Any): Matplotlib axes triggering `xlim_changed`.
        """
        if not self._has_interp_data():
            return

        x_limits = event_ax.get_xlim()
        xlim_min = max(0, int(x_limits[0]))
        xlim_max = min(len(self.interp_data.time_interp), int(x_limits[1]))
        if xlim_max <= xlim_min:
            return

        self.g_plots[1].set_xlim(left=x_limits[0], right=x_limits[1])
        ymin = float(np.min(self.interp_data.tc_interp[0, xlim_min:xlim_max]))
        ymax = float(np.max(self.interp_data.tc_interp[0, xlim_min:xlim_max]))
        self.g_plots[1].set_ylim(bottom=ymin, top=ymax)

        tsp_min = float(np.min(self.interp_data.udiode_interp[0, xlim_min:xlim_max]))
        tsp_max = float(np.max(self.interp_data.udiode_interp[0, xlim_min:xlim_max]))
        tsp_pp = Quantity(tsp_max - tsp_min, "V")

        self.ent_step_temp.delete(0, "end")
        self.ent_step_temp.insert(0, f"{np.mean(self.interp_data.tc_interp[0, xlim_min:xlim_max]):.2f}")

        self.lbl_helpbar.configure(
            text="Zoom into the measurement until the whole plot is filled with the steady state.\n"
            + f"Peak-to-peak spread of {self.utta_data.meta_data.Channels['TSP0'].channel_name} is {tsp_pp}.\n"
            + "When you are satisfied enter the step temperature and click on 'Add Step'",
            style="info.Inverse.TLabel",
        )


if __name__ == "__main__":
    args = parse_cli_args(sys.argv[1:])
    initial_file = args.file_opt or args.file_path
    app = CalApp()
    if initial_file:
        app.after_idle(lambda p=initial_file: app.read_measurement_file_callback(file_path=p))
    app.mainloop()
