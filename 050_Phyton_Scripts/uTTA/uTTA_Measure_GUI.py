#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    utta_Measure_GUI.pyw
Description:    GUI for configuring, monitoring, plotting, and downloading
                measurements from the uTTA thermal impedance instrument.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           04.06.2026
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

import threading
import logging
import queue
import subprocess
import tkinter as tk
import sys
from datetime import datetime
from enum import Enum
from pathlib import Path
from tkinter import filedialog as fd, messagebox
from typing import Any, Protocol
import matplotlib
import numpy as np
import ttkbootstrap as ttk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # type: ignore
from matplotlib.figure import Figure
from ttkbootstrap.constants import BOTH, LEFT, X
from ttkbootstrap.widgets.scrolled import ScrolledText
from ttkbootstrap.widgets.tableview import Tableview


from core.models import TspSensorCalibration, TspCalStatus, AdcChannelCalibration, MeasurementSample, validate_system_calibration, ChannelConfig, RawMeasurementSample

import driver.scpi_constants as utta_scpi_const
import driver.scpi_driver as utta_scpi
from in_out.cal_files import read_calfile2dict
from ui.widgets.modern_nav_sidebar import ModernNavSidebar
from utils.ConfigManager import ConfigManager, ConfigSection

matplotlib.use("TkAgg")

WINDOW_WIDTH = 1580
WINDOW_HEIGHT = 960
DEBUG_LOGGING_LEVEL = logging.INFO


class SettingsPage(Protocol):
    def __init__(self, parent: ttk.Frame, main_app: "uTTA_Measurement_App", config: ConfigSection) -> None: ...

    
class uTTA_Measurement_App(ttk.Window):
    """Main application window for the uTTA Measurement GUI."""

    def __init__(self):
        """Initializes the main window, configuration, tabs, plots, and polling loop."""
        super().__init__(themename="superhero")
        self.title("uTTA Measurement App")
        self.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.minsize(WINDOW_WIDTH, WINDOW_HEIGHT)
        screen_dpi = self.winfo_fpixels("1i")
        geometry = self.winfo_geometry()

        # Resolve directory containing the main GUI script and point to <main_dir>/config/<name>.ini
        ui_dir = Path(__file__).resolve().parent
        config_path = ui_dir / "config" / "Measure_GUI.ini"
        log_path = ui_dir / "log" / "Measure_GUI.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)

        self.logger = logging.getLogger(__name__)
        logging.basicConfig(filename=log_path, level=logging.WARNING, format="%(asctime)s  %(levelname)s | %(message)s")
        logging.getLogger("__main__").setLevel(DEBUG_LOGGING_LEVEL)

        # Channel counts describe the instrument, not INI-controlled visibility.
        self.channels = ChannelConfig()
        self.app_config = [
            # Format: (Sektion, Key, VariableType, Variable, DefaultValue)
            ("Calibration", "Calibration_File_Path", ttk.StringVar, "cal_file_path", "C:/"),
            ("Communication", "COM_Port", ttk.StringVar, "com_port", ""),
            ("Communication", "Serial_Monitor", ttk.BooleanVar, "serial_monitor", False),
            ("Measurement", "Measurement_Name", ttk.StringVar, "meas_name", "Measurement_01"),
            ("Measurement", "Measurement_Note", ttk.StringVar, "meas_note", ""),
            ("Measurement", "Auto_Download", ttk.BooleanVar, "auto_download", True),
            ("Channels", "Sense_Current", ttk.DoubleVar, "i_sense", 10.0),
            ("Channels", "CH0_Offset", ttk.DoubleVar, "ch0_offs", -0.4),
            ("Channels", "CH0_PGA_Cooling", ttk.IntVar, "ch0_pga_cool", 0),
            ("Channels", "CH0_PGA_Heating", ttk.IntVar, "ch0_pga_heat", 0),
            ("Channels", "CH1-3_Offset", ttk.DoubleVar, "ch13_offs", -0.6),
            *[
                ("Channels", f"CH{idx}_Name", ttk.StringVar, f"ch{idx}_name", "Dummy" if idx == 0 else "OFF")
                for idx in self.channels.diode_indices
            ],
            ("Timing", "PreHeating", ttk.IntVar, "preheating_time", 60),
            ("Timing", "Heating", ttk.IntVar, "heating_time", 3600),
            ("Timing", "Cooling", ttk.IntVar, "cooling_time", 3600),
            ("Timing", "Measurement_Mode", ttk.StringVar, "meas_mode", "Normal"),
        ]

        self.cfg = ConfigManager(config_path, scheme=self.app_config)
        self.cfg.load()

        self.utta_com_handle: utta_scpi.uTTA_Serial_Communication | None = None
        self.utta_dev_meta_data: Any = None
        self.utta_tsp_cal: dict[str, TspSensorCalibration] = {}

        # uTTA Device Calibration Data
        self._utta_dev_has_cal: bool = False
        self.utta_cal_data: dict[str,AdcChannelCalibration] = {}

        self._poll_job: str | None = None
        self._live_apply_job: str | None = None
        self._last_meas_active = False
        self._meas_start_ts: float | None = None
        self._download_in_progress = False
        self._last_dut_filename: str | None = None
        self._range_warning_active = False

        # Every channel buffer shares the same time base.
        self._plot_t: list[float] = []
        self._plot_diode: list[list[float]] = [[] for _ in self.channels.diode_indices]
        self._plot_thermocouple: list[list[float]] = [[] for _ in self.channels.thermocouple_indices]
        self._plot_current: list[list[float]] = [[] for _ in range(self.channels.current_count)]
        self._max_plot_points = 2000

        self.meas_progress = tk.IntVar(value=0)

        icon_path = ui_dir / "assets" / "uTTA_Icon.ico"
        if icon_path.exists():
            self.iconbitmap(str(icon_path))

        self.logger.info(f"DPI: {screen_dpi} Geometry: {geometry}")
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.paned = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        self.paned.pack(fill=tk.BOTH, expand=True)

        # Left column: navigation and settings tabs.
        self.frm_left = ttk.Frame(self.paned)
        self.PAGES: dict[str, type[SettingsPage]] = {"Interface": interface_settings_tab,
                                                  "Channels": channel_settings_tab,
                                                  "Timing": timing_settings_tab,
                                                  "Calibration": calibration_manager_tab, }
        self.instantiated_pages: dict[str, Any] = {}
        self.current_page_widget: ttk.Frame | None = None

        self.sidebar = ModernNavSidebar(self.frm_left, callback=self.on_navigation, bootstyle="dark")
        self.sidebar.add_menu_item("Interface", "🔌", "Interface")
        self.sidebar.add_menu_item("Timing", "⏱", "Timing")
        self.sidebar.add_menu_item("Channels", "🎛", "Channel Settings")
        self.sidebar.add_menu_item("Calibration", "📐", "Calibration Settings")

        self.content_container = ttk.Frame(self.frm_left)
        self.content_container.pack(side=LEFT, fill=BOTH, expand=True)

        self.init_all_pages()
        self._load_last_calibration_on_startup()
        self.on_navigation("Interface")
        self.paned.add(self.frm_left)

        # Right column: control bar, multi-subplot area, and toolbar.
        self.frm_right = ttk.Frame(self.paned)

        self.lbl_helpbar = ttk.Label(master=self.frm_right, anchor="center", style="inverse-info", wraplength=1080, padding=4, )
        self.lbl_helpbar.pack(fill=tk.X, padx=5, pady=5)
        self.lbl_helpbar.configure(text="Welcome to the uTTA Measurement GUI. Connect to a COM port to begin.")

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Start & Stop Buttons
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_start_stop = ttk.Labelframe(self.frm_right, text="Measurement")
        self.frm_start_stop.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=self.frm_start_stop, text="Name", anchor="e").grid(row=0, column=0, padx=5, pady=8, sticky="e")
        self.ent_meas_name = ttk.Entry(self.frm_start_stop, textvariable=self.cfg.Measurement.meas_name, state="disabled", width=22)  # type: ignore[attr-defined]
        self.ent_meas_name.grid(row=0, column=1, padx=5, pady=5, sticky="ew")

        # self.btn_apply_cfg = ttk.Button(self.frm_start_stop, text="Apply Config", state="disabled", command=self.apply_config_callb, width=12)
        # self.btn_apply_cfg.grid(row=0, column=2, padx=5, pady=5, sticky="ew")

        self.btn_start = ttk.Button(self.frm_start_stop, text="Start", state="disabled", command=self.start_meas_callb, width=10)
        self.btn_start.grid(row=0, column=3, padx=5, pady=5, sticky="ew")

        self.btn_stop = ttk.Button(self.frm_start_stop, text="Stop", state="disabled", command=self.stop_meas_callb, width=10)
        self.btn_stop.grid(row=0, column=4, padx=5, pady=5, sticky="ew")

        # self.btn_download = ttk.Button(self.frm_start_stop, text="Download", state="disabled", command=self.download_measurement_callb, width=12)
        # self.btn_download.grid(row=0, column=5, padx=5, pady=5, sticky="ew")

        self.pb_meas_progress = ttk.Progressbar(self.frm_start_stop, maximum=100, length=180, variable=self.meas_progress)
        self.pb_meas_progress.grid(row=0, column=6, padx=5, pady=5, sticky="ew")

        self.cb_auto_dl = ttk.Checkbutton(self.frm_start_stop, text="Auto-DL", variable=self.cfg.Measurement.auto_download, bootstyle="info-round-toggle")  # type: ignore[attr-defined]
        self.cb_auto_dl.grid(row=0, column=7, padx=5, pady=5)

        # Measurement note editor. The same splitting function used by the
        # SCPI driver determines the displayed capacity and validation state.
        self.frm_meas_note = ttk.Labelframe(self.frm_right, text="Measurement Description")
        self.frm_meas_note.pack(fill=tk.X, padx=5, pady=(0, 5))
        self.txt_meas_note = tk.Text(self.frm_meas_note, height=4, width=60, wrap="word", undo=True)
        self.txt_meas_note.pack(fill=tk.X, expand=True, padx=8, pady=(5, 2))
        self.meas_note_status = tk.StringVar(value="")
        self.lbl_meas_note_capacity = ttk.Label(self.frm_meas_note, textvariable=self.meas_note_status, anchor="w")
        self.lbl_meas_note_capacity.pack(fill=tk.X, padx=8, pady=(0, 5))
        self.txt_meas_note.insert("1.0", self.cfg.Measurement.meas_note.get())
        self.txt_meas_note.edit_modified(False)
        self.txt_meas_note.bind("<<Modified>>", self._on_meas_note_modified)
        self._update_meas_note_capacity()

        # Plot area: all diode channels, current channels and thermocouples.
        self.frm_plot_area = ttk.Frame(master=self.frm_right)
        self.frm_plot_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.fig = Figure(figsize=(1200 / screen_dpi, 700 / screen_dpi), dpi=96, tight_layout=True)
        self.plots = self.fig.subplots(3, 1, sharex=True)
        self._init_plot_axes()

        self.canvas = FigureCanvasTkAgg(self.fig, master=self.frm_plot_area)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        self.canvas.draw()
        # Toolbar #########
        toolbar_frame = ttk.Frame(master=self.frm_right, style="secondary.TFrame")
        toolbar_frame.pack(fill=tk.X, padx=10, pady=(0, 8))
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.toolbar.update()

        self.paned.add(self.frm_right)

        self._bind_live_debug_traces()
        self.sync_control_states()
        self._schedule_poll()

    def _init_plot_axes(self) -> None:
        """Configure one plot per measurement type using ChannelConfig."""
        ax_diode, ax_current, ax_tc = self.plots

        ax_diode.set_title("Diode Voltages")
        ax_diode.set_ylabel("Voltage [V]")
        ax_diode.grid(True, alpha=0.3)
        self._base_labels_diode = [f"CH{idx}" for idx in self.channels.diode_indices]
        self._lines_diode = [
            ax_diode.plot([], [], label=lbl, linewidth=1.1)[0]
            for lbl in self._base_labels_diode
        ]
        if self._lines_diode:
            ax_diode.legend(loc="upper left")

        ax_current.set_title("Heating Current")
        ax_current.set_ylabel("Current [A]")
        ax_current.grid(True, alpha=0.3)
        self._base_labels_current = [f"I{idx}" for idx in range(self.channels.current_count)]
        self._lines_current = [
            ax_current.plot([], [], label=lbl, linewidth=1.2)[0]
            for lbl in self._base_labels_current
        ]
        if self._lines_current:
            ax_current.legend(loc="upper left")

        ax_tc.set_title("Thermocouple Temperatures")
        ax_tc.set_xlabel("Elapsed Time [s]")
        ax_tc.set_ylabel("Temperature [°C]")
        ax_tc.grid(True, alpha=0.3)
        self._base_labels_tc = [f"TC{idx + 1}" for idx in self.channels.thermocouple_indices]
        self._lines_thermocouple = [
            ax_tc.plot([], [], label=lbl, linewidth=1.1)[0]
            for lbl in self._base_labels_tc
        ]
        if self._lines_thermocouple:
            ax_tc.legend(loc="upper left")

    def _bind_live_debug_traces(self) -> None:
        """Registers variable traces so Debug mode pushes control edits live."""
        watched_vars = [
            self.cfg.Channels.i_sense,  # type: ignore[attr-defined]
            self.cfg.Channels.ch0_offs,  # type: ignore[attr-defined]
            self.cfg.Channels.ch13_offs,  # type: ignore[attr-defined]
            self.cfg.Channels.ch0_pga_cool,  # type: ignore[attr-defined]
            self.cfg.Channels.ch0_pga_heat,  # type: ignore[attr-defined]
            self.cfg.Timing.preheating_time,  # type: ignore[attr-defined]
            self.cfg.Timing.heating_time,  # type: ignore[attr-defined]
            self.cfg.Timing.cooling_time,  # type: ignore[attr-defined]
        ]
        watched_vars.extend(
            getattr(self.cfg.Channels, f"ch{idx}_name")
            for idx in self.channels.diode_indices
        )
        for var in watched_vars:
            var.trace_add("write", self._on_config_var_changed)

    def _on_config_var_changed(self, *_args: Any) -> None:
        """Debounces live SCPI updates when running in Debug mode."""
        if not self.is_connected():
            return
        if self.cfg.Timing.meas_mode.get() != "Debug":  # type: ignore[attr-defined]
            return
        if self._live_apply_job is not None:
            self.after_cancel(self._live_apply_job)
        self._live_apply_job = self.after(120, self._push_live_debug_config)

    def _push_live_debug_config(self) -> None:
        """Pushes mutable analog/PGA/channel settings immediately to the device."""
        self._live_apply_job = None
        if self.utta_com_handle is None:
            return
        com = self.utta_com_handle

        i_sense_a = float(self.cfg.Channels.i_sense.get()) / 1000.0  # type: ignore[attr-defined]
        com.set_sense_current(0, i_sense_a)

        ch0_offs = float(self.cfg.Channels.ch0_offs.get())  # type: ignore[attr-defined]
        ch13_offs = float(self.cfg.Channels.ch13_offs.get())  # type: ignore[attr-defined]
        com.set_offset_voltage(utta_scpi_const.OffsetChannel.CH0, ch0_offs)
        com.set_offset_voltage(utta_scpi_const.OffsetChannel.Ch1_2_3, ch13_offs)

        pga_cool = int(self.cfg.Channels.ch0_pga_cool.get())  # type: ignore[attr-defined]
        pga_heat = int(self.cfg.Channels.ch0_pga_heat.get())  # type: ignore[attr-defined]
        com.set_pga_gain(pga_cool, utta_scpi_const.PGA_GainSetModes.Cooling)
        com.set_pga_gain(pga_heat, utta_scpi_const.PGA_GainSetModes.Heating)

        self.lbl_helpbar.configure(text="Debug mode: live parameters pushed to uTTA.", bootstyle="inverse-secondary")

    def init_all_pages(self) -> None:
        """Creates all settings tabs upfront within content_container."""
        tab_sections = {
            "Interface": "Communication",
            "Timing": "Timing",
            "Channels": "Channels",
            "Calibration": "Calibration",
        }
        for page_name, page_class in self.PAGES.items():
            # Get the section name from the mapped page name (e.g. "Communication")           
            section_name = tab_sections.get(page_name)
            if not section_name:
                continue
            section_obj = getattr(self.cfg, section_name, None)
            if section_obj is None:
                self.logger.warning(f"Missing config section '{section_name}' for page '{page_name}'")
                continue
            instance = page_class(self.content_container, self, section_obj)
            # Save the instance within the cache-dictionary
            self.instantiated_pages[page_name] = instance


    def _load_last_calibration_on_startup(self) -> None:
        """Restore the last calibration file after all settings pages exist.

        The persisted path comes from ConfigManager; the Calibration tab
        already owns loading and updating the Channels tab.
        """
        path_str = str(self.cfg.Calibration.cal_file_path.get()).strip()
        if not path_str:
            return
        path = Path(path_str).expanduser()
        if not path.is_file() or path.suffix.lower() != ".ucf":
            self.logger.info("No usable startup calibration file at %s", path)
            return

        cal_page = self.instantiated_pages.get("Calibration")
        if cal_page is None:
            return
        try:
            cal_page.load_cal_file()
            self.logger.info("Loaded startup calibration: %s", path)
        except Exception:
            # A missing/corrupt calibration must not prevent the GUI starting.
            self.logger.exception("Could not load startup calibration: %s", path)

    def on_navigation(self, menu_text: str) -> None:
        """Changes the displayed settings page based on the selected sidebar item.

        Args:
            menu_text (str): Target page key registered in PAGES.
        """
        page = self.instantiated_pages.get(menu_text)
        if page is None:
            return
        if self.current_page_widget is not None:
            # Destroy the old page and remove it from the storage
            self.current_page_widget.pack_forget()
        # get the selected tab from the menu cache
        self.current_page_widget = page
        # display the tab within the container
        page.pack(fill=BOTH, expand=True)
        if menu_text == "Calibration":
            page.after_idle(page.show_calibration_path_end)

        # Automatic folding and unfolding of the sidebar after clicking
        if self.sidebar.is_collapsed:
            self.sidebar.toggle_menu()

    def is_connected(self) -> bool:
        """Returns whether an active SCPI serial driver instance is connected.

        Returns:
            bool: True if connected, False otherwise.
        """
        return self.utta_com_handle is not None

    def is_measurement_running(self) -> bool:
        """Returns whether a measurement is currently active on the device.

        Returns:
            bool: True if measurement is running, False otherwise.
        """
        if self.utta_com_handle is None:
            return False
        return not self.utta_com_handle.check_measurement_complete()

    def sync_control_states(self) -> None:
        """Synchronizes top-bar and tab widget states with connection and run state."""
        connected = self.is_connected()
        running = self.is_measurement_running()
        is_debug = self.cfg.Timing.meas_mode.get() == "Debug"  # type: ignore[attr-defined]

        if connected and not self._download_in_progress and (not running or is_debug):
            self.ent_meas_name.configure(state="normal" if not running else "disabled")
            # self.btn_apply_cfg.configure(state="normal")
        else:
            self.ent_meas_name.configure(state="disabled")
            # self.btn_apply_cfg.configure(state="disabled")

        can_start_or_dl = connected and not running and not self._download_in_progress
        self.btn_start.configure(state="normal" if can_start_or_dl else "disabled")
        # self.btn_download.configure(state="normal" if can_start_or_dl else "disabled")
        self.btn_stop.configure(state="normal" if (connected and running) else "disabled")

        timing_tab = self.instantiated_pages.get("Timing")
        if timing_tab is not None:
            timing_tab.update_widget_states(connected, running)

        cal_tab = self.instantiated_pages.get("Calibration")
        if cal_tab is not None:
            can_file_ops = connected and not running and not self._download_in_progress
            cal_tab.btn_refresh_files.configure(state="normal" if can_file_ops else "disabled")
            cal_tab.btn_download_selected.configure(state="normal" if can_file_ops else "disabled")
            cal_tab.btn_upload_file.configure(state="normal" if can_file_ops else "disabled")
            cal_tab.btn_delete_selected.configure(state="normal" if can_file_ops else "disabled")

            # TODO: Enable as soon as calibration manager is built
            # cal_tab.btn_cal_manager.configure(state="normal" if connected else "disabled")

    def _clear_plots(self) -> None:
        """Clears live plot buffers and resets the start timestamp."""
        self._meas_start_ts = None
        self._plot_t.clear()
        for buffer_group in (self._plot_diode, self._plot_current, self._plot_thermocouple):
            for channel_buffer in buffer_group:
                channel_buffer.clear()
        self.meas_progress.set(0)

    def _meas_note_text(self) -> str:
        """Read the note editor without Tk's trailing sentinel newline.

        Returns:
            str: The complete text entered by the user.
        """
        return self.txt_meas_note.get("1.0", "end-1c")

    def _on_meas_note_modified(self, _event: Any) -> None:
        """Update saved note and capacity when the user edits the text.

        Args:
            _event (Any): Tk virtual text-modification event.
        """
        if not self.txt_meas_note.edit_modified():
            return
        self.txt_meas_note.edit_modified(False)
        self.cfg.Measurement.meas_note.set(self._meas_note_text())
        self._update_meas_note_capacity()

    def _update_meas_note_capacity(self) -> None:
        """Display actual transmitted bytes, slots and remaining capacity.

        The serial transmission may normalize whitespace and wrap lines.
        Therefore the counter uses the driver's actual split algorithm,
        rather than assuming every typed character consumes one byte.
        """
        text = self._meas_note_text()
        raw_count = len(text)
        try:
            blocks = utta_scpi.uTTA_Serial_Communication.split_measurement_note(text)
        except (TypeError, ValueError) as exc:
            self.meas_note_status.set(f"Input: {raw_count} Characters | Limit: 4 x 64 Byte | Not transmittable: {exc}")
            self.lbl_meas_note_capacity.configure(bootstyle="danger")
            return

        transferred = sum(len(block) for block in blocks)
        omitted = max(0, raw_count - transferred)

        # Compute a realistic append allowance instead of simply reporting
        # 256 - transferred: wrapping can leave unused space in earlier slots.
        splitter = utta_scpi.uTTA_Serial_Communication.split_measurement_note
        lower, upper = 0, 256
        while lower < upper:
            candidate = (lower + upper + 1) // 2
            try:
                splitter(text + "X" * candidate)
            except ValueError:
                upper = candidate - 1
            else:
                lower = candidate
        remaining = lower

        self.meas_note_status.set(f"Input: {transferred}/{remaining} characters ")
        self.lbl_meas_note_capacity.configure(bootstyle="warning" if remaining < 24 else "secondary")

    def apply_config_callb(self) -> bool:
        """Apply device settings, including the measurement description.

        Returns:
            bool: False if a checked configuration command failed.
        """
        if self.utta_com_handle is None:
            return False
        com = self.utta_com_handle

        mode_str = self.cfg.Timing.meas_mode.get()  # type: ignore[attr-defined]
        mode_map = {"Normal": utta_scpi_const.SystemModes.NORMAL,
                    "TSP Calibration": utta_scpi_const.SystemModes.NORMAL,
                    "Debug": utta_scpi_const.SystemModes.TEST,
                    }
        mode = mode_map.get(mode_str, utta_scpi_const.SystemModes.NORMAL)
        ok_mode, msg_mode = com.set_mode(mode)
        if not ok_mode:
            messagebox.showerror("SCPI Error", f"Failed to set mode: {msg_mode}")
            return False

        t_pre = int(self.cfg.Timing.preheating_time.get())  # type: ignore[attr-defined]
        t_heat = int(self.cfg.Timing.heating_time.get())  # type: ignore[attr-defined]
        t_cool = int(self.cfg.Timing.cooling_time.get())  # type: ignore[attr-defined]
        com.set_preheating_time(t_pre)
        com.set_heating_time(t_heat)

        if t_heat < 60 and mode_str != "TSP Calibration":
            self.logger.error("Can't run a measurement with heating time less than 60 seconds")
            self.lbl_helpbar.configure(text="Can't run a measurement with heating time less than 60 seconds", bootstyle="inverse-warning")
            return False

        com.set_cooling_time(t_cool)

        i_sense_a = float(self.cfg.Channels.i_sense.get()) / 1000.0  # type: ignore[attr-defined]
        com.set_sense_current(0, i_sense_a)

        ch0_offs = float(self.cfg.Channels.ch0_offs.get())  # type: ignore[attr-defined]
        ch13_offs = float(self.cfg.Channels.ch13_offs.get())  # type: ignore[attr-defined]
        com.set_offset_voltage(utta_scpi_const.OffsetChannel.CH0, ch0_offs)
        com.set_offset_voltage(utta_scpi_const.OffsetChannel.Ch1_2_3, ch13_offs)

        pga_cool = int(self.cfg.Channels.ch0_pga_cool.get())  # type: ignore[attr-defined]
        pga_heat = int(self.cfg.Channels.ch0_pga_heat.get())  # type: ignore[attr-defined]
        com.set_pga_gain(pga_cool, utta_scpi_const.PGA_GainSetModes.Cooling)
        com.set_pga_gain(pga_heat, utta_scpi_const.PGA_GainSetModes.Heating)

        dut_name = str(self.cfg.Measurement.meas_name.get()).strip()  # type: ignore[attr-defined]
        if dut_name:
            ok_dut, dut_info = com.set_dut_name(dut_name)
            if ok_dut:
                self._last_dut_filename = dut_info.get("DUT_Name", f"{dut_name}.umf")

        if self.utta_tsp_cal:
            for ch_idx in self.channels.diode_indices:
                ch_name = str(getattr(self.cfg.Channels, f"ch{ch_idx}_name").get())
                
                cal_entry = self.utta_tsp_cal.get(f"$CHAN_{ch_name}")
                if cal_entry is None:
                    cal_entry = TspSensorCalibration("OFF", coeffs=[0.0, -0.0026, 0.0], calibration_status=TspCalStatus.DUMMY)

                print(f"Setting Channel Description {ch_idx}: {cal_entry}")
                ok, _ = com.set_ch_description(ch_idx, cal_entry)

                if not ok:
                    self.logger.error("Failed to configure channel %d", ch_idx)
                    return False

        if not com.set_measurement_note(self._meas_note_text()):
            return False
        self.lbl_helpbar.configure(text="Configuration applied to uTTA device.", bootstyle="inverse-info")
        return True

    def start_meas_callb(self) -> None:
        """Auto-applies configuration for Normal/TSP modes, resets plots, and starts."""
        if self.utta_com_handle is None:
            return
        mode_str = self.cfg.Timing.meas_mode.get()  # type: ignore[attr-defined]
        if mode_str in ("Normal", "TSP Calibration"):
            if not self.apply_config_callb():
                self.lbl_helpbar.configure(text="Error while configuring device for measurement.", bootstyle="inverse-danger")
                return

        self._clear_plots()
        ok, msg = self.utta_com_handle.set_measure(utta_scpi_const.MeasureAction.START)
        if not ok:
            messagebox.showerror("Measurement Start Failed", msg)
            return

        self._meas_start_ts = datetime.now().timestamp()
        self._last_meas_active = True
        self.lbl_helpbar.configure(text=f"Measurement running ({mode_str})...", bootstyle="inverse-info")
        self.sync_control_states()

    def stop_meas_callb(self) -> None:
        """Stops the active measurement and waits for device post-run completion."""
        if self.utta_com_handle is None:
            return
        self.lbl_helpbar.configure(text="Stopping measurement (waiting for post-run completion)...", bootstyle="inverse-info")
        self.btn_stop.configure(state="disabled")
        self.utta_com_handle.set_measure(utta_scpi_const.MeasureAction.STOP)

    def download_measurement_callb(self, remote_file: str | None = None) -> None:
        """Downloads a measurement file directly to disk with live progress feedback.

        Args:
            remote_file (str | None): Optional remote filename on the device flash.
        """
        if self.utta_com_handle is None or self._download_in_progress:
            return

        target_file = remote_file
        if not target_file:
            ok_dir, entries = self.utta_com_handle.read_directory("/")
            umf_files = [
                e["Name"]
                for e in (entries if ok_dir and isinstance(entries, list) else [])
                if str(e.get("Name", "")).endswith(".umf")
            ]
            if self._last_dut_filename:
                target_file = self._last_dut_filename
            elif umf_files:
                target_file = umf_files[-1]
            else:
                dut_name = str(self.cfg.Measurement.meas_name.get()).strip()  # type: ignore[attr-defined]
                target_file = f"/{dut_name}.umf" if not dut_name.startswith("/") else dut_name

        if not target_file.startswith("/"):
            target_file = f"/{target_file}"

        suggested_name = Path(target_file).name
        save_path = fd.asksaveasfilename(
            defaultextension=".umf",
            initialfile=suggested_name,
            filetypes=(("uTTA Measurement File", "*.umf"), ("CSV / Text", "*.txt;*.csv"), ("All files", "*.*")),
        )
        if not save_path:
            self.lbl_helpbar.configure(text="Download finished (save cancelled).")
            return

        self._download_in_progress = True
        self.sync_control_states()
        self.lbl_helpbar.configure(text=f"Downloading {target_file} (0 lines)...", bootstyle="inverse-info")
        self.pb_meas_progress.configure(mode="indeterminate")
        self.pb_meas_progress.start(12)

        com = self.utta_com_handle
        start_ts = datetime.now().timestamp()
        timeout_s = 300.0
        result_holder: dict[str, tuple[bool, str] | None] = {"value": None}

        def _worker() -> None:
            # Stream directly to disk to avoid O(N^2) buffer joins and RAM spikes[cite: 9].
            try:
                ok, info = com.download_file_to_path(file_name=target_file, dest_path=save_path, timeout=int(timeout_s))
                result_holder["value"] = (ok, info)
            except Exception as exc:  # pragma: no cover - hardware/IO error path
                result_holder["value"] = (False, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

        def _stop_progress_bar() -> None:
            self.pb_meas_progress.stop()
            self.pb_meas_progress.configure(mode="determinate")

        def _poll_download() -> None:
            outcome = result_holder["value"]
            elapsed = datetime.now().timestamp() - start_ts
            lines = getattr(com, "line_count", 0)

            if outcome is None:
                if elapsed >= timeout_s:
                    _stop_progress_bar()
                    self._finish_download_ui(False, target_file, "Download timed out.")
                    return
                self.lbl_helpbar.configure(
                    text=f"Downloading {target_file}... {lines} lines ({elapsed:.0f}s)",
                    bootstyle="inverse-info",
                )
                self.after(200, _poll_download)
                return

            _stop_progress_bar()
            ok, info = outcome
            if ok:
                self._finish_download_ui(True, save_path, f"Saved measurement to {save_path} ({lines} lines)")
            else:
                self._finish_download_ui(False, save_path, info)

        self.after(200, _poll_download)


    def _finish_download_ui(self, ok: bool, target_file: str, payload: str) -> None:
        """Stops download progress UI and prompts for saving on success."""
        self.pb_meas_progress.stop()
        self.pb_meas_progress.configure(mode="determinate")
        self._download_in_progress = False
        self.sync_control_states()

        if not ok:
            messagebox.showerror("Download Failed", f"Could not download {target_file}:\n{payload}")
            self.lbl_helpbar.configure(text="Download failed.", bootstyle="inverse-danger")
            return

        self._launch_postprocessing(target_file)

    def _launch_postprocessing(self, saved_path: str) -> None:
        """Launch the matching postprocessing GUI for the saved measurement file.

        Args:
            saved_path (str): Local path of the downloaded measurement file.
        """
        mode = str(self.cfg.Timing.meas_mode.get()).strip()  # type: ignore[attr-defined]
        scripts_dir = Path(__file__).resolve().parent
        script_name = (
            "uTTA_Postprocess_Calibration_GUI.pyw"
            if mode == "TSP Calibration"
            else "uTTA_Postprocess_Measurement_GUI.pyw"
        )
        script_path = scripts_dir / script_name

        if not script_path.is_file():
            self.logger.warning("Postprocessing script not found: %s", script_path)
            self.lbl_helpbar.configure(text=f"Saved to {saved_path} (script missing: {script_name}).", bootstyle="inverse-warning", )
            return

        # Prefer pythonw.exe on Windows so no extra console window pops up.
        exe_path = Path(sys.executable)
        pythonw = exe_path.with_name("pythonw.exe")
        runner = str(pythonw) if exe_path.name.lower() == "python.exe" and pythonw.is_file() else sys.executable

        try:
            subprocess.Popen(
                [runner, str(script_path), "--file", saved_path],
                cwd=str(scripts_dir),
            )
            self.lbl_helpbar.configure(
                text=f"Saved to {saved_path} — launched {script_name}.",
                bootstyle="inverse-success",
            )
        except OSError as exc:
            self.logger.exception("Failed to launch postprocessing script %s", script_path)
            messagebox.showerror("Postprocessing Error", f"Could not start {script_name}:\n{exc}")

    def _parse_meas_line(self, sample: MeasurementSample) -> tuple[float, MeasurementSample]:
        """Associate elapsed GUI time with an already calibrated sample.

        Args:
            sample (MeasurementSample): Validated, calibrated device sample.

        Returns:
            tuple[float, MeasurementSample]: Elapsed seconds and sample.
        """
        now_ts = datetime.now().timestamp()

        if self._meas_start_ts is None:
            self._meas_start_ts = now_ts

        elapsed = now_ts - self._meas_start_ts

        return elapsed, sample

    def _redraw_plots(self) -> None:
        """Update each channel line, legend readouts, and autoscale axes."""
        if not self._plot_t:
            return

        units = ("V", "A", "°C")
        groups = (
            (self.plots[0], self._lines_diode, self._base_labels_diode, self._plot_diode, units[0]),
            (self.plots[1], self._lines_current, self._base_labels_current, self._plot_current, units[1]),
            (self.plots[2], self._lines_thermocouple, self._base_labels_tc, self._plot_thermocouple, units[2]),
        )

        for ax, lines, base_labels, buffers, unit in groups:
            for line, base_lbl, channel_buffer in zip(lines, base_labels, buffers):
                line.set_data(self._plot_t, channel_buffer)
                last_val = channel_buffer[-1] if channel_buffer else float("nan")
                line.set_label(f"{base_lbl}: {last_val:.4g} {unit}")
            if lines:
                ax.legend(loc="upper left")

        for ax in self.plots:
            ax.relim()
            ax.autoscale_view()
        self.canvas.draw_idle()

    def _poll_serial_and_state(self) -> None:
        """Polls monitor queue, measurement queue, and run state."""
        plots_dirty = False
        iface_tab: interface_settings_tab | None = self.instantiated_pages.get("Interface")  # type: ignore[assignment]

        if self.utta_com_handle is not None:
            com = self.utta_com_handle

            # Drain bidirectional TX/RX monitor events without touching response_queue.
            monitor_q = getattr(com, "monitor_queue", None)
            if monitor_q is not None and iface_tab is not None and iface_tab.is_monitor_enabled():
                for _ in range(100):
                    try:
                        direction, msg = monitor_q.get_nowait()
                    except queue.Empty:
                        break
                    iface_tab.append_monitor_line(msg, direction=direction)

            # Convert samples in the SCPI driver; do not parse #M in the GUI.
            # The raw text is independently available in monitor_queue.
            drained = 0
            while drained < 200:
                has_data, sample = com.get_calibrated_measurement_data()
                if not has_data or sample is None:
                    break
                drained += 1

                elapsed, calibrated = self._parse_meas_line(sample)
                # The currently defined measurement sample has one scalar current.
                current_values = (calibrated.current,)
                if (
                    len(calibrated.diode_voltages) != self.channels.diode_count
                    or len(calibrated.thermocouples) != self.channels.thermocouple_count
                    or len(current_values) != self.channels.current_count
                ):
                    self.logger.warning(
                        "Measurement channel count mismatch: expected (%d, %d, %d), received (%d, %d, %d)",
                        self.channels.diode_count,
                        self.channels.thermocouple_count,
                        self.channels.current_count,
                        len(calibrated.diode_voltages),
                        len(calibrated.thermocouples),
                        len(current_values),
                    )
                    continue

                self._plot_t.append(elapsed)
                for buffer, value in zip(self._plot_diode, calibrated.diode_voltages):
                    buffer.append(float(value))
                for buffer, value in zip(self._plot_thermocouple, calibrated.thermocouples):
                    buffer.append(float(value))
                for buffer, value in zip(self._plot_current, current_values):
                    buffer.append(float(value))
                plots_dirty = True

                if len(self._plot_t) > self._max_plot_points:
                    del self._plot_t[0]
                    for buffer_group in (self._plot_diode, self._plot_current, self._plot_thermocouple):
                        for channel_buffer in buffer_group:
                            del channel_buffer[0]

            if plots_dirty:
                
                raw_sample = getattr(com, "last_raw_sample", None)
                warnings = self._check_channel_range_warnings(raw_sample)
                if warnings:
                    self._range_warning_active = True
                    self.lbl_helpbar.configure(text="ADC limit warning (<5% margin): " + ", ".join(warnings), bootstyle="inverse-warning", )
                elif self._range_warning_active:
                    self._range_warning_active = False
                    self.lbl_helpbar.configure(text="Measurement running." if self.is_measurement_running() else "Ready.", bootstyle="inverse-info", )

                # Update progress bar against expected total duration when available.
                total_s = max(1, int(self.cfg.Timing.preheating_time.get())  # type: ignore[attr-defined]
                               + int(self.cfg.Timing.heating_time.get())  # type: ignore[attr-defined]
                               + int(self.cfg.Timing.cooling_time.get()),  # type: ignore[attr-defined]
                             )
                pct = min(100, int((self._plot_t[-1] / total_s) * 100))
                self.meas_progress.set(pct)
                self._redraw_plots()

            running_now = self.is_measurement_running()
            if self._last_meas_active and not running_now:
                self._last_meas_active = False
                self.meas_progress.set(100)
                self.lbl_helpbar.configure(text="Measurement completed.", bootstyle="inverse-success")
                self.sync_control_states()
                if bool(self.cfg.Measurement.auto_download.get()):  # type: ignore[attr-defined]
                    self.after(200, self.download_measurement_callb)
            elif running_now != self._last_meas_active:
                self._last_meas_active = running_now
                self.sync_control_states()

        self._schedule_poll()


    def _check_channel_range_warnings(self, raw: RawMeasurementSample | None) -> list[str]:
        """Returns warnings for active diode channels within 5% of raw ADC limits."""
        if raw is None:
            return []

        adc_min, adc_max = self.channels.adc_range
        span = adc_max - adc_min
        if span <= 0:
            return []
        margin = 0.05 * span

        warnings: list[str] = []
        for idx in self.channels.diode_indices:
            if idx >= len(raw.adc_diode):
                continue
            ch_name = str(getattr(self.cfg.Channels, f"ch{idx}_name").get())
            if ch_name == "OFF":
                continue

            count = raw.adc_diode[idx]
            if count <= adc_min + margin:
                warnings.append(f"CH{idx} near lower ADC limit ({count})")
            elif count >= adc_max - margin:
                warnings.append(f"CH{idx} near upper ADC limit ({count})")
        return warnings

    def _schedule_poll(self) -> None:
        """Schedules the next UI polling tick."""
        self._poll_job = self.after(100, self._poll_serial_and_state)

    def on_closing(self) -> None:
        """Stops polling, closes serial connection, saves config, and exits."""
        if self._poll_job is not None:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        if self._live_apply_job is not None:
            self.after_cancel(self._live_apply_job)
            self._live_apply_job = None
        if self.utta_com_handle is not None:
            self.utta_com_handle.close()
            self.utta_com_handle = None
        self.cfg.save()
        self.destroy()


class interface_settings_tab(ttk.Frame):
    """Serial interface configuration and color-coded bidirectional monitor tab."""

    class Serial_Connection_State(Enum):
        NoCOM_selected = 0
        COM_selected = 1
        Disconnected = 2
        Connected = 3

    def __init__(self, parent, main_app: uTTA_Measurement_App, config: ConfigSection):
        """Initializes serial port controls and monitor widget.

        Args:
            parent (ttk.Frame): Parent container widget.
            main_app (uTTA_Measurement_App): Reference to the main application window.
            config (ConfigSection): Communication configuration section.
        """
        super().__init__(parent)
        self.main_app = main_app
        self.cfg = config
        self.serial_ports: list[str] = []
        self.update_serial_ports()

        self.frm_com_port = ttk.Labelframe(self, text="Interface")
        self.frm_com_port.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=self.frm_com_port, text="COM Port", anchor="e").grid(row=0, column=0, padx=5, pady=10, sticky="e")

        self.mb_com_port = ttk.Combobox(self.frm_com_port, style="warning.TMenubutton", values=self.serial_ports, justify="center", textvariable=self.cfg.com_port, width=14)
        self.mb_com_port.grid(row=0, column=1, padx=5, pady=5, sticky="w")
        self.mb_com_port.bind("<<ComboboxSelected>>", self.mb_com_changed)

        self.btn_com_connect = ttk.Button(self.frm_com_port, text="Connect", state="disabled", command=self.connect_com_callb, width=12)
        self.btn_com_connect.grid(row=1, column=0, padx=5, pady=5, sticky="ew")

        self.btn_com_disconnect = ttk.Button(self.frm_com_port, text="Disconnect", state="disabled", command=self.disconnect_com_callb, width=12)
        self.btn_com_disconnect.grid(row=1, column=1, padx=5, pady=5, sticky="ew")

        self.frm_serial_mon = ttk.Labelframe(self, text="Serial Monitor")
        self.frm_serial_mon.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        self.cb_serial_mon_enable = ttk.Checkbutton(self.frm_serial_mon, bootstyle="success-round-toggle", text="Enable", state="disabled", variable=self.cfg.serial_monitor)
        self.cb_serial_mon_enable.pack(fill=tk.X, padx=10, pady=5)

        self.st_serial_mon_output = ScrolledText(self.frm_serial_mon, padding=2, width=24, state="disabled")
        self.st_serial_mon_output.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Configure TX/RX/ERR color tags on underlying text widget.
        txt_widget = getattr(self.st_serial_mon_output, "text", self.st_serial_mon_output)
        txt_widget.tag_configure("TX", foreground="#38bdf8")
        txt_widget.tag_configure("RX", foreground="#4ade80")
        txt_widget.tag_configure("ERR", foreground="#f87171")

        initial_state = (
            self.Serial_Connection_State.COM_selected
            if self.cfg.com_port.get()
            else self.Serial_Connection_State.NoCOM_selected
        )
        self.update_widget_states(initial_state)

    def is_monitor_enabled(self) -> bool:
        """Returns whether serial monitor output is enabled.

        Returns:
            bool: True if enabled, False otherwise.
        """
        return bool(self.cfg.serial_monitor.get())

    def append_monitor_line(self, line: str, direction: str = "RX") -> None:
        """Appends a direction-prefixed, color-coded line to the monitor."""
        if not self.is_monitor_enabled():
            return
        tag = "ERR" if line.startswith("Error") or direction == "ERR" else ("TX" if direction == "TX" else "RX")
        prefix = "TX >> " if tag == "TX" else ("ERR ! " if tag == "ERR" else "RX << ")

        txt_widget = getattr(self.st_serial_mon_output, "text", self.st_serial_mon_output)
        txt_widget.configure(state="normal")
        txt_widget.insert(tk.END, f"{prefix}{line.rstrip()}\n", tag)
        txt_widget.see(tk.END)
        txt_widget.configure(state="disabled")


    def update_widget_states(self, comms_state: Serial_Connection_State) -> None:
        """Updates control enable states according to serial connection state.

        Args:
            comms_state (Serial_Connection_State): Target connection state.
        """
        match comms_state:
            case self.Serial_Connection_State.NoCOM_selected:
                self.btn_com_connect.configure(state="disabled")
                self.btn_com_disconnect.configure(state="disabled")
                self.cb_serial_mon_enable.configure(state="disabled")
                self.mb_com_port.configure(state="enabled")
            case self.Serial_Connection_State.COM_selected:
                self.btn_com_connect.configure(state="enabled")
                self.btn_com_disconnect.configure(state="disabled")
                self.cb_serial_mon_enable.configure(state="disabled")
                self.mb_com_port.configure(state="enabled")
            case self.Serial_Connection_State.Disconnected:
                self.btn_com_connect.configure(state="enabled")
                self.btn_com_disconnect.configure(state="disabled")
                self.cb_serial_mon_enable.configure(state="enabled")
                self.mb_com_port.configure(state="enabled")
            case self.Serial_Connection_State.Connected:
                self.btn_com_connect.configure(state="disabled")
                self.btn_com_disconnect.configure(state="enabled")
                self.cb_serial_mon_enable.configure(state="enabled")
                self.mb_com_port.configure(state="disabled")

    def update_serial_ports(self) -> None:
        """Refreshes the list of matching serial ports."""
        ports = utta_scpi.list_serial_ports(vid="0483", name="STLink")
        self.serial_ports = [port["device"] for port in ports] if ports else []

    def mb_com_changed(self, _event: Any) -> None:
        """Handles COM port combobox selection changes.

        Args:
            _event (Any): Tkinter combobox event payload.
        """
        com_val = self.mb_com_port.get()
        if com_val:
            self.update_widget_states(self.Serial_Connection_State.COM_selected)
            self.cfg.com_port.set(com_val)
        else:
            self.update_widget_states(self.Serial_Connection_State.NoCOM_selected)
            self.cfg.com_port.set("")

    def connect_com_callb(self) -> None:
        """Opens the SCPI serial connection and identifies the instrument."""
        port = self.mb_com_port.get()
        if not port:
            return
        try:
            self.main_app.utta_com_handle = utta_scpi.uTTA_Serial_Communication(port=port)
        except Exception as exc:
            messagebox.showerror("Connection Error", f"Failed to open {port}:\n{exc}")
            return


        ok, device_mem_data = self.main_app.utta_com_handle.reset_instrument()

        ok, idn = self.main_app.utta_com_handle.identify_instrument()
        if ok:
            self.main_app.lbl_helpbar.configure(text=f"Connected: {idn}", bootstyle="inverse-success")
        else: 
            self.main_app.lbl_helpbar.configure(text=f"Connected (IDN failed: {idn})", bootstyle="inverse-danger")
            return

        self.update_widget_states(self.Serial_Connection_State.Connected)

        cal_tab = self.main_app.instantiated_pages.get("Calibration")
        if cal_tab is not None:
            ok_dir, entries = self.main_app.utta_com_handle.read_directory("/")
            if ok_dir and isinstance(entries, list):
                cal_tab.set_device_files(entries, status_text=f"{len(entries)} file(s)")
            else:
                cal_tab.clear_device_files(f"Could not read files: {entries}")

        self.main_app._utta_dev_has_cal = device_mem_data["Calibration_File"]
        if device_mem_data['Calibration_File']:

            ok_cal, calibration = self.main_app.utta_com_handle.get_system_calibration()

            if not ok_cal:
                messagebox.showerror("Calibration Error","Could not read system calibration from the device.",)
                return

            valid, invalid_channels = validate_system_calibration(calibration)

            if not valid:
                messagebox.showerror("Calibration Error","Missing or invalid calibration channels:\n" + "\n".join(invalid_channels),)
                return

            self.main_app.utta_cal_data = calibration
        else:
            self.main_app.lbl_helpbar.configure(text=f"Device does not contain a valid calibration. Upload a calibration before starting a new measurement!", bootstyle="inverse-warning")

        self.main_app.sync_control_states()

    def disconnect_com_callb(self) -> None:
        """Closes the active SCPI serial connection."""
        if self.main_app.utta_com_handle is not None:
            self.main_app.utta_com_handle.close()
            self.main_app.utta_com_handle = None
        self.update_widget_states(self.Serial_Connection_State.COM_selected)

        cal_tab = self.main_app.instantiated_pages.get("Calibration")
        if cal_tab is not None:
            cal_tab.clear_device_files("Disconnected.")


        self.main_app.lbl_helpbar.configure(text="Disconnected.", bootstyle="inverse-info")
        self.main_app.sync_control_states()


class timing_settings_tab(ttk.Frame):
    """Measurement timing and mode selection tab."""

    def __init__(self, parent, main_app: uTTA_Measurement_App, config: ConfigSection):
        """Initializes timing spinboxes and mode radio buttons.

        Args:
            parent (ttk.Frame): Parent container widget.
            main_app (uTTA_Measurement_App): Reference to the main application window.
            config (ConfigSection): Timing configuration section.
        """
        super().__init__(parent)
        self.main_app = main_app
        self.cfg = config
        self.meas_modes = ["Normal", "TSP Calibration", "Debug"]
        self.meas_mode_ctrls: list[ttk.Radiobutton] = []

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Measurement Timing
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_timing = ttk.Labelframe(self, text="Measurement Timing")
        self.frm_timing.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=self.frm_timing, text="PreHeating Time", anchor="e").grid(row=0, column=0, padx=5, pady=10, sticky="e")
        ttk.Label(master=self.frm_timing, text="s", anchor="w").grid(row=0, column=2, padx=3, pady=10, sticky="w")
        self.sb_preheat_time = ttk.Spinbox(master=self.frm_timing, from_=30, to=3600, increment=15, width=8, textvariable=self.cfg.preheating_time)
        self.sb_preheat_time.grid(row=0, column=1, padx=(5, 0), pady=5, sticky="w")

        ttk.Label(master=self.frm_timing, text="Heating Time", anchor="e").grid(row=1, column=0, padx=5, pady=10, sticky="e")
        ttk.Label(master=self.frm_timing, text="s", anchor="w").grid(row=1, column=2, padx=4, pady=10, sticky="w")
        self.sb_heat_time = ttk.Spinbox(master=self.frm_timing, from_=0, to=21800, increment=30, width=8, textvariable=self.cfg.heating_time)
        self.sb_heat_time.grid(row=1, column=1, padx=(5, 0), pady=5, sticky="w")

        ttk.Label(master=self.frm_timing, text="Cooling Time", anchor="e").grid(row=2, column=0, padx=5, pady=10, sticky="e")
        ttk.Label(master=self.frm_timing, text="s", anchor="w").grid(row=2, column=2, padx=4, pady=10, sticky="w")
        self.sb_cool_time = ttk.Spinbox(master=self.frm_timing, from_=60, to=21800, increment=60, width=8, textvariable=self.cfg.cooling_time)
        self.sb_cool_time.grid(row=2, column=1, padx=(5, 0), pady=5, sticky="w")

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Measurement Mode
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#

        self.frm_meas_mode = ttk.Labelframe(self, text="Measurement Mode")
        self.frm_meas_mode.pack(fill=tk.X, padx=5, pady=5)

        for mode in self.meas_modes:
            rb = ttk.Radiobutton(self.frm_meas_mode, bootstyle="secondary", variable=self.cfg.meas_mode, text=mode, value=mode, command=self.meas_mode_changed)
            rb.pack(fill=tk.X, padx=10, pady=5)
            self.meas_mode_ctrls.append(rb)

    def update_widget_states(self, connected: bool, measurement_running: bool) -> None:
        """Updates timing and mode control states.

        Args:
            connected (bool): True if serial connection is active.
            measurement_running (bool): True if a measurement is running.
        """
        enabled = connected and not measurement_running
        self.update_meas_mode_states(enabled)
        if not enabled:
            self.sb_preheat_time.configure(state="disabled")
            self.sb_heat_time.configure(state="disabled")
            self.sb_cool_time.configure(state="disabled")
        else:
            self.meas_mode_changed()

    def update_meas_mode_states(self, enabled: bool) -> None:
        """Enables or disables all mode radio buttons.

        Args:
            enabled (bool): Target enabled flag.
        """
        state = "enabled" if enabled else "disabled"
        for rb in self.meas_mode_ctrls:
            rb.configure(state=state)

    def meas_mode_changed(self) -> None:
        """Applies mode-specific spinbox constraints."""
        match self.cfg.meas_mode.get():
            case "Normal":
                self.sb_preheat_time.configure(state="enabled")
                self.sb_heat_time.configure(state="enabled")
                self.sb_cool_time.configure(state="enabled")
            case "TSP Calibration":
                self.sb_preheat_time.configure(state="enabled")
                self.sb_heat_time.configure(state="disabled")
                self.sb_heat_time.set(value=0)
                self.sb_cool_time.configure(state="enabled")
            case "Debug":
                self.sb_preheat_time.configure(state="disabled")
                self.sb_heat_time.configure(state="disabled")
                self.sb_cool_time.configure(state="disabled")
        # self.main_app.sync_control_states()


class channel_settings_tab(ttk.Frame):
    """Analog front-end, reachable input ranges, and channel naming tab."""

    def __init__(self, parent, main_app: uTTA_Measurement_App, config: ConfigSection):
        """Initializes sense current, offsets, PGA settings, and channel names.

        Args:
            parent (ttk.Frame): Parent container widget.
            main_app (uTTA_Measurement_App): Reference to the main application window.
            config (ConfigSection): Channels configuration section.
        """
        super().__init__(parent)
        self.main_app = main_app
        self.cfg = config
        self.pga_options = [0, 1, 2, 3]
        # self.channel_names = ["OFF", "Dummy"]

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Sense Current
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_sense_curr_settings = ttk.Labelframe(self, text="Sense Current")
        self.frm_sense_curr_settings.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=self.frm_sense_curr_settings, text="Current", anchor="e").grid(row=0, column=0, padx=5, pady=10, sticky="e")
        ttk.Label(master=self.frm_sense_curr_settings, text="mA", anchor="w").grid(row=0, column=2, padx=5, pady=10, sticky="w")
        self.sb_sense_current = ttk.Spinbox(master=self.frm_sense_curr_settings, from_=0.01, to=11.0, increment=0.01, width=7, textvariable=self.cfg.i_sense)
        self.sb_sense_current.grid(row=0, column=1, padx=(5, 0), pady=5, sticky="w")

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Heated Channel (CH0)
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_ch0_settings = ttk.Labelframe(self, text="Heated Channel (CH0)", style="primary.TLabelframe")
        self.frm_ch0_settings.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=self.frm_ch0_settings, text="Offset", anchor="e").grid(row=0, column=0, padx=5, pady=10, sticky="e")
        ttk.Label(master=self.frm_ch0_settings, text="V", anchor="w").grid(row=0, column=2, padx=5, pady=10, sticky="w")
        self.sb_heated_ch_offset = ttk.Spinbox(master=self.frm_ch0_settings, from_=-2.5, to=2.5, increment=0.01, width=7, command=self.spinb_offset_changed, textvariable=self.cfg.ch0_offs)
        self.sb_heated_ch_offset.grid(row=0, column=1, padx=(5, 0), pady=5, sticky="w")

        self.frm_pga_settings = ttk.Labelframe(master=self.frm_ch0_settings, text="PGA")
        self.frm_pga_settings.grid(row=1, column=0, columnspan=2, padx=5, pady=5, sticky="nw")

        ttk.Label(master=self.frm_pga_settings, text="Cooling", anchor="e").grid(row=0, column=0, padx=5, pady=8, sticky="e")
        self.mb_pga_cooling = ttk.Combobox(self.frm_pga_settings, style="primary.TMenubutton", values=self.pga_options, justify="center", width=4, state="readonly", textvariable=self.cfg.ch0_pga_cool)
        self.mb_pga_cooling.grid(row=0, column=1, padx=5, pady=5)
        self.mb_pga_cooling.bind("<<ComboboxSelected>>", self.spinb_offset_changed_bind)

        ttk.Label(master=self.frm_pga_settings, text="Heating", anchor="e").grid(row=1, column=0, padx=5, pady=8, sticky="e")
        self.mb_pga_heating = ttk.Combobox(self.frm_pga_settings, style="primary.TMenubutton", values=self.pga_options, justify="center", width=4, state="readonly", textvariable=self.cfg.ch0_pga_heat)
        self.mb_pga_heating.grid(row=1, column=1, padx=5, pady=5)
        self.mb_pga_heating.bind("<<ComboboxSelected>>", self.spinb_offset_changed_bind)

        self.frm_heated_range = ttk.Labelframe(master=self.frm_ch0_settings, text="Input Range")
        self.frm_heated_range.grid(row=1, column=2, padx=5, pady=5, sticky="nw")

        self.ch0_rng_pga_cool = ttk.Label(master=self.frm_heated_range, text="Cool: -", anchor="w")
        self.ch0_rng_pga_cool.grid(row=0, column=0, padx=8, pady=6, sticky="w")
        self.ch0_rng_pga_heat = ttk.Label(master=self.frm_heated_range, text="Heat: -", anchor="w")
        self.ch0_rng_pga_heat.grid(row=1, column=0, padx=8, pady=6, sticky="w")

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Monitor Channels (CH1-3)
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_ch1_3_settings = ttk.Labelframe(self, text=f"Monitored Channels (CH1-CH{max(1, self.main_app.channels.diode_count - 1)})", style="primary.TLabelframe")
        self.frm_ch1_3_settings.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(master=self.frm_ch1_3_settings, text="Offset", anchor="e").grid(row=0, column=0, padx=5, pady=10, sticky="e")
        ttk.Label(master=self.frm_ch1_3_settings, text="V", anchor="w").grid(row=0, column=2, padx=5, pady=10, sticky="w")
        self.sb_monitor_ch_offset = ttk.Spinbox(master=self.frm_ch1_3_settings, from_=-2.5, to=2.5, increment=0.01, width=7, command=self.spinb_offset_changed, textvariable=self.cfg.ch13_offs)
        self.sb_monitor_ch_offset.grid(row=0, column=1, padx=(5, 0), pady=5, sticky="w")

        self.ch1_3_rng = ttk.Label(master=self.frm_ch1_3_settings, text="Input Range: -", anchor="w")
        self.ch1_3_rng.grid(row=1, column=0, columnspan=3, padx=8, pady=6, sticky="w")

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Channel Names
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_channel_names = ttk.Labelframe(self, text="Channels")
        self.frm_channel_names.pack(fill=tk.X, padx=5, pady=5)

        self.ch_chan_name: list[ttk.OptionMenu] = []
        self.ch_temp_range_labels: list[ttk.Label] = []
        # Make total number of channels dynamic
        for idx in self.main_app.channels.diode_indices:
            cfg_var = getattr(self.cfg, f"ch{idx}_name")
            ttk.Label(master=self.frm_channel_names, text=f"Channel {idx}", anchor="e").grid(row=idx, column=0, padx=5, pady=8, sticky="e")
            cb_chan_name = ttk.OptionMenu(self.frm_channel_names, cfg_var, cfg_var.get(), * ["OFF", "Dummy"])
            cb_chan_name.configure(width=15)
            cb_chan_name.grid(row=idx, column=1, padx=5, pady=5, sticky="w")
            self.ch_chan_name.append(cb_chan_name)

            lbl_temp_rng = ttk.Label(master=self.frm_channel_names, text="-", anchor="w")
            lbl_temp_rng.grid(row=idx, column=2, padx=(6, 8), pady=5, sticky="w")
            self.ch_temp_range_labels.append(lbl_temp_rng)

            cfg_var.trace_add("write", lambda *_a: self.update_channel_temp_ranges())

        for var in (self.cfg.ch0_offs, self.cfg.ch13_offs, self.cfg.ch0_pga_cool, self.cfg.ch0_pga_heat):
            var.trace_add("write", lambda *_a: self.spinb_offset_changed())
        self.spinb_offset_changed()

    def update_channel_names(self, channel_names: list[str]) -> None:
        """Updates the available channel names in all OptionMenus.

        Preserves the current selection if it is still available.
        Otherwise, the channel is switched to OFF.

        Args:
            channel_names (list[str]): Available TSP sensor names.
        """
        options = list(dict.fromkeys(["OFF", *channel_names]))

        for idx, option_menu in enumerate(self.ch_chan_name):

            cfg_var = getattr(self.cfg, f"ch{idx}_name")

            # Preserve the previous selection
            current_selection = cfg_var.get()

            if current_selection not in options:
                current_selection = "OFF"

            # Update menu entries
            option_menu.set_menu(current_selection, *options)

            # Synchronize configuration
            cfg_var.set(current_selection)

        self.spinb_offset_changed()

    def spinb_offset_changed_bind(self, _event: Any) -> None:
        """Handles combobox selection change for PGA settings.

        Args:
            _event (Any): Tkinter event payload.
        """
        self.spinb_offset_changed()

    def spinb_offset_changed(self) -> None:
        """Recalculates and displays the reachable analog input range per phase."""
        try:
            offs_ch0 = float(self.cfg.ch0_offs.get())
            offs_ch13 = float(self.cfg.ch13_offs.get())
            gain_cool = int(self.cfg.ch0_pga_cool.get())
            gain_heat = int(self.cfg.ch0_pga_heat.get())

            if self.main_app.utta_cal_data:

                pga_cal_cool = self.main_app.utta_cal_data[f"PA_0{gain_cool}"]
                pga_cal_heat = self.main_app.utta_cal_data[f"PA_0{gain_heat}"]
                diff0_cal = self.main_app.utta_cal_data["DIFF0"]

                pa1_cal = self.main_app.utta_cal_data["PA_10"]
                diff1_cal = self.main_app.utta_cal_data["DIFF1"]

                ch0_cool_v = AdcChannelCalibration.signal_chain_measure_range(pga_cal_cool, diff0_cal, offs_ch0)
                ch0_heat_v = AdcChannelCalibration.signal_chain_measure_range(pga_cal_heat, diff0_cal, offs_ch0)
                ch1_v = AdcChannelCalibration.signal_chain_measure_range(pa1_cal, diff1_cal, offs_ch13)

                ch0_cool_rng_str = f"{ch0_cool_v[0]:.3f}..{ch0_cool_v[1]:.3f}V"
                ch0_heat_rng_str = f"{ch0_heat_v[0]:.3f}..{ch0_heat_v[1]:.3f}V"
                ch1_rng_str = f"{ch1_v[0]:.3f}..{ch1_v[1]:.3f}V"
            else:
                ch0_cool_v = ch0_heat_v = ch1_v = None
                ch0_cool_rng_str = "unknown"
                ch0_heat_rng_str = "unknown"
                ch1_rng_str = "unknown"

            self.ch0_rng_pga_cool.configure(text=f"Cool: {ch0_cool_rng_str}")
            self.ch0_rng_pga_heat.configure(text=f"Heat: {ch0_heat_rng_str}")
            self.ch1_3_rng.configure(text=f"Input Range: {ch1_rng_str}")
            self.update_channel_temp_ranges(ch0_cool_v, ch0_heat_v, ch1_v)
        except (ValueError, tk.TclError):
            return

    @staticmethod
    def _format_temp_range(v_range: tuple[float, float], tsp_cal: TspSensorCalibration | None) -> str:
        """Converts a voltage interval to a Celsius temperature range string.

        Args:
            v_range (tuple[float, float]): Lower and upper voltage limits in volts.
            tsp_cal (TspSensorCalibration | None): Active TSP calibration for the selected DUT.

        Returns:
            str: Formatted temperature range in °C or a fallback status string.
        """
        if tsp_cal is None:
            return "no TSP"
        v_low, v_high = sorted(v_range)
        try:
            temps = tsp_cal.voltage_to_temperature(np.array([v_low, v_high], dtype=np.float64))
        except ValueError:
            return "uncal."

        temps_arr = np.asarray(temps, dtype=np.float64)
        if not np.all(np.isfinite(temps_arr)):
            return "n/a"

        # Reciprocal fits in the UCF are already referenced to °C; forward fits are in K.
        if tsp_cal.calibration_status in (TspCalStatus.CALIBRATED_RECIP, TspCalStatus.UNCALIBRATED_RECIP, TspCalStatus.DUMMY_RECIP):
            temps_c = temps_arr
        else:
            temps_c = temps_arr - 273.15

        return f"{float(np.min(temps_c)):.1f}..{float(np.max(temps_c)):.1f} °C"

    def update_channel_temp_ranges(self, 
                                   ch0_cool_v: tuple[float, float] | None = None, 
                                   ch0_heat_v: tuple[float, float] | None = None, 
                                   ch_mon_v: tuple[float, float] | None = None,) -> None:
        """Updates the temperature range labels next to each TSP selector.

        Args:
            ch0_cool_v (tuple[float, float] | None): Optional CH0 cooling voltage bounds in volts.
            ch0_heat_v (tuple[float, float] | None): Optional CH0 heating voltage bounds in volts.
            ch_mon_v (tuple[float, float] | None): Optional monitored channel voltage bounds in volts.
        """
        if not self.main_app.utta_cal_data:
            for lbl in self.ch_temp_range_labels:
                lbl.configure(text="-")
            return

        try:
            offs_ch0 = float(self.cfg.ch0_offs.get())
            offs_ch13 = float(self.cfg.ch13_offs.get())
            gain_cool = int(self.cfg.ch0_pga_cool.get())
            gain_heat = int(self.cfg.ch0_pga_heat.get())
        except (ValueError, tk.TclError):
            return

        cal_data = self.main_app.utta_cal_data
        diff0_cal = cal_data.get("DIFF0")
        diff1_cal = cal_data.get("DIFF1")
        pa_cool = cal_data.get(f"PA_0{gain_cool}")
        pa_heat = cal_data.get(f"PA_0{gain_heat}")
        pa1_cal = cal_data.get("PA_10")

        if ch0_cool_v is None and pa_cool is not None and diff0_cal is not None:
            ch0_cool_v = AdcChannelCalibration.signal_chain_measure_range(pa_cool, diff0_cal, offs_ch0)
        if ch0_heat_v is None and pa_heat is not None and diff0_cal is not None:
            ch0_heat_v = AdcChannelCalibration.signal_chain_measure_range(pa_heat, diff0_cal, offs_ch0)
        if ch_mon_v is None and pa1_cal is not None and diff1_cal is not None:
            ch_mon_v = AdcChannelCalibration.signal_chain_measure_range(pa1_cal, diff1_cal, offs_ch13)

        for idx, lbl in enumerate(self.ch_temp_range_labels):
            ch_name = str(getattr(self.cfg, f"ch{idx}_name").get())
            if ch_name == "OFF":
                lbl.configure(text="OFF")
                continue

            tsp_cal = self.main_app.utta_tsp_cal.get(f"$CHAN_{ch_name}")
            if idx == 0:
                cool_txt = self._format_temp_range(ch0_cool_v, tsp_cal) if ch0_cool_v else "n/a"
                heat_txt = self._format_temp_range(ch0_heat_v, tsp_cal) if ch0_heat_v else "n/a"
                lbl.configure(text=f"C: {cool_txt}\nH: {heat_txt}")
            else:
                mon_txt = self._format_temp_range(ch_mon_v, tsp_cal) if ch_mon_v else "n/a"
                lbl.configure(text=mon_txt)


class calibration_manager_tab(ttk.Frame):
    """Calibration file loader and device file manager tab."""

    def __init__(self, parent, main_app: uTTA_Measurement_App, config: ConfigSection):
        """Initializes file picker and device file table.

        Args:
            parent (ttk.Frame): Parent container widget.
            main_app (uTTA_Measurement_App): Reference to the main application window.
            config (ConfigSection): Calibration configuration section.
        """
        super().__init__(parent)
        self.main_app = main_app
        self.cfg = config

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Calibration File
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_cal_file = ttk.Labelframe(self, text="Calibration File")
        self.frm_cal_file.pack(fill=tk.X, padx=5, pady=5)

        self.ent_cal_file_path = ttk.Entry(self.frm_cal_file, textvariable=self.cfg.cal_file_path, justify="right")
        self.ent_cal_file_path.pack(side="left", fill=tk.X, expand=True, padx=5, pady=5)
        # A hidden navigation page has no final width yet: scroll when mapped.
        self.ent_cal_file_path.bind("<Map>", lambda _event: self.after_idle(self.show_calibration_path_end))
        self.ent_cal_file_path.bind("<Configure>", lambda _event: self.after_idle(self.show_calibration_path_end))
        self.cfg.cal_file_path.trace_add("write", lambda *_: self.after_idle(self.show_calibration_path_end))

        self.btn_browse_cal_file = ttk.Button(self.frm_cal_file, text="Browse", command=self.browse_cal_file)
        self.btn_browse_cal_file.pack(side="right", padx=5, pady=5)

        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Calibration Manager
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_cal_manager = ttk.Labelframe(self, text="Calibration Manager")
        self.frm_cal_manager.pack(fill=tk.X, padx=5, pady=5)

        # self.btn_cal_manager = ttk.Button(self.frm_cal_manager, text="Open", state="disabled", command=self.__open_cal_manager)
        # self.btn_cal_manager.pack(fill=tk.X, padx=10, pady=5)

 # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        # Device Files (from Connect)
        # +#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#+#
        self.frm_device_files = ttk.Labelframe(self, text="Device Files")
        self.frm_device_files.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Row 1: Status / file count label
        row_status = ttk.Frame(self.frm_device_files)
        row_status.pack(fill=tk.X, padx=5, pady=(5, 2))

        self.lbl_device_files_status = ttk.Label(row_status, text="Not connected.", anchor="w")
        self.lbl_device_files_status.pack(fill=tk.X, expand=True)

        # Row 2: Refresh and Delete
        row_manage = ttk.Frame(self.frm_device_files)
        row_manage.pack(fill=tk.X, padx=5, pady=2)
        row_manage.columnconfigure((0, 1), weight=1)

        self.btn_refresh_files = ttk.Button(row_manage, text="Refresh", state="disabled", command=self.refresh_device_files)
        self.btn_refresh_files.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.btn_delete_selected = ttk.Button(row_manage, text="Delete", state="disabled", command=self.delete_selected_file)
        self.btn_delete_selected.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        # Row 3: Upload and Download
        row_transfer = ttk.Frame(self.frm_device_files)
        row_transfer.pack(fill=tk.X, padx=5, pady=(2, 5))
        row_transfer.columnconfigure((0, 1), weight=1)

        self.btn_upload_file = ttk.Button(row_transfer, text="Upload", state="disabled", command=self.upload_file)
        self.btn_upload_file.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.btn_download_selected = ttk.Button(row_transfer, text="Download", state="disabled", command=self.download_selected_file)
        self.btn_download_selected.grid(row=0, column=1, sticky="ew", padx=(3, 0))


        self.tbl_device_files = Tableview(self.frm_device_files,
                                          coldata=[{"text": "Name", "stretch": True},
                                                   {"text": "Size", "width": 120, "anchor": "e"}, ],
                                          rowdata=[], searchable=False, bootstyle="info", )
        self.tbl_device_files.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

    def set_device_files(self, entries: list[dict[str, Any]] | None, status_text: str | None = None) -> None:
        """Populates the device file table with directory entries.

        Args:
            entries (list[dict[str, Any]] | None): File dicts containing Name and Size keys.
            status_text (str | None): Optional status message shown above the table.
        """
        rows = [(str(entry.get("Name", "")), str(entry.get("Size", ""))) for entry in (entries or [])]
        self.tbl_device_files.build_table_data(
            coldata=[
                {"text": "Name", "stretch": True},
                {"text": "Size", "width": 120, "anchor": "e"},
            ],
            rowdata=rows,
        )
        if status_text is not None:
            self.lbl_device_files_status.configure(text=status_text)
        else:
            self.lbl_device_files_status.configure(text=f"{len(rows)} file(s) on device.")

    def clear_device_files(self, status_text: str = "Not connected.") -> None:
        """Clears the device file table and updates the status label.

        Args:
            status_text (str): Status text to display after clearing.
        """
        self.set_device_files([], status_text=status_text)

    def refresh_device_files(self) -> None:
        """Queries the root directory of the connected uTTA device."""
        com = self.main_app.utta_com_handle
        if com is None:
            self.clear_device_files("Not connected.")
            return
        ok_dir, entries = com.read_directory("/")
        if ok_dir and isinstance(entries, list):
            self.set_device_files(entries, status_text=f"{len(entries)} file(s) on device.")
        else:
            self.clear_device_files(f"Directory read failed: {entries}")

    def delete_selected_file(self) -> None:
        """Deletes the selected file from device flash after confirmation."""
        com = self.main_app.utta_com_handle
        if com is None:
            return
        selected = self.tbl_device_files.get_rows(selected=True)
        if not selected:
            return
        remote_name = str(selected[0].values[0]).strip()
        if not remote_name:
            return
        target = remote_name if remote_name.startswith("/") else f"/{remote_name}"
        if not messagebox.askyesno("Delete File", f"Delete '{target}' from device flash?"):
            return
        if com.delete_file(target):
            self.refresh_device_files()
            self.main_app.lbl_helpbar.configure(text=f"Deleted {target}.", bootstyle="inverse-info")
        else:
            messagebox.showerror("Delete Failed", f"Could not delete {target}.")

    def download_selected_file(self) -> None:
        """Downloads the currently selected file from the device table."""
        selected = self.tbl_device_files.get_rows(selected=True)
        if not selected:
            return
        remote_name = str(selected[0].values[0]).strip()
        if remote_name:
            self.main_app.download_measurement_callb(remote_file=remote_name)

    def upload_file(self) -> None:
        """Opens a file dialog and uploads the selected file to the uTTA device.

        For .ucf calibration files, asks for confirmation before replacing Cali.ucf
        and triggering a device reset. Refreshes the device file list and UI state
        after the transfer finishes.
        """
        com = self.main_app.utta_com_handle
        if com is None:
            self.lbl_device_files_status.configure(text="Not connected.")
            return

        initial_dir = ""
        cal_path = str(self.cfg.cal_file_path.get()).strip()  # type: ignore[attr-defined]
        if cal_path and Path(cal_path).parent.exists():
            initial_dir = str(Path(cal_path).parent)

        file_path = fd.askopenfilename(
            title="Select file to upload",
            initialdir=initial_dir,
            filetypes=(
                ("uTTA Calibration File", "*.ucf"),
                ("Text / Config Files", "*.txt;*.cfg;*.csv"),
                ("All files", "*.*"),
            ),
        )
        if not file_path:
            return

        is_ucf = Path(file_path).suffix.lower() == ".ucf"
        if is_ucf:
            confirmed = messagebox.askyesno(
                title="Upload Calibration File",
                message=(
                    f"Replace existing Cali.ucf with:\n{Path(file_path).name}\n\n"
                    "The device will save the calibration and perform a reset."
                ),
            )
            if not confirmed:
                return

        self.lbl_device_files_status.configure(text=f"Uploading {Path(file_path).name}...")
        self.main_app.lbl_helpbar.configure(
            text=f"Uploading {Path(file_path).name}...", bootstyle="inverse-info"
        )
        self.update_idletasks()

        try:
            ok, status = com.upload_file(file_path)
        except Exception as exc:  # pragma: no cover - hardware/IO error path
            ok, status = False, {"Error": str(exc)}

        if ok:
            if is_ucf:
                # Reload driver shadow calibration after device reset.
                com.get_system_calibration()
                msg = f"Calibration updated & reset ({Path(file_path).name})."
            else:
                remote_name = status.get("File_Name", Path(file_path).name)
                msg = f"Uploaded {remote_name}."

            self.refresh_device_files()
            self.lbl_device_files_status.configure(text=msg)
            self.main_app.lbl_helpbar.configure(text=msg, bootstyle="inverse-success")
            messagebox.showinfo(title="Upload complete", message=msg)
        else:
            err = status.get("Error", "Unknown upload error.")
            msg = f"Upload failed: {err}"
            self.lbl_device_files_status.configure(text=msg)
            self.main_app.lbl_helpbar.configure(text=msg, bootstyle="inverse-danger")
            messagebox.showerror(title="Upload failed", message=msg)

        if hasattr(self.main_app, "sync_control_states"):
            self.main_app.sync_control_states()


    def __open_cal_manager(self) -> None:
        """Queries calibration coefficients from the connected uTTA device."""
        if self.main_app.utta_com_handle is None:
            return
        # TODO: Add Calibration Manager
        # ok, cal_dict = self.main_app.utta_com_handle.get_system_calibration()
        # if not ok:
        #     messagebox.showerror("Calibration Read Error", str(cal_dict))
        #     return
        # self.main_app.lbl_helpbar.configure(text=f"Loaded {len(cal_dict)} calibration entries from device.")

    def show_calibration_path_end(self) -> None:
        """Show the filename once the calibration Entry is visible and sized."""
        if self.ent_cal_file_path.winfo_viewable():
            self.ent_cal_file_path.xview("end")

    def browse_cal_file(self) -> None:
        """Opens a file dialog to select a *.ucf calibration file."""
        file_selected = fd.askopenfilename(
            defaultextension="*.ucf",
            filetypes=(("uTTA Calibration File", "*.ucf"), ("Text-Files", "*.txt"), ("All files", "*.*")),
        )
        if file_selected:
            self.cfg.cal_file_path.set(file_selected)
            self.load_cal_file()

    def load_cal_file(self) -> None:
        """Loads calibration parameters from the configured *.ucf file."""
        path_str = str(self.cfg.cal_file_path.get()).strip()
        if path_str and Path(path_str).exists():
            cal_data, meta_data, tsp_cal = read_calfile2dict(path_str)
            self.main_app.utta_cal_data = cal_data
            self.main_app.utta_dev_meta_data = meta_data
            if tsp_cal:
                self.main_app.utta_tsp_cal = tsp_cal
                tsp_names = ["OFF", "Dummy"]
                for _, tsp in tsp_cal.items():
                    tsp_names.append(tsp.channel_name)

                tsp_names = list(dict.fromkeys(tsp_names))

                channels_page = self.main_app.instantiated_pages.get("Channels")
                if channels_page is not None:
                    channels_page.update_channel_names(tsp_names)





if __name__ == "__main__":
    app = uTTA_Measurement_App()
    app.mainloop()