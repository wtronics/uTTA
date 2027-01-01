#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    cooling.py
Description:    Cooling curve extraction, zero-current detection, heating power
                calculation, TSP start voltage evaluation, and transient start
                extrapolation for uTTA Zth measurements.

Author:         wtronics
Date:           12.12.2026
Version:        $VERSION$
"""

import logging
import numpy as np
from in_out.cal_files import UTTAMetaData
from in_out.settings import CoolingSettings
from core.measurement import MeasurementData, ZthResult
from processing.pyrth_adapter import extrapolate_temperature_with_pyrth
from utils.array_helpers import find_nearest


def calculate_cooling_curve(measurement: MeasurementData, result: ZthResult,
                            meta_data: UTTAMetaData,
                            settings: CoolingSettings,
                            logger: logging.Logger | None = None, 
                            ) -> tuple[bool, bool, bool]:
    """Extracts the cooling phase, detects zero-current start, and computes heating power.

    Args:
        measurement (MeasurementData): Measurement time-series container (updated in place).
        result (ZthResult): Zth result container holding heating values (updated in place).
        meta_data (UTTAMetaData): Measurement metadata including block counts and timing.
        settings (CoolingSettings): Cooling extraction and zero-current detection settings.
        logger (logging.Logger | None): Optional logger instance. Defaults to None.

    Returns:
        tuple[bool, bool, bool]: Tuple of `(flag_zero_current_unfeasible,
            flag_cooling_curve_calculated, flag_heating_calculated)`.
    """
    log = logger or logging.getLogger("uTTA_Studio.cooling")
    flag_zero_current_unfeasible = False
    flag_cooling_curve_calculated = False
    flag_heating_calculated = False

    if meta_data.FlagTSPCalibrationFile:
        log.error("Unable to calculate power dissipation on a calibration file!")
        return flag_zero_current_unfeasible, flag_cooling_curve_calculated, flag_heating_calculated

    if not meta_data.FlagImportSucessful:
        log.error("No file imported. Unable to calculate cooling curve and power dissipation!")
        return flag_zero_current_unfeasible, flag_cooling_curve_calculated, flag_heating_calculated

    # Slice full timebase and signals from the configured cooling start block onward
    pre_cooling_samples = meta_data.CoolingStartBlock * meta_data.SamplesPerDecade
    log.info(f"Total Samples: {len(measurement.time_full)} ,Pre Cooling Samples:  {pre_cooling_samples}")

    time_base_cooling = measurement.time_full[pre_cooling_samples:] - measurement.time_full[pre_cooling_samples - 1]
    udiode_full_arr = np.asarray(measurement.udiode_full)
    udiode_cooling = udiode_full_arr[:, pre_cooling_samples:] if udiode_full_arr.ndim == 2 else udiode_full_arr[pre_cooling_samples:]
    current_cooling = measurement.current_full[pre_cooling_samples:]

    jut_imin = float(np.min(current_cooling))
    jut_imax = float(np.max(current_cooling))
    result.jut_imin = jut_imin
    result.jut_imax = jut_imax

    log.info(f"Min Diode Current:  {jut_imin:.2f}A; Max Diode current: {jut_imax:.2f}A")
    log.info(f"Zero Current Detection Mode: {settings.zero_current_detection_mode}.")

    if settings.zero_current_detection_mode == "Ratio":
        zero_current_trsh = (jut_imax - jut_imin) * settings.zero_current_detection_ratio
        cooling_start_idx = int(find_nearest(current_cooling, zero_current_trsh))
        log.info(f"Zero Current Detection Ratio: {settings.zero_current_detection_ratio}. "
                 f"Threshold: {zero_current_trsh:.2f}A")
    else:
        cooling_start_idx = int(np.where(np.isclose(current_cooling, jut_imin))[0][0])
        log.info(f"Index of closest value: {cooling_start_idx} at time "
                 f"{measurement.time_full[pre_cooling_samples + cooling_start_idx]}")

    if cooling_start_idx > settings.cooling_start_idx_max_trsh:
        log.error("The start index of the cooling curve is far out of the nominal range!\n"
                  "Calculation is not feasible and will be stopped!")
        flag_zero_current_unfeasible = True

    measurement.cooling_start_idx = cooling_start_idx
    measurement.udiode_cooling = udiode_cooling[:, cooling_start_idx:] if udiode_cooling.ndim == 2 else udiode_cooling[cooling_start_idx:]
    measurement.current_cooling = current_cooling[cooling_start_idx:]
    measurement.time_cooling = time_base_cooling[cooling_start_idx:] - time_base_cooling[cooling_start_idx - 1]
    flag_cooling_curve_calculated = True

    # Average heating current, voltage, and power over the window prior to cooling start
    cooling_start_block = meta_data.CoolingStartBlock
    samp_decade = meta_data.SamplesPerDecade
    t_calc_start_idx = (cooling_start_block - 2) * samp_decade
    t_calc_end_idx = ((cooling_start_block - 1) * samp_decade) - 1

    i_heat = float(np.mean(measurement.current_full[t_calc_start_idx:t_calc_end_idx]))
    u_heat_slice = udiode_full_arr[0, t_calc_start_idx:t_calc_end_idx] if udiode_full_arr.ndim == 2 else udiode_full_arr[t_calc_start_idx:t_calc_end_idx]
    u_dio_heated = float(np.mean(u_heat_slice))
    p_dio_heat = i_heat * u_dio_heated

    log.info(f"HEATING VALUES: Range: {measurement.time_full[t_calc_start_idx]:.2f}s to "
             f"{measurement.time_full[t_calc_end_idx]:.2f}s,Current: {i_heat:.2f}A, "
             f"Voltage: {u_dio_heated:.2f}V, Power: {p_dio_heat:.2f}W")

    result.i_heat = i_heat
    result.u_heat = u_dio_heated
    result.p_heat = p_dio_heat
    flag_heating_calculated = True

    return flag_zero_current_unfeasible, flag_cooling_curve_calculated, flag_heating_calculated


def calculate_tsp_start_voltages(measurement: MeasurementData, result: ZthResult, meta_data: UTTAMetaData,
                                 logger: logging.Logger | None = None,) -> None:
    """Calculates start and end diode voltages and initial cooling temperatures per TSP channel.

    Args:
        measurement (MeasurementData): Container with full and cooling-phase signals.
        result (ZthResult): Result container updated with cold voltages and raw cooling temperatures.
        meta_data (UTTAMetaData): Metadata containing TSP channel calibrations and channel count.
        logger (logging.Logger | None): Optional logger instance. Defaults to None.
    """
    log = logger or logging.getLogger("uTTA_Studio.cooling")
    no_of_tsp = meta_data.UseableChannels

    u_dio_cold_start = np.zeros((no_of_tsp,), dtype=np.float32)
    u_dio_cold_end = np.zeros((no_of_tsp,), dtype=np.float32)
    t_diode_cold_start = np.zeros((no_of_tsp,), dtype=np.float32)
    t_diode_cold_end = np.zeros((no_of_tsp,), dtype=np.float32)
    t_monitor_heated = np.zeros((no_of_tsp,), dtype=np.float32)
    samp_decade = meta_data.SamplesPerDecade

    udiode_full_arr = np.asarray(measurement.udiode_full)
    udiode_cool_arr = np.asarray(measurement.udiode_cooling)

    # Ensure 2D shape (channels, samples) for consistent channel indexing
    if udiode_cool_arr.ndim == 1:
        t_dio = np.zeros((max(1, no_of_tsp), udiode_cool_arr.shape[0]), dtype=np.float64)
        udiode_cool_2d = udiode_cool_arr.reshape((1, -1))
    else:
        t_dio = np.zeros_like(udiode_cool_arr, dtype=np.float64)
        udiode_cool_2d = udiode_cool_arr

    udiode_full_2d = udiode_full_arr if udiode_full_arr.ndim == 2 else udiode_full_arr.reshape((1, -1))

    heat_start_idx = (meta_data.CoolingStartBlock - 2) * samp_decade
    heat_end_idx = ((meta_data.CoolingStartBlock - 1) * samp_decade) - 1

    for ch_idx in range(no_of_tsp):
        ch_tsp = f"TSP{ch_idx}"
        chan_cal_data = meta_data.Channels[ch_tsp]
        if chan_cal_data.channel_name != "OFF":
            src_idx = ch_idx if ch_idx < udiode_full_2d.shape[0] else 0
            cool_idx = ch_idx if ch_idx < udiode_cool_2d.shape[0] else 0

            u_dio_cold_start[ch_idx] = float(np.mean(udiode_full_2d[src_idx, 0:samp_decade]))
            u_dio_cold_end[ch_idx] = float(np.mean(udiode_full_2d[src_idx, -samp_decade:-1]))
            delta_u = float(u_dio_cold_start[ch_idx] - u_dio_cold_end[ch_idx])

            t_diode_cold_start[ch_idx] = float(np.mean(chan_cal_data.voltage_to_temperature(udiode_full_2d[src_idx, 0:samp_decade])))
            t_diode_cold_end[ch_idx] = float(np.mean(chan_cal_data.voltage_to_temperature(udiode_full_2d[src_idx, -samp_decade:-1])))
            delta_t = float(t_diode_cold_end[ch_idx] - t_diode_cold_start[ch_idx])

            t_dio[ch_idx, :] = chan_cal_data.voltage_to_temperature(udiode_cool_2d[cool_idx, :])
            t_monitor_heated[ch_idx] = float(np.mean(chan_cal_data.voltage_to_temperature(udiode_full_2d[src_idx, heat_start_idx:heat_end_idx])))

            if ch_idx == 0:
                log.info(
                    f"COLD VOLTAGE: DUT{ch_idx} at Start: {u_dio_cold_start[ch_idx]: 3.4f}V; "
                    f"at End: {u_dio_cold_end[ch_idx]: 3.4f}V; Delta U: {delta_u: 3.4f}V; Delta T: {delta_t: 3.4f}°C")
            else:
                log.info(
                    f"COLD VOLTAGE: DUT{ch_idx} at Start: {u_dio_cold_start[ch_idx]: 3.4f}V; "
                    f"at End: {u_dio_cold_end[ch_idx]: 3.4f}V; Delta U: {delta_u: 3.4f}V; "
                    f"Delta T: {delta_t: 3.4f}°C; Heated Temp: {t_monitor_heated[ch_idx]: 3.4f}°C")

    result.u_dio_cold_start = u_dio_cold_start
    result.u_dio_cold_end = u_dio_cold_end
    result.t_monitor_heated_offs = t_monitor_heated
    result.t_monitor_heated = np.zeros((no_of_tsp,), dtype=np.float32)
    result.t_dio_raw = t_dio


def interpolate_zth_curve_start(measurement: MeasurementData, result: ZthResult, meta_data: UTTAMetaData, settings: CoolingSettings,
                                logger: logging.Logger | None = None,) -> None:
    """Extrapolates the early cooling transient via PyRth and computes Zth curves.

    Uses ``extrapolate_temperature_with_pyrth`` as the single central sqrt(t)
    extrapolation engine, evaluates the resulting polynomial onto the uTTA cooling
    timebase, estimates active die area and maximum thickness, and updates all
    primary and coupling Zth curves in ``result``.

    Args:
        measurement (MeasurementData): Container with cooling timebase and diode voltages.
        result (ZthResult): Container updated with extrapolation parameters, dT, and Zth.
        meta_data (UTTAMetaData): Metadata containing active TSP channel definitions and count.
        settings (CoolingSettings): Extrapolation window and silicon material settings.
        logger (logging.Logger | None): Optional logger instance. Defaults to None.
    """
    log = logger or logging.getLogger("uTTA_Studio.cooling")
    no_of_tsp = meta_data.UseableChannels

    t_dio_raw_2d = np.asarray(result.t_dio_raw, dtype=np.float64)
    if t_dio_raw_2d.ndim == 1:
        t_dio_raw_2d = t_dio_raw_2d.reshape((1, -1))

    time_cooling = np.asarray(measurement.time_cooling, dtype=np.float64)

    # Central sqrt(t) temperature extrapolation via PyRth adapter
    pyrth_extrap = extrapolate_temperature_with_pyrth(time_raw=time_cooling, temp_raw=t_dio_raw_2d[0, :],
                                                      t_fit_start=settings.interp_t_start,
                                                      t_fit_end=settings.interp_t_end, )

    extrap_idx_start = pyrth_extrap.lower_fit_index
    extrap_idx_end = pyrth_extrap.upper_fit_index
    offset_val = float(pyrth_extrap.poly_coeffs[0])
    factor_m = float(pyrth_extrap.poly_coeffs[1])
    t_die_start = float(pyrth_extrap.t_null)

    log.info(f"EXTRAPOLATION (PyRth): Start: {settings.interp_t_start:.6f}s (idx {extrap_idx_start}); "
             f"End: {settings.interp_t_end:.6f}s (idx {extrap_idx_end})")

    k_therm = float(2.0 / np.sqrt(np.pi * settings.cth_si * settings.rho_si * settings.kappa_si))
    est_die_size_mm2 = float(1_000_000.0 * (k_therm * (-result.p_heat / factor_m))) if factor_m != 0.0 else 0.0
    die_max_thickness_m = float(np.sqrt((time_cooling[extrap_idx_start] * 2.0 * settings.kappa_si) / (settings.cth_si * settings.rho_si)))

    log.info(f"Maximum Die thickness based on current extrapolation: {die_max_thickness_m * 1e6: .2f}µm")

    # Reconstruct extrapolated early cooling segment on uTTA's cooling timebase
    t_dio_extrapolated = np.copy(t_dio_raw_2d)
    t_dio_extrapolated[0, 0:extrap_idx_start] = np.sqrt(time_cooling[0:extrap_idx_start]) * factor_m + offset_val

    log.info(f"EXTRAPOLATION (PyRth): Factor M: {factor_m: .4f}; Offset (T0): {offset_val: .4f}K; "
             f"Estimated Die Size: {est_die_size_mm2: .2f}mm²")

    udiode_cool_arr = np.asarray(measurement.udiode_cooling)
    zth_shape = udiode_cool_arr.shape if udiode_cool_arr.ndim == 2 else (max(1, no_of_tsp), udiode_cool_arr.shape[0])
    zth = np.full(zth_shape, np.nan, dtype=np.float64)
    r_th_static = np.zeros(no_of_tsp, dtype=np.float64)
    dt_diode = np.zeros(shape=(max(1, no_of_tsp), len(t_dio_extrapolated[0, :])), dtype=np.float64)
    t_monitor_heated = np.zeros((no_of_tsp,), dtype=np.float32)

    for ch_idx in range(no_of_tsp):
        ch_tsp = f"TSP{ch_idx}"
        if meta_data.Channels[ch_tsp].channel_name != "OFF":
            if ch_idx == 0:
                dt_diode[ch_idx, :] = t_dio_extrapolated[ch_idx, :] - t_die_start
                zth[ch_idx, :] = dt_diode[ch_idx, :] / -result.p_heat
                r_th_static[ch_idx] = float(np.mean(zth[ch_idx, -100:-1]))
                log.info(f"Static Zth for Channel{ch_idx}: {r_th_static[ch_idx]: .4f}K/W")
            else:
                t_dio_extrapolated[ch_idx, 0:extrap_idx_start] = np.nan
                t_monitor_heated[ch_idx] = offset_val - result.t_monitor_heated_offs[ch_idx]
                dt_diode[ch_idx, extrap_idx_start:] = (
                    t_dio_extrapolated[ch_idx, extrap_idx_start:]
                    - t_dio_extrapolated[0, extrap_idx_start:]
                    + t_monitor_heated[ch_idx]
                )
                zth[ch_idx, extrap_idx_start:] = dt_diode[ch_idx, extrap_idx_start:] / result.p_heat
                r_th_static[ch_idx] = float(np.mean(zth[ch_idx, -100:-1]))
                log.info(f"Static Coupling-Zth for Channels 0-{ch_idx}: {r_th_static[ch_idx]: .4f}K/W")

    result.extrapolation_factor_m = factor_m
    result.extrapolation_offset = offset_val
    result.estimated_die_size_mm2 = est_die_size_mm2
    result.die_max_thickness_m = die_max_thickness_m
    result.t_dio_extrapolated = t_dio_extrapolated
    result.t_monitor_heated = t_monitor_heated
    result.dT_diode = dt_diode
    result.zth = zth
    result.r_th_static = r_th_static
