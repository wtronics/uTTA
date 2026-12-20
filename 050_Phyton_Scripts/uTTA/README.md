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
  * Supports Foster and Cauer network representations with parameter tables and circuit diagrams.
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
### How to Run

1. Open your terminal (**Command Prompt** or **PowerShell** on Windows, **Terminal** on macOS/Linux).
2. Navigate to the project directory:
   ```bash
   cd path/to/uTTA
   ```

3. Run the setup and launcher script:

* Windows:
   ```DOS
   python install_and_run.py
   ```
* macOS/Linux
   ```bash
   python3 install_and_run.py
   ```

4. Launch the desktop application:
   ```bash
   python uTTA_Postprocess_Measurement_GUI.pyw
   ```
5. Import a `.umf` measurement file to populate plots, signal quality metrics, and metadata.
6. Adjust processing parameters as needed, apply settings to persist and recalculate, and export an HTML report.

## What the Script Does Automatically
* Virtual Environment Setup: Detects whether a local environment (```.venv/```) exists. If missing, it creates one automatically.
* Dependency Management: Reads ```pyproject.toml``` and installs or updates all required Python packages with live progress in the console.
* Script Discovery & Execution:
   * If only one ```.py```/```.pyw``` script is present in the directory, it launches automatically.
   * If multiple scripts are found, an interactive menu allows you to select which script to execute.

* Logging: All execution output and setup steps are simultaneously printed to the console and saved to ```install_log.txt``` for troubleshooting.

## File Structure
* ```install_and_run.py``` - Cross-platform launcher and setup script.
* ```pyproject.toml``` - Project configuration and dependency definitions.
* ```install_log.txt``` - Log file generated automatically during setup and execution.
* ```.venv/``` - Local virtual environment (created on first run).

## Notes & License

* Plotly axis labels use Unicode symbols (such as `Δ`, `τ`, `·`, and `√`) instead of HTML entities to avoid SVG rendering issues, and report channel dictionaries are scoped to usable channels (`TSP0` through `TSP{UseableChannels-1}`).
* See file headers for module-level licensing details (including CC BY-NC-SA 4.0 where specified).
