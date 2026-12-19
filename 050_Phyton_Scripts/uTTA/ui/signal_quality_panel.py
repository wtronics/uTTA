#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    signal_quality_panel.py
Description:    Signal quality UI helper for MeasurementInfoWidget in postprocessing_widgets.py.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           19.12.2026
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


from typing import Any
import tkinter as tk
import ttkbootstrap as ttk


class SignalQualityPanel:
    """Self-contained signal quality panel backed by its own ttk.Frame.

    Manages its own outer frame, header summary, and plateau noise table so callers
    can embed it in either a ``pack()`` or ``grid()`` container without coupling
    to the parent's internal layout.
    """

    def __init__(self, parent: tk.Misc, title: str = "Signal Quality (Diode Voltage)", 
                 padding: int = 8, **frame_kwargs: Any, ) -> None:
        """Initializes a standalone frame containing the signal quality summary and table.

        Args:
            parent (tk.Misc): Parent Tkinter or ttkbootstrap container.
            title (str): Label text shown on the panel's inner LabelFrame.
            padding (int): Inner padding in pixels for the LabelFrame.
            **frame_kwargs (Any): Additional keyword arguments forwarded to the outer Frame.
        """
        # Own outer frame isolates layout from surrounding parent grids/packs
        self.frame = ttk.Frame(parent, **frame_kwargs)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)

        self._container = ttk.Labelframe(self.frame, text=title, padding=padding)
        self._container.grid(row=0, column=0, sticky="nsew")
        self._container.columnconfigure(0, weight=1)

        self._summary_var = tk.StringVar(value="Rating: -  |  SNR: -  |  dV: -")
        self._summary_label = ttk.Label(
            self._container,
            textvariable=self._summary_var,
            font=("Segoe UI", 9, "bold"),
        )
        self._summary_label.grid(row=0, column=0, sticky="w", pady=(0, 6))

        columns = ("plateau", "samples", "rms_mv", "pp_mv", "drift_mv_s", "rms_mk", "rms_zth")
        self._tree = ttk.Treeview(self._container, columns=columns, show="headings", height=3)
        headings = {"plateau": "Plateau",
                    "samples": "N",
                    "rms_mv": "RMS [mV]",
                    "pp_mv": "P-P [mV]",
                    "drift_mv_s": "Drift [mV/s]",
                    "rms_mk": "RMS dT [mK]",
                    "rms_zth": "RMS Zth [mK/W]", }
        
        widths = {"plateau": 105,
                  "samples": 60,
                  "rms_mv": 85,
                  "pp_mv": 85,
                  "drift_mv_s": 95,
                  "rms_mk": 95,
                  "rms_zth": 105, }
        
        for col in columns:
            self._tree.heading(col, text=headings[col])
            self._tree.column(col, width=widths[col], anchor="e" if col != "plateau" else "w")

        self._tree.grid(row=1, column=0, sticky="ew")

    def pack(self, **kwargs: Any) -> "SignalQualityPanel":
        """Packs the panel's own outer frame into its parent container.

        Args:
            **kwargs (Any): Keyword arguments forwarded to ``frame.pack()``.

        Returns:
            SignalQualityPanel: Self for fluent chaining.
        """
        self.frame.pack(**kwargs)
        return self

    def grid(self, **kwargs: Any) -> "SignalQualityPanel":
        """Places the panel's own outer frame using ``grid()``.

        Args:
            **kwargs (Any): Keyword arguments forwarded to ``frame.grid()``.

        Returns:
            SignalQualityPanel: Self for fluent chaining.
        """
        self.frame.grid(**kwargs)
        return self

    def update_from_utta_data(self, utta_data: Any) -> None:
        """Updates the summary header and plateau table from ``utta_data.signal_quality``.

        Args:
            utta_data (Any): Processed uTTA pipeline object containing ``signal_quality``.
        """
        for row_id in self._tree.get_children():
            self._tree.delete(row_id)

        sq = getattr(utta_data, "signal_quality", None)
        if sq is None or not getattr(sq, "plateaus", None):
            self._summary_var.set("Rating: -  |  SNR: -  |  dV: -")
            return

        snr_str = f"{sq.snr_db:.1f} dB" if getattr(sq, "snr_db", None) is not None else "n/a"
        dv_str = f"{sq.delta_v_total * 1e3:.2f} mV"
        self._summary_var.set(f"Rating: {sq.rating}  |  SNR: {snr_str}  |  dV: {dv_str}")

        for key in ("preheat", "heating_end", "cooling_end"):
            p = sq.plateaus.get(key)
            if p is None:
                continue
            rms_mk_str = f"{p.rms_temp_k * 1e3:.2f}" if p.rms_temp_k is not None else "-"
            rms_zth_str = f"{p.rms_zth_k_per_w * 1e3:.2f}" if p.rms_zth_k_per_w is not None else "-"
            self._tree.insert(
                "",
                "end",
                values=(
                    p.name,
                    int(p.samples),
                    f"{p.rms_v * 1e3:.3f}",
                    f"{p.pp_v * 1e3:.3f}",
                    f"{p.drift_v_per_s * 1e3:.3f}",
                    rms_mk_str,
                    rms_zth_str,
                ),
            )
