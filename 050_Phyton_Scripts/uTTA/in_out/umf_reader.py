#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    uTTA_data_import.py
Description:    Data import and calibration parsing utilities for uTTA measurements.
                Provides functionality to read measurement files (*.umf) and 
                device/channel calibration files (*.ucf).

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

from pathlib import Path
import logging
import numpy as np
from core.models import TspSensorCalibration, AdcChannelCalibration, UTTAMetaData

MCU_Clock = 72000000
TimerPrescaler = 9
TimerClock = MCU_Clock / TimerPrescaler


def read_measurement_file(filename: str, flag_raw_value_mode: int = 0, logger: logging.Logger | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, UTTAMetaData]:
    """Import function to read *.umf measurement files.
    Originally this function bundled a common import function for all file versions.
    As all old measurement files have been abandoned the old import functions have been deprecaded and removed.
    
    Parses header metadata, thermocouple records, and raw ADC counts first, then
    scales the full ADC arrays in a vectorized post-processing step.

    Args:
        filename (str): File path to the *.umf file including the extension.
        flag_raw_value_mode (int): Set to 1 to output unscaled ADC values. Defaults to 0.
        logger (logging.Logger | None): Logger for common logging. Defaults to None.

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray, UTTAMetaData]:
            timebase_total (np.ndarray): Calculated sample time for each sample.
            adc (np.ndarray): Scaled or unscaled values of each ADC channel.
            temp (np.ndarray): All temperature samples of Type K thermocouples.
            meta_data (UTTAMetaData): Metadata related to the measurement.
    """
    log = logger or logging.getLogger("uTTA_Studio.import")

    path = Path(filename)
    meta = UTTAMetaData()

    if not path.is_file():
        log.error(f"Measurement file not found: {path}")
        return np.array([]), np.zeros((4, 0)), np.zeros((4, 0)), meta

    with open(path, "r", encoding="utf-8") as fil:
        lines = fil.readlines()

    num_lines = len(lines)
    if num_lines == 0:
        return np.empty((1, 1)), np.empty((4, 1)), np.empty((4, 1)), UTTAMetaData()

    # Read file version from first line and determine thermocouple scaling divider
    first_cells = lines[0].rstrip("\r\n").split(";")
    umf_fileversion = float(str(first_cells[1]))
    log.info(f"File Version: {umf_fileversion:.1f}")

    if umf_fileversion >= 3.3:      # Scaling to fix miscalculated thermocouple scaling in older file versions
        temp_divider = 1.0
    elif umf_fileversion >= 3.2:
        temp_divider = 4.0
    else:
        temp_divider = 8.0

    # Pre-allocate buffers using upper-bound line count
    adc = np.zeros((4, num_lines), dtype=np.float64)
    temp = np.zeros((4, num_lines), dtype=np.float64)
    pga = np.zeros((num_lines,), dtype=np.int16)
    block_no = np.zeros((num_lines,), dtype=np.int16)

    adc_idx = 0
    temp_idx = 0
    pga_now = 0
    last_block_no = 0
    block_count = 0
    adc_samples_in_block = 0

    for line_num, raw_line in enumerate(lines, 1):
        line = raw_line.rstrip("\r\n")
        if not line:
            continue  # Skip empty lines

        cells = line.split(";")
        first_cell = cells[0]

        if not first_cell.isnumeric():
            match first_cell:
                case "#B" | "#BlockNo":
                    if len(cells) > 1 and cells[1].isnumeric():
                        last_block_no = int(cells[1])
                        block_count += 1
                    else:
                        log.error(f"Line {line_num}: Corrupted block number format '{line}'")

                    if adc_samples_in_block > 0:
                        log.warning(
                            f"Line {line_num}: Block {last_block_no - 1} ended with "
                            f"{adc_samples_in_block} missing samples."
                        )
                    adc_samples_in_block = meta.SamplesPerDecade

                case "#P" | "#PGA":
                    if len(cells) > 1 and cells[1].isnumeric():
                        pga_now = int(cells[1])
                    else:
                        log.error(f"Line {line_num}: Corrupted PGA value '{line}'")

                case "#T" | "#TEMP":
                    if len(cells) >= 5:
                        try:
                            for cell_idx in range(1, 5):
                                temp[cell_idx - 1, temp_idx] = float(cells[cell_idx]) / temp_divider
                            temp_idx += 1
                        except ValueError:
                            log.error(f"Line {line_num}: Non-numeric temperature values in '{line}'")
                    else:
                        log.error(f"Line {line_num}: Insufficient columns for #TEMP record")

                case "FileVersion":
                    meta.FileVersion = str(cells[1]) if len(cells) > 1 else ""

                case "Device":
                    meta.DeviceInfo["DeviceVersion"] = str(cells[1]) if len(cells) > 1 else ""

                case "StartTime":
                    meta.Measurement["StartTime"] = str(cells[1]) if len(cells) > 1 else ""

                case "StartDate":
                    meta.Measurement["StartDate"] = str(cells[1]) if len(cells) > 1 else ""
                    log.info(f"Measurement Started {meta.Measurement.get('StartDate', '')} "
                             f"{meta.Measurement.get('StartTime', '')}")

                case "CH1 Name":
                    meta.Channels["TSP0"] = TspSensorCalibration.from_umf_measurement(cells)

                case "CH2 Name":
                    meta.Channels["TSP1"] = TspSensorCalibration.from_umf_measurement(cells)

                case "CH3 Name":
                    meta.Channels["TSP2"] = TspSensorCalibration.from_umf_measurement(cells)

                case s if s.startswith("#CAL_"):
                    channel = first_cell.replace("#CAL_", "")
                    meta.CalData[channel] = AdcChannelCalibration.from_umf_measurement(cells)

                case "#ISEN":
                    if len(cells) > 1:
                        meta.Isense = float(cells[1]) / 1000000.0
                        log.info(f"SENSING: Sense Current was:    {meta.Isense * 1000:>7.2f}mA")

                case "#VOFFS0" | "#VOFFS1":
                    if len(cells) > 1:
                        meta.Voffset[int(first_cell.replace("#VOFFS", ""))] = float(cells[1]) / 1000.0

                case "T_Preheat":
                    if len(cells) > 1:
                        meta.TPreheat = int(cells[1])

                case "T_Heat":
                    if len(cells) > 1:
                        meta.THeating = int(cells[1])
                        meta.FlagTSPCalibrationFile = int(cells[1]) == 0     # Set the flag in case the heating time was set to zero

                case "T_Cool":
                    if len(cells) > 1:
                        meta.TCooling = int(cells[1])
                        log.info(f"TIMING:   Preheating:    {meta.TPreheat / 60:>7.2f}Min ; "
                                 f"Heating:  {meta.THeating / 60:>7.2f}Min ; "
                                 f"Cooling:  {meta.TCooling / 60:>7.2f}Min")

                case "Cooling Start Block":
                    if len(cells) > 1:
                        meta.CoolingStartBlock = int(cells[1]) + 1

                case "Total Blocks":
                    if len(cells) > 1:
                        meta.TotalBlocks = int(cells[1])
                        log.info(f"BLOCKS:   Cool start block:  {meta.CoolingStartBlock}    ; Total:        {meta.TotalBlocks}")
                        if meta.CoolingStartBlock > meta.TotalBlocks:
                            meta.CoolingStartBlock = meta.TotalBlocks
                            meta.FlagTSPCalibrationFile = True

                case "ADC1":        # dummy case to remove skipped line statement
                    pass

                case _:
                    log.info(f"Skipped line: {line}")
        else:
            # Store raw ADC counts and active PGA index without per-sample calibration overhead
            if len(cells) < 4:
                log.error(f"Line {line_num}: Incomplete data row '{line}' (expected 4 values, got {len(cells)})")
                continue

            try:
                adc[0, adc_idx] = float(cells[0])
                adc[1, adc_idx] = float(cells[1])
                adc[2, adc_idx] = float(cells[2])
                adc[3, adc_idx] = float(cells[3])

            except ValueError as err:
                log.error(f"Line {line_num}: Non-numeric sample data found in '{line}'")
                raise ValueError(f"Line {line_num}: Invalid numeric format in '{line}'") from err

            pga[adc_idx] = pga_now
            adc_samples_in_block -= 1
            block_no[adc_idx] = last_block_no
            adc_idx += 1

    # Truncate arrays to actual recorded sample lengths
    temp = temp[:, :temp_idx]
    adc = adc[:, :adc_idx]
    pga = pga[:adc_idx]

    # Post-validation checks
    if meta.TotalBlocks == 0:
        raise ValueError("File validation failed: 'Total Blocks' metadata missing or set to 0.")

    if meta.CoolingStartBlock == 0:
        raise ValueError("File header corrupted: 'Cooling Start Block' is missing or 0.")

    if block_count != (meta.TotalBlocks + 1):
        raise ValueError(f"File truncated: Expected {meta.TotalBlocks} blocks, but found only {block_count} blocks.")

    _validate_meta_data_schema(meta)

    # Apply vectorized calibration scaling across full channel arrays
    if flag_raw_value_mode == 0 and adc_idx > 0:
        adc = _scale_adc_channels(adc_raw=adc, pga=pga, meta=meta)

    timebase_total = _create_timebase_for_measurement(meta=meta)

    return timebase_total, adc, temp, meta


def _scale_adc_channels(
    adc_raw: np.ndarray,
    pga: np.ndarray,
    meta: UTTAMetaData,
) -> np.ndarray:
    """Scales all four raw ADC channels into physical units using vectorized array operations.

    Channel 0 uses switchable post-amplifier gains (PA_00..PA_03) tracked per sample in `pga`,
    followed by differential stage `DIFF0` and offset `Voffset[0]`.
    Channels 1 and 2 use fixed post-amplifiers (`PA_10`, `PA_20`), differential stages (`DIFF1`, `DIFF2`),
    and offset `Voffset[1]`.
    Channel 3 (`ADC_I`) scales raw counts directly into current in amperes.

    Args:
        adc_raw (np.ndarray): Raw ADC counts array of shape `(4, num_samples)`.
        pga (np.ndarray): Per-sample PGA selector values for channel 0 of shape `(num_samples,)`.
        meta (UTTAMetaData): Parsed measurement metadata containing calibration parameters.

    Returns:
        np.ndarray: Scaled physical values of shape `(4, num_samples)`.

    Raises:
        ValueError: If required calibration entries are missing in `meta.CalData`.
    """
    scaled = np.empty_like(adc_raw, dtype=np.float64)

    # Channel 0: process each active PGA gain segment in bulk
    diff0_cal = _require_cal_entry(meta, "DIFF0")
    v_off0 = meta.Voffset[0]

    for pga_val in np.unique(pga):
        ch_pa = f"PA_0{int(pga_val)}"
        pa_cal = _require_cal_entry(meta, ch_pa)
        mask = pga == pga_val

        # Combine PA_0x (with offset, lin_gain, quad_gain) and DIFF0 (with offset, lin_gain)
        scaled[0, mask] = AdcChannelCalibration.scale_signal_chain(
            adc_counts=adc_raw[0, mask],
            pa_cal=pa_cal,
            diff_cal=diff0_cal,
            v_offset=v_off0,
        )

    # Channels 1 and 2: fixed PA_x0 + DIFFx chain scaled across all samples at once
    v_off1 = meta.Voffset[1]
    for ch_idx in (1, 2):
        pa_cal = _require_cal_entry(meta, f"PA_{ch_idx}0")
        diff_cal = _require_cal_entry(meta, f"DIFF{ch_idx}")

        scaled[ch_idx, :] = AdcChannelCalibration.scale_signal_chain(
            adc_counts=adc_raw[ch_idx, :],
            pa_cal=pa_cal,
            diff_cal=diff_cal,
            v_offset=v_off1,
        )

    # Channel 3: current sense channel
    adc_i_cal = _require_cal_entry(meta, "ADC_I")
    scaled[3, :] = adc_i_cal.scale_current_channel(adc_raw[3, :])

    return scaled


def _require_cal_entry(meta: UTTAMetaData, channel_key: str) -> AdcChannelCalibration:
    """Fetches a required calibration entry from metadata or raises a descriptive error.

    Args:
        meta (UTTAMetaData): Measurement metadata container.
        channel_key (str): Calibration key name (e.g., 'PA_00', 'DIFF0', 'ADC_I').

    Returns:
        AdcChannelCalibration: Matching calibration instance.

    Raises:
        ValueError: If `channel_key` is missing in `meta.CalData`.
    """
    if channel_key not in meta.CalData:
        raise ValueError(f"Missing required calibration factor '{channel_key}' in measurement metadata.")
    return meta.CalData[channel_key]


def _create_timebase_for_measurement(meta: UTTAMetaData) -> np.ndarray:
    """Generates the timebase for the whole measurement.

    Args:
        meta (UTTAMetaData): Dataclass containing all measurement-relevant information.

    Returns:
        np.ndarray: Timebase in seconds as a 1D NumPy array.
    """
    tsamp_fast = (1000000 * 4.0) / TimerClock
    tsamp_slow = (1000000 * 524288.0) / TimerClock

    # Timebase calculation for pre-heating and heating phase
    time_base_heating = np.arange(0.0,
                                  (meta.CoolingStartBlock * meta.SamplesPerDecade) * tsamp_slow,
                                  tsamp_slow,
                                  dtype=np.float64)
    timebase_total = np.copy(time_base_heating)

    # Create logarithmic block timebase for cooling phase
    for block_idx in range(meta.CoolingStartBlock, meta.TotalBlocks + 1):
        tb_start = timebase_total[-1]
        tb_increment = tsamp_fast * pow(2, min(meta.MaxDivider, block_idx - meta.CoolingStartBlock))
        tb_add = np.arange(tb_start + tb_increment,
                           tb_start + (tb_increment * (meta.SamplesPerDecade + 1)),
                           tb_increment)

        timebase_total = np.append(timebase_total, tb_add)

    return timebase_total / 1000000.0


def _validate_meta_data_schema(meta_data: UTTAMetaData) -> None:
    """Validates that all required keys are present in the generated metadata dictionaries.

    Args:
        meta_data (UTTAMetaData): The generated metadata structure to check.

    Raises:
        ValueError: If any required key is missing from the dictionaries.
    """
    required_measurement_keys = [
        "StartTime",
        "StartDate",
    ]

    for key in required_measurement_keys:
        if key not in meta_data.Measurement or not meta_data.Measurement[key]:
            raise ValueError(f"Generated metadata is incomplete: Missing required key '{key}' in Measurement dictionary.")

    required_cal_keys = ["DAC_ISEN", "DAC_SPARE",
                         "DAC_OFF0", "DAC_OFF1",
                         "DIFF0", "DIFF1", "DIFF2", "DIFF3",
                         "PA_00", "PA_01", "PA_02", "PA_03",
                         "PA_10", "PA_20", "PA_30",
                         "ADC_I",]

    for key in required_cal_keys:
        if key not in meta_data.CalData or not meta_data.CalData[key]:
            raise ValueError(f"Generated metadata is incomplete: Missing required key '{key}' in CalData dictionary.")

    required_channel_keys = ["TSP0", "TSP1", "TSP2"]

    for key in required_channel_keys:
        if key not in meta_data.Channels or not meta_data.Channels[key]:
            raise ValueError(f"Generated metadata is incomplete: Missing required key '{key}' in Channels dictionary.")
