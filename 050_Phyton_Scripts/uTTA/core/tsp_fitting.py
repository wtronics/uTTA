#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    tsp_fitting.py
Description:    Shared TSP calibration fitting, AIC/BIC model selection,
                validation helpers, and GUI mode mappings.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           24.12.2026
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

from __future__ import annotations

from dataclasses import dataclass, replace
import numpy as np

from core.models import TspCalStatus, TspSensorCalibration

R2_THRESHOLD = 0.98

INTERP_MODE_TO_DEG: dict[str, int] = {
    "Auto (AIC/BIC)": 0,
    "Linear (deg=1)": 1,
    "Quadratic (deg=2)": 2,
}
DEG_TO_INTERP_MODE: dict[int, str] = {v: k for k, v in INTERP_MODE_TO_DEG.items()}
INTERP_MODE_LABELS: list[str] = list(INTERP_MODE_TO_DEG.keys())


@dataclass(frozen=True)
class TspFitSelection:
    """Result of fitting and optionally selecting a TSP calibration model.

    Args:
        calibration (TspSensorCalibration): Selected calibration object.
        selection_note (str): Human-readable summary of model selection.
        warnings (list[str]): Validation warnings for the selected fit.
    """

    calibration: TspSensorCalibration
    selection_note: str
    warnings: list[str]


def validate_tsp_fit(fit: TspSensorCalibration, r2_threshold: float = R2_THRESHOLD) -> list[str]:
    """Validates fitted TSP coefficients for physical plausibility.

    Args:
        fit (TspSensorCalibration): Fitted TSP calibration instance.
        r2_threshold (float): Minimum acceptable coefficient of determination.

    Returns:
        list[str]: Human-readable warning messages; empty when valid.
    """
    warnings: list[str] = []
    if fit.channel_name == "OFF":
        return warnings
    if not all(np.isfinite(c) for c in fit.coeffs):
        return ["non-finite coefficients (NaN/Inf)"]
    if fit.r2 < r2_threshold:
        warnings.append(f"low R² ({fit.r2:.3f} < {r2_threshold:.2f})")

    c1 = abs(fit.coeffs[1])
    if fit.calibration_status.value >= TspCalStatus.CALIBRATED_RECIP.value:
        # Reciprocal fit T(V): typical diode slope is roughly -300..-1000 K/V.
        if not (50.0 <= c1 <= 5000.0):
            warnings.append(f"unusual reciprocal slope |c1|={c1:.2f} K/V")
    else:
        # Forward fit V(T): typical diode slope is roughly -0.5..-10 mV/K.
        if not (1e-4 <= c1 <= 5e-2):
            warnings.append(f"unusual forward slope |c1|={c1:.3e} V/K")
    return warnings


def append_low_r2_note(tsp: TspSensorCalibration, r2_threshold: float = R2_THRESHOLD) -> TspSensorCalibration:
    """Appends a warning note if R² is below the configured threshold.

    Args:
        tsp (TspSensorCalibration): Fitted TSP calibration object.
        r2_threshold (float): Minimum acceptable R² value.

    Returns:
        TspSensorCalibration: Updated calibration copy with note if needed.
    """
    if tsp.r2 >= r2_threshold:
        return tsp

    note_tag = f"Low R² warning: R²={tsp.r2:.4f} < {r2_threshold:.2f}"
    existing_notes = (tsp.notes or "").strip()
    if "Low R² warning:" in existing_notes:
        return tsp

    updated_notes = f"{existing_notes}; {note_tag}" if existing_notes else note_tag
    return replace(tsp, notes=updated_notes)


def append_selection_note(tsp: TspSensorCalibration, selection_note: str) -> TspSensorCalibration:
    """Appends a model-selection note to calibration notes.

    Args:
        tsp (TspSensorCalibration): Calibration object to annotate.
        selection_note (str): Selection summary string.

    Returns:
        TspSensorCalibration: Updated calibration copy.
    """
    existing_notes = (tsp.notes or "").strip()
    updated_notes = f"{existing_notes}; {selection_note}" if existing_notes else selection_note
    return replace(tsp, notes=updated_notes)
def compute_aic_bic(fit: TspSensorCalibration, temperature_c: np.ndarray, voltage: np.ndarray, num_params: int, ) -> tuple[float, float] | None:
    """Computes Gaussian AIC and BIC from calibration fit residuals.

    Args:
        fit (TspSensorCalibration): Candidate TSP calibration fit.
        temperature_c (np.ndarray): Measured step temperatures in °C.
        voltage (np.ndarray): Measured diode voltages in V.
        num_params (int): Number of effective model parameters (k).

    Returns:
        tuple[float, float] | None: Tuple of (AIC, BIC), or None if underdetermined.
    """
    n_pts = len(temperature_c)
    if n_pts <= num_params or not all(np.isfinite(c) for c in fit.coeffs):
        return None

    v_arr = np.asarray(voltage, dtype=np.float64)
    t_meas = np.asarray(temperature_c, dtype=np.float64)

    if fit.calibration_status.value >= TspCalStatus.CALIBRATED_RECIP.value:
        # Coefficients are stored in Kelvin for reciprocal fits.
        t_pred = (fit.coeffs[0] + fit.coeffs[1] * v_arr + fit.coeffs[2] * (v_arr ** 2)) - 273.15
    else:
        if abs(fit.coeffs[1]) < 1e-12:
            return None
        t_pred = (v_arr - fit.coeffs[0]) / fit.coeffs[1]

    residuals = t_meas - t_pred
    if not np.all(np.isfinite(residuals)):
        return None

    rss = max(float(np.sum(residuals ** 2)), 1e-12)
    log_mse = float(np.log(rss / n_pts))
    aic = n_pts * log_mse + 2.0 * num_params
    bic = n_pts * log_mse + num_params * float(np.log(n_pts))
    return aic, bic


def select_best_tsp_fit(channel_name: str, 
                        temperature: np.ndarray, 
                        voltage: np.ndarray, 
                        sense_current_ma: float, 
                        calibration_date: str, requested_degree: int, 
                        r2_threshold: float = R2_THRESHOLD, ) -> TspFitSelection:
    """Fits linear/quadratic TSP calibration and selects the best model via AIC/BIC.

    Args:
        channel_name (str): DUT channel name.
        temperature (np.ndarray): Step temperatures in °C.
        voltage (np.ndarray): Mean diode voltages in V.
        sense_current_ma (float): Sense current in mA.
        calibration_date (str): Measurement start date string.
        requested_degree (int): 0 for automatic selection, 1 for linear, 2 for quadratic.
        r2_threshold (float): Threshold used for plausibility warnings.

    Returns:
        TspFitSelection: Selected calibration, selection note, and warnings.
    """
    n_pts = len(temperature)

    def _fit(deg: int) -> TspSensorCalibration:
        return TspSensorCalibration.from_measurement_arrays(
            channel_name=channel_name,
            temperature=temperature,
            voltage=voltage,
            reciprocal=True,
            poly_degree=deg,
            sense_current_ma=sense_current_ma,
            calibration_date=calibration_date,
        )

    if requested_degree in (1, 2):
        effective_deg = 1 if (requested_degree == 2 and n_pts < 3) else requested_degree
        fit = _fit(effective_deg)
        return TspFitSelection(fit, f"manual(deg={effective_deg})", validate_tsp_fit(fit, r2_threshold))

    fit_lin = _fit(1)
    if n_pts < 3:
        return TspFitSelection(fit_lin, "auto->deg=1 (<3 pts)", validate_tsp_fit(fit_lin, r2_threshold))

    fit_quad = _fit(2)
    lin_warnings = validate_tsp_fit(fit_lin, r2_threshold)
    quad_warnings = validate_tsp_fit(fit_quad, r2_threshold)

    ic_lin = compute_aic_bic(fit_lin, temperature, voltage, num_params=2)
    ic_quad = compute_aic_bic(fit_quad, temperature, voltage, num_params=3)

    if ic_quad is not None and not quad_warnings:
        aic_q, bic_q = ic_quad
        if ic_lin is None:
            return TspFitSelection(fit_quad, f"auto->deg=2 (AIC={aic_q:.2f}, BIC={bic_q:.2f})", quad_warnings)

        aic_l, bic_l = ic_lin
        if (bic_q < bic_l - 2.0) and (aic_q <= aic_l):
            return TspFitSelection(
                fit_quad,
                f"auto->deg=2 (dBIC={bic_q - bic_l:.2f}, dAIC={aic_q - aic_l:.2f})",
                quad_warnings,
            )
        if lin_warnings:
            return TspFitSelection(fit_quad, f"auto->deg=2 (lin warnings, BIC={bic_q:.2f})", quad_warnings)

    if ic_lin is not None:
        aic_l, bic_l = ic_lin
        return TspFitSelection(fit_lin, f"auto->deg=1 (AIC={aic_l:.2f}, BIC={bic_l:.2f})", lin_warnings)

    fallback = fit_quad if ic_quad is not None else fit_lin
    return TspFitSelection(fallback, "auto->fallback", validate_tsp_fit(fallback, r2_threshold))
