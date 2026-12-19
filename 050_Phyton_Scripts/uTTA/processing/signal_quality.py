#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    signal_quality.py
Description:    Signal quality and plateau noise analysis for uTTA diode voltage measurements.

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


from dataclasses import dataclass, field
from typing import Any
import numpy as np


@dataclass
class PlateauNoiseMetrics:
    """Noise and residual drift metrics for a single measurement plateau."""

    name: str
    t_start: float
    t_end: float
    samples: int = 0
    mean_v: float = 0.0
    rms_v: float = 0.0
    pp_v: float = 0.0
    p99_p1_v: float = 0.0
    drift_v_per_s: float = 0.0
    rms_temp_k: float | None = None
    drift_k_per_s: float | None = None
    rms_zth_k_per_w: float | None = None


@dataclass
class SignalQualityReport:
    """Aggregated signal quality assessment across all plateaus of a measurement."""

    channel_name: str = "TSP0"
    delta_v_total: float = 0.0
    snr_db: float | None = None
    rating: str = "UNKNOWN"
    plateaus: dict[str, PlateauNoiseMetrics] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serializes the report into a plain dictionary for templates or JSON export."""
        return {
            "channel_name": self.channel_name,
            "delta_v_total": self.delta_v_total,
            "snr_db": self.snr_db,
            "rating": self.rating,
            "plateaus": {
                key: {
                    "name": p.name,
                    "t_start": p.t_start,
                    "t_end": p.t_end,
                    "samples": p.samples,
                    "mean_v": p.mean_v,
                    "rms_v": p.rms_v,
                    "pp_v": p.pp_v,
                    "p99_p1_v": p.p99_p1_v,
                    "drift_v_per_s": p.drift_v_per_s,
                    "rms_temp_k": p.rms_temp_k,
                    "drift_k_per_s": p.drift_k_per_s,
                    "rms_zth_k_per_w": p.rms_zth_k_per_w,
                }
                for key, p in self.plateaus.items()
            },
        }


def analyze_plateau_noise(name: str, time: np.ndarray, voltage: np.ndarray, 
                          t_start: float, t_end: float, 
                          k_factor_v_per_k: float | None = None, 
                          p_heat_w: float | None = None, ) -> PlateauNoiseMetrics:
    """Analyzes noise and residual drift of a diode voltage signal within a time window.

    Args:
        name (str): Human-readable plateau identifier.
        time (np.ndarray): Full measurement time vector in seconds.
        voltage (np.ndarray): Raw diode voltage vector in volts.
        t_start (float): Start time of the plateau window in seconds.
        t_end (float): End time of the plateau window in seconds.
        k_factor_v_per_k (float | None): Linear TSP sensitivity in V/K.
        p_heat_w (float | None): Heating power in W.

    Returns:
        PlateauNoiseMetrics: Computed noise, drift, and thermal equivalent metrics.
    """
    t_arr = np.asarray(time, dtype=np.float64)
    v_arr = np.asarray(voltage, dtype=np.float64)
    n_pts = min(t_arr.size, v_arr.size)
    t_arr = t_arr[:n_pts]
    v_arr = v_arr[:n_pts]

    if n_pts == 0 or t_end <= t_start:
        return PlateauNoiseMetrics(name=name, t_start=t_start, t_end=t_end)

    mask = (t_arr >= t_start) & (t_arr <= t_end) & np.isfinite(t_arr) & np.isfinite(v_arr)
    t_win = t_arr[mask]
    v_win = v_arr[mask]

    if t_win.size < 5:
        return PlateauNoiseMetrics(name=name, t_start=t_start, t_end=t_end, samples=int(t_win.size))

    # Detrend linearly to separate residual thermal drift from stochastic noise
    t_rel = t_win - t_win[0]
    if np.ptp(t_rel) > 0.0:
        slope, intercept = np.polyfit(t_rel, v_win, deg=1)
    else:
        slope, intercept = 0.0, float(np.mean(v_win))

    v_detrended = v_win - (slope * t_rel + intercept)
    rms_v = float(np.std(v_detrended, ddof=1))
    pp_v = float(np.max(v_detrended) - np.min(v_detrended))
    p99_p1_v = float(np.percentile(v_detrended, 99) - np.percentile(v_detrended, 1))

    rms_temp_k: float | None = None
    drift_k_per_s: float | None = None
    rms_zth_k_per_w: float | None = None

    if k_factor_v_per_k is not None and abs(k_factor_v_per_k) > 0.0:
        rms_temp_k = float(rms_v / abs(k_factor_v_per_k))
        drift_k_per_s = float(slope / k_factor_v_per_k)
        if p_heat_w is not None and p_heat_w > 0.0:
            rms_zth_k_per_w = float(rms_temp_k / p_heat_w)

    return PlateauNoiseMetrics( name=name,
                                t_start=float(t_win[0]),
                                t_end=float(t_win[-1]),
                                samples=int(t_win.size),
                                mean_v=float(np.mean(v_win)),
                                rms_v=rms_v,
                                pp_v=pp_v,
                                p99_p1_v=p99_p1_v,
                                drift_v_per_s=float(slope),
                                rms_temp_k=rms_temp_k,
                                drift_k_per_s=drift_k_per_s,
                                rms_zth_k_per_w=rms_zth_k_per_w, )


def evaluate_measurement_signal_quality(time_full: np.ndarray, udiode_ch0: np.ndarray, 
                                        t_preheat: float, t_heating: float, t_cooling: float, 
                                        channel_name: str = "TSP0", k_factor_v_per_k: float | None = None, p_heat_w: float | None = None, ) -> SignalQualityReport:
    """Evaluates diode voltage noise across preheat, end-of-heating, and end-of-cooling plateaus.

    Args:
        time_full (np.ndarray): Full measurement time vector in seconds.
        udiode_ch0 (np.ndarray): Raw diode voltage of primary channel TSP0 in volts.
        t_preheat (float): Duration of the preheat phase in seconds.
        t_heating (float): Duration of the heating phase in seconds.
        t_cooling (float): Duration of the cooling phase in seconds.
        channel_name (str): Label of the analyzed primary channel.
        k_factor_v_per_k (float | None): Optional linear TSP sensitivity in V/K.
        p_heat_w (float | None): Optional heating power in W.

    Returns:
        SignalQualityReport: Structured signal quality assessment for GUI and HTML report.
    """
    t_arr = np.asarray(time_full, dtype=np.float64)
    v_arr = np.asarray(udiode_ch0, dtype=np.float64)
    n_pts = min(t_arr.size, v_arr.size)

    if n_pts < 10:
        return SignalQualityReport(channel_name=channel_name, rating="INSUFFICIENT_DATA")

    t_arr = t_arr[:n_pts]
    v_arr = v_arr[:n_pts]

    t_heat_start = max(0.0, float(t_preheat))
    t_cool_start = t_heat_start + max(0.0, float(t_heating))
    t_total_end = t_cool_start + max(0.0, float(t_cooling))

    pre_start = 0.10 * t_heat_start
    pre_end = 0.50 * t_heat_start

    heat_end_start = t_heat_start + 0.90 * max(0.0, float(t_heating))
    heat_end_stop = max(heat_end_start, t_cool_start - 0.05 * max(0.0, float(t_heating)))

    cool_end_start = t_cool_start + 0.90 * max(0.0, float(t_cooling))
    cool_end_stop = t_total_end if t_total_end > cool_end_start else float(t_arr[-1])

    pre_metrics = analyze_plateau_noise("Preheat", t_arr, v_arr, pre_start, pre_end, k_factor_v_per_k, p_heat_w)
    heat_metrics = analyze_plateau_noise("Heating End", t_arr, v_arr, heat_end_start, heat_end_stop, k_factor_v_per_k, p_heat_w)
    cool_metrics = analyze_plateau_noise("Cooling End", t_arr, v_arr, cool_end_start, cool_end_stop, k_factor_v_per_k, p_heat_w)

    plateaus = {
        "preheat": pre_metrics,
        "heating_end": heat_metrics,
        "cooling_end": cool_metrics, }

    delta_v_total = abs(heat_metrics.mean_v - pre_metrics.mean_v)
    rms_values = [m.rms_v for m in plateaus.values() if m.samples >= 5 and m.rms_v > 0.0]
    max_rms_v = max(rms_values) if rms_values else 0.0

    snr_db: float | None = None
    rating = "UNKNOWN"
    if delta_v_total > 0.0 and max_rms_v > 0.0:
        snr_db = float(20.0 * np.log10(delta_v_total / max_rms_v))
        if snr_db >= 46.0:
            rating = "GOOD"
        elif snr_db >= 34.0:
            rating = "FAIR"
        else:
            rating = "POOR"

    return SignalQualityReport(channel_name=channel_name,
                               delta_v_total=float(delta_v_total),
                               snr_db=snr_db,
                               rating=rating,
                               plateaus=plateaus, )
