
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    pyrth_adapter.py
Description:    Adapter functions bridging uTTA postprocessing data structures
                with PyRth numerical routines (extrapolation, deconvolution, and
                thermal structure function calculation).

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           14.12.2026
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

from dataclasses import dataclass
import logging
from typing import Any

import numpy as np
from PyRth.transient_scripts import Evaluation
from PyRth.utils import transient_utils as utl
from PyRth.utils.transient_utils import extrapolate_temperature

from core.models import TspCalStatus, TspSensorCalibration

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeconvolutionResult:
    """Container for outputs produced by PyRth deconvolution and structure function calculation.

    Attributes:
        method (str): Normalized deconvolution mode executed by PyRth.
        log_time (np.ndarray): Logarithmic time axis of the evaluated spectrum.
        zth_input (np.ndarray): Input thermal impedance values aligned with ``log_time``.
        time_spec (np.ndarray): Deconvolved time-constant spectrum.
        sum_time_spec (np.ndarray): Cumulative sum of the time-constant spectrum.
        zth_reconstructed (np.ndarray): Reconstructed impedance curve from backward evaluation.
        rth_static (float): Reference static thermal resistance value.
        struc_method (str): Cauer transformation method used for structure function calculation.
        rth_struc (np.ndarray): Cumulative thermal resistance axis of the structure function in K/W.
        cth_cum (np.ndarray): Cumulative thermal capacitance of the structure function in J/K.
        diff_struc (np.ndarray): Differential structure function dCth/dRth in J/(K*W).
        cauer_r (np.ndarray): Discretized Cauer thermal resistance elements in K/W.
        cauer_c (np.ndarray): Discretized Cauer thermal capacitance elements in J/K.
        module (Any): Underlying PyRth ``StructureFunction`` instance for further inspection.
    """

    method: str
    log_time: np.ndarray
    zth_input: np.ndarray
    time_spec: np.ndarray
    sum_time_spec: np.ndarray
    zth_reconstructed: np.ndarray
    rth_static: float
    struc_method: str
    rth_struc: np.ndarray
    cth_cum: np.ndarray
    diff_struc: np.ndarray
    cauer_r: np.ndarray
    cauer_c: np.ndarray
    module: Any


def _normalize_deconv_mode(mode: str) -> str:
    """Normalizes user-facing deconvolution algorithm names to PyRth modes.

    Args:
        mode (str): Requested deconvolution algorithm name.

    Returns:
        str: Canonical mode name supported by PyRth.

    Raises:
        ValueError: If the requested mode is not supported.
    """
    normalized = mode.strip().lower()
    aliases = {
        "fft": "fourier",
        "fourier": "fourier",
        "bayesian": "bayesian",
        "bayes": "bayesian",
        "lasso": "lasso",
        "adaptive": "adaptive",
    }
    if normalized not in aliases:
        valid = ", ".join(sorted({"fourier", "fft", "bayesian", "lasso", "adaptive"}))
        raise ValueError(f"Unsupported deconvolution algorithm '{mode}'. Valid options: {valid}.")
    return aliases[normalized]


def _normalize_struc_method(struc_method: str) -> str:
    """Normalizes user-facing structure function transformation names to PyRth modes.

    Args:
        struc_method (str): Requested Cauer transformation method name.

    Returns:
        str: Canonical structure function method name supported by PyRth.

    Raises:
        ValueError: If the requested structure function method is not supported.
    """
    normalized = struc_method.strip().lower()
    valid_methods = {"sobhy", "lanczos", "boor_golub", "khatwani", "polylong"}
    if normalized not in valid_methods:
        valid = ", ".join(sorted(valid_methods))
        raise ValueError(f"Unsupported structure function method '{struc_method}'. Valid options: {valid}.")
    return normalized


def run_deconvolution_with_pyrth(
    time_cooling: np.ndarray,
    zth_cooling: np.ndarray,
    method: str = "bayesian",
    extra_params: dict[str, Any] | None = None,
) -> DeconvolutionResult:
    """Runs PyRth's standard evaluation pipeline for deconvolution and structure function calculation.

    Args:
        time_cooling (np.ndarray): Cooling time vector in seconds.
        zth_cooling (np.ndarray): Primary cooling thermal impedance vector in K/W.
        method (str): Deconvolution algorithm name (``"bayesian"``, ``"fourier"``/``"fft"``,
            ``"lasso"``, or ``"adaptive"``). Defaults to ``"bayesian"``.
        extra_params (dict[str, Any] | None): Optional PyRth parameter overrides for smoothing,
            padding, filter, Bayesian steps, Lasso settings, or structure function options.
            Defaults to None.

    Returns:
        DeconvolutionResult: Structured deconvolution and structure function outputs.

    Raises:
        ValueError: If input arrays are invalid or empty.
    """
    t_arr = np.asarray(time_cooling, dtype=np.float64).ravel()
    z_arr = np.asarray(zth_cooling, dtype=np.float64).ravel()

    if t_arr.size == 0 or z_arr.size == 0:
        raise ValueError("time_cooling and zth_cooling must not be empty.")
    if t_arr.shape != z_arr.shape:
        raise ValueError(f"Shape mismatch between time_cooling {t_arr.shape} and zth_cooling {z_arr.shape}.")
    if np.any(t_arr <= 0.0):
        raise ValueError("time_cooling must contain strictly positive values.")

    deconv_mode = _normalize_deconv_mode(method)
    raw_struc_method = (extra_params or {}).get("struc_method", "sobhy")
    struc_method = _normalize_struc_method(str(raw_struc_method))

    # Disable internal extrapolation because cooling Zth is already prepared upstream
    params: dict[str, Any] = {
        "input_mode": "impedance",
        "extrapolate": False,
        "calc_struc": True,
        "struc_method": struc_method,
        "save_back_impedance": True,
        "deconv_mode": deconv_mode,
        "data": np.column_stack((t_arr, z_arr)),
    }
    if extra_params:
        params.update(extra_params)
        params["deconv_mode"] = deconv_mode
        params["struc_method"] = struc_method
        params["input_mode"] = "impedance"
        params["extrapolate"] = False

    evaluator = Evaluation()
    module = evaluator.standard_module(params)

    log_time_out = np.asarray(module.log_time_pad, dtype=np.float64)
    zth_interp = np.interp(log_time_out, np.asarray(module.log_time, dtype=np.float64), z_arr)
    time_spec_out = np.asarray(module.time_spec, dtype=np.float64)
    sum_time_spec_out = np.asarray(module.sum_time_spec, dtype=np.float64)

    back_imp = getattr(module, "back_imp", None)
    if back_imp is not None:
        zth_reconstructed = np.asarray(back_imp, dtype=np.float64)
    elif module.log_time_pad is not None and module.time_spec is not None:
        _, reconstructed_imp = utl.time_const_to_imp(module.log_time_pad, module.time_spec)
        zth_reconstructed = np.asarray(reconstructed_imp, dtype=np.float64)
    else:
        zth_reconstructed = sum_time_spec_out.copy()

    rth_static = float(np.max(z_arr))

    # Extract structure function arrays safely via getattr for static type checkers
    rth_struc = np.asarray(getattr(module, "int_cau_res", np.array([])), dtype=np.float64)
    cth_cum = np.asarray(getattr(module, "int_cau_cap", np.array([])), dtype=np.float64)
    diff_struc = np.asarray(getattr(module, "diff_struc", np.array([])), dtype=np.float64)
    cauer_r = np.asarray(getattr(module, "cau_res", np.array([])), dtype=np.float64)
    cauer_c = np.asarray(getattr(module, "cau_cap", np.array([])), dtype=np.float64)

    return DeconvolutionResult(
        method=deconv_mode,
        log_time=log_time_out,
        zth_input=zth_interp,
        time_spec=time_spec_out,
        sum_time_spec=sum_time_spec_out,
        zth_reconstructed=zth_reconstructed,
        rth_static=rth_static,
        struc_method=struc_method,
        rth_struc=rth_struc,
        cth_cum=cth_cum,
        diff_struc=diff_struc,
        cauer_r=cauer_r,
        cauer_c=cauer_c,
        module=module,
    )


@dataclass(frozen=True)
class ExtrapolationResult:
    """Container for outputs produced by PyRth's temperature extrapolation.

    Attributes:
        time (np.ndarray): Extended and stitched time vector in seconds.
        temperature (np.ndarray): Extrapolated and stitched temperature vector.
        poly_coeffs (np.ndarray): Linear polynomial coefficients in ``sqrt(t)`` domain
            ``[c0, c1]`` where ``T(t) = c0 + c1 * sqrt(t)``.
        t_null (float): Extrapolated reference temperature at ``t = 0`` (``c0``).
        lower_fit_index (int): Lower sample index used for the linear ``sqrt(t)`` fit.
        upper_fit_index (int): Upper sample index used for the linear ``sqrt(t)`` fit.
    """

    time: np.ndarray
    temperature: np.ndarray
    poly_coeffs: np.ndarray
    t_null: float
    lower_fit_index: int
    upper_fit_index: int


def extrapolate_temperature_with_pyrth(time_raw: np.ndarray, temp_raw: np.ndarray, t_fit_start: float, t_fit_end: float, additional_decades: int = 4, ) -> ExtrapolationResult:
    """Runs PyRth's ``extrapolate_temperature`` on raw cooling/heating transient data.

    Converts the physical time window ``[t_fit_start, t_fit_end]`` into sample indices
    via ``np.searchsorted`` (matching PyRth's ``StructureFunction._process_temp_volt_data``)
    and delegates the ``sqrt(t)`` extrapolation to ``pyrth.utils.transient_utils.extrapolate_temperature``.

    Args:
        time_raw (np.ndarray): 1D time array in seconds (strictly positive for log10/sqrt).
        temp_raw (np.ndarray): 1D temperature array aligned with ``time_raw``.
        t_fit_start (float): Lower bound of the time window used for linear ``sqrt(t)`` fitting.
        t_fit_end (float): Upper bound of the time window used for linear ``sqrt(t)`` fitting.
        additional_decades (int): Number of additional decades extrapolated below ``time_raw[0]``.
            Defaults to 4.

    Returns:
        ExtrapolationResult: Dataclass containing extrapolated time, temperature,
            ``sqrt(t)`` polynomial coefficients, ``t_null``, and resolved fit indices.

    Raises:
        ValueError: If input arrays are empty, mismatched, or yield an invalid fit window.
    """
    t_arr = np.asarray(time_raw, dtype=np.float64).ravel()
    temp_arr = np.asarray(temp_raw, dtype=np.float64).ravel()

    if t_arr.size == 0 or temp_arr.size == 0:
        raise ValueError("time_raw and temp_raw must not be empty.")
    if t_arr.shape != temp_arr.shape:
        raise ValueError(f"Shape mismatch between time_raw {t_arr.shape} and temp_raw {temp_arr.shape}.")
    if np.any(t_arr <= 0.0):
        raise ValueError("time_raw must contain strictly positive values for logarithmic/sqrt extrapolation.")
    if t_fit_end <= t_fit_start:
        raise ValueError(f"Invalid fit window: t_fit_end ({t_fit_end}) must be greater than t_fit_start ({t_fit_start}).")

    lower_idx = int(np.searchsorted(t_arr, t_fit_start))
    upper_idx = int(np.searchsorted(t_arr, t_fit_end))

    upper_idx = min(upper_idx, t_arr.size)
    lower_idx = min(lower_idx, max(0, upper_idx - 2))

    if upper_idx - lower_idx < 2:
        raise ValueError(f"Fit window [{t_fit_start}, {t_fit_end}] resolved to fewer than 2 samples "
                         f"(indices [{lower_idx}, {upper_idx}]).")

    logger.debug("Calling PyRth extrapolate_temperature with indices [%d, %d] for time window [%.6g, %.6g] s",
                 lower_idx,
                 upper_idx,
                 t_fit_start,
                 t_fit_end, )

    time_ext, temp_ext, poly_coeffs, t_null = extrapolate_temperature(t_arr,
                                                                      temp_arr,
                                                                      lower_idx,
                                                                      upper_idx,
                                                                      additional_decades=additional_decades, )

    return ExtrapolationResult(
        time=np.asarray(time_ext, dtype=np.float64),
        temperature=np.asarray(temp_ext, dtype=np.float64),
        poly_coeffs=np.asarray(poly_coeffs, dtype=np.float64),
        t_null=float(t_null),
        lower_fit_index=lower_idx,
        upper_fit_index=upper_idx,
    )


def tsp_calibration_to_pyrth_array(tsp_cal: TspSensorCalibration,
                                   t_start: float = 20.0, t_stop: float = 100.0, t_step: float = 10.0,
                                   as_columns: bool = True,
                                   ) -> np.ndarray:
    """Builds a 2D temperature-voltage lookup array for Pyrth from a TSP calibration.

    Args:
        tsp_cal (TspSensorCalibration): Source TSP calibration instance.
        t_start (float): Start temperature in °C. Defaults to 20.0.
        t_stop (float): End temperature in °C (inclusive). Defaults to 100.0.
        t_step (float): Step size in K/°C. Defaults to 10.0.
        as_columns (bool): If True, returns shape `(N, 2)` `[T, V]`; if False, `(2, N)`.

    Returns:
        np.ndarray: 2D float64 array of temperature and voltage values.

    Raises:
        ValueError: If parameters are invalid or the calibration state is unsupported.
    """
    if t_step <= 0.0:
        raise ValueError(f"Temperature step must be positive (got {t_step}).")

    # Build inclusive temperature grid (e.g., 20, 30, ..., 100 °C)
    n_steps = int(np.floor((t_stop - t_start) / t_step + 1e-9)) + 1
    temperatures = t_start + np.arange(n_steps, dtype=np.float64) * t_step

    c0, c1, c2 = tsp_cal.coeffs
    forward_states = {TspCalStatus.CALIBRATED, TspCalStatus.DUMMY}
    reciprocal_states = {TspCalStatus.CALIBRATED_RECIP, TspCalStatus.DUMMY_RECIP}

    if tsp_cal.calibration_status in forward_states:
        # Direct evaluation of V(T) = c0 + c1*T + c2*T^2
        voltages = c0 + c1 * temperatures + c2 * (temperatures**2)
    elif tsp_cal.calibration_status in reciprocal_states:
        # Invert T(V) = c0 + c1*V + c2*V^2 to solve for V at each temperature
        if np.isclose(c2, 0.0):
            if np.isclose(c1, 0.0):
                raise ValueError(
                    f"Reciprocal linear coefficient of '{tsp_cal.channel_name}' must not be zero."
                )
            voltages = (temperatures - c0) / c1
        else:
            discriminant = c1**2 - 4.0 * c2 * (c0 - temperatures)
            if np.any(discriminant < 0.0):
                raise ValueError(
                    f"No real voltage solution for '{tsp_cal.channel_name}' across temperature range."
                )
            sqrt_disc = np.sqrt(discriminant)
            v_plus = (-c1 + sqrt_disc) / (2.0 * c2)
            v_minus = (-c1 - sqrt_disc) / (2.0 * c2)
            voltages = v_plus if c1 < 0 else v_minus
    else:
        raise ValueError(
            f"Cannot build Pyrth lookup array for '{tsp_cal.channel_name}' "
            f"with status {tsp_cal.calibration_status.name}."
        )

    return np.column_stack((temperatures, voltages)) if as_columns else np.vstack((temperatures, voltages))
