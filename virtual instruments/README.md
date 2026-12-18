# Five instrument simulators

**English** · [简体中文](README.zh-CN.md)

All five simulators read the local language preference at launch. Override it with `--lang en-US` or `--lang zh-CN`. An open instrument window keeps its language. Original SpectraLab and CryoStage captures require English. Match the other instruments to their original captures.

Use the [project setup instructions](../README.md) to create a Python environment with Tcl/Tk. From the repository root, start an individual simulator or build all five executables.

```powershell
.\backend\.venv\Scripts\python.exe ".\virtual instruments\src\spectrometer.py"
& ".\virtual instruments\src\build.ps1"
```

The build checks Tcl initialization and verifies Tk components in each executable. If this fails, install full Python with Tcl/Tk or point TCL_LIBRARY and TK_LIBRARY at the matching tcl8.6 and tk8.6 directories in the current PowerShell session.

Double-click a compiled simulator. Each has menus, numerical inputs, graphs, indicators, dialogs and simulated faults. These are independent test applications. The one-file executables extract on startup, which usually takes 1–3 seconds. Two processes of the same name are normal. The child owns the window.

| Executable | Window | Appearance |
|---|---|---|
| Spectrometer.exe | SpectraLab 3000 - Spectrometer Control | Classic gray Windows controls |
| Beam Profiler.exe | BeamView Beam Profiler v2.3 | Dark panel |
| Motion Stage.exe | MotionPro Three-Axis Stage Controller | Light industrial panel |
| Cryo Stage.exe | CryoStage TC-500 Temperature Controller | Seven-segment front panel |
| Magnet Controller.exe | MagCtrl Magnet Controller | Flat cards |

## SpectraLab 3000

- Set integration time with Apply or Enter. Choose averaging, boxcar width, dark subtraction, electronic dark correction, Halogen, Deuterium, Hg-Ar or Off, display range and Scope, Absorbance or Transmittance.
- Start with F5, take a single spectrum with F6, stop with F7, store dark or reference data and save CSV with Ctrl+S. Settings opens Device Settings with lists, fields and OK, Cancel and Apply.
- Inspect the live trace and peak marker, wavelength, peak intensity, FWHM, integrated counts, Acquiring, Saturated, Connected and Lamp indicators, scan progress, status bar and event history.
- Test values outside 1–10,000 ms, missing reference or dark data, storing a reference with the lamp off and starting while disconnected. Simulate lamp failure, saturation or USB communication errors. After USB failure use File > Connect Device.

## BeamView

- Set exposure using the slider or field and confirmation button. Adjust gain, automatic exposure, background subtraction and frame rate. Select rainbow, heat or grayscale palettes, crosshairs and ellipse display.
- Start, stop, acquire a single frame, capture background or save a PNG. Space toggles acquisition.
- Inspect the false-color image, scale, X and Y profiles, results, camera settings and logs. Read centroid, D4σ widths, ellipticity, peak, saturation and frame rate. Watch saturation, beam loss and camera indicators. Disable slow drift in the menu if needed.
- Test exposure outside 0.1–50 ms, background subtraction without a background and beam loss. Switch the laser off and on or disconnect the camera and reconnect through the menu.

## MotionPro

- Absolute motion uses X, Y and Z target coordinates. Relative motion accepts signed increments and zero leaves an axis stationary. Apply all three with Move, Enter or Ctrl+M.
- Jog each axis with the two directional buttons. Select 0.001–10 mm increments and 0.1–20 mm/s speed. Home one axis or all axes.
- Switch position readouts between mm and µm. Check homed, moving, limit and alarm indicators. The XY plot shows actual position in blue and target as a red cross. Inspect Z height, saved positions, motion history and status. Save, recall or delete a position.
- Soft limits are 0–100 mm for X and Y and 0–25 mm for Z. An invalid move is canceled. The first move after startup asks whether to home.
- Emergency stop or Esc halts motion and shows a warning. Reset before moving again. Simulated X drive alarms require reset and homing. A Z limit switch fault is also available.

## CryoStage TC-500

- Enter a setpoint with SET or Enter. Select Ramp or Fast, set the ramp rate and choose Off, Low, Medium or High for limits of 0, 2, 10 or 50 °C/min respectively. Use RUN (F9), HOLD or STOP.
- The temperature approaches the target with slight overshoot. STABLE lights after 10 s within ±0.1 °C. STOP turns heating off and temperature drifts toward ambient.
- PV and SP use drawn seven-segment digits to challenge OCR. Watch HEATER, RAMPING, STABLE, ALARM, LN2 LOW and LOGGING, the power bar, percentage, state, 2-, 10- or 30-minute trend and messages.
- Use Setup > PID Parameters, switch °C or K and start CSV logging from File. Test E-03 outside −190 to 400 °C, E-04 outside 0.1–50 °C/min or starting with heating off.
- W-07 simulates low nitrogen, flashes the indicator and limits cooling to −150 °C. E-10 opens the sensor circuit and shows OPEn or Err. Use Clear Sensor Fault.

## MagCtrl

- Enter a target and press Enter to start. The linked slider spans ±1,000 mT. Presets are −500, −100, 0, +100, +500 and +1,000. Set sweep rate from 0.1 to 50 mT/s, polarity, operating mode and automatic hold. Start, pause, zero or reset.
- The field ramps linearly and oscillates with damping near the target. Stability requires 5 s within ±0.05 mT.
- Monitor field, current, voltage, coil temperature, sweep, stability, hold, quench and overheating indicators, progress, field trend, dashed target and status. Units include mT, Gs, Oe and T.
- Check range and rate errors, high-field confirmation above 800 mT, zero confirmation and exit at nonzero field. A simulated quench rapidly decays the field. Reset requires coil temperature below 6 K. Supply overheating freezes the output.
- Multi-level menu for testing menu commands: Tools > Markers > Add marker > Channel A / B / C adds 1 to that counter, Tools > Markers > Clear markers resets them. The counters are shown at the right of the status bar.

## Source and rebuilding

The `src` directory contains Tkinter programs. `common.py` supplies plots, indicators and seven-segment widgets. The applications are `spectrometer.py`, `beam_profiler.py`, `motion_stage.py`, `cryo_stage.py` and `magnet.py`. Running `selftest.py` opens windows, performs actions, checks results and captures screenshots. Allow several minutes of uninterrupted desktop time. The PowerShell build defaults to PyInstaller in `backend\.venv`.
