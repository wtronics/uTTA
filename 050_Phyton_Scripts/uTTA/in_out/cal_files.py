#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    cal_files.py
Description:    Calibration data parsing utilities for uTTA measurements.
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
import numpy as np
import configparser
import logging
from typing import Any
from tkinter import messagebox
from core.models import TspSensorCalibration, AdcChannelCalibration, UTTAMetaData


def read_calfile2dict(filename: str) -> tuple[dict[str, AdcChannelCalibration], dict[str, Any], dict[str,TspSensorCalibration]]:
    """Imports a uTTA calibration file (*.ucf) into dictionaries.
    Dictionaries for:
        - uTTA Device Calibration Data
        - uTTA Device Meta Data
        - TSP Calibration data from a Junction under Test (JUT)
        - Thermocouple calibration data (mostly not used)

    Args:
        filename (str): Path to the uTTA calibration file.

    Returns:
        tuple[dict[str, AdcChannelCalibration], dict[str, Any], dict[str, Any], dict[str, Any]]:
            utta_cal_data (dict[str, AdcChannelCalibration]): Device channel calibration factors.
            utta_dev_meta_data (dict[str, Any]): Device metadata.
            utta_tsp_cal (dict[str,TspSensorCalibration]): Junction under test TSP calibration data.
    """
    print("Reading calibration values from file: " + filename)
    config = configparser.ConfigParser()
    config.optionxform = str  # type: ignore # set configparser to Case-Sensitive

    with open(filename, "r", encoding="utf-8") as cal_file:
        config.read_file(cal_file)

    utta_cal_data: dict[str, AdcChannelCalibration] = {}
    utta_dev_meta_data: dict[str, Any] = {}
    utta_tsp_cal: dict[str, TspSensorCalibration] = {}

    for sect in config.sections():
        match sect:
            case s if s.startswith("$CHAN_"):
                utta_tsp_cal[str(sect)] = TspSensorCalibration.from_dict(sect, dict(config[str(sect)]))
            case "DEVICE_INFO":
                utta_dev_meta_data["DEVICE_INFO"] = dict(config["DEVICE_INFO"])
            case s if s.startswith(("DIFF", "DAC_", "PA_", "ADC_I")):
                utta_cal_data[str(sect)] = AdcChannelCalibration.from_dict(sect, dict(config[str(sect)]))
            case _:
                utta_dev_meta_data[sect] = dict(config[str(sect)])

    return utta_cal_data, utta_dev_meta_data, utta_tsp_cal


def write_tsp_cal_to_file(filename: str, tsp_cal: dict[str, TspSensorCalibration]) -> None:
    """Writes TSP calibration data to a uTTA calibration file (*.ucf).

    Args:
        filename (str): Path to the uTTA calibration file.
        tsp_cal (dict[str, Any]): Dictionary of TSP calibration data.
    """
    print(f"Writing calibration values to file: {filename}")

    config = configparser.ConfigParser()
    config.optionxform = str  # type: ignore # set configparser to Case-Sensitive

    with open(filename, "r", encoding="utf-8") as cal_file:
        config.read_file(cal_file)

    for tsp_name, tsp in tsp_cal.items():
        print(tsp)

        chan_tsp_name = f"$CHAN_{tsp_name}"

        if config.has_section(chan_tsp_name):
            msgbox_ret = messagebox.askquestion("Existing Calibration",
                                                f"The channel '{tsp_name}' already exists.\n"
                                                "Do you wish to overwrite existing values?",
                                                icon="warning")
            if msgbox_ret == "yes":

                _, config[chan_tsp_name] = tsp.to_dict()

        else:
            config.add_section(chan_tsp_name)
            _, config[chan_tsp_name] = tsp.to_dict()


        # save to a file
        with open(filename, "w", encoding="utf-8") as configfile:
            config.write(configfile)
