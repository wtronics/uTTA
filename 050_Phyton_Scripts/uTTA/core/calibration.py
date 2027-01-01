#!/usr/bin/env python3
# -*- coding: utf-8 -*-
 
"""
Module Name:    calibration.py
Description:    Routines for processing data related to the calibration

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           30.11.2026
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
import logging
import numpy as np


@dataclass
class TspCalibrationInterpData:
    """Interpolated time-series container used during TSP calibration analysis.

    Attributes:
        time_interp (np.ndarray): Common interpolated timebase in seconds.
        adc_interp (np.ndarray): ADC channel values interpolated onto `time_interp`.
        tc_interp (np.ndarray): Thermocouple temperatures interpolated onto `time_interp`.
    """
    time_interp: np.ndarray = field(default_factory=lambda: np.array([]))
    udiode_interp: np.ndarray = field(default_factory=lambda: np.array([]))
    tc_interp: np.ndarray = field(default_factory=lambda: np.array([]))

    @classmethod
    def from_measurement(cls, timebase: np.ndarray, udiode: np.ndarray, tc: np.ndarray, logger: logging.Logger | None = None,) -> "TspCalibrationInterpData":
        """Interpolates ADC and thermocouple channels onto a common timebase.

        Args:
            time_full (np.ndarray): Full measurement timebase in seconds.
            udiode_full (np.ndarray): Scaled diode voltage array across channels.
            tc (np.ndarray): Measured thermocouple temperature array.
            logger (logging.Logger | None): Optional logger instance. Defaults to None.

        Returns:
            TspCalibrationInterpData: Container with interpolated timebase, ADC, and TC data.
        """
        log = logger or logging.getLogger("uTTA_Studio.calibration")

        if len(timebase) == 0 or len(udiode) == 0 or len(tc) == 0:
            # Return empty arrays when measurement or channel data is missing
            return cls()

        t_end = float(timebase[-1])
        if t_end <= 0.0:
            return cls()

        log.debug(f"Number of temperature samples: {len(tc[0])}, "
                  f"Duration of measurement: {t_end} = {len(tc[0]) / t_end} Samples/Second")

        # Build uniform time grid with 1-second step resolution
        timebase_int = np.linspace(0.0, stop=t_end, num=int(t_end) + 1)

        num_adc = len(udiode)
        udiode_int = np.zeros((num_adc, len(timebase_int)), dtype=np.float32)
        for ch_idx in range(num_adc):
            udiode_int[ch_idx, :] = np.interp(timebase_int, timebase, udiode[ch_idx, :])

        num_tc = len(tc)
        timebase_tc = np.linspace(start=0.0, stop=t_end, num=len(tc[0]))
        tc_int = np.zeros((num_tc, len(timebase_int)), dtype=np.float32)
        for ch_idx in range(num_tc):
            tc_int[ch_idx, :] = np.interp(timebase_int, timebase_tc, tc[ch_idx, :])

        return cls(time_interp=timebase_int, udiode_interp=udiode_int, tc_interp=tc_int,)

def interpolate_to_common_timebase(
    time_full: np.ndarray,
    udiode_full: np.ndarray,
    tc: np.ndarray,
    flag_import_successful: bool = True,
    logger: logging.Logger | None = None,
) -> TspCalibrationInterpData:
    """Interpolates measurement ADC and thermocouple data onto a common timebase.

    Args:
        time_full (np.ndarray): Full measurement timebase in seconds.
        udiode_full (np.ndarray): Scaled diode voltage array across channels.
        tc (np.ndarray): Measured thermocouple temperature array.
        flag_import_successful (bool): Guards interpolation when import failed. Defaults to True.
        logger (logging.Logger | None): Optional logger instance. Defaults to None.

    Returns:
        TspCalibrationInterpData: Interpolated timebase, ADC, and TC arrays.
    """
    if not flag_import_successful:
        return TspCalibrationInterpData()

    # Delegate construction to the dataclass factory method
    return TspCalibrationInterpData.from_measurement(
        timebase=time_full,
        udiode=udiode_full,
        tc=tc,
        logger=logger,
    )

def find_static_states(indata:list|np.ndarray, threshold: float=0.01, min_length: int=5):
    """ Detects static areas within a numpy-array where values stay within a certain threshold and have a minimum length.
    Search is done by iterating through the array and checking over the whole length of 'min_length'. As soon as a matching area is found the search is continioued with an offset of half the min_length width.

    Args:
        indata (numpy.ndarray): Input data array
        threshold (float): Maximum absolute difference between values of the range.
        min_length (int): Minimum amount of consecutive values which must be within the threshold.

    Returns:
        list: a list of tuples which represent the start and end points of each area.
    """
    ranges = []

    end_idx =int(min_length)
    in_len = len(indata)

    while end_idx < in_len-min_length-1:
        start_idx = max(0, end_idx - min_length)
        comp_arr = indata[start_idx: end_idx]
        arr_pp = max(comp_arr) - min(comp_arr)
        
        if arr_pp <= threshold:
            ranges.append((start_idx, end_idx))
            # Advance by half the minimum steady state window width. This makes sure there is enough overlap to merge these windows later.
            end_idx += int(min_length/2)        
        else:
            end_idx +=1
    return ranges
