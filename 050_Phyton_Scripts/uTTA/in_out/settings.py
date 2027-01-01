#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    settings.py
Description:    INI configuration loading and saving helpers for processing settings.

Author:         wtronics
Date:           12.12.2026
Version:        $VERSION$
"""

import configparser
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from utils.file_helpers import resolve_ini_path


@dataclass
class CoolingSettings:
    """Single source of truth for cooling curve and start-transient parameters.

    Attributes:
        cooling_start_idx_max_trsh (int): Maximum allowed cooling start sample index.
        zero_current_detection_mode (str): Detection mode ('Minimum' or 'Ratio').
        zero_current_detection_ratio (float): Threshold ratio `(I_max - I_min) * ratio`.
        interp_t_start (float): Start time of the sqrt(t) interpolation window in seconds.
        interp_t_end (float): End time of the sqrt(t) interpolation window in seconds.
        interp_avg_half_width (int): Half-width in samples around start/end for averaging.
        cth_si (float): Specific thermal capacity of silicon in J/(kg*K).
        rho_si (float): Mass density of silicon in kg/m³.
        kappa_si (float): Thermal conductivity of silicon in W/(m*K).
    """
    cooling_start_idx_max_trsh: int = 150
    zero_current_detection_mode: str = "Minimum"
    zero_current_detection_ratio: float = 0.312
    interp_t_start: float = 0.00010
    interp_t_end: float = 0.00020
    interp_avg_half_width: int = 3
    cth_si: float = 700.0
    rho_si: float = 2330.0
    kappa_si: float = 148.0


@dataclass
class ProcessingSettings:
    """Central settings container for processing, materials, export, deconvolution, and structure function.

    Attributes:
        max_delta_t_start_end (float): Maximum allowed temperature drift between start and end in K.
        cooling (CoolingSettings): Cooling curve and start-interpolation parameters.
        export_zth_samples_decade (int): Number of exported Zth samples per logarithmic decade.
        export_tdim_reduce_time (float): Time threshold in seconds for TDIM data reduction.
        export_tdim_max_points (int): Maximum number of data points exported to TDIM format.
        pyrth_deconv_mode (str): PyRth deconvolution mode ('bayesian', 'fourier', 'lasso', 'adaptive').
        pyrth_log_time_size (int): Number of points on the log-time grid used in PyRth.
        pyrth_bay_steps (int): Iteration count for PyRth Bayesian deconvolution.
        pyrth_filter_name (str): Window filter name for PyRth Fourier deconvolution.
        pyrth_filter_range (float): Filter cutoff range parameter for PyRth Fourier deconvolution.
        pyrth_lasso_alpha (float): Regularization alpha for PyRth LASSO/adaptive deconvolution.
        pyrth_lasso_cv_folds (int): Cross-validation folds for PyRth LASSO deconvolution.
        pyrth_struc_method (str): Cauer transformation method ('sobhy', 'lanczos', 'boor_golub', 'khatwani', 'polylong').
        pyrth_struc_stages (int): Number of Foster/Cauer stages generated for the structure function.
    """
    max_delta_t_start_end: float = 1.0
    cooling: CoolingSettings = field(default_factory=CoolingSettings)
    export_zth_samples_decade: int = 10
    export_tdim_reduce_time: float = 100.0
    export_tdim_max_points: int = 49999
    pyrth_deconv_mode: str = "bayesian"
    pyrth_log_time_size: int = 250
    pyrth_bay_steps: int = 1000
    pyrth_filter_name: str = "hann"
    pyrth_filter_range: float = 0.60
    pyrth_lasso_alpha: float = 1e-4
    pyrth_lasso_cv_folds: int = 1
    pyrth_struc_method: str = "sobhy"
    pyrth_struc_stages: int = 120


# Mapping entries: (section, ini_key, owner_role, attr_name, cast_type)
# owner_role is "root" for ProcessingSettings or "cooling" for ProcessingSettings.cooling
_SETTINGS_MAP: list[tuple[str, str, str, str, type]] = [
    ("Settings", "MaxDeltaT_StartEnd", "root", "max_delta_t_start_end", float),
    ("Settings", "CoolingStartIndexMaxTrsh", "cooling", "cooling_start_idx_max_trsh", int),
    ("Settings", "ZeroCurrentDetectionMode", "cooling", "zero_current_detection_mode", str),
    ("Settings", "ZeroCurrentDetectionRatio", "cooling", "zero_current_detection_ratio", float),
    ("Interpolation", "AvgHalfWidth", "cooling", "interp_avg_half_width", int),
    ("Interpolation", "Tstart", "cooling", "interp_t_start", float),
    ("Interpolation", "Tend", "cooling", "interp_t_end", float),
    ("Materials", "Cth_Si", "cooling", "cth_si", float),
    ("Materials", "rho_Si", "cooling", "rho_si", float),
    ("Materials", "kappa_SI", "cooling", "kappa_si", float),
    ("Export", "Zth_SamplesDecade", "root", "export_zth_samples_decade", int),
    ("Export", "TDIM_MaxSamples", "root", "export_tdim_max_points", int),
    ("Export", "TDIM_ReduceTime", "root", "export_tdim_reduce_time", float),
    ("Deconvolution_PyRth", "Mode", "root", "pyrth_deconv_mode", str),
    ("Deconvolution_PyRth", "LogTimeSize", "root", "pyrth_log_time_size", int),
    ("Deconvolution_PyRth", "BaySteps", "root", "pyrth_bay_steps", int),
    ("Deconvolution_PyRth", "FilterName", "root", "pyrth_filter_name", str),
    ("Deconvolution_PyRth", "FilterRange", "root", "pyrth_filter_range", float),
    ("Deconvolution_PyRth", "LassoAlpha", "root", "pyrth_lasso_alpha", float),
    ("Deconvolution_PyRth", "LassoCvFolds", "root", "pyrth_lasso_cv_folds", int),
    ("StructureFunction_PyRth", "StrucMethod", "root", "pyrth_struc_method", str),
    ("StructureFunction_PyRth", "StrucStages", "root", "pyrth_struc_stages", int),
]


def _resolve_target_obj(settings: ProcessingSettings, owner_role: str) -> Any:
    """Returns the dataclass instance holding the target setting attribute.

    Args:
        settings (ProcessingSettings): Root processing settings instance.
        owner_role (str): Target holder key ("root" or "cooling").

    Returns:
        Any: Either `settings` or `settings.cooling`.
    """
    # Route nested cooling settings to the CoolingSettings sub-dataclass
    return settings.cooling if owner_role == "cooling" else settings


def _get_default_value(target_obj: Any, attr_name: str) -> Any:
    """Reads the dataclass field default value directly from type metadata.

    Args:
        target_obj (Any): Dataclass instance owning `attr_name`.
        attr_name (str): Field name on `target_obj`.

    Returns:
        Any: Configured default value for the field.
    """
    for f in fields(target_obj):
        if f.name == attr_name:
            return f.default
    raise AttributeError(f"Unknown settings field '{attr_name}' on {type(target_obj).__name__}")


def load_processing_settings(settings: ProcessingSettings, gui_name: str | Path) -> ProcessingSettings:
    """Loads processing settings from an INI file into a `ProcessingSettings` instance.

    Args:
        settings (ProcessingSettings): Settings object updated in place from the INI file.
        gui_name (str | Path): Path or name used to resolve the matching `.ini` file.

    Returns:
        ProcessingSettings: The updated `ProcessingSettings` instance.
    """
    ini_path = resolve_ini_path(gui_name)
    if not ini_path.is_file():
        return settings

    config = configparser.ConfigParser()
    config.optionxform = str  # type: ignore[assignment]
    with open(ini_path, "r", encoding="utf-8") as cal_file:
        config.read_file(cal_file)

    for section, key, owner_role, attr_name, cast_type in _SETTINGS_MAP:
        target_obj = _resolve_target_obj(settings, owner_role)
        default_val = _get_default_value(target_obj, attr_name)
        raw_val = config.get(section, key, fallback=str(default_val))
        try:
            # Cast string value to target field type
            value = cast_type(raw_val)
        except (ValueError, TypeError):
            value = default_val
        setattr(target_obj, attr_name, value)

    return settings


def save_processing_settings(settings: ProcessingSettings, gui_name: str | Path) -> None:
    """Saves values from a `ProcessingSettings` instance into a matching `.ini` file.

    Args:
        settings (ProcessingSettings): Source settings instance to persist.
        gui_name (str | Path): Path or name used to resolve the matching `.ini` file.
    """
    ini_path = resolve_ini_path(gui_name)
    config = configparser.ConfigParser()
    config.optionxform = str  # type: ignore[assignment]

    for section, key, owner_role, attr_name, _ in _SETTINGS_MAP:
        target_obj = _resolve_target_obj(settings, owner_role)
        default_val = _get_default_value(target_obj, attr_name)
        if not config.has_section(section):
            config.add_section(section)
        value = getattr(target_obj, attr_name, default_val)
        config.set(section, key, str(value))

    # Ensure target directory exists before writing
    ini_path.parent.mkdir(parents=True, exist_ok=True)
    with open(ini_path, "w", encoding="utf-8") as configfile:
        config.write(configfile)
