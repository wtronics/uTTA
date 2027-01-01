#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    measurement.py
Description:    Measurement data and post-processing result containers for uTTA Studio.

Author:         wtronics
Date:           12.12.2026
Version:        $VERSION$
"""

from dataclasses import dataclass, field
import numpy as np


@dataclass
class MeasurementData:
    """Container for raw, sliced, and extrapolated measurement time series.

    Attributes:
        time_full (np.ndarray): Full measurement timebase in seconds.
        udiode_full (np.ndarray): Full scaled diode voltage array across channels.
        current_full (np.ndarray): Full measured drive/sense current array in amperes.
        tc (np.ndarray): Measured thermocouple temperature array in °C.
        cooling_start_idx (int): Sample index where cooling starts within the cooling section.
        time_cooling (np.ndarray): Rescaled cooling-phase timebase starting near 0 s.
        udiode_cooling (np.ndarray): Diode voltages during the cooling phase.
        current_cooling (np.ndarray): Drive current during the cooling phase.
    """
    time_full: np.ndarray = field(default_factory=lambda: np.array([]))
    udiode_full: np.ndarray = field(default_factory=lambda: np.array([]))
    current_full: np.ndarray = field(default_factory=lambda: np.array([]))
    tc: np.ndarray = field(default_factory=lambda: np.array([]))
    cooling_start_idx: int = 0
    time_cooling: np.ndarray = field(default_factory=lambda: np.array([]))
    udiode_cooling: np.ndarray = field(default_factory=lambda: np.array([]))
    current_cooling: np.ndarray = field(default_factory=lambda: np.array([]))



@dataclass
class ZthResult:
    """Container for thermal impedance (Zth) and transient cooling evaluation results.

    Attributes:
        i_heat (float): Average heating current before cooling start in amperes.
        u_heat (float): Average diode voltage during heating before cooling start in volts.
        p_heat (float): Average dissipated heating power in watts.
        jut_imin (float): Minimum current observed in the cooling section in amperes.
        jut_imax (float): Maximum current observed in the cooling section in amperes.
        dT_diode (np.ndarray): Temperature change array per TSP channel in kelvin.
        zth (np.ndarray): Calculated thermal impedance array Zth(t) in K/W.
        r_th_static (np.ndarray): Static thermal resistance values per channel in K/W.
        u_dio_cold_start (np.ndarray): Mean diode voltage at measurement start per channel in V.
        u_dio_cold_end (np.ndarray): Mean diode voltage at measurement end per channel in V.
        t_dio_raw (np.ndarray): Unextrapolated diode temperature curves during cooling.
        t_dio_extrapolated (np.ndarray): Diode temperature curves with start extrapolation applied.
        t_monitor_heated_offs (np.ndarray): Initial heated monitor temperatures in °C.
        t_monitor_heated (np.ndarray): Offset-referenced monitor temperatures in °C.
        extrapolation_factor_m (float): Slope m of dT vs. sqrt(t) in the extrapolation window.
        extrapolation_offset (float): Extrapolated intercept at t = 0 s.
        estimated_die_size_mm2 (float): Estimated active silicon die area in mm².
        die_max_thickness_m (float): Estimated maximum valid die thickness in meters.
    """
    i_heat: float = 0.0
    u_heat: float = 0.0
    p_heat: float = 0.0
    jut_imin: float = 0.0
    jut_imax: float = 0.0
    dT_diode: np.ndarray = field(default_factory=lambda: np.array([]))
    zth: np.ndarray = field(default_factory=lambda: np.array([]))
    r_th_static: np.ndarray = field(default_factory=lambda: np.array([]))
    u_dio_cold_start: np.ndarray = field(default_factory=lambda: np.array([]))
    u_dio_cold_end: np.ndarray = field(default_factory=lambda: np.array([]))
    t_dio_raw: np.ndarray = field(default_factory=lambda: np.array([]))
    t_dio_extrapolated: np.ndarray = field(default_factory=lambda: np.array([]))
    t_monitor_heated_offs: np.ndarray = field(default_factory=lambda: np.array([]))
    t_monitor_heated: np.ndarray = field(default_factory=lambda: np.array([]))
    extrapolation_factor_m: float = 0.0
    extrapolation_offset: float = 0.0
    estimated_die_size_mm2: float = 0.0
    die_max_thickness_m: float = 0.0