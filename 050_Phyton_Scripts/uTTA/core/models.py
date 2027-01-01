#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    models.py
Description:    Core data structures and metadata containers for uTTA Studio.
                Ensures backward compatibility with legacy processing and reporting modules.

Author:         wtronics
Date:           16.11.2026
Version:        $VERSION$
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from enum import Enum
from datetime import date, datetime
import numpy as np

@dataclass(frozen=True)
class ChannelConfig:
    """Configuration of the measurement channels.

    Args:
        adc_reference (float): The reference voltage of the ADC in volts
        diode_count (int): Number of diode measurement channels (ch0 is heated, others are monitored).
        thermocouple_count (int): Number of thermocouple channels.
        current_count (int): Number of current measurement channels.
        state_range (tuple[int, int]): Valid inclusive range for internal state machine values.
        pga_range (tuple[int, int]): Valid inclusive range for PGA gain indices.
        adc_resolution (int): The resolution of the measurement devices ADC in bit.
        adc_range (tuple[int, int]): Valid inclusive raw ADC count range.
        tc_range (tuple[float, float]): Valid inclusive thermocouple temperature range in °C.
    """
    
    adc_reference: float = 3.3
    diode_count: int = 3
    thermocouple_count: int = 4
    current_count: int = 1
    state_range: tuple[int, int] = (0, 21)
    pga_range: tuple[int, int] = (0, 3)
    adc_resolution: int = 12
    adc_range: tuple[int, int] = (0, (2**adc_resolution) - 1)
    tc_range: tuple[float, float] = (0.0, 127.0)

    @property
    def diode_indices(self) -> range:
        """Return the indices of all diode channels including the heated channel."""
        return range(self.diode_count)

    @property
    def monitor_diode_indices(self) -> range:
        """Return the indices of all monitoring diode channels."""
        if self.diode_count > 0:
            return range(1, max(1, self.diode_count))
        return range(0, 0)

    @property
    def thermocouple_indices(self) -> range:
        """Return the indices of all thermocouple channels."""
        return range(self.thermocouple_count)

    @property
    def current_indices(self) -> range:
        """Return the indices of all current sense channels."""
        return range(self.current_count)

    @property
    def adc_channel_count(self) -> int:
        """Return total raw ADC values per sample (diodes plus currents)."""
        return self.diode_count + self.current_count

    @property
    def expected_meas_fields(self) -> int:
        """Return total semicolon-delimited fields in a '#M;' frame including prefix."""
        # Format: #M;state;pga;<diode_adc...>;<current_adc...>;<tc...>
        return 3 + self.adc_channel_count + self.thermocouple_count


@dataclass
class AdcChannelCalibration:
    """Calibration parameters for a single hardware stage (DIFFx, PA_xx, DAC_*, or ADC_I).

    Attributes:
        parameter_name (str): INI section identifier (e.g., 'DIFF0', 'PA_00', 'ADC_I').
        offset (float): Zero-point offset in physical units or LSB.
        lin_gain (float): Linear scaling factor.
        quad_gain (float): Quadratic scaling factor (used by PA_xx stages).
        unit (str): Physical unit of the scaled signal ('V' or 'A').
    """
    parameter_name: str
    offset: float = 0.0
    lin_gain: float = 1.0
    quad_gain: float = 0.0
    unit: str = "V"

    @classmethod
    def from_scpi_line(cls, line: str) -> "AdcChannelCalibration":
        """Parse one SYST:CAL? line (name, offset, linear, quadratic).

        SCPI DAC_ISEN and DAC_OFF values use 1e6 scaling, independently
        of the calibration-file scaling used by from_dict/to_dict.
        """
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 4:
            raise ValueError(f"Invalid SYST:CAL response line: {line!r}")
        name = parts[0].upper()
        _, unit = cls._scale_to_AdcChannelCalibration(name)
        factor = 1.0e-6 if name.startswith(("DAC_ISEN", "DAC_OFF")) else 1.0
        values = [float(value) * factor for value in parts[1:]]
        if not all(np.isfinite(value) for value in values):
            raise ValueError(f"Non-finite SYST:CAL coefficients for {name}")
        return cls(name, *values, unit=unit)

    @classmethod
    def from_dict(cls, section: str, cal_dict: Mapping[str, Any]) -> "AdcChannelCalibration":
        """Converts a mapping from a calibration file into an AdcChannelCalibration instance.

        Args:
            section (str): The section name from the configuration.
            cal_dict (Mapping[str, Any]): Key-value mapping containing channel calibration entries.

        Returns:
            AdcChannelCalibration: The created ADC calibration instance.
        """
        channel_name = section.upper()

        lin_gain = _parse_float(cal_dict, ["LinGain", "Lin_Gain"], default=1.0)
        quad_gain = _parse_float(cal_dict, ["Quad_Gain", "QuadGain"], default=0.00)
        offset = _parse_float(cal_dict, ["Offset"], default=0.00)

        scaling_factor, unit = cls._scale_to_AdcChannelCalibration(channel_name)

        return cls(
            parameter_name=channel_name,
            offset=offset / scaling_factor,
            lin_gain=lin_gain / scaling_factor,
            quad_gain=quad_gain / scaling_factor,
            unit=unit,
        )

    def to_dict(self) -> tuple[str, dict[str, Any]]:
        """Converts a dataclass back to a dictionary which can be written to a calibration file.

        Returns:
            tuple[str, dict[str, Any]]: Preformatted channel name and dictionary containing
                a single channel calibration.
        """
        scaling_factor, _ = self._scale_to_AdcChannelCalibration(self.parameter_name)

        return self.parameter_name, {
            "Offset": self.offset * scaling_factor,
            "LinGain": self.lin_gain * scaling_factor,
            "QuadGain": self.quad_gain * scaling_factor,
            }

    @classmethod
    def from_umf_measurement(cls, line: list[str]) -> "AdcChannelCalibration":
        """Converts a single line from an .umf-measurement file into an AdcChannelCalibration instance.

        Args:
            line (list[str]): A single line from the measurement file already split into a list of strings.

        Returns:
            AdcChannelCalibration: The created ADC calibration instance.

        Raises:
            ValueError: In case the line does not contain enough fields.
        """
        if len(line) != 4:
            raise ValueError(f"Line <{line}> does not contain the valid amount of values to parse from")

        channel_name = line[0].replace("#CAL_", "")

        scaling_factor, unit = cls._scale_to_AdcChannelCalibration(ch_name=channel_name)

        offset = float(line[1].replace(",", "."))
        lin_gain = float(line[2].replace(",", "."))
        quad_gain = float(line[3].replace(",", "."))

        return cls(
            parameter_name=channel_name,
            offset=offset * scaling_factor,
            lin_gain=lin_gain * scaling_factor,
            quad_gain=quad_gain * scaling_factor,
            unit=unit,
        )

    @staticmethod
    def _scale_to_AdcChannelCalibration(ch_name: str) -> tuple[float, str]:
        """Helper function for central scaling factor calculation when converting from
        calibration file or umf-measurement file to this class or vice versa.

        Args:
            ch_name (str): Name of the channel to be scaled.

        Returns:
            tuple[float, str]: Scaling factor to be applied to all calibration values and
                the SI base unit of the scaled value.

        Raises:
            ValueError: In case a calibration value name is unknown.
        """
        scaling_factor = 1.0
        ch = ch_name.upper()
        if ch.startswith("DAC_OFF"):
            unit = "V"
            scaling_factor = 1.0e3      # Offset voltage is scaled by 1,000
        elif ch.startswith("DAC_ISEN"):
            unit = "A"
            scaling_factor = 1.0e6      # Sense current is scaled by 1,000,000
        elif ch.startswith("DAC_SPARE"):
            unit = "V"
        elif ch.startswith("DIFF"):
            unit = "V"
        elif ch.startswith("PA_"):
            unit = "V"
        elif ch == "ADC_I":
            unit = "A"
        else:
            raise ValueError(f"Unknown Calibration Value '{ch_name}'. Can't assign unit to unknown value!")

        return scaling_factor, unit

    def pa_counts_to_voltage(self, adc_counts: np.ndarray | float) -> np.ndarray:
        """Converts raw ADC counts through the post-amplifier (PA_xx) into amplifier input voltage.

        Applies offset, linear gain, and optional quadratic gain of the PA stage:
            V_pa = offset + lin_gain * counts + quad_gain * counts^2

        Args:
            adc_counts (np.ndarray | float): Raw ADC counts array or scalar value.

        Returns:
            np.ndarray: Voltage after differential amplifier stage in volts.
        """
        # Convert input to float64 array for vectorized arithmetic
        counts = np.asarray(adc_counts, dtype=np.float64)
        if np.isclose(self.quad_gain, 0.0):
            return (counts * self.lin_gain) + self.offset
        return (counts * self.lin_gain) + (np.square(counts) * self.quad_gain) + self.offset

    def diff_voltage_to_input(self, pa_voltage: np.ndarray | float, v_offset: float = 0.0) -> np.ndarray:
        """Inverts the differential amplifier stage (DIFFx) to recover the physical input voltage.

        Applies the external DAC offset and differential stage gain/offset:
            V_in = (V_pa - v_offset - diff.offset) / diff.lin_gain

        Args:
            pa_voltage (np.ndarray | float): Voltage signal at the output of the DIFFx stage in volts.
            v_offset (float): Applied DAC offset voltage for this channel in volts. Defaults to 0.0.

        Returns:
            np.ndarray: Physical input voltage at the DUT/JUT in volts.

        Raises:
            ValueError: If linear gain of the DIFFx stage is zero.
        """
        if np.isclose(self.lin_gain, 0.0):
            raise ValueError(f"Linear gain of '{self.parameter_name}' must not be zero.")

        # Convert input to float64 array for vectorized arithmetic
        v_stage = np.asarray(pa_voltage, dtype=np.float64)
        return (v_stage - v_offset - self.offset) / self.lin_gain

    @staticmethod
    def scale_signal_chain(
        adc_counts: np.ndarray | float,
        pa_cal: "AdcChannelCalibration",
        diff_cal: "AdcChannelCalibration",
        v_offset: float = 0.0,
    ) -> np.ndarray:
        """Converts raw ADC counts through a combined PA_xx and DIFFx stage into physical input voltage.

        Args:
            adc_counts (np.ndarray | float): Raw ADC counts array or scalar value.
            pa_cal (AdcChannelCalibration): Calibration parameters of the post-amplifier stage (PA_xx).
            diff_cal (AdcChannelCalibration): Calibration parameters of the differential amplifier stage (DIFFx).
            v_offset (float): Applied DAC offset voltage in volts. Defaults to 0.0.

        Returns:
            np.ndarray: Physical input voltage in volts.
        """
        # First convert ADC counts through PA_xx, then invert DIFFx stage
        v_pa = pa_cal.pa_counts_to_voltage(adc_counts)
        return diff_cal.diff_voltage_to_input(v_pa, v_offset=v_offset)

    @staticmethod
    def signal_chain_measure_range(pa_cal: "AdcChannelCalibration", diff_cal: "AdcChannelCalibration", v_offset: float = 0.0, ) -> tuple[float, float]:
        """Calculates the upper and lower boundary of the measurement channel while using the current setting

        Args:
            pa_cal (AdcChannelCalibration): Calibration parameters of the post-amplifier stage (PA_xx).
            diff_cal (AdcChannelCalibration): Calibration parameters of the differential amplifier stage (DIFFx).
            v_offset (float, optional): Applied DAC offset voltage in volts. Defaults to 0.0.

        Returns:
            tuple[float, float] : Lower and Upper measurement boundary
        """        
        v_min = float(AdcChannelCalibration.scale_signal_chain(adc_counts=0,pa_cal=pa_cal,diff_cal=diff_cal,v_offset=v_offset,))
        v_max = float(AdcChannelCalibration.scale_signal_chain(adc_counts=4095,pa_cal=pa_cal,diff_cal=diff_cal,v_offset=v_offset,))

        return (v_min, v_max)

    def scale_current_channel(self, adc_counts: np.ndarray | float) -> np.ndarray:
        """Converts raw ADC counts of the current sense channel (ADC_I) into current in amperes.

        Args:
            adc_counts (np.ndarray | float): Raw ADC counts array or scalar value.

        Returns:
            np.ndarray: Measured current in amperes.
        """
        # Apply linear (and optional quadratic) scaling for current sense channel
        counts = np.asarray(adc_counts, dtype=np.float64)
        if np.isclose(self.quad_gain, 0.0):
            return (counts * self.lin_gain) + self.offset
        return (counts * self.lin_gain) + (np.square(counts) * self.quad_gain) + self.offset

    def __str__(self) -> str:
        """Returns a concise, human-readable summary of the ADC channel calibration."""
        return (
            f"{self.parameter_name} [{self.unit}]: "
            f"offset={self.offset:.6g}, lin={self.lin_gain:.6g}, quad={self.quad_gain:.6g}"
        )


class TspCalStatus(Enum):
    """ Holds all possible calibration states for a TSP calibration."""
    UNCALIBRATED = 0
    CALIBRATED = 1
    DUMMY = 2
    CALIBRATED_RECIP = 3
    UNCALIBRATED_RECIP = 4
    DUMMY_RECIP = 5


@dataclass
class TspSensorCalibration:
    """Temperature Sensitive Parameter (TSP) calibration data for a DUT/JUT channel.

    Attributes:
        channel_name (str): Channel identifier (e.g., 'BUZ11').
        coeffs (list[float]): Polynomial coefficients of the fit [c0, c1, c2, ...].
        coeff_units (list[str]): Units corresponding to each polynomial coefficient.
        sense_current_ma (float): Sense current used during calibration in mA.
        calibration_status (TspCalStatus): Validity and mode of the calibration parameters.
        calibration_date (date): Date when the TSP was calibrated.
        r2 (float): Coefficient of determination (R²) of the polynomial fit.
        notes (str): Additional sensor metadata.
    """
    channel_name: str
    coeffs: list[float] = field(default_factory=lambda: [0.7, -0.0026, 0.0])
    coeff_units: list[str] = field(default_factory=lambda: ["V", "V/K", "V/K²"])
    sense_current_ma: float = 1.0
    calibration_status: TspCalStatus = TspCalStatus.UNCALIBRATED
    calibration_date: date = field(default_factory=date.today)
    r2: float = 0.0
    notes: str = ""

    def to_scpi_chdesc_command(self, channel_index: int) -> str:
        """Build the MEAS:CHDESC command from this calibration.

        Forward polynomials are scaled by 1e6; reciprocal ones are not.
        The channel index is zero-based, while SCPI numbers start at one.
        """
        import re
        if not 0 <= channel_index <= 3:
            raise ValueError("Measurement channel must be in range 0..3")
        if not isinstance(self.calibration_status, TspCalStatus):
            raise ValueError("Invalid TSP calibration status")
        if len(self.coeffs) != 3 or not all(np.isfinite(v) for v in self.coeffs):
            raise ValueError("Expected three finite TSP calibration coefficients")
        name = re.sub(r"[^a-zA-Z0-9]", "_", self.channel_name[:30])
        if not name:
            raise ValueError("TSP channel name must not be empty")
        scale = 1.0e6 if self.calibration_status.value <= TspCalStatus.DUMMY.value else 1.0
        coef = [f"{value * scale}" for value in self.coeffs]
        return (f"MEAS:CHDESC {channel_index + 1},{name},"
                f"{','.join(coef)},{self.calibration_status.value}")

    @classmethod
    def from_scpi_chdesc_response(
        cls, response: str, original: "TspSensorCalibration", channel_index: int
    ) -> "TspSensorCalibration":
        """Decode a #CH acknowledgement into a copy of the original dataclass.

        The device response has channel, name, and three coefficients, but
        not status, current, dates, quality, or notes. Those are kept from
        the original object rather than invented.
        """
        if not response.startswith("#CH "):
            raise ValueError("Invalid #CH response prefix")
        parts = [part.strip() for part in response[4:].split(";")]
        if len(parts) != 5 or int(parts[0]) != channel_index + 1:
            raise ValueError("Invalid #CH response fields or channel index")
        scale = 1.0e6 if original.calibration_status.value <= TspCalStatus.DUMMY.value else 1.0
        coefficients = [float(value) / scale for value in parts[2:]]
        if not all(np.isfinite(value) for value in coefficients):
            raise ValueError("Non-finite #CH response coefficients")
        return replace(original, channel_name=parts[1], coeffs=coefficients.copy(),
                       coeff_units=cls.set_units(original.calibration_status))

    @classmethod
    def from_dict(cls, section: str, cal_dict: Mapping[str, Any]) -> "TspSensorCalibration":
        """Converts a mapping from a calibration file into a TspSensorCalibration instance.

        Args:
            section (str): The section name from the configuration.
            cal_dict (Mapping[str, Any]): Key-value mapping containing TSP calibration entries.

        Returns:
            TspSensorCalibration: The created sensor calibration instance.
        """
        channel_name = section.replace("$CHAN_", "")
        sense_current_ma = _parse_float(cal_dict, ["Isense_mA", "ISense", "SenseCurrent"], default=0.0)
        notes = str(cal_dict.get("Notes", "")).replace('"', '')
        calibration_date = datetime.strptime(
            str(cal_dict.get("CalDate", "01.01.2000")).replace('"', ''), "%d.%m.%Y"
        ).date()
        calibration_status = TspCalStatus(int(_parse_float(cal_dict, ["CalStatus"], default=1.0)))

        lin_gain = _parse_float(cal_dict, ["Lin_Gain", "LinGain"], default=-0.002)
        quad_gain = _parse_float(cal_dict, ["Quad_Gain", "QuadGain"], default=0.00)
        offset = _parse_float(cal_dict, ["Offset"], default=0.0)

        coeffs = [offset, lin_gain, quad_gain]

        return cls(
            channel_name=channel_name,
            coeffs=coeffs,
            coeff_units=cls.set_units(calibration_status),
            sense_current_ma=sense_current_ma,
            calibration_status=calibration_status,
            calibration_date=calibration_date,
            notes=notes,
        )

    @classmethod
    def from_cal_dict(cls, section: str, cal_dict: Mapping[str, Any]) -> "TspSensorCalibration":
        """Converts a typed dictionary from a calibration file into a TspSensorCalibration instance.

        Args:
            section (str): The channel section name.
            cal_dict (Mapping[str, Any]): Key-value mapping containing TSP calibration entries.

        Returns:
            TspSensorCalibration: The created sensor calibration instance.
        """
        channel_name = section
        sense_current_ma = _get_float(cal_dict, ["Isense_mA", "ISense", "SenseCurrent"], default=0.0)
        notes = str(cal_dict.get("Notes", "")).replace('"', '')
        calibration_date = datetime.strptime(
            str(cal_dict.get("CalDate", "01.01.2000")).replace('"', ''), "%d.%m.%Y"
        ).date()
        calibration_status = TspCalStatus(int(_get_float(cal_dict, ["CalStatus"], default=1.0)))

        lin_gain = _get_float(cal_dict, ["Lin_Gain", "LinGain"], default=-0.002)
        quad_gain = _get_float(cal_dict, ["Quad_Gain", "QuadGain"], default=0.00)
        offset = _get_float(cal_dict, ["Offset"], default=0.0)

        coeffs = [offset, lin_gain, quad_gain]

        return cls(
            channel_name=channel_name,
            coeffs=coeffs,
            coeff_units=cls.set_units(calibration_status),
            sense_current_ma=sense_current_ma,
            calibration_status=calibration_status,
            calibration_date=calibration_date,
            notes=notes,
        )

    def to_dict(self) -> tuple[str, dict[str, Any]]:
        """Converts a dataclass back to a dictionary which can be written to a calibration file.

        Returns:
            tuple[str, dict[str, Any]]: Preformatted channel name and dictionary containing
                a single channel calibration.
        """
        ret_dict: dict[str, Any] = {}

        ret_dict["Isense_mA"] = f'"{self.sense_current_ma:.3e}"'
        ret_dict["Notes"] = f'"{self.notes}"'
        ret_dict["CalDate"] = f'"{self.calibration_date.strftime("%d.%m.%Y")}"'
        ret_dict["CalStatus"] = str(self.calibration_status.value)

        ret_dict["Offset"] = f'"{self.coeffs[0]:.6e}"'
        ret_dict["LinGain"] = f'"{self.coeffs[1]:.6e}"'
        ret_dict["QuadGain"] = f'"{self.coeffs[2]:.6e}"'

        clean_name = self.channel_name.replace("$CHAN_", "")
        return f"$CHAN_{clean_name}", ret_dict

    @classmethod
    def from_umf_measurement(cls, line: list[str]) -> "TspSensorCalibration":
        """Converts a single line from an .umf-measurement file into a TspSensorCalibration instance.

        Args:
            line (list[str]): A single line from the measurement file already split into a list of strings.

        Returns:
            TspSensorCalibration: The created sensor calibration instance.

        Raises:
            ValueError: In case the line does not contain enough fields.
        """
        if len(line) != 6:
            raise ValueError("Line does not contain the valid amount of values to parse from")

        channel_name = line[1]
        sense_current_ma = 0.0
        notes = "From measurement file"
        calibration_date = date(2000, 1, 1)
        calibration_status = TspCalStatus(int(line[5]))

        offset = float(line[2].replace(",", "."))
        lin_gain = float(line[3].replace(",", "."))
        quad_gain = float(line[4].replace(",", "."))

        if calibration_status.value < TspCalStatus.CALIBRATED_RECIP.value:
            # Standard calibration values are upscaled to uV to get better resolution on 6 digits
            coeffs = [offset / 1.0e6, lin_gain / 1.0e6, quad_gain / 1.0e6]
        else:
            coeffs = [offset, lin_gain, quad_gain]

        return cls(
            channel_name=channel_name,
            coeffs=coeffs,
            coeff_units=cls.set_units(calibration_status),
            sense_current_ma=sense_current_ma,
            calibration_status=calibration_status,
            calibration_date=calibration_date,
            notes=notes,
        )

    @staticmethod
    def set_units(cal_status: TspCalStatus) -> list[str]:
        """Assigns the correct units to the scaling factors depending on the calibration method.

        Args:
            cal_status (TspCalStatus): The calibration method used for calibration.

        Returns:
            list[str]: Units for [offset, lin_gain, quad_gain].
        """
        if cal_status.value <= TspCalStatus.DUMMY.value:
            return ["V", "V/K", "V/K²"]
        return ["K", "K/V", "K/V²"]

    def voltage_to_temperature(self, voltage: np.ndarray) -> np.ndarray:
        """Converts measured diode voltage values into temperature in Kelvin.

        Args:
            voltage (np.ndarray): Measured voltage array in volts.

        Returns:
            np.ndarray: Calculated temperature array in Kelvin.

        Raises:
            ValueError: If the calibration status is uncalibrated or unsupported.
        """
        # Convert input to float array to avoid integer division or dtype issues
        v = np.asarray(voltage, dtype=np.float64)

        # Dispatch table mapping calibration status to evaluation strategy
        handlers = {
            TspCalStatus.CALIBRATED: self._eval_from_forward_poly,
            TspCalStatus.CALIBRATED_RECIP: self._eval_from_reciprocal_poly,
            TspCalStatus.DUMMY: self._eval_from_forward_poly,
        }

        handler = handlers.get(self.calibration_status)
        if handler is None:
            raise ValueError(
                f"Cannot convert voltage for channel '{self.channel_name}' "
                f"with status {self.calibration_status.name}."
            )

        return handler(v)

    def _eval_from_forward_poly(self, voltage: np.ndarray) -> np.ndarray:
        """Evaluates T(V) analytically by inverting V(T) = c0 + c1*T + c2*T^2.

        Args:
            voltage (np.ndarray): Voltage array in volts.

        Returns:
            np.ndarray: Temperature array in Kelvin.
        """
        # Unpack forward calibration coefficients: V(T) = a0 + a1*T + a2*T^2
        a0, a1, a2 = self.coeffs

        # Handle near-linear case to avoid division by zero in quadratic formula
        if np.isclose(a2, 0.0):
            return (voltage - a0) / a1

        # Compute discriminant for a2*T^2 + a1*T + (a0 - V) = 0
        discriminant = np.maximum(a1**2 - 4.0 * a2 * (a0 - voltage), 0.0)
        return (-a1 - np.sqrt(discriminant)) / (2.0 * a2)

    def _eval_from_reciprocal_poly(self, voltage: np.ndarray) -> np.ndarray:
        """Evaluates T(V) directly using polynomial coefficients in voltage.

        Args:
            voltage (np.ndarray): Voltage array in volts.

        Returns:
            np.ndarray: Temperature array in Kelvin.
        """
        # Unpack coefficients ordered as [b0, b1, b2] for T(V) = b0 + b1*V + b2*V^2
        b0, b1, b2 = self.coeffs
        return b0 + b1 * voltage + b2 * (voltage**2)

    @classmethod
    def from_measurement_arrays(cls, channel_name: str, temperature: np.ndarray, voltage: np.ndarray, 
                                reciprocal: bool = False, poly_degree: int = 2, sense_current_ma: float = 1.0, calibration_date: date | str | None = None, notes: str = "") -> "TspSensorCalibration":
        """Fits calibration coefficients from temperature and voltage arrays.

        Args:
            channel_name (str): Channel identifier (e.g., 'TSP0').
            temperature (np.ndarray): Measured temperature values in Kelvin.
            voltage (np.ndarray): Measured diode voltage values in volts.
            reciprocal (bool): If True, fits T(V) and sets TspCalStatus.CALIBRATED_RECIP.
                If False, fits V(T) and sets TspCalStatus.CALIBRATED.
            poly_degree (int): Polynomial degree for the fit (1 for linear, 2 for quadratic).
            sense_current_ma (float): Sense current used during calibration in mA.
            calibration_date (date | str | None): Calibration date; defaults to today if None.
            notes (str): Additional sensor metadata.

        Returns:
            TspSensorCalibration: Populated calibration instance with fitted coefficients.

        Raises:
            ValueError: If input arrays have mismatched lengths or too few points.
        """
        # Ensure 1D float64 arrays for numerical stability
        temp_arr = np.asarray(temperature, dtype=np.float64).ravel()
        volt_arr = np.asarray(voltage, dtype=np.float64).ravel()

        if isinstance(calibration_date, str):
            cal_date = datetime.strptime(calibration_date.strip().strip('"'), "%d.%m.%Y").date()
        elif isinstance(calibration_date, date):
            cal_date = calibration_date
        else:
            cal_date = date.today()

        if temp_arr.shape != volt_arr.shape:
            raise ValueError(
                f"Temperature and voltage arrays must have the same length "
                f"(got {temp_arr.size} and {volt_arr.size})."
            )

        if temp_arr.size <= poly_degree:
            raise ValueError(
                f"Need at least {poly_degree + 1} data points for a degree-{poly_degree} fit "
                f"(got {temp_arr.size})."
            )

        # Select fit direction: T(V) for reciprocal mode, V(T) for forward mode
        if reciprocal:
            x_data, y_data = volt_arr, temp_arr
            status = TspCalStatus.CALIBRATED_RECIP
        else:
            x_data, y_data = temp_arr, volt_arr
            status = TspCalStatus.CALIBRATED

        # np.polyfit returns highest degree first; reverse to [c0, c1, c2, ...]
        raw_coeffs = np.polyfit(x_data, y_data, deg=poly_degree)[::-1]

        # Pad to 3 coefficients so [offset, lin, quad] indexing is always valid
        coeffs = [0.0, 0.0, 0.0]
        for idx, val in enumerate(raw_coeffs[:3]):
            coeffs[idx] = float(val)

        if abs(coeffs[1]) > 0.00001:        # check if there is at least some slope
            y_fit = coeffs[0] + coeffs[1] * temp_arr + coeffs[2] * temp_arr * temp_arr
            corr_mat = np.corrcoef(volt_arr, y_fit)
            corr = corr_mat[0, 1]
            r_sq = float(corr**2)
        else:
            r_sq = 1.0

        return cls(
            channel_name=channel_name,
            coeffs=coeffs,
            coeff_units=cls.set_units(status),
            sense_current_ma=sense_current_ma,
            calibration_status=status,
            calibration_date=cal_date,
            r2=r_sq,
            notes=notes,
        )

    def __str__(self) -> str:
        """Returns a concise, human-readable summary of the TSP calibration."""
        c0, c1, c2 = self.coeffs
        u0, u1, u2 = self.coeff_units
        cal_date_str = self.calibration_date.strftime("%d.%m.%Y")
        return (
            f"{self.channel_name} [{self.calibration_status.name}]: "
            f"offset={c0:.6g} {u0}, lin={c1:.6g} {u1}, quad={c2:.6g} {u2}, R²: {self.r2:.5g}, Isense={self.sense_current_ma}mA "
            f"Calibration Date: {cal_date_str}, Notes: {self.notes}"
        )


_DEFAULT_CAL_CHANNELS: tuple[str, ...] = (
    "DAC_ISEN",
    "DAC_SPARE",
    "DAC_OFF0",
    "DAC_OFF1",
    "DIFF0",
    "DIFF1",
    "DIFF2",
    "DIFF3",
    "PA_00",
    "PA_01",
    "PA_02",
    "PA_03",
    "PA_10",
    "PA_20",
    "PA_30",
    "ADC_I",
)


def _default_cal_data() -> dict[str, AdcChannelCalibration]:
    """Creates default calibration entries for all expected ADC and DAC channels.

    Returns:
        dict[str, AdcChannelCalibration]: Mapping of channel names to default calibration instances.
    """
    # Initialize each channel with its own AdcChannelCalibration instance
    return {
        ch_name: AdcChannelCalibration(parameter_name=ch_name)
        for ch_name in _DEFAULT_CAL_CHANNELS
    }


def _default_tsp_channels() -> dict[str, TspSensorCalibration]:
    """Creates default TSP calibration entries for channels CH0 through CH2.

    Returns:
        dict[str, TspSensorCalibration]: Mapping of channel keys to default TSP calibration instances.
    """
    # Create independent default instances per UTTAMetaData object
    return {
        f"CH{idx}": TspSensorCalibration(
            channel_name=f"TSP{idx}",
            coeffs=[0.7, -0.0026, 0.0],
            sense_current_ma=10.0,
            calibration_status=TspCalStatus.DUMMY,
            notes="Default value",
        )
        for idx in range(ChannelConfig().diode_count)
    }


@dataclass
class UTTAMetaData:
    """Container for measurement metadata, device info, and active channel configurations.

    Maintains attribute compatibility with UttaZthProcessing and uTTA_Reporting.

    Attributes:
        FileVersion (str): Measurement file format version (e.g., '3.5').
        DeviceInfo (dict[str, str]): Hardware identification details.
        Measurement (dict[str, Any]): General measurement session metadata.
        CalData (dict[str, AdcChannelCalibration]): Raw and parsed calibration parameters.
        Channels (dict[str, TspSensorCalibration]): Active TSP channel configurations ('TSP0'..'TSP2').
        SamplesPerDecade (int): Acquisition sampling density per logarithmic decade.
        MaxDivider (int): Maximum timer divider exponent for cooling phase blocks.
        CoolingStartBlock (int): Block index marking the transition from heating to cooling.
        TotalBlocks (int): Total number of recorded measurement blocks.
        Voffset (list[float]): Applied DAC offset voltages in V.
        Isense (float): Sense current in A.
        TPreheat (float): Pre-heating duration in s.
        THeating (float): Heating pulse duration in s.
        TCooling (float): Cooling recording duration in s.
        FlagTSPCalibrationFile (bool): True if the loaded file represents a TSP calibration run.
    """
    FileVersion: str = "0.0"
    DeviceInfo: dict[str, str] = field(default_factory=dict)
    Measurement: dict[str, Any] = field(default_factory=dict)
    CalData: dict[str, AdcChannelCalibration] = field(default_factory=_default_cal_data)
    Channels: dict[str, TspSensorCalibration] = field(default_factory=_default_tsp_channels)
    SamplesPerDecade: int = 250
    MaxDivider: int = 17
    UseableChannels: int = field(default_factory=lambda: ChannelConfig().diode_count)
    CoolingStartBlock: int = 0
    TotalBlocks: int = 0
    Voffset: list[float] = field(default_factory=lambda: [0.0, 0.0])
    Isense: float = 0.001
    TPreheat: float = 0.0
    THeating: float = 0.0
    TCooling: float = 0.0
    FlagTSPCalibrationFile: bool = False
    FlagImportSucessful: bool = False


@dataclass(frozen=True)
class RawMeasurementSample:
    """Raw measurement packet from the uTTA."""

    state: int
    pga_gain: int

    adc_diode: tuple[int, ...]
    adc_current: int

    thermocouples: tuple[float, ...]


@dataclass(frozen=True)
class MeasurementSample:
    """Calibrated measurement values."""

    state: int
    pga_gain: int

    diode_voltages: tuple[float, ...]
    current: float

    thermocouples: tuple[float, ...]



def _parse_float(data: Mapping[str, Any], keys: list[str], default: float) -> float:
    """Extracts the first matching float value from a mapping given candidate keys.

    Args:
        data (Mapping[str, Any]): Source key-value mapping.
        keys (list[str]): Candidate key names to check in order.
        default (float): Fallback value if no valid float is found.

    Returns:
        float: Parsed float value or default.
    """
    for k in keys:
        if k in data:
            try:
                return float(str(data[k]).replace(",", ".").replace('"', ''))
            except ValueError:
                continue
    return default


def _get_float(data: Mapping[str, Any], keys: list[str], default: float) -> float:
    """Extracts the first matching float value from a typed mapping given candidate keys.

    Args:
        data (Mapping[str, Any]): Source key-value mapping.
        keys (list[str]): Candidate key names to check in order.
        default (float): Fallback value if no valid float is found.

    Returns:
        float: Parsed float value or default.
    """
    for k in keys:
        if k in data:
            try:
                return float(data[k])
            except ValueError:
                continue
    return default


from collections.abc import Mapping


def validate_system_calibration(calibration: Mapping[str, AdcChannelCalibration],) -> tuple[bool, list[str]]:
    """Validate the completeness of the system calibration.

    Checks whether all required calibration channels defined in
    _DEFAUL_CAL_CHANNELS are present and contain valid calibration
    objects.

    Args:
        calibration (Mapping[str, AdcChannelCalibration]): Dictionary
            containing calibration data indexed by channel name.

    Returns:
        tuple[bool, list[str]]: Validation status and a list of
            missing or invalid calibration channel names.
    """
    invalid_channels = [
        channel
        for channel in _DEFAULT_CAL_CHANNELS
        if not isinstance(
            calibration.get(channel),
            AdcChannelCalibration,
        )
    ]

    return len(invalid_channels) == 0, invalid_channels
