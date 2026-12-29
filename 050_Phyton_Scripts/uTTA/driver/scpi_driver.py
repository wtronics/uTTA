#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    utta_SCPI_Driver.py
Description:    Serial Port SCPI Driver for the uTTA measurement device.
                Includes all necessary functions to control the device.

    [ Application ] ---> (_send_command) ---> [ Serial Port TX ]
       ^                                           |
       |                                           v
    [ Queues: response_queue / meas_data_queue ] <-- (_reader_loop Thread) <-- [ Serial Port RX ]

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           11.01.2026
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

import os
import queue
import re
import textwrap
import threading
import time
from datetime import datetime
from typing import Any, IO

import serial
import serial.tools.list_ports

import driver.scpi_constants as scpi_consts
from in_out.cal_files import read_calfile2dict
from core.models import AdcChannelCalibration, TspSensorCalibration, MeasurementSample, RawMeasurementSample, ChannelConfig


def list_serial_ports(pid: str | None = None, vid: str | None = None, name: str | None = None) -> list[dict[str, Any]]:
    """Lists all available hardware and software COM serial ports.

    Optionally filters USB devices based on PID, VID, or device name.

    Args:
        pid (str | None): Product ID filter for USB devices.
        vid (str | None): Vendor ID filter for USB devices.
        name (str | None): Device name description filter.

    Returns:
        list[dict[str, Any]]: Matching serial port records with device, name, manufacturer, and hwid properties.
    """
    # Get all available serial ports from the system.
    ports = serial.tools.list_ports.comports()
    out_ports = []
    if ports:
        # Filter ports that match all supplied criteria.
        for port in ports:
            include = True
            if pid and f":{pid}" not in port.hwid:
                include = False
            if vid and f"{vid}:" not in port.hwid:
                include = False
            if name and name not in port.description:
                include = False

            port_info = {
                "device": port.device,
                "name": port.description,
                "manufacturer": port.manufacturer if port.manufacturer else "Unknown",
                "hwid": port.hwid,
            }
            if include:
                out_ports.append(port_info)

    return out_ports


class uTTA_Serial_Communication:
    """Manages serial port communication stack for the uTTA measurement device."""

    MAX_RX_CHUNK_SIZE = 65536

    def __init__(self, port: str, baudrate: int = 250000):
        """Initializes the serial communication connection and spawns reader threads.

        Args:
            port (str): Serial port descriptor string (e.g., 'COM3').
            baudrate (int): Baud rate for communication.
        """
        self.ser = serial.Serial(port, baudrate, timeout=1, write_timeout=2)
        self.running = True
        self.send_termination = "\n"
        self.device_id = None
        self._channels = ChannelConfig()

        # Separate locks for serial I/O and shared reader/writer state.
        self._io_lock = threading.Lock()
        self._state_lock = threading.Lock()

        self._response_qualifier: str | None = None
        self._multiline_response: bool = False
        self._multiline_buffer: list[str] = []
        self._stream_file: IO[str] | None = None
        self._stream_skip_first_line: bool = False
        self._stream_header_skipped: bool = False
        self._rx_buffer = bytearray()
        self._last_raw_sample: RawMeasurementSample | None = None
        self.line_count = 0
        self._measurement_running = scpi_consts.MeasureAction.STOP

        # Queue for standard command responses.
        self.response_queue: queue.Queue[str] = queue.Queue()

        # Queue for incoming asynchronous measurement data streams.
        self.meas_data_queue: queue.Queue[str] = queue.Queue()

        # Queue for bidirectional TX/RX serial monitor events.
        self.monitor_queue: queue.Queue[tuple[str, str]] = queue.Queue()

        # Internal shadow copy of the device calibration.
        self.system_calibration: dict[str, AdcChannelCalibration] = {}
        self.v_offs0: float = 0.0
        self.v_offs1: float = 0.0

        print(f"Device Name: {self.ser.name}")

        # Continuous background reader thread for serial communication.
        self.read_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self.read_thread.start()

        self.error_codes = scpi_consts.error_codes

    @property
    def measurement_running(self) -> scpi_consts.MeasureAction:
        """Returns the current measurement running state thread-safely.

        Returns:
            scpi_consts.MeasureAction: Current measurement state.
        """
        with self._state_lock:
            return self._measurement_running

    @property
    def last_raw_sample(self) -> RawMeasurementSample | None:
        """Returns the most recently parsed raw measurement sample.

        Returns:
            RawMeasurementSample | None: Latest raw sample or None if unavailable.
        """
        with self._state_lock:
            return self._last_raw_sample


    @measurement_running.setter
    def measurement_running(self, value: scpi_consts.MeasureAction) -> None:
        """Updates the current measurement running state thread-safely.

        Args:
            value (scpi_consts.MeasureAction): New measurement state.
        """
        with self._state_lock:
            self._measurement_running = value

    def close(self) -> None:
        """Closes the active serial port connection and stops worker threads."""
        with self._state_lock:
            self.running = False
        if self.read_thread.is_alive():
            self.read_thread.join(timeout=2)
        with self._io_lock:
            if self.ser.is_open:
                self.ser.close()

    def _flush_received(self) -> None:
        """Clears all pending items from the response queue."""
        with self._state_lock:
            while not self.response_queue.empty():
                try:
                    self.response_queue.get_nowait()
                except queue.Empty:
                    break

    def _reset_rx_state_unlocked(self) -> None:
        """Resets response matching and streaming state; caller must hold _state_lock."""
        self._response_qualifier = None
        self._multiline_response = False
        self._multiline_buffer.clear()
        self._stream_file = None
        self._stream_skip_first_line = False
        self._stream_header_skipped = False
        self.line_count = 0

    def _reader_loop(self) -> None:
        """Serial communication reader loop.

        Cyclically reads available bytes from the serial port in large chunks,
        splits them into lines without copying the full buffer per line, and
        dispatches them to response_queue, meas_data_queue, or a stream file.
        """
        while True:
            with self._state_lock:
                if not self.running:
                    break

            chunk = b""
            try:
                with self._io_lock:
                    if self.ser.is_open and self.ser.in_waiting > 0:
                        read_len = min(self.ser.in_waiting, self.MAX_RX_CHUNK_SIZE)
                        chunk = self.ser.read(read_len)
            except (serial.SerialException, OSError):
                with self._state_lock:
                    if not self.running:
                        break
                time.sleep(0.05)
                continue

            if not chunk:
                # If bytes sit in _rx_buffer without a trailing newline during a command, check them.
                if self._rx_buffer:
                    with self._state_lock:
                        qualifier = self._response_qualifier
                    if qualifier is not None:
                        pending = self._rx_buffer.decode("utf-8", errors="replace").strip()
                        if qualifier.lower() in pending.lower():
                            self._rx_buffer.clear()
                            self._handle_rx_line(pending)
                time.sleep(0.005)
                continue


            self._rx_buffer.extend(chunk)

            # Parse all complete lines using an index offset to avoid O(N^2) buffer copies.
            start = 0
            while True:
                nl_pos = self._rx_buffer.find(b"\n", start)
                if nl_pos == -1:
                    break
                raw_line = self._rx_buffer[start:nl_pos]
                start = nl_pos + 1
                last_line = raw_line.decode("utf-8", errors="replace").strip()
                self._handle_rx_line(last_line)

            if start > 0:
                del self._rx_buffer[:start]

    def _handle_rx_line(self, last_line: str) -> None:
        """Classifies and queues a single received line under state lock.

        Args:
            last_line (str): Stripped UTF-8 line received from the device.
        """
        with self._state_lock:
            qualifier = self._response_qualifier
            multiline = self._multiline_response
            stream_file = self._stream_file

            if qualifier is not None and qualifier.lower() in last_line.lower():
                # Standard command confirmation or expected qualifier received.
                if stream_file is not None:
                    # Streaming mode: footer line completes the file without joining in RAM.
                    print(f"Received (stream EOF): \033[95m {last_line} \033[0m")
                    self.monitor_queue.put(("RX", last_line))
                    self.response_queue.put(last_line)
                elif multiline:
                    self._multiline_buffer.append(last_line)
                    self.line_count = len(self._multiline_buffer)
                    # Join once at completion instead of on every line (avoids O(N^2) overhead).
                    payload = "\n".join(self._multiline_buffer)
                    print(f"Received (multiline, {self.line_count} lines)")
                    self.monitor_queue.put(("RX", f"<multiline {self.line_count} lines, EOF: {last_line}>"))
                    self.response_queue.put(payload)
                else:
                    print(f"Received: \033[95m {last_line} \033[0m")
                    self.monitor_queue.put(("RX", last_line))
                    self.response_queue.put(last_line)
                self._reset_rx_state_unlocked()
                return

            if last_line.startswith("Error"):
                # Device returned an error message.
                print(f"\033[91mErr Received: {last_line} \033[0m")
                self.monitor_queue.put(("ERR", last_line))
                self.response_queue.put(last_line)
                self._reset_rx_state_unlocked()
                self._measurement_running = scpi_consts.MeasureAction.STOP
                return

            if last_line.startswith("#M;"):
                # Continuous measurement data packet.
                print(f"Meas  Received: \033[94m {last_line} \033[0m")
                self.monitor_queue.put(("RX", last_line))
                self.meas_data_queue.put(last_line)
                return

            if last_line.startswith("Measurement completed!"):
                # Signal indicating measurement process finish.
                self.monitor_queue.put(("RX", last_line))
                self._measurement_running = scpi_consts.MeasureAction.STOP
                return

            # Accumulate intermediate multiline or streamed payload lines.
            if stream_file is not None:
                if self._stream_skip_first_line and not self._stream_header_skipped:
                    self._stream_header_skipped = True
                else:
                    stream_file.write(f"{last_line}\n")
                    self.line_count += 1
            elif multiline:
                self._multiline_buffer.append(last_line)
                self.line_count = len(self._multiline_buffer)

    def _prepare_and_write(self, cmd: str, resp_qualifier: str | None, multiline_response: bool,
                           stream_file: IO[str] | None = None, skip_first_line: bool = False, ) -> None:
        """Resets response state atomically and writes the SCPI command to UART.

        Args:
            cmd (str): SCPI command string without termination.
            resp_qualifier (str | None): Expected response qualifier substring.
            multiline_response (bool): True if the command expects a multi-line response.
            stream_file (IO[str] | None): Optional open file handle to stream multiline lines directly to disk.
            skip_first_line (bool): True to omit the first framing header line when streaming.
        """
        with self._state_lock:
            while not self.response_queue.empty():
                try:
                    self.response_queue.get_nowait()
                except queue.Empty:
                    break

            self._response_qualifier = resp_qualifier
            self._multiline_response = multiline_response
            self._multiline_buffer.clear()
            self._stream_file = stream_file
            self._stream_skip_first_line = skip_first_line
            self._stream_header_skipped = False
            self.line_count = 0

            if cmd.startswith("MEAS:START"):
                self._measurement_running = scpi_consts.MeasureAction.START
            elif cmd.startswith("MEAS:STOP"):
                self._measurement_running = scpi_consts.MeasureAction.STOP

        full_cmd = f"{cmd}{self.send_termination}".encode("utf-8")
        print(f"Sending: \033[96m {full_cmd}, Multiline: {multiline_response}\033[0m")
        with self._io_lock:
            self.ser.write(full_cmd)
            self.monitor_queue.put(("TX", cmd))


    def _send_command_async(self, cmd: str, resp_qualifier: str | None = None, timeout: float = 2, multiline_response: bool = False) -> None:
        """Sends an SCPI command asynchronously without waiting for a synchronous response.

        Args:
            cmd (str): SCPI command string to transmit.
            resp_qualifier (str | None): Expected response prefix to validate completion.
            timeout (float): Maximum allowed wait window in seconds.
            multiline_response (bool): Indicates if response contains multiple lines.
        """
        _ = timeout
        self._prepare_and_write(cmd, resp_qualifier, multiline_response)

    def _check_async_command_complete(self) -> tuple[bool, str]:
        """Checks non-blockingly whether an asynchronous response has arrived.

        Returns:
            tuple[bool, str]: Completion flag and validated response or error string.
        """
        try:
            response = str(self.response_queue.get(timeout=0.001))
            return self.__validate_response(response)
        except queue.Empty:
            return False, ""

    def check_measurement_complete(self) -> bool:
        """Determines whether the active measurement procedure has finished.

        Returns:
            bool: True if measurement is completed or stopped, False otherwise.
        """
        return self._measurement_running != scpi_consts.MeasureAction.START

    def get_measurement_data(self) -> tuple[bool, str]:
        """Fetches the latest line from the measurement data queue.

        Returns:
            tuple[bool, str]: Tuple indicating data availability and raw string content.
        """
        try:
            return True, self.meas_data_queue.get_nowait()
        except queue.Empty:
            return False, ""

    def _send_command(self, cmd: str, resp_qualifier: str | None = None, timeout: float = 2, multiline_response: bool = False,
                      stream_file: IO[str] | None = None, skip_first_line: bool = False, ) -> tuple[bool, str]:
        """Sends an SCPI command and waits synchronously for matching response.

        Args:
            cmd (str): SCPI command string.
            resp_qualifier (str | None): Mandatory string qualifier expected in response.
            timeout (float): Maximum time in seconds to block for answer.
            multiline_response (bool): Indicates multi-line stream handling.
            stream_file (IO[str] | None): Optional open file handle for direct line-by-line streaming.
            skip_first_line (bool): True to omit the first header line in streaming mode.

        Returns:
            tuple[bool, str]: Tuple containing execution success status and device response output.
        """
        self._prepare_and_write(cmd, resp_qualifier, multiline_response, stream_file, skip_first_line)

        if resp_qualifier:
            try:
                response = self.response_queue.get(timeout=timeout)
                return self.__validate_response(response, expected_qualifier=resp_qualifier)
            except queue.Empty:
                with self._state_lock:
                    if self._response_qualifier == resp_qualifier:
                        self._reset_rx_state_unlocked()
                return False, f"1.100 {self.error_codes['1.100']}"
        return True, "No Query"

    def __validate_response(self, response: str, expected_qualifier: str | None = None) -> tuple[bool, str]:
        """Validates incoming device payload against the expected response qualifier.

        Args:
            response (str): Device output line string.
            expected_qualifier (str | None): Expected qualifier substring for this request.

        Returns:
            tuple[bool, str]: Tuple containing status boolean and formatted response/error string.
        """
        err_code = "0.000"
        if expected_qualifier is not None and expected_qualifier in response:
            return True, response
        if response.startswith("Error"):
            err_code = response.replace("Error ", "")
            if err_code in self.error_codes:
                err_text = f"{err_code} {self.error_codes[err_code]}"
            else:
                err_text = f"{err_code} Error - Unknown Error"
            return False, err_text
        return False, f"{err_code} Error -  Unknown Response Format"

    def identify_instrument(self) -> tuple[bool, str]:
        """Queries hardware identification and parses serial number.

        Returns:
            tuple[bool, str]: Success indicator and raw identification payload string.
        """
        success, msg = self._send_command("*IDN?", resp_qualifier=", uTTA, SN")
        if success:
            dev_sn = msg.split(", uTTA, SN")[1]
            dev_sn = dev_sn.split(",")[0]
            self.device_id = f"SN{dev_sn.strip()}"
            print(f"Device Serial Number: {self.device_id}")
        return success, msg

    def reset_instrument(self) -> tuple[bool, dict]:
        """Executes hardware soft reset and parses reboot system parameters.

        Returns:
            tuple[bool, dict]: Tuple containing execution success status and device parameters dictionary.
        """
        success, msg = self._send_command("*RST", resp_qualifier="RTC Time: ", timeout=10, multiline_response=True)
        info = {}
        if success:
            lines = msg.splitlines()
            for line in lines:
                match line:
                    case s if s.startswith("Manufacturer"):
                        info["Memory_Manufacturer"] = int(line.replace("Manufacturer       = ", "").strip(), 16)
                    case s if s.startswith("Device"):
                        info["Memory_Device_Type"] = int(line.replace("Device             = ", "").strip(), 16)
                    case s if s.startswith("Block size"):
                        line = line.replace("Block size         = ", "").strip()
                        items = line.split(" ")
                        info["Block_Size"] = int(items[0], 16)
                    case s if s.startswith("Block count"):
                        line = line.replace("Block count        = ", "").strip()
                        items = line.split(" ")
                        info["Block_Count"] = int(items[0], 16)
                    case s if s.startswith("Total size (in kB)"):
                        line = line.replace("Total size (in kB) = ", "").strip()
                        items = line.split(" ")
                        info["Total_Size_kB"] = int(items[0], 16)
                    case s if s.startswith("CALIBRATION_FILE:"):
                        line = line.replace("CALIBRATION_FILE: ", "").strip()
                        info["Calibration_File"] = line == "Available"
        else:
            info["Error"] = msg
        return success, info

    def get_system_clock(self) -> tuple[bool, datetime | None]:
        """Fetches the internal real-time clock timestamp from the target device.

        Returns:
            tuple[bool, datetime | None]: Status indicator and parsed datetime object if available.
        """
        self._flush_received()
        success, msg = self._send_command("SYST:CLOCK?", resp_qualifier="#TIME")
        if success:
            msg = msg.replace("#TIME ", "")
            date_time = datetime.strptime(msg, "%d.%m.%Y %H:%M:%S")
            return success, date_time
        return success, None

    def sync_system_time(self) -> None:
        """Checks the uTTA RTC against the PC clock and updates it if drift >= 10 seconds."""
        _, utta_time = self.get_system_clock()
        system_time = datetime.now()
        if utta_time:
            d_time = abs(utta_time - system_time)
            print(f"System Time {system_time}, uTTA-Time {utta_time}, Difference {d_time.seconds}")

            # Re-synchronize when deviation equals or exceeds 10 seconds.
            if d_time.seconds >= 10:
                self.set_system_date(datetime.now())
                self.set_system_time(datetime.now())

    def set_system_time(self, sys_time: datetime) -> bool:
        """Sets target device clock time component.

        Args:
            sys_time (datetime): Time source instance.

        Returns:
            bool: True on success, False otherwise.
        """
        success = False
        if sys_time:
            timestr = datetime.strftime(sys_time, "%H,%M,%S")
            success, _ = self._send_command(f"SYST:CLOCK TIME,{timestr}")
        return success

    def set_system_date(self, sys_date: datetime) -> bool:
        """Sets the uTTA device system date to the given date.

        Args:
            sys_date (datetime): Date to be set on the device.

        Returns:
            bool: True when executed successfully, False otherwise.
        """
        success = False
        if sys_date:
            datestr = datetime.strftime(sys_date, "%d,%m,%Y")
            success, _ = self._send_command(f"SYST:CLOCK DATE,{datestr}")
        return success

    def memory_speedtest(self) -> int:
        """Performs a memory speed test to check if the attached SPI flash can keep up with the demands during
        the high sample rate period of the measurement.
        This function is locked during any measurement and can only be performed while the measurement is stopped. 

        Returns:
            int: Required write duration in milliseconds, or -1 on error.
        """
        success, msg = self._send_command("MEM:WRITE", resp_qualifier="Write took ", timeout=30)
        if success:
            msg = msg.replace("Write took ", "").replace(" ms", "")
            return int(msg)
        return -1

    def delete_file(self, file_name: str) -> bool:
        """Delete file from SPI Flash file system. This function can't delete folder, files only!
        This function is locked during any measurement and can only be performed while the measurement is stopped. 

        Args:
            file_name (str): Full target file name including relative paths and extension.

        Returns:
            bool: True on success, False otherwise.
        """
        success = False
        if file_name:
            success, _ = self._send_command(f"MEM:DEL  {file_name}", resp_qualifier="Deleted: ")
        return success

    def write_calibration_file(self, file_name: str) -> bool:
        """Writes the uTTA device calibration data from a given calibration file to the device.
        To perform this operation the existing device calibration must be deleted before writing a new calibration file.
        Furthermore, the device serial number in the calibration file must match the serial number of the connected device.
        Otherwise, the calibration file will not be written to the device.
        This function is locked during any measurement and can only be performed while the measurement is stopped. 

        Args:
            file_name (str): Local path string ending in *.ucf containing calibration parameters.

        Returns:
            bool: True if calibration upload and commit succeeded, False otherwise.
        """
        success = False
        if file_name.endswith(".ucf"):
            dev_cal_data, dev_meta_data, _ = read_calfile2dict(file_name)
            dev_serial = dev_meta_data["DEVICE_INFO"]["SN"].replace('"', "")
            print(f"Calibration file for {dev_serial}")
            if dev_serial == self.device_id:
                success_all = True
                scaling_factor = 1.0
                for key, cal_set in dev_cal_data.items():
                    cmd = (
                        f"SYST:CAL {key},{cal_set.offset * scaling_factor},"
                        f"{cal_set.lin_gain * scaling_factor},{cal_set.quad_gain * scaling_factor}"
                    )
                    print(cmd)
                    ok, _ = self._send_command(cmd, resp_qualifier="#CAL ")
                    success_all = success_all and ok
                if success_all:
                    ok, _ = self._send_command("SYST:SAVE", resp_qualifier="Calibration written")
                    success_all = success_all and ok
                return success_all
            # TODO: Test if all this works
            print("Device ID doesn't match calibration file")
        return success

    def read_directory(self, directory: str = r"/") -> tuple[bool, str | list]:
        """Recursively reads the contents of a directory on the device. Files and Folders are reported in a list of strings.
        This function is locked during any measurement and can only be performed while the measurement is stopped. 

        Args:
            directory (str): Target root directory path. Defaults to r'/'.

        Returns:
            tuple[bool, str | list]: Status indicator and list of file dictionaries or error string.
        """
        outfiles = []
        success, msg = self._send_command(f"MEM:DIR {directory}", resp_qualifier="#END", multiline_response=True)
        if success:
            for line in msg.splitlines():
                if line.startswith("reg "):
                    items = line.replace("reg ", "").split("\t")
                    outfiles.append({"Name": items[0], "Size": items[1]})
        else:
            outfiles = msg
        return success, outfiles

    def download_file(self, file_name: str = r"/", timeout: int = 300) -> tuple[bool, str]:
        """Downloads a data file synchronously from hardware flash storage.
        This function blocks during download.

        Args:
            file_name (str): Target file path. Defaults to r'/'.
            timeout (int): Timeout threshold in seconds. Defaults to 300.

        Returns:
            tuple[bool, str]: Success status and processed file content or error string.
        """
        success, msg = self._send_command(f"MEM:READ {file_name}",
                                          resp_qualifier="Read took ",
                                          timeout=timeout,
                                          multiline_response=True, )
        if success:
            msg = self.process_downloaded_file(msg)
        return success, msg

    def download_file_to_path(self, file_name: str, dest_path: str | os.PathLike, timeout: int = 300, ) -> tuple[bool, str]:
        """Streams a flash file directly to disk to avoid large RAM spikes and GC stalls.

        Args:
            file_name (str): Remote target file path on the device flash.
            dest_path (str | os.PathLike): Local file path to write the streamed data into.
            timeout (int): Timeout threshold in seconds. Defaults to 300.

        Returns:
            tuple[bool, str]: Success status and EOF footer message or error string.
        """
        with open(dest_path, "w", encoding="utf-8", buffering=65536) as out_f:
            success, msg = self._send_command(
                f"MEM:READ {file_name}",
                resp_qualifier="Read took ",
                timeout=timeout,
                multiline_response=True,
                stream_file=out_f,
                skip_first_line=True,
            )
        return success, msg

    def download_file_v2(self, file_name: str = r"/", timeout: int = 300) -> None:
        """Starts a non-blocking download of a measurement file from the uTTA device.
        This is a non blocking function. Download progress must be checked in a spearate call. 
        Example implementation of a possible read out of the progress
            while True:
                success, msg = self._check_async_command_complete()
                if success:
                    return success, self.process_downloaded_file(msg)     
                else:
                    print(f"Number of lines read: {self.line_count}")
                    time.sleep(0.2)

        Args:
            file_name (str): Target file path. Defaults to r'/'.
            timeout (int): Operation timeout in seconds. Defaults to 300.
        """
        self._send_command_async(f"MEM:READ {file_name}",
                                 resp_qualifier="Read took ",
                                 timeout=timeout,
                                 multiline_response=True, )

    def process_downloaded_file(self, fil_data: str) -> str:
        """Removes framing header and footer lines from a downloaded file dump.

        Args:
            fil_data (str): Raw string output received from memory dump.

        Returns:
            str: Cleaned string containing payload lines only.
        """
        lines = fil_data.splitlines()
        if len(lines) >= 2:
            del lines[0]
            del lines[-1]
        return "\n".join(lines)

    def upload_file(self, file_path: str) -> tuple[bool, dict]:
        """Uploads a local file to device flash or applies a .ucf calibration file.

        For .ucf files, the existing Cali.ucf entry is deleted, the file is
        written via write_calibration_file, and the device is reset so the new
        calibration is loaded into active RAM. All other files use MEM:UPL.

        Args:
            file_path (str): Local filesystem source path.

        Returns:
            tuple[bool, dict]: Success status and execution status dictionary.
        """
        status: dict[str, Any] = {}
        if not file_path:
            status["Error"] = "No file path provided"
            return False, status

        if not os.path.isfile(file_path):
            status["Error"] = f"File not found: {file_path}"
            return False, status

        if os.path.splitext(file_path)[1].lower() == ".ucf":
            return self._upload_calibration_file(file_path)

        file_name = os.path.basename(file_path)
        with open(file_path, "r", encoding="utf-8") as send_file:
            file_content = send_file.readlines()
        return self.__file_upload(file_name, file_content)

    def _upload_calibration_file(self, file_path: str) -> tuple[bool, dict]:
        """Replaces Cali.ucf, writes calibration via driver, and reloads via reset.

        Args:
            file_path (str): Local path to a .ucf calibration file.

        Returns:
            tuple[bool, dict]: Success status and step-by-step status dictionary.
        """
        status: dict[str, Any] = {"Calibration_File": os.path.basename(file_path)}

        if not self.delete_file("Cali.ucf"):
            status["Error"] = "Failed to delete existing Cali.ucf"
            return False, status
        status["Deleted_Existing"] = True

        if not self.write_calibration_file(file_path):
            status["Error"] = "Failed to write calibration file"
            return False, status
        status["Written"] = True

        reset_ok, reset_info = self.reset_instrument()
        status["Reset_Info"] = reset_info
        if not reset_ok:
            status["Error"] = f"Reset after calibration failed: {reset_info}"
            return False, status
        status["Reloaded_RAM"] = True
        return True, status


    def __file_upload(self, file_name: str, file_contents: list[str], interline_delay: float = 0.02, ) -> tuple[bool, dict]:
        """Uploads raw file lines across the serial link.

        Args:
            file_name (str): Target filename restricted to maximum length limits.
            file_contents (list[str]): List of line strings to transmit.
            interline_delay (float): Pacing delay in seconds between lines. Defaults to 0.02.

        Returns:
            tuple[bool, dict]: Success flag and dictionary of status results or errors.
        """
        tx_max_chunk_size = 64
        status: dict[str, Any] = {}
        l_delay = min(1.0, max(interline_delay, 0.01))

        # Sanitize and truncate target file name for device filesystem limits.
        f_name = re.sub("[^a-zA-Z0-9._]", "_", file_name)
        f_name_parts = f_name.split(".")
        name = f_name_parts[0]
        max_chars = 16 - (1 + len(f_name_parts[-1]))
        f_name_parts[0] = name[:max_chars] if len(name) > max_chars else name
        f_name = ".".join(f_name_parts)

        success, msg = self._send_command(f"MEM:UPL {f_name}",
                                          resp_qualifier="Entering File upload Mode for File:",
                                          timeout=5, )
        if success:
            status["File_Name"] = msg.replace("Entering File upload Mode for File:", "").strip()
            for line in file_contents:
                if len(line) > tx_max_chunk_size:
                    print(f"Line >{line}< is too long. This line will be shortened!")
                    line = line[:tx_max_chunk_size]

                if len(line.strip()) < 1:
                    print("\033[95m Padding empty line\033[0m")
                    line = "#"

                success, msg = self._send_command(f"{line.strip()}", resp_qualifier="Writing: ")
                time.sleep(l_delay)

                if not success:
                    status["Error"] = msg
                    break

            if success:
                success, msg = self._send_command("<EOF>",
                                                  resp_qualifier="Received end of file flag, closing file!",
                                                  timeout=5, )
                if not success:
                    status["Error"] = msg
        else:
            status["Error"] = msg

        return success, status

    def set_cooling_time(self, t_cool: int) -> tuple[bool, dict]:
        """Sets the cooling time for the next measurement.
        The cooling time is the interval between the heating time and the end of the measurement.
        This parameter is locked during any measurement and can only be written while the measurement is stopped. 

        Args:
            t_cool (int): Cooling time duration in seconds (Range: 60...21600).

        Returns:
            tuple[bool, dict]: Success status and execution metrics or error detail.
        """
        success = False
        status: dict[str, Any] = {}
        if t_cool >= 0:
            success, msg = self._send_command(f"MEAS:TIM:COOL {t_cool * 1000}", resp_qualifier="MEAS:TIM ")
            if success:
                status = self.__parse_timing_response(msg)
            else:
                status["Error"] = msg
        return success, status

    def set_heating_time(self, t_heat: int) -> tuple[bool, dict]:
        """Sets the heating time for the next measurement. The heating time is the period when the JUT is heated by the heating current.
        This parameter is locked during any measurement and can only be written while the measurement is stopped. 

        Args:
            t_heat (int): Heating time in seconds (Range: 60...10800, or 0 for TSP calibration).

        Returns:
            tuple[bool, dict]: Success status and execution metrics or error detail.
        """
        success = False
        status: dict[str, Any] = {}
        if t_heat >= 0:
            success, msg = self._send_command(f"MEAS:TIM:HEAT {t_heat * 1000}", resp_qualifier="MEAS:TIM ")
            if success:
                status = self.__parse_timing_response(msg)
            else:
                status["Error"] = msg
        return success, status

    def set_preheating_time(self, t_preheat: int) -> tuple[bool, dict]:
        """Sets the pre-heating time for the next measurement. The heating time is the period when the JUT is heated by the heating current.
        This parameter is locked during any measurement and can only be written while the measurement is stopped. 
        Args:
            t_preheat (int): Pre-heating duration in seconds (Range: 30...21600).

        Returns:
            tuple[bool, dict]: Success status and execution metrics or error detail.
        """
        success = False
        status: dict[str, Any] = {}
        if t_preheat >= 0:
            success, msg = self._send_command(f"MEAS:TIM:PRE {t_preheat * 1000}", resp_qualifier="MEAS:TIM ")
            if success:
                status = self.__parse_timing_response(msg)
            else:
                status["Error"] = msg
        return success, status

    def get_time_settings(self) -> tuple[bool, dict]:
        """Queries configured timing durations (preheat, heat, cool) from device.

        Returns:
            tuple[bool, dict]: Success flag and parameter map dictionary.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command("MEAS:TIME?", resp_qualifier="MEAS:TIM ")
        if success:
            status = self.__parse_timing_response(msg)
        else:
            status["Error"] = msg
        return success, status

    def __parse_timing_response(self, time_resp: str) -> dict:
        """Parses hardware timing output into a dictionary.

        Args:
            time_resp (str): Raw string parameter returned from device query.

        Returns:
            dict: Parsed timing parameters dictionary or error entry.
        """
        measure_times: dict[str, Any] = {}
        if time_resp:
            times = time_resp.replace("MEAS:TIM ", "").split(";")
            if len(times) == 3:
                measure_times["T_Preheat"] = int(times[0]) / 1000
                measure_times["T_Heat"] = int(times[1]) / 1000
                measure_times["T_Cool"] = int(times[2]) / 1000
            else:
                measure_times["Error"] = "Too few parameters returned"
        return measure_times

    def set_dut_name(self, dut_name: str) -> tuple[bool, dict]:
        """Sets the DUT name (used as base file name for the next measurement).
        The file name shall not include a file extension. This is done by the uTTA device itself.
        This parameter is locked during a normal measurement and can only be written while the
        measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            dut_name (str): Alphanumeric name string (max 50 characters, no extension).

        Returns:
            tuple[bool, dict]: Success flag and dictionary containing target DUT_Name.
        """
        success = False
        status: dict[str, Any] = {}
        max_chars = 50
        if dut_name:
            name = (dut_name[:max_chars]) if len(dut_name) > max_chars else dut_name   # limit string to length
            name = re.sub("[^a-zA-Z0-9]", "_", name)
            success, msg = self._send_command(f"MEAS:DUT {name}", resp_qualifier="OK ")
            if success:
                status["DUT_Name"] = msg.replace("OK ", "").strip()
        else:
            status["Error"] = "No DUT name given"
        return success, status

    @staticmethod
    def split_measurement_note(description: str) -> list[str]:
        """Split a user note into up to four SCPI-compatible blocks.

        Explicit newlines start new blocks. Long paragraphs wrap at word
        boundaries when possible; blank lines are omitted. All content is
        validated before any SCPI command is transmitted.

        Args:
            description (str): Note text entered in the GUI.

        Returns:
            list[str]: Up to four ASCII blocks of at most 64 bytes each.

        Raises:
            TypeError: If description is not a string.
            ValueError: If characters are unsupported or the note is too long.
        """
        if not isinstance(description, str):
            raise TypeError("Measurement note must be a string")

        description = description.replace("\r\n", "\n").replace("\r", "\n")
        if any(
            (ord(char) < 32 and char != "\n")
            or ord(char) > 126
            or char in ",;"
            for char in description
        ):
            raise ValueError("Only printable ASCII without ',' or ';' is supported")

        blocks: list[str] = []
        for paragraph in description.split("\n"):
            paragraph = " ".join(paragraph.split())
            if not paragraph:
                continue
            blocks.extend(textwrap.wrap(
                paragraph,
                width=64,
                break_long_words=True,
                break_on_hyphens=False,
            ))
        if len(blocks) > 4:
            raise ValueError("Measurement note exceeds four blocks of 64 characters")
        if any(block == "-" for block in blocks):
            raise ValueError("A standalone '-' is reserved for the clear command")
        return blocks

    def clear_measurement_note(self) -> bool:
        """Clear all four note lines in device RAM.

        Returns:
            bool: True when the device acknowledges the global clear.
        """
        success, _ = self._send_command(
            "MEAS:NOTE 0,-", resp_qualifier="OK NOTE CLEAR"
        )
        return success

    def set_measurement_note(self, description: str) -> bool:
        """Replace the entire device note with a wrapped description.

        The text is validated before clearing. A clear is sent before any
        new blocks to ensure unused slots do not retain old content. If a
        block fails, a best-effort clear prevents partial descriptions from
        unintentionally appearing in the subsequent measurement file.

        Args:
            description (str): Arbitrary-length input, limited to four
                transmitted blocks containing at most 64 ASCII bytes each.

        Returns:
            bool: True if clear and every subsequent block were accepted.

        Raises:
            TypeError: If description is not a string.
            ValueError: If any unsupported character or excess text occurs.
        """
        blocks = self.split_measurement_note(description)
        if not self.clear_measurement_note():
            return False

        for index, block in enumerate(blocks):
            success, _ = self._send_command(
                f"MEAS:NOTE {index},{block}",
                resp_qualifier=f"OK NOTE {index}",
            )
            if not success:
                self.clear_measurement_note()
                return False
        return True

    def set_ch_description(self, meas_ch_no: int, calibration: TspSensorCalibration) -> tuple[bool, TspSensorCalibration | None]:
        """Set a TSP calibration and return the device-confirmed dataclass.
        This parameter is locked during a normal measurement and can only be written while 
        the measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            meas_ch_no (int): Zero-based measurement channel index (0 for heated, 1..3 for monitored).
            calibration (TspSensorCalibration): Name, coefficients, and calibration status.
        Returns:
            tuple[bool, TspSensorCalibration | None]: Success status and device-confirmed parameters or error.
                        None indicates either a command error or an invalid device response.
        """
        try:
            cmd = calibration.to_scpi_chdesc_command(meas_ch_no)
        except (AttributeError, TypeError, ValueError) as exc:
            print(f"Invalid TSP calibration: {exc}")
            return False, None
        success, response = self._send_command(cmd, resp_qualifier="#CH ")
        if not success:
            print(f"MEAS:CHDESC failed: {response}")
            return False, None
        try:
            confirmed = TspSensorCalibration.from_scpi_chdesc_response(
                response, calibration, meas_ch_no
            )
        except (ValueError, TypeError) as exc:
            print(f"Invalid MEAS:CHDESC response: {exc}")
            return False, None
        return True, confirmed

    def set_measure(self, action: scpi_consts.MeasureAction) -> tuple[bool, str]:
        """Triggers or stops an active device measurement run.

        Args:
            action (scpi_consts.MeasureAction): MeasureAction.START or MeasureAction.STOP.

        Returns:
            tuple[bool, str]: Success flag and raw text message or status string.
        """
        if action == scpi_consts.MeasureAction.START:
            return self._send_command("MEAS:START", resp_qualifier="OK")
        if action == scpi_consts.MeasureAction.STOP:
            return self._send_command("MEAS:STOP", resp_qualifier="Measurement completed!", timeout=15)
        return False, f"1.001 {self.error_codes['1.001']}"

    def set_mode(self, mode: scpi_consts.SystemModes) -> tuple[bool, str]:
        """Sets the operating mode of the target measurement device.

        Args:
            mode (scpi_consts.SystemModes): Target operating mode enum.

        Returns:
            tuple[bool, str]: Success status and execution response payload.
        """
        return self._send_command(f"SYST:MODE {mode.name}", resp_qualifier="OK")

    def get_system_calibration(self) -> tuple[bool, dict[str, AdcChannelCalibration]]:
        """Read device calibration entries as typed dataclasses.
        The dictionary keys are hardware calibration identifiers. The DAC
        conversion factor is retained from the original SCPI driver.

        Returns:
            tuple[bool, dict[str, AdcChannelCalibration]]: On success, the
            calibration mapping; on failure, an empty dictionary.
        """
        success, msg = self._send_command("SYST:CAL?", resp_qualifier="#EOF", multiline_response=True)
        if not success:
            print(f"SYST:CAL? failed: {msg}")
            return False, {}
        result: dict[str, AdcChannelCalibration] = {}
        try:
            for line in msg.splitlines():
                line = line.strip()
                if not line or line == "#EOF" or line == "CALIBRATION_FILE: Available":
                    continue
                cal = AdcChannelCalibration.from_scpi_line(line)
                result[cal.parameter_name] = cal
        except (ValueError, OverflowError) as exc:
            print(f"Invalid SYST:CAL? response: {exc}")
            return False, {}

        self.system_calibration = result
        return True, result

    def get_system_error_status(self) -> tuple[bool, list]:
        """Reads hardware event status register (*ESR?) flags.

        Returns:
            tuple[bool, list]: Success indicator and list of active system error events.
        """
        outfiles = []
        success, msg = self._send_command("*ESR?", resp_qualifier="#ERR", multiline_response=True)
        if not success:
            outfiles.append(msg)
        return success, outfiles

    def get_system_status(self) -> tuple[bool, dict]:
        """Queries device status byte register (*STB?).

        Returns:
            tuple[bool, dict]: Success status and mapped Status/Error hexadecimal bitfields.
        """
        ret_val: dict[str, Any] = {}
        success, msg = self._send_command("*STB?", resp_qualifier="SYST:STAT ")
        if success:
            print(msg)
            payload = msg.replace("SYST:STAT ", "").strip()
            ret_val = {"Errors": int(payload[:2], 16),
                       "Status": int(payload[2:], 16), }
        else:
            ret_val["Error"] = msg
        return success, ret_val

    def set_offset_voltage(self, channel: scpi_consts.OffsetChannel, voltage: float) -> tuple[bool, str]:
        """Sets a channel's offset voltage in Volts.
        The settable range ist roughly between -2.5V and 2.5V. Nevertheless, the gain of the last 
        amplifier stage will limit the useful range to less.
        This parameter is locked during a normal measurement and can only be written while the 
        measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            channel (scpi_consts.OffsetChannel): Target channel selector enum.
            voltage (float): Offset voltage value in Volts.

        Returns:
            tuple[bool, str]: Success status and execution response text or mapped error label.
        """
        success, msg = self._send_command(f"MEAS:SET VOFF,{channel.value},{voltage * 1000}", resp_qualifier="OK ")
        if success:
            ret_val = int(msg.replace("OK ", "").strip())
            if ret_val == -2:
                return False, f"1.003 {self.error_codes['1.003']}"
            if ret_val == 2:
                return False, f"3.007 {self.error_codes['3.007']}"
            if ret_val == 1:
                if channel == scpi_consts.OffsetChannel.CH0:
                    self.v_offs0 = voltage

                elif channel == scpi_consts.OffsetChannel.Ch1_2_3:
                    self.v_offs1 = voltage
                return True, "OK"
            return False, f"1.003 {self.error_codes['1.003']}"
        return success, msg

    def set_sense_current(self, channel: int, i_sense: float) -> tuple[bool, str]:
        """Sets the sense current for sensing JUT temperatures.
        The settable range ist roughly between 10µA and 11mA. Typically 10mA is a good value to start with.
        The channel input parameter is a placeholder in case this value will be settable on a channel basis in the future.
        This parameter is locked during a normal measurement and can only be written while the measurement is stopped. 
        In Test-Mode the parameter can be changed on the fly.

        Args:
            channel (int): Target channel index (reserved placeholder, forced to 0).
            i_sense (float): Excitation current value in Amperes.

        Returns:
            tuple[bool, str]: Success status and execution result string.
        """
        _ = channel
        ch = 0  # Forced to zero.
        success, msg = self._send_command(f"MEAS:SET ISEN,{ch},{i_sense * 1000000}", resp_qualifier="OK ")
        if success:
            ret_val = int(msg.replace("OK ", "").strip())
            if ret_val == -2:
                return False, f"1.003 {self.error_codes['1.003']}"
            if ret_val == 2:
                return False, f"3.007 {self.error_codes['3.007']}"     # No device calibration available
            if ret_val == 1:
                return True, "OK"
            return False, f"1.003 {self.error_codes['1.003']}"
        return success, msg

    def set_pga_gain(self, gain: int, mode: scpi_consts.PGA_GainSetModes) -> tuple[bool, dict]:
        """Sets the PGA gain for channel 0.
        This parameter is locked during a normal measurement
        and can only be written while the measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            gain (int): Discrete gain index value (0..3).
            mode (scpi_consts.PGA_GainSetModes): Phase mode selector (Heating, Cooling, All).

        Returns:
            tuple[bool, dict]: Success status and dictionary of PGA gain settings or Error.
        """
        measure_gains: dict[str, Any] = {}
        if mode == scpi_consts.PGA_GainSetModes.ALL:
            cmd = f"SYST:GAIN {gain}"
        else:
            cmd = f"SYST:GAIN {mode.name.upper()},{gain}"

        success, msg = self._send_command(cmd, resp_qualifier="#PGA ")
        if success:
            measure_gains = self.__parse_pga_gains(msg)
        else:
            measure_gains["Error"] = msg
        return success, measure_gains

    def get_pga_gain(self) -> tuple[bool, dict]:
        """Reads the PGA settings for channel 0 across all phases.
        There is no dedicated getter function for each setting. 
        This function will return the settings for all phases including the currently applied setting.

        Returns:
            tuple[bool, dict]: Success status and dictionary of PGA gain settings or Error.
        """
        measure_gains: dict[str, Any] = {}
        success, msg = self._send_command("SYST:GAIN?", resp_qualifier="#PGA ")
        if success:
            measure_gains = self.__parse_pga_gains(msg)
        else:
            measure_gains["Error"] = msg
        return success, measure_gains

    def __parse_pga_gains(self, msg: str) -> dict:
        """Parses PGA status response text into a dictionary.

        Args:
            msg (str): Device response output payload string.

        Returns:
            dict: Parsed PGA settings map or error explanation entry.
        """
        gains = msg.replace("#PGA ", "").strip().split(";")
        if len(gains) == 3:
            return {"Set": int(gains[0]), "Cooling": int(gains[1]), "Heating": int(gains[2])}
        return {"Error": "Too few parameters returned"}

    def control_ext_power_supply(self, enable: bool) -> tuple[bool, dict]:
        """Controls the external power supply output (the optocoupler).
        This output can be used to control an external power supply.
        e.g. it can be used to disable the power supply after the heating
        phase to reduce leakage currents through the MOSFET stage.
        This parameter is locked during a normal measurement and can only be written while 
        the measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            enable (bool): True enables output, False disables output.

        Returns:
            tuple[bool, dict]: Success status and output state dictionary.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command(f"SYST:PSU {enable}", resp_qualifier="#PSU ")
        if success:
            status["PSU"] = bool(int(msg.replace("#PSU ", "")))
        else:
            status["Error"] = msg
        return success, status

    def get_ext_power_supply(self) -> tuple[bool, dict]:
        """Reads the current control status of the external power supply output.

        Returns:
            tuple[bool, dict]: Success status and PSU state dictionary.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command("SYST:PSU?", resp_qualifier="#PSU ")
        if success:
            status["PSU"] = bool(int(msg.replace("#PSU ", "")))
        else:
            status["Error"] = msg
        return success, status

    def control_gate_driver_power(self, enable: bool) -> tuple[bool, dict]:
        """Controls the power supply for the heating power stage.
        e.g. it can be used to disable the power supply for the power stage  after the 
        heating phase to reduce quiesent current and improve battery lifetime.
        This parameter is locked during a normal measurement and can only be written while 
        the measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            enable (bool): True enables gate driver power, False disables power.

        Returns:
            tuple[bool, dict]: Success status and Gate_Drive_Power state dictionary.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command(f"SYST:GDPOW {enable}", resp_qualifier="#GD ")
        if success:
            status["Gate_Drive_Power"] = bool(int(msg.replace("#GD ", "")))
        else:
            status["Error"] = msg
        return success, status

    def get_gate_driver_power(self) -> tuple[bool, dict]:
        """Queries the power state of the internal power stage gate driver circuit.

        Returns:
            tuple[bool, dict]: Success status and Gate_Drive_Power state map.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command("SYST:GDPOW?", resp_qualifier="#GD ")
        if success:
            status["Gate_Drive_Power"] = bool(int(msg.replace("#GD ", "")))
        else:
            status["Error"] = msg
        return success, status

    def control_heating_power_stage(self, enable: bool) -> tuple[bool, dict]:
        """Controls the heating power stage switch.
        This parameter is locked during a normal measurement and can only be written while 
        the measurement is stopped. In Test-Mode the parameter can be changed on the fly.

        Args:
            enable (bool): True enables the power stage, False disables it.

        Returns:
            tuple[bool, dict]: Success status and Heating_Power_Stage state dictionary.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command(f"SYST:POWER {enable}", resp_qualifier="#PWSTG ")
        if success:
            status["Heating_Power_Stage"] = bool(int(msg.replace("#PWSTG ", "")))
        else:
            status["Error"] = msg
        return success, status

    def get_heating_power_stage(self) -> tuple[bool, dict]:
        """Queries the target power stage output switch status.

        Returns:
            tuple[bool, dict]: Success status and Heating_Power_Stage state dictionary.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command("SYST:POWER?", resp_qualifier="#PWSTG ")
        if success:
            status["Heating_Power_Stage"] = bool(int(msg.replace("#PWSTG ", "")))
        else:
            status["Error"] = msg
        return success, status

    def get_gate_driver_power_good(self) -> tuple[bool, dict]:
        """Queries the hardware power-good status signal from the gate driver.

        Returns:
            tuple[bool, dict]: Success status and Gate_Driver_Power_Good indicator map.
        """
        status: dict[str, Any] = {}
        success, msg = self._send_command("SYST:PWUV?", resp_qualifier="#UVLO ")
        if success:
            status["Gate_Driver_Power_Good"] = bool(int(msg.replace("#UVLO ", "")))
        else:
            status["Error"] = msg
        return success, status

    def set_console_sample_rate(self, sample_rate: float) -> tuple[bool, dict]:
        """Configures console output streaming sample rate for calibration tasks.

        Args:
            sample_rate (float): Desired rate in Samples/second (Range: 0.4 S/s to 40 S/s).

        Returns:
            tuple[bool, dict]: Success status and updated Console_Sample_Rate mapping.
        """
        status: dict[str, Any] = {}
        sr = int((1 / sample_rate) * 1000)
        success, msg = self._send_command(f"SYST:RATE {sr}", resp_qualifier="#CSR ")
        if success:
            ret_sr = int(msg.replace("#CSR ", ""))
            status["Console_Sample_Rate"] = 1.0 / float(ret_sr / 1000)
        else:
            status["Error"] = msg
        return success, status

    def calibrate_measurement(self, raw: RawMeasurementSample) -> MeasurementSample:
        """Applies channel calibration to a raw measurement sample.

        Args:
            raw (RawMeasurementSample): Uncalibrated ADC sample from the device.

        Returns:
            MeasurementSample: Calibrated diode voltages, current, and thermocouple temperatures.
        """
        cal = self.system_calibration
        diode_voltages = []

        for ch in range(self._channels.diode_count):
            # Select differential amplifier calibration.
            diff_cal = cal[f"DIFF{ch}"]

            if ch == 0:
                # Variable PGA for heated channel.
                pa_name = f"PA_0{raw.pga_gain}"
                v_offset = self.v_offs0
            else:
                # Fixed gain for monitored channels.
                pa_name = f"PA_{ch}0"
                v_offset = self.v_offs1

            pa_cal = cal[pa_name]
            voltage = AdcChannelCalibration.scale_signal_chain(adc_counts=raw.adc_diode[ch],
                                                               pa_cal=pa_cal,
                                                               diff_cal=diff_cal,
                                                               v_offset=v_offset, )
            diode_voltages.append(float(voltage))

        current = cal["ADC_I"].scale_current_channel(raw.adc_current)

        return MeasurementSample(
            state=raw.state,
            pga_gain=raw.pga_gain,
            diode_voltages=tuple(diode_voltages),
            current=float(current),
            thermocouples=raw.thermocouples,
        )

    def parse_measurement_line(self, line: str) -> RawMeasurementSample | None:
        """Parses a raw SCPI measurement data packet.
        Message Format:

        #M;dd;dd;dddd;dddd;dddd;dddd;ff.ff;ff.ff;ff.ff;ff.ff\n
            ^  ^   ^    ^    ^    ^    ^     ^     ^     ^-------- Thermocouple 4 temperature value  [0.0...127.0]
            |  |   |    |    |    |    |     |     +-------------- Thermocouple 3 temperature value  [0.0...127.0]
            |  |   |    |    |    |    |     +-------------------- Thermocouple 2 temperature value  [0.0...127.0]
            |  |   |    |    |    |    +-------------------------- Thermocouple 1 temperature value  [0.0...127.0]
            |  |   |    |    |    +------------------------------- Current measurement ADC raw value [0...4095]
            |  |   |    |    +------------------------------------ Diode Channel 2 ADC raw value     [0...4095]
            |  |   |    +----------------------------------------- Diode Channel 1 ADC raw value     [0...4095]
            |  |   +---------------------------------------------- Diode Channel 0 ADC raw value     [0...4095]
            |  +-------------------------------------------------- Current PGA setting               [0...3]
            +----------------------------------------------------- Internal state machine state      [0...21]

        Args:
            line (str): Raw measurement packet starting with '#M;'.

        Returns:
            MeasurementSample | None:
                Parsed measurement values or None if invalid.


        """
        if not line.startswith("#M;"):
            return None

        fields = line.strip().split(";")
        cfg = self._channels

        # Prefix + 10 values.
        if len(fields) != cfg.expected_meas_fields:
            return None

        try:
            state = int(fields[1])
            pga = int(fields[2])

            adc_start = 3
            adc_end = adc_start + cfg.adc_channel_count
            tc_end = adc_end + cfg.thermocouple_count

            adc_diode = tuple(int(v) for v in fields[adc_start:adc_start + cfg.diode_count])
            adc_current = tuple(int(v) for v in fields[adc_start + cfg.diode_count:adc_end])
            tc = tuple(float(v) for v in fields[adc_end:tc_end])
        except ValueError:
            return None

        state_min, state_max = cfg.state_range
        pga_min, pga_max = cfg.pga_range
        adc_min, adc_max = cfg.adc_range
        tc_min, tc_max = cfg.tc_range

        if not (state_min <= state <= state_max) or not (pga_min <= pga <= pga_max):
            return None
        if any(not (adc_min <= v <= adc_max) for v in (*adc_diode, *adc_current)):
            return None
        if any(not (tc_min <= v <= tc_max) for v in tc):
            return None

        # Keep single-current compatibility while preserving all parsed current ADCs.
        primary_current_adc = adc_current[0] if adc_current else 0
        self._last_raw_sample = RawMeasurementSample(state=state,
                                                     pga_gain=pga,
                                                     adc_diode=adc_diode,
                                                     adc_current=primary_current_adc,
                                                     thermocouples=tc, )
        return self._last_raw_sample

    def get_calibrated_measurement_data(self) -> tuple[bool, MeasurementSample | None]:
        """Read and calibrate the next measurement packet."""

        available, line = self.get_measurement_data()
        if not available:
            return False, None

        raw = self.parse_measurement_line(line)
        if raw is None:
            return False, None

        if not self.system_calibration:
            return False, None

        try:
            sample = self.calibrate_measurement(raw)
        except (KeyError, ValueError):
            return False, None

        return True, sample
