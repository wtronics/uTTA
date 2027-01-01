# uTTA – Thermal Transient Analysis & Postprocessing Suite

**uTTA** is a Python-based application for postprocessing, analyzing, visualizing, and documenting transient thermal measurements, primarily $Z_{\text{th}}$ characterizations and TSP calibrations. It pairs a `ttkbootstrap` desktop GUI with an analysis pipeline, thermal RC network modeling, schematic generation, and interactive HTML reporting.

## GUI Capabilities & Workflows

* **Measurement Import & Signal Quality Assessment**
  * Loads `.umf` measurement files and extracts timing, device metadata, calibration coefficients, and raw diode/current traces.
  * Automatically evaluates plateau noise and residual drift on the primary channel (`TSP0`) across preheat, end-of-heating, and end-of-cooling windows (linear detrending, RMS and peak-to-peak noise, SNR in dB, rating, and optional thermal/$Z_{\text{th}}$ equivalents).
* **Interactive Measurement & Cooling Views**
  * Displays full-trace diode voltage, heating current, cooling curves, temperature derivatives, thermocouple data, and early-time cooling extrapolation.
  * Shows coupling $Z_{\text{th}}$ curves for active monitor channels alongside metadata and calibration summaries.
* **Deconvolution & Structure Functions**
  * Computes time-constant spectra and cumulative/differential structure functions to inspect thermal paths and total chain resistance.
* **Thermal RC Network Fitting & Schematics**
  * Supports Foster and Cauer network representations with parameter tables and `schemdraw` circuit diagrams (including adaptive stage spacing and right-aligned Cauer capacitor labels).
* **Configurable Processing & Exports**
  * Lets users adjust zero-current detection, semiconductor material constants, deconvolution/structure-function settings, and export parameters, persisting changes to INI configuration files.
* **HTML Report Generation**
  * Produces interactive measurement and calibration reports via `Jinja2` and `Plotly`, including fit overlay and residual error plots ($\Delta Z_{\text{th}}$, Foster RMSE), network schematics, deconvolution and structure-function views, signal quality metrics, and optional annotated setup photos.

## Key Packages & Domain Libraries

* **PyRth:** Used for deconvolution of transient thermal curves into time-constant spectra and extraction of cumulative/differential structure functions as well as Cauer ladder parameters.
* **thermal-network (`thermal_network`):** Used for Foster and Cauer network data structures and impedance calculations (such as `FosterNetwork` and `foster_impedance_time_domain`).
* **Core Scientific & UI Stack:** `numpy`, `scipy`, `matplotlib`, `plotly`, `jinja2`, `schemdraw`, `quantiphy`, and `ttkbootstrap`.

## Project Layout (Excerpt)

```text
├── uTTA_Postprocess_Measurement_GUI.pyw
├── plotting/
│   ├── plot_engine.py
│   └── rc_circuit_representation.py
├── processing/
│   ├── pipeline.py
│   └── signal_quality.py
├── reporting/
│   ├── reporting.py
│   └── reporting_annotations.py
├── Report_Templates/
│   ├── Master_Template.html
│   ├── Calibration_Template.html
│   ├── uTTA_Logo.png
│   └── Your_Logo.png
└── ui/
    ├── postprocessing_widgets.py
    └── signal_quality_panel.py
```

## Getting Started

1. Launch the desktop application:
   ```bash
   python uTTA_Postprocess_Measurement_GUI.pyw
   ```
2. Import a `.umf` measurement file to populate plots, signal quality metrics, and metadata.
3. Adjust processing parameters as needed, apply settings to persist and recalculate, and export an HTML report.

## Legacy Hardware & File Format Reference (`.t3r`)

The sections below document the earlier hardware acquisition and plain-text `.t3r` format for reference. Note that the standalone scripts (`uTTA_Postprocess_Measurement.py`, `uTTA_FFT_Deconvolution.py`), the LabVIEW transfer GUI, and `.t3i` intermediate files have been superseded by the integrated Python GUI, `PyRth`/`thermal_network` pipeline, and HTML report export.

### Measurement Data Retrieval

All measurement values of the ADC are transferred via DMA into a circular buffer array with a length of 5000 samples. From there the values are taken in blocks of 250 samples, transformed into a human readable format and transferred into the flash memory. As soon as the measurement is completed the user can transfer these measurement data files onto the PC via the serial port. For this purpose a LabView GUI was built to ease up the transfer process. After the transfer you will get a measurement file with the file extension `*.t3r`. This file extension was borrowed from the T3STER system, but is __NOT__ compatible with any of these systems.

![image](https://github.com/user-attachments/assets/a3dba701-24d7-4477-b0a1-089ddd8503ab)

### The Measurement Data File

As said before the measurement file has a `*.t3r` file extension to give it a unique name. Nevertheless, this is still just a plain text file you can open with any text editor.

#### File Header

Each measurement file starts with a file header which includes general information and settings which are needed for the postprocessing. All values are separated by a semicolon (the German delimiter for CSV-files).

![image](https://github.com/user-attachments/assets/faa9e262-1cba-4002-8281-dba8d7bdf8c3)

##### File Version
The first line always indicates the file version. At the moment this should be version 2.2. Earlier file versions contained less information.

##### CH_ Name
The following three lines always define a set of parameters for the measurement channels:
+ The symbolic name of the channel. This is intended to ease up the postprocessing process. Especially when you do a lot of measurements.
+ $JUT_{Offset}$: The offset voltage of the diode voltage to temperature conversion line in µV. This value is not used by anything and can therefore be set to 0. The postprocessing function simply does a difference temperature measurement, therefore an accurate offset is not needed.
+ $JUT_{LinearGain}$: The linear portion of the voltage to temperature conversion slope in µV/K.
+ $JUT_{QuadraticGain}$: The quadratic portion of the voltage to temperature conversion slow in µV/K<sup>2</sup>. This value is currently not used and can therefore be set to 0.

For conversion of the measured voltage to a temperature the postprocessing function does the following calculation: $\frac{U_{JUT.cold} + JUT_{Offset}}{JUT_{LinearGain}}$

##### StartTime
Contains the start time of the measurement. Sometimes it's helpful to know when you started your measurement (especially when you're debugging).

##### StartDate
The date when the measurement was performed in DD.MM.YYYY format.

##### T<sub>samp,fast</sub>
Is the setting of the fast sample rate which is used at the start of the cooling section. This cryptic value can be converted to Samples per second with the following formula:
$\frac{8 MHz}{T_{samp,fast}}$

##### T<sub>samp,low</sub>
Is the setting of the lowest sample rate which is used most of the measurement time. This cryptic value can be converted to Samples per second with the following formula:
$\frac{8 MHz}{T_{samp,low}}$

##### Samples/Decade ($N_{SamplesDecade}$)
The name might be a bit misleading. It is not a decade but the length of a sampling block. The name is a historical choice I didn't bother to change.

##### Max. Divider
Is a slightly redundant value to T<sub>samp,low</sub>. This value basically describe how many times the sample time is halved at the beginning of the cooling section. Therefore T<sub>samp,low</sub> can be calculated from T<sub>samp,fast</sub> with the following formula:
$T_{samp,low} = T_{samp,fast} * 2^{MaxDivider}$

##### T_Preheat
This value represents the preheating time used for the measurement in seconds. Please note that this value might not be precisely reflected in the measurement as the internal state machine switched only at the beginning of a new block. Therefore a skew between the setting and the real measurement of $T_{samp.low}*N_{SamplesDecade}$ might occur.

##### T_Heat
This value represents the heating time used for the measurement in seconds. Please note that this value might not be precisely reflected in the measurement as the internal state machine switched only at the beginning of a new block. Therefore a skew between the setting and the real measurement of $T_{samp.low}*N_{SamplesDecade}$ might occur.

##### T_Cool
This value represents the cooling time used for the measurement in seconds. Please note that this value might not be precisely reflected in the measurement as the internal state machine switched only at the beginning of a new block. Therefore a skew between the setting and the real measurement of $T_{samp.low}*N_{SamplesDecade}$ might occur.

##### ADC1;ADC2;ADC3;ADC4
This is the final line of the file header. After this line the measurement data block starts.

#### Measurement Data

![image](https://github.com/user-attachments/assets/a4f91378-fdc0-49c0-bf9d-de3a11be3a3d)

##### #T lines
Lines starting with #T indicate a measurement data set from the type K thermocouples. After this prefix there are 4 values reflecting the 4 type K thermocouples. The values given are in tens of degrees Celsius, thus you need to divide this value by 10.

##### #B lines
Lines starting with #B indicate the start of a new block. After this prefix there is the block number which is continuously counted up to the end of the measurement. In theory you don't need this tag because with complete data (without data loss) there shouldn't be the need for it. In practice these lines have proven useful while debugging, therefore I kept them in.

##### #P lines
Lines starting with #P indicated the current gain configuration of the programmable gain amplifier. This is needed for the postprocessing to know which calibration factors need to be applied to channel 1.

##### Lines with raw numbers
All lines with raw numbers are raw ADC measurement values. The measurement values are not scaled within the measurement system, this is done at the postprocessing stage.

#### File Footer

![image](https://github.com/user-attachments/assets/3c58dec5-f375-47b5-9789-b21b32e433f1)

##### Cooling Start Block
This line is a helping line for the postprocessing software. As the exact number of blocks from start of the measurement to the start of the cooling phase might vary due to aforementioned timing inaccuracies an indicator was needed to find the first block of the cooling section more easily.

##### Total Blocks
This value reflects the total number of blocks generated during the measurement.

### Background: Z<sub>th</sub> Curves & Deconvolution Concepts

The legacy `uTTA_Postprocess_Measurement.py` and `uTTA_FFT_Deconvolution.py` workflows were replaced by the integrated GUI and `PyRth` pipeline, though the underlying measurement interpretation remains relevant:

![image](https://github.com/user-attachments/assets/bcc2d592-240c-4dc4-836e-da91909fe5c0)

+ Top left: JUT voltage changes across the measurement period (jumping during heating due to heating current).
+ Top right: Measured heating current for sanity verification.
+ Second row: Cooling section with electrical transients on JUT voltages and amplifier recovery on the current trace.
+ Third row left: Converted temperatures with early-time extrapolation on the heated JUT.
+ Third row right: Thermocouple measurements.
+ Bottom left: Calculated thermal impedance curve showing interpolation and measured regions.
+ Bottom right: Coupling impedances between heated and monitored JUTs.

For historical FFT-based deconvolution, uneven cooling samples are mapped onto an evenly spaced logarithmic axis $z = \ln(t)$, differentiated, zero-padded, and processed with the weighting function $w_z(z) = e^{z-e^z}$ and filter function $\frac{1}{e^{\left|\frac{|\Phi|-\Phi_0}{\rho}\right|}+1}$ (see [THERMINIC 2005 Tutorial, p. 58 ff.](https://therminic.org/therminic2005/APoppe_Tutorial.pdf) and [TU Graz](https://diglib.tugraz.at/download.php?id=5cc8223dd3723&location=browse)).

## Notes & License

* Plotly axis labels use Unicode symbols (such as `Δ`, `τ`, `·`, and `√`) instead of HTML entities to avoid SVG rendering issues, and report channel dictionaries are scoped to usable channels (`TSP0` through `TSP{UseableChannels-1}`).
* See file headers for module-level licensing details (including CC BY-NC-SA 4.0 where specified).
