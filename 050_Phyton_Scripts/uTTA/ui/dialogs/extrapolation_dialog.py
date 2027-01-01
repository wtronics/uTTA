#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    extrapolation_dialog.py
Description:    Interactive dialog window for inspecting and adjusting the early-time
                square-root-of-time interpolation window of uTTA cooling curves.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           14.12.2026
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

import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # type: ignore
from matplotlib.figure import Figure
import matplotlib.pyplot as plt
import numpy as np
from quantiphy import Quantity
import ttkbootstrap as ttk

from processing.pipeline import UttaZthProcessing
from processing.pyrth_adapter import extrapolate_temperature_with_pyrth
from utils.array_helpers import as_2d_channel_array, find_nearest

matplotlib.use("TkAgg")


class TSPExtrapolationApp(ttk.Window):
    """Interactive window for adjusting start/end times and averaging width of Zth start extrapolation."""

    def __init__(self, mainwindow: Any, logger: logging.Logger | None = None) -> None:
        """Initializes the extapolation dialog and binds it to the main window pipeline.

        Args:
            mainwindow (Any): Main application window exposing `utta_data` and callbacks.
            logger (logging.Logger | None): Optional logger instance. Defaults to None.
        """
        super().__init__()
        if logger is None:
            self.logger = logging.getLogger("dummy")
            self.logger.addHandler(logging.NullHandler())
            self.logger.propagate = False # Important: prevents forwarding to the root logger
        else:
            self.logger = logger

        self.mainwindow = mainwindow
        utta_data: UttaZthProcessing = self.mainwindow.utta_data
        cool_cfg = utta_data.settings.cooling
        meas = utta_data.measurement
        zth_res = utta_data.zth_result

        self.timebase_scale_set = tk.StringVar(self)
        self.timebase_scale_set.set("Sqrt")

        self.interpolation_averaging_hw = tk.IntVar(self)
        self.show_tangent = True

        self.interp_points_idx_start = int(find_nearest(meas.time_cooling, cool_cfg.interp_t_start))
        self.interp_points_idx_end = int(find_nearest(meas.time_cooling, cool_cfg.interp_t_end))

        self.title("uTTA TSP Interpolation")
        self.geometry("1000x960")
        self.minsize(1000, 960)
        screen_dpi = self.winfo_fpixels("1i")

        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Upper GUI Part (Plot Window)
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Helper Bar Frame
        self.frm_help_bar = ttk.Frame(master=self, width=990, height=40, style='info.TFrame')
        self.frm_help_bar.place(x=5, y=5)

        self.lbl_helpbar = ttk.Label(master=self.frm_help_bar, anchor="w", style="inverse-info", wraplength=980)
        self.lbl_helpbar.place(x=5, y=5, width=980)
        self.lbl_helpbar.configure(text="Welcome to the uTTA interpolation tool.")

        self.frm_plot_area = ttk.Frame(master=self)
        self.frm_plot_area.place(x=5, y=50, width=990, height=760)

        self.interpol_fig: Figure | None = Figure(figsize=(980 / screen_dpi, 700 / screen_dpi), dpi=96)
        self.interpol_plot = self.interpol_fig.add_subplot(111)

        self.canvas: FigureCanvasTkAgg | None = FigureCanvasTkAgg(self.interpol_fig, master=self.frm_plot_area)
        self.canvas.draw()
        self.canvas.get_tk_widget().grid(row=1, column=1, rowspan=18, columnspan=5, padx=5, pady=5, sticky="ew")

        # Toolbar Frame
        toolbar_frame = ttk.Frame(master=self.frm_plot_area)
        toolbar_frame.place(x=5, y=710)
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)

        # matplotlib default settings
        matplotlib.rcParams["axes.labelsize"] = 8
        matplotlib.rcParams["legend.fontsize"] = 7
        matplotlib.rcParams["font.size"] = 9.5
        matplotlib.rcParams["xtick.labelsize"] = 8
        matplotlib.rcParams["ytick.labelsize"] = 8

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Lower GUI Part (Controls)
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        #  Timescale Controls
        self.frm_controls = ttk.Frame(master=self, width=990, height=90, style="info.TFrame")
        self.frm_controls.place(x=5, y=815)

        # Time scale selection with radio buttons
        self.frm_timescale = ttk.Labelframe(self.frm_controls, text="Timescale")
        self.frm_timescale.place(x=5, y=5, width=120, height=80)

        self.ctrl_timescale_log = ttk.Radiobutton(master=self.frm_timescale,
                                                  text="Logarithmic",
                                                  variable=self.timebase_scale_set, 
                                                  value="Log", command=self.update_plots, )
        self.ctrl_timescale_log.place(x=5, y=5)
        self.ctrl_timescale_sqrt = ttk.Radiobutton(master=self.frm_timescale,
                                                   text="Square-Root",
                                                   variable=self.timebase_scale_set,
                                                   value="Sqrt", command=self.update_plots, )
        self.ctrl_timescale_sqrt.place(x=5, y=30)

        self.interpol_marker_ctrl = InterpolControlsWidget(self.frm_controls, self)

        self.frm_interpol_results = ttk.Labelframe(master=self.frm_controls, text="Interpolation Results")
        self.frm_interpol_results.place(x=425, y=5, width=290, height=80)

        self.lbl_interpol_depth_title = ttk.Label(master=self.frm_interpol_results, text="Max. Interpolation Depth", anchor="w")
        self.lbl_interpol_depth_title.place(x=5, y=5, width=175)

        self.lbl_interpol_depth = ttk.Label(master=self.frm_interpol_results, style="inverse")
        self.lbl_interpol_depth.configure(text="")
        self.lbl_interpol_depth.place(x=180, y=5, width=90)

        self.lbl_est_die_size_title = ttk.Label(master=self.frm_interpol_results, text="Estimated Active Area", anchor="w")
        self.lbl_est_die_size_title.place(x=5, y=30, width=175)

        self.lbl_est_die_size = ttk.Label(master=self.frm_interpol_results, style="inverse")
        self.lbl_est_die_size.configure(text="")
        self.lbl_est_die_size.place(x=180, y=30, width=90)

        self.frm_interpol_settings = ttk.Labelframe(master=self.frm_controls, text="Interpolation Settings")
        self.frm_interpol_settings.place(x=425 + 290 + 10, y=5, width=290, height=80)

        self.lbl_interpol_width = ttk.Label(master=self.frm_interpol_settings, text="Averaging Half Width", anchor="w")
        self.lbl_interpol_width.place(x=5, y=5, width=160)

        self.spinb_interpol_point_hw = ttk.Spinbox(master=self.frm_interpol_settings,
                                                   width=40,
                                                   from_=1, to=20, increment=1,
                                                   textvariable=self.interpolation_averaging_hw,
                                                   command=self.recalculate_and_refresh, )
        self.spinb_interpol_point_hw.place(x=165, y=5, width=50)
        self.spinb_interpol_point_hw.set(value=cool_cfg.interp_avg_half_width)

        # Data Plotting Part (Display)
        t_dio_raw_2d = as_2d_channel_array(zth_res.t_dio_raw, max(1, utta_data.meta_data.UseableChannels))
        t_dio_extrap_2d = as_2d_channel_array(zth_res.t_dio_extrapolated, max(1, utta_data.meta_data.UseableChannels))

        self.timebase = meas.time_cooling
        self.diode_temp_values = t_dio_raw_2d[0, :]
        self.interpol_plot_cutoff = self.interpol_marker_ctrl.interpolation_plot_end_time
        self.interpol_plot_cutoff_idx = int(find_nearest(self.timebase, self.interpol_plot_cutoff))

        interp_curve_0 = t_dio_extrap_2d[0, :]
        interp_len = min(len(self.timebase), len(interp_curve_0), self.interpol_plot_cutoff_idx)

        self.plotdata: dict[str, Any] = {}
        (self.plotdata["raw_data"],) = self.interpol_plot.semilogx(self.timebase[0:self.interpol_plot_cutoff_idx], self.diode_temp_values[0:self.interpol_plot_cutoff_idx], )
        (self.plotdata["interp"],) = self.interpol_plot.semilogx(self.timebase[0:interp_len], interp_curve_0[0:interp_len], )

        self.plot_markerlines = {"start": self.interpol_plot.axvline(cool_cfg.interp_t_start, color="b", linewidth=0.5),
                                 "end": self.interpol_plot.axvline(cool_cfg.interp_t_end, color="r", linewidth=0.5),
                                 }

        self.interpol_plot.set_xlabel(r"${Time \; / \; [s]}$")
        self.interpol_plot.set_ylabel(r"${Temperature \; / \; [K]}$")
        self.interpol_plot.grid(which="both")
        self.canvas.draw()

        self.toolbar.update()
        self.update_plots()
        self.update_displays()
        self.update()

    def create_si_string(self, value: float, unit: str) -> str:
        """Formats a numeric value with an SI unit using `Quantity`.

        Args:
            value (float): Numeric value to format.
            unit (str): Target SI unit string.

        Returns:
            str: Formatted SI quantity string.
        """
        return f"{Quantity(value, unit)}"

    def recalculate_and_refresh(self) -> None:
        """Syncs settings, runs central pipeline up to extrapolation without main-GUI lag, and updates dialog."""
        utta_data: UttaZthProcessing = self.mainwindow.utta_data
        utta_data.settings.cooling.interp_avg_half_width = int(self.spinb_interpol_point_hw.get())
        self.mainwindow.recalculate_extrapolation(update_main_widgets=False)
        self.update_displays()
        self.update_plots()

    def update_displays(self) -> None:
        """Synchronizes averaging half-width and refreshes marker and result labels."""
        utta_data: UttaZthProcessing = self.mainwindow.utta_data
        cool_cfg = utta_data.settings.cooling
        zth_res = utta_data.zth_result

        cool_cfg.interp_avg_half_width = int(self.spinb_interpol_point_hw.get())
        self.interpol_marker_ctrl.lbl_interpol_start_time.configure(text=self.create_si_string(cool_cfg.interp_t_start, "s"))
        self.interpol_marker_ctrl.lbl_interpol_end_time.configure(text=self.create_si_string(cool_cfg.interp_t_end, "s"))

        self.lbl_interpol_depth.configure(text=self.create_si_string(zth_res.die_max_thickness_m, "m"))
        self.lbl_est_die_size.configure(text=self.create_si_string(zth_res.estimated_die_size_mm2, "mm²"))

    def update_plots(self) -> None:
        """Updates plot x-scale, raw/interpolated curves, and start/end vertical markers."""
        if self.canvas is None:
            return

        utta_data: UttaZthProcessing = self.mainwindow.utta_data
        cool_cfg = utta_data.settings.cooling
        zth_res = utta_data.zth_result

        t_dio_extrap_2d = as_2d_channel_array(zth_res.t_dio_extrapolated, max(1, utta_data.meta_data.UseableChannels))
        interp_curve_0 = t_dio_extrap_2d[0, :]

        if self.timebase_scale_set.get() == "Log":
            tb_show = self.timebase[0:self.interpol_plot_cutoff_idx]
            self.interpol_plot.set_xscale("log")
            self.interpol_plot.set_xlabel(r"${Time \; / \; [s]}$")
        else:
            tb_show = np.sqrt(self.timebase[0:self.interpol_plot_cutoff_idx])
            self.interpol_plot.set_xscale("linear")
            self.interpol_plot.set_xlabel(r"${\sqrt{Time} \; / \; [\sqrt{s}]}$")

        self.plotdata["raw_data"].set_data(tb_show,
                                           self.diode_temp_values[0:self.interpol_plot_cutoff_idx], )

        if self.show_tangent:
            min_y = float(np.min(self.diode_temp_values[0:self.interpol_plot_cutoff_idx]))
            interp_start = np.sqrt(self.timebase[0:self.interpol_plot_cutoff_idx]) * zth_res.extrapolation_factor_m + zth_res.extrapolation_offset
            interp_cutoff_idx = int(find_nearest(interp_start, min_y))
            interp_cutoff_idx = int(np.min([interp_cutoff_idx, self.interpol_plot_cutoff_idx]))
            self.plotdata["interp"].set_data(tb_show[0:interp_cutoff_idx], interp_start[0:interp_cutoff_idx])
        else:
            interp_len = min(len(tb_show), len(interp_curve_0))
            self.plotdata["interp"].set_data(tb_show[0:interp_len], interp_curve_0[0:interp_len])

        if self.timebase_scale_set.get() == "Log":
            self.plot_markerlines["start"].set_xdata([cool_cfg.interp_t_start, cool_cfg.interp_t_start])
            self.plot_markerlines["end"].set_xdata([cool_cfg.interp_t_end, cool_cfg.interp_t_end])
        else:
            self.plot_markerlines["start"].set_xdata(np.sqrt([cool_cfg.interp_t_start, cool_cfg.interp_t_start]))
            self.plot_markerlines["end"].set_xdata(np.sqrt([cool_cfg.interp_t_end, cool_cfg.interp_t_end]))

        self.canvas.draw_idle()  # type: ignore

    def on_closing(self) -> None:
        """Triggers main window recalculation and cleans up Matplotlib and Tk resources."""
        self.logger.info("Closing Interpolation Window. Triggering recalculation.")

        self.mainwindow.recalculate_extrapolation()
        self.mainwindow.extrapolation_window_closed()

        if self.canvas is not None:
            self.canvas.get_tk_widget().destroy()
            self.canvas = None

        if self.interpol_fig is not None:
            plt.close(self.interpol_fig)
            self.interpol_fig = None

        plt.clf()  # Cleans up the figure in the global context
        plt.close('all')  # Close all remaining figures
        self.interpol_marker_ctrl.destroy()
        self.logger.info("Destroying Interpolation Window Instance.")
        self.destroy()


class InterpolControlsWidget(ttk.Frame):
    """Step controls for shifting start and end time markers of Zth start interpolation."""

    def __init__(self, parent: ttk.Frame, window: TSPExtrapolationApp) -> None:
        """Initializes marker step buttons inside the control panel.

        Args:
            parent (ttk.Frame): Parent control frame.
            window (TSPInterpolationApp): Owning interpolation dialog window.
        """
        super().__init__(parent)
        self.parent = parent
        self.__window = window

        self.interpolation_marker_move_fast = 20
        self.interpolation_marker_move_slow = 1
        self.interpolation_plot_end_time = 0.1      # the plot goes up to 0.1s

        # Interpolation Marker Controls
        self.frm_interpol_markers = ttk.Labelframe(master=self.parent)
        self.frm_interpol_markers.place(x=130, y=5, width=290, height=80)

        self.btn_interpol_start_left_fast = ttk.Button(master=self.frm_interpol_markers,
                                                       text="<--",
                                                       command=self.change_interpolation_start_neg_fast,
                                                       style="dark", )
        self.btn_interpol_start_left_fast.place(x=5, y=2, height=25, width=40)

        self.btn_interpol_start_left = ttk.Button(master=self.frm_interpol_markers,
                                                  text="<-",
                                                  command=self.change_interpolation_start_neg,
                                                  style="dark", )
        self.btn_interpol_start_left.place(x=45, y=2, height=25, width=40)

        self.lbl_interpol_start = ttk.Label(master=self.frm_interpol_markers, text="Start", anchor="center")
        self.lbl_interpol_start.place(x=85, y=5, width=40)

        self.btn_interpol_start_right = ttk.Button(master=self.frm_interpol_markers,
                                                   text="->",
                                                   command=self.change_interpolation_start_pos,
                                                   style="dark", )
        self.btn_interpol_start_right.place(x=125, y=2, height=25, width=40)

        self.btn_interpol_start_right_fast = ttk.Button(master=self.frm_interpol_markers,
                                                        text="-->",
                                                        command=self.change_interpolation_start_pos_fast,
                                                        style="dark", )
        self.btn_interpol_start_right_fast.place(x=165, y=2, height=25, width=40)

        self.lbl_interpol_start_time = ttk.Label(master=self.frm_interpol_markers, text="", anchor="center")
        self.lbl_interpol_start_time.place(x=205, y=5, width=80)

        self.btn_interpol_end_left_fast = ttk.Button(master=self.frm_interpol_markers,
                                                     text="<--",
                                                     command=self.change_interpolation_end_neg_fast,
                                                     style="dark", )
        self.btn_interpol_end_left_fast.place(x=5, y=27, height=25, width=40)

        self.btn_interpol_end_left = ttk.Button(master=self.frm_interpol_markers,
                                                text="<-",
                                                command=self.change_interpolation_end_neg,
                                                style="dark", )
        self.btn_interpol_end_left.place(x=45, y=27, height=25, width=40)

        self.lbl_interpol_end = ttk.Label(master=self.frm_interpol_markers, text="End", anchor="center")
        self.lbl_interpol_end.place(x=85, y=30, width=40)

        self.btn_interpol_end_right = ttk.Button(master=self.frm_interpol_markers,
                                                 text="->",
                                                 command=self.change_interpolation_end_pos,
                                                 style="dark", )
        self.btn_interpol_end_right.place(x=125, y=27, height=25, width=40)

        self.btn_interpol_end_right_fast = ttk.Button(master=self.frm_interpol_markers,
                                                      text="-->",
                                                      command=self.change_interpolation_end_pos_fast,
                                                      style="dark", )
        self.btn_interpol_end_right_fast.place(x=165, y=27, height=25, width=40)

        self.lbl_interpol_end_time = ttk.Label(master=self.frm_interpol_markers, text="", anchor="center")
        self.lbl_interpol_end_time.place(x=205, y=30, width=80)

    def change_interpolation_start_pos_fast(self) -> None:
        """Shifts interpolation start index forward by the fast step size."""
        self.change_interpolation_settings("start", self.interpolation_marker_move_fast)

    def change_interpolation_start_pos(self) -> None:
        """Shifts interpolation start index forward by 1 sample."""
        self.change_interpolation_settings("start", self.interpolation_marker_move_slow)

    def change_interpolation_start_neg(self) -> None:
        """Shifts interpolation start index backward by 1 sample."""
        self.change_interpolation_settings("start", -self.interpolation_marker_move_slow)

    def change_interpolation_start_neg_fast(self) -> None:
        """Shifts interpolation start index backward by the fast step size."""
        self.change_interpolation_settings("start", -self.interpolation_marker_move_fast)

    def change_interpolation_end_pos_fast(self) -> None:
        """Shifts interpolation end index forward by the fast step size."""
        self.change_interpolation_settings("end", self.interpolation_marker_move_fast)

    def change_interpolation_end_pos(self) -> None:
        """Shifts interpolation end index forward by 1 sample."""
        self.change_interpolation_settings("end", self.interpolation_marker_move_slow)

    def change_interpolation_end_neg(self) -> None:
        """Shifts interpolation end index backward by 1 sample."""
        self.change_interpolation_settings("end", -self.interpolation_marker_move_slow)

    def change_interpolation_end_neg_fast(self) -> None:
        """Shifts interpolation end index backward by the fast step size."""
        self.change_interpolation_settings("end", -self.interpolation_marker_move_fast)

    def change_interpolation_settings(self, point: str, value: int) -> None:
        """Updates start or end time marker, recomputes interpolation, and refreshes UI.

        Args:
            point (str): Marker to adjust (`"start"` or `"end"`).
            value (int): Sample index delta to apply.
        """
        utta_data: UttaZthProcessing = self.__window.mainwindow.utta_data
        cool_cfg = utta_data.settings.cooling

        if point == "start":
            if 0 <= self.__window.interp_points_idx_start + value < self.__window.interpol_plot_cutoff_idx:
                self.__window.interp_points_idx_start += value
                cool_cfg.interp_t_start = float(utta_data.measurement.time_cooling[self.__window.interp_points_idx_start])

        elif point == "end":
            if self.__window.interp_points_idx_start < self.__window.interp_points_idx_end + value < self.__window.interpol_plot_cutoff_idx:
                self.__window.interp_points_idx_end += value
                cool_cfg.interp_t_end = float(utta_data.measurement.time_cooling[self.__window.interp_points_idx_end])

        self.__window.recalculate_and_refresh()
