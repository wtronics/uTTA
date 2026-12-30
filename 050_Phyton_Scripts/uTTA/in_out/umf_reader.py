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

import base64
import binascii
import logging
from pathlib import Path
import logging
import numpy as np
from core.models import AdcChannelCalibration, ChannelConfig, TspSensorCalibration, UTTAMetaData

MCU_Clock = 72000000
TimerPrescaler = 9
TimerClock = MCU_Clock / TimerPrescaler


def _parse_dec_sample_line(line: str, line_num: int, channel_count: int, log: logging.Logger, ) -> np.ndarray:
    """Parses a semicolon-separated decimal sample line into ADC counts.

    Args:
        line (str): Raw line without trailing CR/LF characters.
        line_num (int): 1-based line number for error reporting.
        channel_count (int): Expected number of ADC channels per sample.
        log (logging.Logger): Logger instance for diagnostics.

    Returns:
        np.ndarray: 1D float64 array of length `channel_count`.
    """
    cells = [c for c in line.split(";") if c != ""]
    if len(cells) < channel_count:
        log.error(f"Line {line_num}: Incomplete data row '{line}' (expected {channel_count} values, got {len(cells)})")
        raise ValueError(f"Line {line_num}: Incomplete data row '{line}'")
    try:
        return np.array([float(cells[i]) for i in range(channel_count)], dtype=np.float64)
    except ValueError as err:
        log.error(f"Line {line_num}: Non-numeric sample data found in '{line}'")
        raise ValueError(f"Line {line_num}: Invalid numeric format in '{line}'") from err


def _parse_hex4_sample_line(line: str, line_num: int, channel_count: int, log: logging.Logger, ) -> np.ndarray:
    """Parses a fixed-width hex line (4 hex chars per uint16 channel) into ADC counts.

    Args:
        line (str): Raw line containing concatenated 4-digit hex values.
        line_num (int): 1-based line number for error reporting.
        channel_count (int): Expected number of ADC channels per sample.
        log (logging.Logger): Logger instance for diagnostics.

    Returns:
        np.ndarray: 1D float64 array of length `channel_count`.
    """
    token = line.strip()
    expected_len = channel_count * 4
    if len(token) != expected_len:
        log.error(f"Line {line_num}: Invalid HEX sample length {len(token)} (expected {expected_len}) in '{line}'")
        raise ValueError(f"Line {line_num}: Invalid HEX sample length in '{line}'")
    try:
        return np.array(
            [float(int(token[i * 4:(i + 1) * 4], 16)) for i in range(channel_count)],
            dtype=np.float64,
        )
    except ValueError as err:
        log.error(f"Line {line_num}: Invalid HEX sample data in '{line}'")
        raise ValueError(f"Line {line_num}: Invalid HEX sample data in '{line}'") from err


def _parse_base64_sample_line(line: str, line_num: int, channel_count: int, log: logging.Logger, ) -> np.ndarray:
    """Parses a Base64 line encoding little-endian uint16 ADC channels.

    Args:
        line (str): Raw Base64-encoded sample line.
        line_num (int): 1-based line number for error reporting.
        channel_count (int): Expected number of ADC channels per sample.
        log (logging.Logger): Logger instance for diagnostics.

    Returns:
        np.ndarray: 1D float64 array of length `channel_count`.
    """
    token = line.strip()
    try:
        raw = base64.b64decode(token, validate=True)
    except (binascii.Error, ValueError) as err:
        log.error(f"Line {line_num}: Invalid BASE64 sample data in '{line}'")
        raise ValueError(f"Line {line_num}: Invalid BASE64 sample data in '{line}'") from err

    expected_bytes = channel_count * 2
    if len(raw) != expected_bytes:
        log.error(f"Line {line_num}: Expected {expected_bytes} decoded bytes, got {len(raw)} in '{line}'")
        raise ValueError(f"Line {line_num}: Expected {expected_bytes} decoded bytes in '{line}'")

    vals = np.frombuffer(raw, dtype=np.dtype("<u2"), count=channel_count)
    return vals.astype(np.float64)


def _parse_temp_base64_payload(payload: str, line_num: int, tc_count: int, log: logging.Logger, ) -> np.ndarray:
    """Decodes a Base64-encoded int16 temperature payload in 1/8 °C units.

    Args:
        payload (str): Base64 string after '#T;'.
        line_num (int): 1-based line number for error reporting.
        tc_count (int): Number of thermocouple channels to unpack.
        log (logging.Logger): Logger instance for diagnostics.

    Returns:
        np.ndarray: 1D float64 array of temperatures in °C.
    """
    token = payload.strip()
    try:
        raw = base64.b64decode(token, validate=True)
    except (binascii.Error, ValueError) as err:
        log.error(f"Line {line_num}: Invalid BASE64 temperature data '{payload}'")
        raise ValueError(f"Line {line_num}: Invalid BASE64 temperature data") from err

    expected_bytes = tc_count * 2
    if len(raw) != expected_bytes:
        log.error(f"Line {line_num}: Expected {expected_bytes} decoded bytes for #T, got {len(raw)}")
        raise ValueError(f"Line {line_num}: Expected {expected_bytes} decoded bytes for #T")

    eighths = np.frombuffer(raw, dtype=np.dtype("<i2"), count=tc_count)
    return eighths.astype(np.float64) / 8.0


def _assemble_notes(notes_parts: list[str]) -> str:
    """Assembles Note0..Note3 segments into a single metadata note string.

    Args:
        notes_parts (list[str]): Ordered list of four note strings.

    Returns:
        str: Combined note text with redundant whitespace trimmed.
    """
    non_empty = [part.strip() for part in notes_parts if part.strip()]
    return " ".join(non_empty)


def _looks_like_encoded_sample(line: str, data_format: str, channel_count: int) -> bool:
    """Heuristically detects an ADC payload line when a block header was missed.

    Args:
        line (str): Stripped line without CR/LF.
        data_format (str): Active ADC format ('DEC', 'HEX', or 'BASE64').
        channel_count (int): Expected number of ADC channels.

    Returns:
        bool: True if the line matches the expected encoded payload shape.
    """
    token = line.strip()
    if data_format == "HEX":
        return len(token) == channel_count * 4 and all(c in "0123456789abcdefABCDEF" for c in token)
    if data_format == "BASE64":
        expected_len = ((channel_count * 2 + 2) // 3) * 4
        return len(token) == expected_len and ";" not in token
    return False


def _is_channel_header_line(line: str) -> bool:
    """Checks whether a line is the ADC column header delimiter ending the file header.

    Args:
        line (str): Stripped line without CR/LF.

    Returns:
        bool: True if the line declares ADC column headers (e.g. 'ADC1;ADC2;ADC3;ADC4').
    """
    tokens = [token.strip() for token in line.split(";") if token.strip()]
    return len(tokens) >= 2 and all(token.startswith("ADC") for token in tokens)


def parse_measurement_header(lines: list[str], logger: logging.Logger | None = None, channel_config: ChannelConfig | None = None, ) -> tuple[UTTAMetaData, str, float, int]:
    """Parses the *.umf header up to and including the ADC column header line.

    Args:
        lines (list[str]): All lines of a *.umf measurement file.
        logger (logging.Logger | None): Logger for common logging. Defaults to None.
        channel_config (ChannelConfig | None): Channel layout configuration. Defaults to ChannelConfig().

    Returns:
        tuple[UTTAMetaData, str, float, int]:
            meta (UTTAMetaData): Populated metadata container.
            data_format (str): Declared ADC data format ('DEC', 'HEX', or 'BASE64').
            temp_divider (float): Legacy thermocouple scaling divider derived from FileVersion.
            body_start_idx (int): Index in `lines` where measurement body records begin.
    """
    log = logger or logging.getLogger("uTTA_Studio.import")
    cfg = channel_config or ChannelConfig()
    meta = UTTAMetaData()
    meta.UseableChannels = cfg.diode_count

    if not lines:
        return meta, "DEC", 1.0, 0

    first_cells = lines[0].rstrip("\r\n").split(";")
    umf_fileversion = float(str(first_cells[1])) if len(first_cells) > 1 else 0.0
    log.info(f"File Version: {umf_fileversion:.1f}")

    if umf_fileversion >= 3.3:      # Scaling to fix miscalculated thermocouple scaling in older file versions
        temp_divider = 1.0
    elif umf_fileversion >= 3.2:
        temp_divider = 4.0
    else:
        temp_divider = 8.0

    data_format = "DEC"
    notes_parts = ["", "", "", ""]
    body_start_idx = len(lines)

    for idx, raw_line in enumerate(lines):
        line = raw_line.rstrip("\r\n")
        if not line:
            continue

        if _is_channel_header_line(line):
            body_start_idx = idx + 1
            break

        cells = line.split(";")
        first_cell = cells[0].strip()

        match first_cell:
            case "Format":
                if len(cells) > 1 and cells[1].strip():
                    fmt = cells[1].strip().upper()
                    if fmt not in ("DEC", "HEX", "BASE64"):
                        raise ValueError(f"Line {idx + 1}: Unsupported Format '{cells[1]}'")
                    data_format = fmt
                    meta.Measurement["Format"] = data_format
                    log.info(f"ADC Data Format: {data_format}")

            case "Note0" | "Note1" | "Note2" | "Note3":
                note_idx = int(first_cell[-1])
                notes_parts[note_idx] = cells[1] if len(cells) > 1 else ""

            case "Samples/Decade":
                if len(cells) > 1 and cells[1].strip().isnumeric():
                    meta.SamplesPerDecade = int(cells[1].strip())

            case "FileVersion":
                meta.FileVersion = str(cells[1]).strip() if len(cells) > 1 else ""

            case "Device":
                meta.DeviceInfo["DeviceVersion"] = str(cells[1]).strip() if len(cells) > 1 else ""

            case "StartTime":
                meta.Measurement["StartTime"] = str(cells[1]).strip() if len(cells) > 1 else ""

            case "StartDate":
                meta.Measurement["StartDate"] = str(cells[1]).strip() if len(cells) > 1 else ""
                log.info(
                    f"Measurement Started {meta.Measurement.get('StartDate', '')} "
                    f"{meta.Measurement.get('StartTime', '')}"
                )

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
                    log.info(
                        f"TIMING:   Preheating:    {meta.TPreheat / 60:>7.2f}Min ; "
                        f"Heating:  {meta.THeating / 60:>7.2f}Min ; "
                        f"Cooling:  {meta.TCooling / 60:>7.2f}Min"
                    )

            case _:
                log.info(f"Skipped header line: {line}")

    combined_notes = _assemble_notes(notes_parts)
    meta.Measurement["Notes"] = combined_notes

    return meta, data_format, temp_divider, body_start_idx


def parse_measurement_body(lines: list[str], start_idx: int, meta: UTTAMetaData, data_format: str = "DEC", 
                           temp_divider: float = 1.0, flag_raw_value_mode: int = 0, logger: logging.Logger | None = None, 
                           channel_config: ChannelConfig | None = None, ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Parses measurement blocks, temperatures, and footer metadata starting at `start_idx`.

    Args:
        lines (list[str]): All lines of a *.umf measurement file.
        start_idx (int): Index in `lines` where measurement body records begin.
        meta (UTTAMetaData): Metadata object populated by `parse_measurement_header`.
        data_format (str): Active ADC payload format ('DEC', 'HEX', or 'BASE64').
        temp_divider (float): Legacy thermocouple scaling divider.
        flag_raw_value_mode (int): Set to 1 to return unscaled ADC counts. Defaults to 0.
        logger (logging.Logger | None): Logger for common logging. Defaults to None.
        channel_config (ChannelConfig | None): Channel layout configuration. Defaults to ChannelConfig().

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray]:
            timebase_total (np.ndarray): Calculated sample time for each sample.
            adc (np.ndarray): Scaled or unscaled values of each ADC channel.
            temp (np.ndarray): All temperature samples of thermocouple channels.
    """
    log = logger or logging.getLogger("uTTA_Studio.import")
    cfg = channel_config or ChannelConfig()
    adc_ch_count = cfg.adc_channel_count
    tc_count = cfg.thermocouple_count

    body_lines = lines[start_idx:]
    num_body_lines = len(body_lines)
    max_adc_samples = max(1, num_body_lines * 4)

    adc = np.zeros((adc_ch_count, max_adc_samples), dtype=np.float64)
    temp = np.zeros((tc_count, max(1, num_body_lines)), dtype=np.float64)
    pga = np.zeros((max_adc_samples,), dtype=np.int16)
    block_no = np.zeros((max_adc_samples,), dtype=np.int16)

    adc_idx = 0
    temp_idx = 0
    pga_now = 0
    last_block_no = 0
    block_count = 0
    remaining_block_samples = 0
    active_format = data_format.upper()

    for offset, raw_line in enumerate(body_lines):
        line_num = start_idx + offset + 1
        line = raw_line.rstrip("\r\n")
        if not line:
            continue

        if remaining_block_samples > 0:
            stripped = line.strip()
            if (stripped.startswith(("#B;", "#BlockNo;", "Cooling Start Block", "Total Blocks"))
                or stripped in ("#B", "#BlockNo")):
                log.warning(f"Line {line_num}: Block {last_block_no} ended early with "
                            f"{remaining_block_samples} missing {active_format} samples.")
                remaining_block_samples = 0
            elif stripped.startswith(("#P;", "#PGA;")):
                parts = stripped.split(";")
                if len(parts) > 1 and parts[1].strip().isnumeric():
                    pga_now = int(parts[1].strip())
                continue
            elif stripped.startswith(("#T;", "#TEMP;")):
                parts = stripped.split(";")
                if active_format == "BASE64":
                    payload = parts[1].strip() if len(parts) > 1 else ""
                    if payload:
                        temp[:, temp_idx] = _parse_temp_base64_payload(payload, line_num, tc_count, log)
                        temp_idx += 1
                    else:
                        log.error(f"Line {line_num}: Missing BASE64 payload for #TEMP record")
                else:
                    non_empty_cells = [c.strip() for c in parts[1:] if c.strip() != ""]
                    if len(non_empty_cells) >= tc_count:
                        try:
                            for ch_i in range(tc_count):
                                temp[ch_i, temp_idx] = float(non_empty_cells[ch_i]) / temp_divider
                            temp_idx += 1
                        except ValueError:
                            log.error(f"Line {line_num}: Non-numeric temperature values in '{line}'")
                    else:
                        log.error(f"Line {line_num}: Insufficient columns for #TEMP record")
            else:
                if active_format == "HEX":
                    vals = _parse_hex4_sample_line(line, line_num, adc_ch_count, log)
                elif active_format == "BASE64":
                    vals = _parse_base64_sample_line(line, line_num, adc_ch_count, log)
                else:
                    vals = _parse_dec_sample_line(line, line_num, adc_ch_count, log)

                adc[:, adc_idx] = vals
                pga[adc_idx] = pga_now
                block_no[adc_idx] = last_block_no
                adc_idx += 1
                remaining_block_samples -= 1
                continue


        cells = line.split(";")
        first_cell = cells[0].strip()

        match first_cell:
            case "#B" | "#BlockNo":
                if len(cells) > 1 and cells[1].strip().isnumeric():
                    last_block_no = int(cells[1].strip())
                    block_count += 1
                else:
                    log.error(f"Line {line_num}: Corrupted block number format '{line}'")
                remaining_block_samples = meta.SamplesPerDecade if meta.SamplesPerDecade > 0 else 250

            case "#P" | "#PGA":
                if len(cells) > 1 and cells[1].strip().isnumeric():
                    pga_now = int(cells[1].strip())
                else:
                    log.error(f"Line {line_num}: Corrupted PGA value '{line}'")

            case "#T" | "#TEMP":
                non_empty_cells = [c.strip() for c in cells[1:] if c.strip() != ""]
                if len(non_empty_cells) == 1 and active_format == "BASE64":
                    temp[:, temp_idx] = _parse_temp_base64_payload(non_empty_cells[0], line_num, tc_count, log)
                    temp_idx += 1
                elif len(non_empty_cells) >= tc_count:
                    try:
                        for ch_i in range(tc_count):
                            temp[ch_i, temp_idx] = float(non_empty_cells[ch_i]) / temp_divider
                        temp_idx += 1
                    except ValueError:
                        log.error(f"Line {line_num}: Non-numeric temperature values in '{line}'")
                else:
                    log.error(f"Line {line_num}: Insufficient columns for #TEMP record")

            case "Cooling Start Block":
                if len(cells) > 1:
                    meta.CoolingStartBlock = int(cells[1]) + 1

            case "Total Blocks":
                if len(cells) > 1:
                    meta.TotalBlocks = int(cells[1])
                    log.info(
                        f"BLOCKS:   Cool start block:  {meta.CoolingStartBlock}    ; "
                        f"Total:        {meta.TotalBlocks}"
                    )
                    if meta.CoolingStartBlock > meta.TotalBlocks:
                        meta.CoolingStartBlock = meta.TotalBlocks
                        meta.FlagTSPCalibrationFile = True

            case _:
                if _looks_like_encoded_sample(line, active_format, adc_ch_count):
                    log.warning(
                        f"Line {line_num}: Sample encountered outside active block (last_block={last_block_no})."
                    )
                else:
                    log.info(f"Skipped line: {line}")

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
    return timebase_total, adc, temp


def read_measurement_header(filename: str, logger: logging.Logger | None = None, channel_config: ChannelConfig | None = None, ) -> UTTAMetaData:
    """Reads only the header metadata of a *.umf measurement file.

    Args:
        filename (str): File path to the *.umf file including the extension.
        logger (logging.Logger | None): Logger for common logging. Defaults to None.
        channel_config (ChannelConfig | None): Channel layout configuration. Defaults to ChannelConfig().

    Returns:
        UTTAMetaData: Parsed metadata container.
    """
    log = logger or logging.getLogger("uTTA_Studio.import")
    path = Path(filename)
    if not path.is_file():
        log.error(f"Measurement file not found: {path}")
        return UTTAMetaData()

    with open(path, "r", encoding="utf-8") as fil:
        lines = fil.readlines()

    meta, _, _, _ = parse_measurement_header(lines=lines, logger=log, channel_config=channel_config)
    return meta


def read_measurement_file(filename: str, flag_raw_value_mode: int = 0, logger: logging.Logger | None = None, 
                          channel_config: ChannelConfig | None = None, ) -> tuple[np.ndarray, np.ndarray, np.ndarray, UTTAMetaData]:
    """Imports a *.umf measurement file supporting DEC, HEX, and BASE64 ADC blocks.

    Args:
        filename (str): File path to the *.umf file including the extension.
        flag_raw_value_mode (int): Set to 1 to output unscaled ADC values. Defaults to 0.
        logger (logging.Logger | None): Logger for common logging. Defaults to None.
        channel_config (ChannelConfig | None): Channel layout configuration. Defaults to ChannelConfig().

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray, UTTAMetaData]:
            timebase_total (np.ndarray): Calculated sample time for each sample.
            adc (np.ndarray): Scaled or unscaled values of each ADC channel.
            temp (np.ndarray): All temperature samples of thermocouple channels.
            meta_data (UTTAMetaData): Metadata related to the measurement.
    """
    log = logger or logging.getLogger("uTTA_Studio.import")
    cfg = channel_config or ChannelConfig()

    path = Path(filename)
    if not path.is_file():
        log.error(f"Measurement file not found: {path}")
        return np.array([]), np.zeros((cfg.adc_channel_count, 0)), np.zeros((cfg.thermocouple_count, 0)), UTTAMetaData()

    with open(path, "r", encoding="utf-8") as fil:
        lines = fil.readlines()

    if not lines:
        return (
            np.empty((1, 1)),
            np.empty((cfg.adc_channel_count, 1)),
            np.empty((cfg.thermocouple_count, 1)),
            UTTAMetaData(),
        )

    meta, data_format, temp_divider, body_start_idx = parse_measurement_header(
        lines=lines,
        logger=log,
        channel_config=cfg,
    )


    # return (
    #         np.empty((1, 1)),
    #         np.empty((cfg.adc_channel_count, 1)),
    #         np.empty((cfg.thermocouple_count, 1)),
    #         UTTAMetaData(),
    #     )
    timebase_total, adc, temp = parse_measurement_body(
        lines=lines,
        start_idx=body_start_idx,
        meta=meta,
        data_format=data_format,
        temp_divider=temp_divider,
        flag_raw_value_mode=flag_raw_value_mode,
        logger=log,
        channel_config=cfg,
    )
    return timebase_total, adc, temp, meta


def _scale_adc_channels(adc_raw: np.ndarray, pga: np.ndarray, meta: UTTAMetaData, ) -> np.ndarray:
    """Scales raw ADC channels into physical units using ChannelConfig.

    Args:
        adc_raw (np.ndarray): Raw ADC counts array of shape `(adc_channel_count, num_samples)`.
        pga (np.ndarray): Per-sample PGA selector values for channel 0.
        meta (UTTAMetaData): Parsed measurement metadata containing calibration parameters.

    Returns:
        np.ndarray: Scaled physical values matching `adc_raw.shape`.
    """
    scaled = np.empty_like(adc_raw, dtype=np.float64)

    channel_config = ChannelConfig()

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
    for ch_idx in channel_config.monitor_diode_indices:
        if ch_idx >= channel_config.diode_count or ch_idx >= adc_raw.shape[0]:
            continue
        pa_cal = _require_cal_entry(meta, f"PA_{ch_idx}0")
        diff_cal = _require_cal_entry(meta, f"DIFF{ch_idx}")
        scaled[ch_idx, :] = AdcChannelCalibration.scale_signal_chain(
            adc_counts=adc_raw[ch_idx, :],
            pa_cal=pa_cal,
            diff_cal=diff_cal,
            v_offset=v_off1,
        )

    current_start = channel_config.diode_count
    for cur_idx in channel_config.current_indices:
        row_idx = current_start + cur_idx
        if row_idx >= adc_raw.shape[0]:
            continue
        cal_key = "ADC_I" if cur_idx == 0 else f"ADC_I{cur_idx}"
        adc_i_cal = _require_cal_entry(meta, cal_key)
        scaled[row_idx, :] = adc_i_cal.scale_current_channel(adc_raw[row_idx, :])

    return scaled


def _require_cal_entry(meta: UTTAMetaData, channel_key: str) -> AdcChannelCalibration:
    """Fetches a required calibration entry from metadata or raises ValueError.

    Args:
        meta (UTTAMetaData): Measurement metadata container.
        channel_key (str): Calibration key name (e.g., 'PA_00', 'DIFF0', 'ADC_I').

    Returns:
        AdcChannelCalibration: Matching calibration instance.
    """
    if channel_key not in meta.CalData:
        raise ValueError(f"Missing required calibration factor '{channel_key}' in measurement metadata.")
    return meta.CalData[channel_key]


def _create_timebase_for_measurement(meta: UTTAMetaData) -> np.ndarray:
    """Generates the timebase for the whole measurement.

    Args:
        meta (UTTAMetaData): Dataclass containing measurement timing metadata.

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
    """Validates that all required keys are present in the metadata dictionaries.

    Args:
        meta_data (UTTAMetaData): Generated metadata structure to check.
    """
    required_measurement_keys = ["StartTime", "StartDate"]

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
