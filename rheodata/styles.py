"""Plot style helpers: markers, line styles, colours and report figure formats."""
from __future__ import annotations

import matplotlib
import numpy as np

MARKERS = {
    "circle": "o", "square": "s", "triangle up": "^", "triangle down": "v",
    "diamond": "D", "pentagon": "p", "hexagon": "h", "star": "*",
    "plus": "P", "cross": "X", "point": ".", "none": "None",
}
LINESTYLES = {"none": "None", "solid": "-", "dashed": "--", "dotted": ":",
              "dash-dot": "-."}
FILLS = ["filled", "open"]           # open = white face (MATLAB 'MarkerFaceColor','w')

# Okabe–Ito colour-blind safe palette (default colour per test)
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9",
           "#D55E00", "#F0E442", "#000000"]
COLORMAPS = ["Okabe–Ito (categorical)", "copper (reversed)", "copper", "viridis",
             "plasma", "cividis", "coolwarm", "Blues", "Reds", "Greys"]

# default style of a protocol segment (MATLAB convention: '-o',
# increasing ramp filled, decreasing ramp open/white)
DEFAULT_SEG_STYLE = {
    "constant": dict(marker="square", fill="filled", line="none"),
    "up": dict(marker="circle", fill="filled", line="solid"),
    "down": dict(marker="circle", fill="open", line="solid"),
    "mixed": dict(marker="diamond", fill="filled", line="solid"),
}

# ----------------------------------------------------------------------------
# Report figure formats. Widths are MATLAB figure pixels (1 px = 1/96 in =
# 0.75 pt), i.e. 791.67 px = 593.75 pt, 520.83 px = 390.6 pt, 250 px = 187.5 pt.
# Margins (px) reproduce Fig_Flow_Curve_SIG… (Figure) and Fig_FTIR (MarginFigure):
#   Figure:  Px = 0.105·520.83 ≈ 55 px, Py = 0.20·250 = 50 px, dx = 0.02·520.83 ≈ 10 px
#   Margin:  Px = 0.22·250 = 55 px,     Py = 0.15·300 = 45 px, right/top = 0.02·L
# ----------------------------------------------------------------------------
PX_PER_INCH = 96.0
FORMATS = {
    "WideFigure": dict(Lx=791.67, Ly=250.0, left=55, bottom=50, right=10, top=10),
    "Figure": dict(Lx=520.83, Ly=250.0, left=55, bottom=50, right=10, top=10),
    "MarginFigure": dict(Lx=250.0, Ly=300.0, left=55, bottom=45, right=5, top=6),
}
GAP_SHARED = 10      # px between panels sharing an axis (tick labels removed)
GAP_FREE_H = 55      # px between panels when each keeps its own y tick labels + label
GAP_FREE_V = 45      # px between panel rows when each keeps its own x labels

# MATLAB graphic defaults of the thesis scripts
MATLAB_STYLE = dict(
    fontsize=12,            # axis labels (LaTeX interpreter)
    dfont=2,                # tick labels: fontsize - dfont
    axes_linewidth=1.0,     # XRuler/YRuler.LineWidth
    ticklength=0.03,        # TickLength(1), fraction of the longest axis
    linewidth=1.0,          # data lines (Linewidth2)
    markersize=6.0,
    markeredgewidth=1.0,
)


def apply_rc():
    """Global rcParams: Arial for text and tick labels, Computer Modern for
    LaTeX-like axis labels (set per label with math_fontfamily='cm')."""
    rc = matplotlib.rcParams
    rc["font.family"] = "sans-serif"
    rc["font.sans-serif"] = ["Arial", "Liberation Sans", "Helvetica", "DejaVu Sans"]
    rc["mathtext.fontset"] = "custom"          # tick labels like 10^{-2} in Arial
    rc["mathtext.rm"] = "sans"
    rc["mathtext.it"] = "sans:italic"
    rc["mathtext.bf"] = "sans:bold"
    rc["mathtext.cal"] = "sans"
    rc["mathtext.sf"] = "sans"
    rc["axes.unicode_minus"] = True
    rc["pdf.fonttype"] = 42
    rc["ps.fonttype"] = 42
    rc["svg.fonttype"] = "path"
    rc["axes.xmargin"] = 0.05                  # MATLAB 'axis padded'
    rc["axes.ymargin"] = 0.05


def colors_from_map(name: str, n: int) -> list[str]:
    if name.startswith("Okabe"):
        return [PALETTE[i % len(PALETTE)] for i in range(n)]
    reverse = name.endswith("(reversed)")
    cmap = matplotlib.colormaps[name.split(" ")[0]]
    if n == 1:
        pos = np.array([0.5])
    elif name.split(" ")[0] in ("Blues", "Reds", "Greys"):
        pos = np.linspace(0.35, 1.0, n)      # avoid near-white
    else:
        pos = np.linspace(0, 1, n)
    if reverse:
        pos = pos[::-1]
    return [matplotlib.colors.to_hex(cmap(p)) for p in pos]
