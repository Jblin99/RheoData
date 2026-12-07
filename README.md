# RheoData v3 – Rheonova & TA Instruments (TRIOS) post-processing GUI

## Install & run (dedicated conda environment)
```
conda create -n rheodata python=3.11 -y
conda activate rheodata
pip install -r requirements.txt
python RheoData.py [rheonova_folder | trios_export.txt ...]
```
Build a standalone Windows executable: `build_exe.bat` → `dist\RheoData\RheoData.exe`.

## Supported data
- **Rheonova / easyRheo** – a measurement folder (`all_steps_*.csv`, `add_data_*.csv`,
  `measurement.log`, `stepNNN.csv`). Split into protocol steps from the imposed speed
  (rest steps separate the blocks). Clicking a point opens its 1 kHz raw acquisition.
- **TA Instruments TRIOS (ARES-G3, DHR…)** – the text export with all steps in one file
  (header `Filename / Instrument name / … / proceduresegments`, then one `[step]` section
  per step: title, column names, units, data). The `.tri` file itself is a proprietary
  binary format: export it to text in TRIOS first.
  - Each `[step]` section becomes one series. Its type is recognised from the data:
    flow curve (increasing / decreasing shear rate or stress), temperature ramp
    (heating / cooling), frequency or amplitude sweep, otherwise the TRIOS step name
    (e.g. "Stress Growth"). Increasing ramps are filled, decreasing ramps open.
  - Values are converted to the same canonical quantities as the Rheonova data
    (µN·m → N·m, mPa·s → Pa·s, …), so both instruments share axes, units and figures.
    TRIOS-only quantities are available too: strain, normal force, normal stress
    coefficient, gap, G′, G″, |G*|, |η*|, tan δ, phase angle, ω, oscillation amplitudes.
  - Torque: taken from the export when present; otherwise derived from the stress with
    the geometry factor read in the geometry name (CPxx: σ/M = 3/2πR³, PPxx: 2/πR³),
    so the low-torque limit also works on flow sweeps exported without torque.
  - The procedure list of the header is used only when it matches the exported steps
    one to one (TRIOS can keep a stale procedure list in the header).
  - **File > Split TRIOS export into step files…** writes one tab-separated file per
    step (`<export>_<step title>.txt`, header with `_` instead of spaces, no units line,
    numbers exactly as exported) – same output as `Data_extraction_TRIOS_v3.m`.

## Tabs
- **Data** – add a Rheonova folder, TRIOS file(s), or every test below a parent folder
  (recursive search for both formats); folders and files can also be dropped on the
  window. Per series: colour, marker, filled/open, size, line. Test rows set the colour
  of all their series; "Colour tests from" applies a colormap. Names are editable
  (legend text). **Checkboxes = series shown in the active subplot.** Tooltips give the
  instrument, geometry, procedure and σ/M factor of each test.
- **Subplot** – active subplot (or click a panel in the preview); X/Y quantity, log/lin,
  limits (blank = auto, or take them from a toolbar zoom), legend and location.
- **Figure** – report formats with fixed width: WideFigure 791.67 px, Figure 520.83 px,
  MarginFigure 250 px (1 px = 1/96 in = 0.75 pt), editable height; rows × columns grid;
  shared Y in rows / X in columns; panel letters; margins; MATLAB graphic defaults.
- **Points & units** – minimum torque limit (grey area), discarded points, display units
  for viscosity, stress/modulus, torque, time, angle, strain, normal force and gap.

Exports use a freshly drawn figure at exactly Lx × Ly (no tight bounding box). Data
export uses the display units; TRIOS rows carry their TRIOS step name and point number.

## Code layout
- `rheodata/rheonova_io.py` – Rheonova readers, log parser, protocol segmentation
- `rheodata/trios_io.py` – TRIOS text-export reader, unit conversion, step classification,
  geometry factor, step splitting
- `rheodata/quantities.py` – quantities, units, axis labels
- `rheodata/styles.py` – formats, MATLAB defaults, markers, colormaps, rcParams
- `rheodata/figure_builder.py` – draws the whole figure from the state (preview + export)
- `rheodata/main_window.py` – GUI
- `rheodata/raw_window.py` – raw-data window (Rheonova only)

## MATLAB companion scripts (TRIOS)
- `import_trios.m` – `[Steps, Info] = import_trios(file)`: one table per step
  (`Steps(k).Data.Shear_rate`, units in `VariableUnits`, ramp direction in `Steps(k).Trend`).
  Base MATLAB only.
- `Data_extraction_TRIOS_v3.m` – splits every TRIOS export of its folder into clean
  per-step files readable with `readtable(...,'VariableNamingRule','preserve')`.
