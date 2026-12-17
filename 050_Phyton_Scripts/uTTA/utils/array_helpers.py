#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    uTTA_data_export.py
Description:    uTTA Data exporting utilities.
                This is a collection of export functions for various tasks:
                - Export of raw diode voltages.
                - Generation of t3i-files as intermediate files between uTTA_Postprocess_Measurement_GUI and uTTA_Zth_Comparison_GUI.
                - TDIM-Master measurement files to be directly importable into JESD51-14 TDIM Master Software.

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

import numpy as np
from typing import List

def compress_array(arr: np.ndarray, length: int) -> list[float] | np.ndarray:
    """Compresses a given input array into an array of a specified maximum length.

    If the input array is shorter than the desired length, the original array is returned.
    To compress, the algorithm splits the input array into equal segments and averages each.

    Args:
        arr (np.ndarray): One-dimensional input array to compress.
        length (int): Desired maximum output length.

    Returns:
        list[float] | np.ndarray: Compressed array as a list or original array.

    Raises:
        ValueError: If length is a negative integer.
    """
    if not isinstance(length, int) or length < 0:
        raise ValueError("Input 'length' must be a non-negative integer.")
    if length == 0:
        return []
    if length >= len(arr):
        return list(arr)

    compressed_arr: list[float] = []
    ratio = len(arr) / length

    for i in range(length):
        start_index = int(i * ratio)
        end_index = int((i + 1) * ratio)
        end_index = min(end_index, len(arr))

        segment = arr[start_index:end_index]
        if len(segment) == 0:
            compressed_arr.append(0.0)
        else:
            compressed_arr.append(float(np.mean(segment)))

    return compressed_arr


def compress_curve(timebase: np.ndarray, data: np.ndarray, samples_decade: int) -> np.ndarray:
    """ Compresses measurement data to an array with a selectable number of points per decade.

    Args:
        timebase (np.ndarray): Timebase vector from uTTA data processing.
        data (np.ndarray): Zth curve data array from uTTA data processing.
        samples_decade (int): Target number of samples per decade to export.

    Returns:
        np.ndarray: Matrix where first column is time and subsequent columns are interpolated Zth curves.

    Raises:
        ValueError: If samples_decade is not a positive integer.
    """
    if not isinstance(samples_decade, int) or samples_decade <= 0:
        raise ValueError("Input 'samples_decade' must be a positive integer.")
    if samples_decade >= len(timebase):
        return np.empty((0, 1 + data.shape[0]))

    # Build the basic timebase for one decade. This will be reused and multiplied by the corresponding decade
    sub_timebase = np.power(10.0, np.linspace(0, 1 / samples_decade * (samples_decade - 1), samples_decade))

    time_multiplier = -6.0
    interpol_timebase: List[float] = []
    while True:    # make a little do-while loop...
        timestep = np.power(10.0, time_multiplier)
        segment_timebase = timestep * sub_timebase
        time_multiplier += 1
        interpol_timebase.extend(segment_timebase.tolist())

        if np.max(interpol_timebase) > np.max(timebase):
            break

    filtered_timebase = [tim for tim in interpol_timebase if tim <= np.max(timebase)]

    if filtered_timebase[-1] < np.max(timebase):
        filtered_timebase.append(float(np.max(timebase)))

    arr_width = len(data[:, 0])  # check for the width of the array to do an interpolation for every column
    data_output = np.zeros(shape=(1 + arr_width, len(filtered_timebase)))
    data_output[0, :] = filtered_timebase
    for col in range(1, arr_width + 1):
        data_output[col, :] = np.interp(filtered_timebase, timebase, data[col - 1, :])

    return np.transpose(data_output)


def find_nearest(arr: np.ndarray, value: float) -> np.intp:
    """Finds the index of the element in an array that is closest to a specified value.

    Args:
        arr (np.ndarray): One-dimensional array to search through.
        value (float): Target value to search for.

    Returns:
        np.intp: Index of the array element closest to value.
    """
    idx = (np.abs(arr - value)).argmin()
    return idx

def as_2d_channel_array(arr: np.ndarray, num_channels: int = 1) -> np.ndarray:
    """Ensures a signal array has shape `(channels, samples)` for channel indexing.

    Args:
        arr (np.ndarray): Input 1D or 2D NumPy array.
        num_channels (int): Fallback channel count when `arr` is 1D. Defaults to 1.

    Returns:
        np.ndarray: 2D array with at least `max(1, num_channels)` rows if 1D was given.
    """
    data = np.asarray(arr)
    rows = max(1, num_channels)
    if data.size == 0:
        return np.zeros((rows, 0), dtype=np.float64)
    if data.ndim == 1:
        return np.broadcast_to(data, (rows, data.shape[0]))
    return data