# RheoData v4 – Rheonova & TA Instruments (TRIOS) post-processing GUI

RheoData is a desktop application for plotting, styling and exporting rheological data
measured on a **Rheonova** rheometer (easyRheo software) and on **TA Instruments**
rheometers (ARES-G3, DHR…, through TRIOS text exports). Each measurement is split into
its protocol steps. You can overlay the steps of several tests and arrange them in a
report figure with a fixed width, then export it as a vector or bitmap image, as a data
table, or (for TRIOS data) as an editable MATLAB script.

- [Features](#features)
- [Installation](#installation)
  - [Python packages installed](#python-packages-installed)
  - [Option A – Anaconda / Miniconda](#option-a--anaconda--miniconda-windows-or-macos)
  - [Option B – VS Code with a virtual environment](#option-b--vs-code-with-a-python-virtual-environment-windows-or-macos)
  - [Running RheoData](#running-rheodata)
  - [Updating](#updating)
  - [Optional – standalone application](#optional--standalone-application-pyinstaller)
  - [Troubleshooting](#troubleshooting)
- [Supported data](#supported-data)
- [User interface](#user-interface)
- [Exports](#exports)
- [MATLAB companion scripts](#matlab-companion-scripts-trios)
- [Code layout](#code-layout)

---

## Features

- **Two instruments, one figure engine.** Rheonova measurement folders and TRIOS text
  exports are read into the same canonical quantities and units. Tests from both
  instruments can be shown on the same axes.
- **Automatic step segmentation.** Every protocol step becomes a series: flow curves
  (increasing/decreasing ramps), temperature ramps, frequency and amplitude sweeps,
  stress growth, …
- **Report figure formats** with a fixed width and an editable height: WideFigure
  (791.67 px), Figure (520.83 px) and MarginFigure (250 px); 1 px = 1/96 in = 0.75 pt.
- **Subplot grids.** Each panel has its own axes, quantities, limits, legend and
  selection of overlaid series. Neighbouring panels that show the same quantity share
  their axes, and panels get letters (a), (b), …
- **Layout editor.** A drawing of the figure to scale. Drag edges to change the figure
  height and the column and row proportions.
- **Left and right Y axes**, with several quantities on each one (e.g. G′ and G″
  together), log or linear scales and display units you can change.
- **Full styling per series:** colour, marker, filled/open, size, line style, plus
  colormaps that colour whole tests.
- **Colour scales.** Colour series from a data quantity (e.g. temperature, time) or from
  a test parameter you type in (e.g. concentration), on a linear or log scale, with an
  optional colour bar.
- **Legend editing.** Legend entries are separate from the imported file names and can
  be renamed, hidden, reordered and resized.
- **Data quality tools.** A minimum-torque limit with grey shading. Points can be
  discarded when the instrument flags them, when they fall below the torque limit or
  when the stress or viscosity is non-positive.
- **Colour picker** with colour-blind-safe Okabe–Ito, MATLAB and matplotlib palettes,
  and custom colours kept between sessions.
- **Raw data viewer** (Rheonova). Click a point to see its 1 kHz raw acquisition.
- **Exports:** figure (SVG, PDF, PNG, EPS, TIFF) at exactly the chosen size, plotted data
  (CSV/TXT), and an editable MATLAB script that rebuilds the figure (TRIOS data).
- **TRIOS step splitter.** Splits a TRIOS export into one clean file per step.

---

## Installation

RheoData is a Python program (Python **3.10 or newer**; 3.11 recommended). It runs on
**Windows** and **macOS** (and Linux). Install it once in a *dedicated environment*. This
keeps its packages separate from your other Python projects.

### Get the code

Either clone the repository with git:

```
git clone https://github.com/Jblin99/RheoData.git
cd RheoData
```

or, on GitHub, click **Code ▸ Download ZIP**, unzip the archive and open a terminal in the
unzipped `RheoData` folder. You can also clone it with **GitHub Desktop**
(**File ▸ Clone repository**).

> **Opening a terminal in a folder.** On Windows, open the folder in File Explorer, type
> `cmd` in the address bar and press Enter. Use the **Anaconda Prompt** instead with
> Anaconda. On macOS, right-click the folder in Finder ▸ **New Terminal at Folder**, or
> open *Terminal* and type `cd ` followed by the folder dragged onto the window.

### Python packages installed

`requirements.txt` lists the four packages RheoData imports directly:

| Package | Role in RheoData |
|---|---|
| **PySide6** | Qt 6 graphical interface (windows, tabs, dialogs, drag & drop) |
| **matplotlib** | Figure engine: preview and export of all plots |
| **numpy** | Numerical arrays, unit conversion, discarded-point masks |
| **pandas** | Reading the Rheonova CSV files and TRIOS exports, data export |

`pip` also installs their dependencies automatically: `shiboken6`, `PySide6-Essentials` and
`PySide6-Addons` (for PySide6); `contourpy`, `cycler`, `fonttools`, `kiwisolver`,
`packaging`, `pillow` and `pyparsing` (for matplotlib); `python-dateutil`, `pytz`, `tzdata`
and `six` (for pandas and matplotlib). PySide6 is the largest download. Allow a few
minutes on the first install.

Everything else RheoData uses comes with Python itself (`os`, `sys`, `re`, `json`, …).
MATLAB is **not** needed to run RheoData. It is only needed to run the exported `.m`
scripts.

### Option A – Anaconda / Miniconda (Windows or macOS)

Use this if you already use Anaconda, Miniconda or Spyder.

1. Open a terminal: the **Anaconda Prompt** on Windows (Start menu), or the **Terminal**
   on macOS. On macOS, the prompt shows `(base)` when conda is active.
2. Create and activate a dedicated environment:
   ```
   conda create -n rheodata python=3.11 -y
   conda activate rheodata
   ```
3. Go to the RheoData folder and install the packages:
   ```
   cd path/to/RheoData
   pip install -r requirements.txt
   ```
   (On Windows, if the folder is on another drive, use `cd /d D:\path\to\RheoData`.)
4. Start the program:
   ```
   python RheoData.py
   ```

Each later session: open the Anaconda Prompt / Terminal, then run
`conda activate rheodata`, `cd path/to/RheoData` and `python RheoData.py`.

> **Spyder users.** Spyder runs its own Qt application in its IPython console, which can
> clash with RheoData's Qt window. Start RheoData from the Anaconda Prompt / Terminal as
> shown above. If you start it from Spyder instead, choose **Run ▸ Configuration per
> file ▸ Execute in an external system terminal**, and select the `rheodata` environment
> as Spyder's interpreter (**Preferences ▸ Python interpreter**).
>
> Install the packages with `pip` inside the `rheodata` environment, as above, and not in
> the conda `base` environment. Mixing pip and conda Qt packages in `base` often breaks
> Spyder or Anaconda Navigator.

### Option B – VS Code with a Python virtual environment (Windows or macOS)

Use this if you work in VS Code or prefer a plain Python install.

1. **Install Python 3.11** (or newer) if needed:
   - Windows: download it from [python.org](https://www.python.org/downloads/) and tick
     **"Add python.exe to PATH"** in the first installer screen.
   - macOS: download it from [python.org](https://www.python.org/downloads/), or use
     `brew install python@3.11` if you use Homebrew. On macOS, use `python3` instead of
     `python` in the commands below.
2. **Install VS Code** and its **Python** extension (Extensions panel ▸ search "Python"
   by Microsoft).
3. Open the folder: **File ▸ Open Folder…** ▸ `RheoData`.
4. Open a terminal in VS Code (**Terminal ▸ New Terminal**) and create a virtual
   environment named `.venv` in the folder:

   | | Windows (PowerShell) | macOS |
   |---|---|---|
   | create | `py -3.11 -m venv .venv` | `python3 -m venv .venv` |
   | activate | `.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |
   | install | `pip install -r requirements.txt` | `pip install -r requirements.txt` |

   If PowerShell refuses to run `Activate.ps1` ("running scripts is disabled"), run
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use the *Command
   Prompt* terminal and `.venv\Scripts\activate.bat`.
5. Select the interpreter: `Ctrl+Shift+P` (`Cmd+Shift+P` on macOS) ▸ **Python: Select
   Interpreter** ▸ the one in `.venv`. New VS Code terminals then activate the
   environment automatically, and the prompt shows `(.venv)`.
6. Run `python RheoData.py` in the terminal, or open `RheoData.py` and click **Run
   Python File** (▷).

Alternatively, VS Code can do steps 4–5 for you: `Ctrl/Cmd+Shift+P` ▸ **Python: Create
Environment** ▸ *Venv* ▸ tick `requirements.txt`.

If you prefer conda inside VS Code, create the environment as in Option A, then select
`rheodata` in **Python: Select Interpreter**.

The `.venv` folder is ignored by git (see `.gitignore`).

### Running RheoData

```
python RheoData.py                                   # empty window
python RheoData.py path/to/rheonova_folder           # open a Rheonova measurement
python RheoData.py export1.txt export2.txt           # open TRIOS text exports
```

Any number of Rheonova folders and TRIOS files can be passed as arguments. Tests can
also be added from the **File** menu or dropped onto the window.

### Updating

```
git pull                            # or download the ZIP again
pip install -r requirements.txt     # in the activated environment, if requirements changed
```

### Optional – standalone application (PyInstaller)

To give RheoData to colleagues who do not use Python, build an executable in the
activated environment. The `matlab` folder is bundled so that the MATLAB-script export
can copy `import_trios.m` next to the exported scripts.

```
pip install pyinstaller
# Windows
pyinstaller --noconfirm --windowed --name RheoData --add-data "matlab;matlab" RheoData.py
# macOS
pyinstaller --noconfirm --windowed --name RheoData --add-data "matlab:matlab" RheoData.py
```

The result is `dist/RheoData/RheoData.exe` on Windows (share the whole
`dist/RheoData` folder) and `dist/RheoData.app` on macOS. The executable only runs on the
operating system it was built on. `build/`, `dist/` and `*.spec` are ignored by git.

### Troubleshooting

- **`ModuleNotFoundError: No module named 'PySide6'`** – the environment is not active,
  or the wrong interpreter is selected. Activate it (`conda activate rheodata` or the
  `.venv` activate command), or select it in VS Code, then run `pip install -r
  requirements.txt` again.
- **`python` is not recognised (Windows)** – use `py` instead, or reinstall Python with
  "Add to PATH" ticked, or use the Anaconda Prompt.
- **Qt platform plugin error / window does not open (Windows)** – usually two Qt
  installations are clashing in the same environment (e.g. PyQt5 from conda `base`). Use
  a fresh dedicated environment as described above.
- **macOS: "app is damaged / from an unidentified developer"** (PyInstaller build only)
  – right-click the app ▸ **Open**, or run `xattr -cr dist/RheoData.app`.

---

## Supported data

- **Rheonova / easyRheo** – a measurement folder (`all_steps_*.csv`, `add_data_*.csv`,
  `measurement.log`, `stepNNN.csv`; `;`-separated, latin-1). It is split into protocol
  steps from the imposed speed (rest steps separate the blocks). The log adds per-step
  details and instrument warnings. Clicking a point opens its 1 kHz raw acquisition.
- **TA Instruments TRIOS (ARES-G3, DHR…)** – the text export with all steps in one file
  (TRIOS **Export ▸ Text file**). The header contains `Filename / Instrument name / … /
  proceduresegments`, then there is one `[step]` section per step with its title, column
  names, units and data. The `.tri` file itself is a proprietary binary format: export it
  to text in TRIOS first.
  - Each `[step]` section becomes one series. Its type is recognised from the data: flow
    curve (increasing / decreasing shear rate or stress), temperature ramp (heating /
    cooling), frequency or amplitude sweep. Other steps keep their TRIOS step name (e.g.
    "Stress Growth"). Increasing ramps are drawn filled and decreasing ramps open.
  - Values are converted to the same canonical quantities as the Rheonova data
    (µN·m → N·m, mPa·s → Pa·s, …), so both instruments share axes, units and figures.
    TRIOS-only quantities are available too: strain, normal force, normal stress
    coefficient, gap, G′, G″, |G*|, |η*|, tan δ, phase angle, ω and oscillation
    amplitudes.
  - Torque is taken from the export when present. Otherwise it is derived from the
    stress with the geometry factor read from the geometry name (CPxx: σ/M = 3/2πR³,
    PPxx: 2/πR³), so the low-torque limit also works on flow sweeps exported without
    torque.
  - The procedure list in the header is used only when it matches the exported steps one
    to one (TRIOS can keep an outdated procedure list in the header).

---

## User interface

The window has a figure preview (with the matplotlib zoom/pan toolbar), an **Export**
box, and six tabs.

### Data
- Add a Rheonova folder, TRIOS file(s), or every test below a parent folder (recursive
  search for both formats). Folders and files can also be dropped onto the window.
- **Subplot buttons (a) (b) …** above the list choose the subplot whose series are
  ticked, so you do not need to switch tabs. **Checkboxes = series shown in that
  subplot.** *Select all* / *Unselect all* act on the selected subplot.
- Per series: colour, **colour by** (a fixed colour or a colour scale), marker (with a
  preview of the shape), filled/open, size (− value +) and line (with a preview of the
  pattern). Test rows set the colour or the colour scale of all their series.
  **Colour tests from** applies a palette or colormap to the tests, with previews in the
  list.
- **Styles are per subplot.** Colour, colour scale, marker, fill, size and line apply to
  the selected subplot only. For example, one subplot can use categorical colours and
  the next a colour scale. Tick *Style changes apply to all subplots* to edit every
  subplot at once, or use *Copy these styles to all subplots*.
- **Colour picker.** Its basic colours come from the Okabe–Ito (colour-blind safe),
  MATLAB (lines) and matplotlib (tab10) palettes. Custom colours are unlimited and kept
  between sessions. They can be imported and exported as text files, one colour per
  line: `R G B` in 0–1 or 0–255, or `#RRGGBB`.
- **Plotting order.** Drag a test among the tests, or a step within its test; the lowest
  row is drawn on top. *Reverse order* reverses the order of the tests. Untick
  *Reordering applies to all subplots* to keep the new order for the active subplot
  only; the list then shows that subplot's order.
- Tooltips give the instrument, geometry, procedure and σ/M factor of each test.

### Subplot
- Choose the active subplot here, or click a panel in the preview or in the layout
  drawing.
- **X axis**: quantity, with its **display unit right next to it**, log/lin and limits.
  The unit applies to every axis that shows the same kind of quantity, and to the data
  export.
- **Left Y axis**: one row per plotted quantity (*+ Add quantity*, e.g. G′ and G″), each
  with its unit and its own marker features: marker, fill, size, line and colour.
  "series" (or "ser." for the size, or an unticked colour) keeps the value set for each
  series in the Data tab. A second quantity gets open markers by default (G′ filled,
  G″ open).
- **Right Y axis** (tick the group): the same rows for the quantities of a right axis
  (e.g. tan δ, shown by default as dashed open triangles), with its own log/lin and
  limits. The layout makes room for the right tick labels and axis label. Neighbouring
  right axes that show the same quantity share their range.
- **Limits**: blank = auto. *Use preview view* takes the toolbar zoom as limits, and
  *Reset limits to auto* clears them.
- When a subplot shows several quantities, their symbol is added to the legend entries
  (", $G'$"). This text can be written per quantity ("-" = nothing). Axis labels group
  the quantities that share a unit: $G', G'' \ [\rm Pa]$.
- **Colour bar of this subplot**: scale, position (right, top, or inside a corner),
  thickness (px) and length (fraction of the panel side). Right and top colour bars get
  their own room in the layout, like a right Y axis.
- **Legend** on/off and location. Axes settings and series selections can be copied to
  all subplots.

### Legend
- One entry per series, per test, or "test – series". The font size defaults to the
  tick-label size.
- Legend texts are written here, separately from the imported names. An empty text uses
  the imported name, and LaTeX between `$…$` is allowed. A step can be left out of the
  legend. The *Entry shown* column previews the result, and *Reset all legend texts*
  goes back to the imported names.

### Colours
- A **colour scale** gives each series a colour computed from a variable. The variable is
  either a quantity of the series or a **test parameter**:
  - a quantity is reduced to one value per series (mean, median, first, last, min or max
    over the protocol step, in display units), e.g. the test temperature or the time;
  - a test parameter is typed into the **Test parameters** table (e.g. a concentration),
    with one column per parameter and one value per test.
- Options: colormap (with previews, reversible), automatic or manual limits, linear or
  log mapping (log ticks on the colour bar), and the colour-bar label (automatic, typed,
  or `-` for none). Series without a value are drawn in grey.
- Buttons colour the series of the selected subplot with the scale and show its colour
  bar.

### Figure
- Report formats with a fixed width: WideFigure 791.67 px, Figure 520.83 px and
  MarginFigure 250 px (1 px = 1/96 in = 0.75 pt), with an editable height. The size is
  also shown in pt and cm.
- Rows × columns grid, shared axes and panel letters.
- **Layout drawing** (to scale):
  - drag the bottom edge to change the height Ly; all subplots scale linearly, the same
    as typing a new Ly;
  - drag a dotted boundary between two columns (rows) to resize those two columns (rows)
    only. The figure size, margins and gaps are kept, and the grid stays aligned;
  - while you drag, arrows show the width and height of each subplot as a fraction of
    the total subplot width (height), margins and gaps excluded. *Equal sizes* resets
    them, and green edges mark shared axes;
  - colour bars are drawn too: drag their long outer edge to change the thickness, and
    their ends to change the length.
- **Shared axes between neighbours.** Two neighbouring panels that show the same quantity
  on the same scale share their range, even when a third neighbour shows another
  quantity. The inner tick labels are removed (narrow gap) when the sharing holds along
  a whole column (row) boundary. Otherwise the gap keeps room for the labels.
- *Advanced graphical features* (collapsed): outer margins and graphic style (MATLAB
  defaults: fonts, line widths, ticks…), and preview zoom.

### Points
- **Minimum-torque limit** (with its unit) and an optional grey area below it on the
  graphs.
- **Discarded points.** Points are discarded when they carry instrument flags (min.
  torque, abort…), fall below the torque limit, or have a non-positive stress or
  viscosity. Discarded points can be shown or hidden.
- Display units for viscosity, stress/modulus, torque, time, angle, strain, normal force
  and gap.

### File menu
Add Rheonova folder (`Ctrl+O`), Add TRIOS file(s) (`Ctrl+T`), Add all tests below a
folder, Split TRIOS export into step files, Export figure (`Ctrl+E`), Export data
(`Ctrl+Shift+E`), Export MATLAB script (`Ctrl+M`). On macOS, use `Cmd` instead of `Ctrl`.

---

## Exports

- **Figure** – SVG, PDF, PNG, EPS or TIFF (dpi setting for PNG/TIFF). The exported figure
  is drawn again at exactly Lx × Ly, with no tight bounding box, so it drops into a
  report at its final size.
- **Plotted data** – CSV (comma), TXT (tab-separated), or CSV with `;` and decimal comma
  for French-locale Excel. Values are in the display units, with columns for the test,
  the series and the legend text. Discarded points can be included. TRIOS rows carry
  their TRIOS step name and point number.
- **MATLAB script** (TRIOS data only) – an editable `.m` script that re-reads the TRIOS
  exports with `import_trios.m` and rebuilds the figure:
  - layout: the same axes positions (px), shared axes, limits, legends and panel letters;
  - data: the same styles, units, plotting order, discarded points and low-torque
    shading, with several quantities per axis and right axes (`yyaxis`);
  - colours: the colours computed from colour scales, and colour bars with the same
    colormap, limits, lin/log scale and position.

  The torque derived from the stress, and the experiment time, are computed in the
  script from the file columns. `import_trios.m` is copied next to the script when
  available, and the script name is made a valid MATLAB identifier.
- **Split TRIOS export into step files** – writes one tab-separated file per step
  (`<export>_<step title>.txt`). Each file has one header line with `_` instead of spaces
  and no units line, and the numbers are exactly as exported. This is the same output
  as `Data_extraction_TRIOS_v3.m`.
- **Raw data window** (Rheonova) – exports the raw acquisition as CSV/TXT and its figure
  as PNG/PDF/SVG.

---

## MATLAB companion scripts (TRIOS)

Found in `matlab/`, using base MATLAB only (no toolbox):

- `import_trios.m` – `[Steps, Info] = import_trios(file)` returns one table per step
  (`Steps(k).Data.Shear_rate`, units in `VariableUnits`, ramp direction in
  `Steps(k).Trend`). The scripts that RheoData exports use it, and RheoData copies it
  next to each exported script.
- `Data_extraction_TRIOS_v3.m` – splits every TRIOS export in its folder into clean
  per-step files readable with `readtable(file, 'VariableNamingRule', 'preserve')`.

---

## Code layout

```
RheoData.py                 entry point (accepts folders / exports as arguments)
requirements.txt            PySide6, matplotlib, numpy, pandas
rheodata/
  rheonova_io.py            Rheonova readers, log parser, protocol segmentation, raw steps
  trios_io.py               TRIOS text-export reader, unit conversion, step classification,
                            geometry factor, step splitting
  quantities.py             quantities, display units, LaTeX axis labels
  styles.py                 report formats, MATLAB defaults, markers, colormaps, rcParams
  figure_builder.py         draws the whole figure from the state (preview + export)
  layout_editor.py          drawing of the layout to scale, for subplot proportions
  colorscales.py            colour scales and colour bars
  main_window.py            main window and tabs
  raw_window.py             raw-data window (Rheonova only)
  widgets.py                colour/palette dialogs, size stepper, previews, series tree
  matlab_export.py          export of the figure as an editable MATLAB script
matlab/
  import_trios.m            MATLAB reader for TRIOS text exports
  Data_extraction_TRIOS_v3.m  TRIOS export → one file per step
```
