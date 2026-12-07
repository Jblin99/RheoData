"""Colour scales: colours of series computed from a variable.

A colour scale maps a value of each series onto a colormap:
    - a data quantity of the series (mean, median, first, last, min or max of
      the column over the protocol step, in display units), e.g. the test
      temperature or the time;
    - or a test parameter typed by the user for every test (concentration…).
Limits are automatic (range of the series using the scale) or manual; the
mapping is linear or logarithmic (log ticks on the colour bar).

A colour bar (CbarSpec) can be attached to a subplot: right of the panel,
above it, or inside one of its corners; its thickness (px) and length
(fraction of the panel side) are edited on the layout schematic.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import matplotlib
import numpy as np
from matplotlib.colors import LogNorm, Normalize

from . import quantities as Q

COLORMAPS_CONT = ["viridis", "plasma", "inferno", "magma", "cividis", "turbo", "copper",
                  "coolwarm", "RdBu_r", "Spectral_r", "Blues", "Reds", "Greens", "Greys",
                  "jet", "hot", "winter", "autumn"]
STATS = ["mean", "median", "first", "last", "min", "max"]
CB_POSITIONS = ["right", "top", "inside upper right", "inside lower right",
                "inside upper left", "inside lower left"]
MISSING = "#9a9a9a"          # colour of a series without value


@dataclass
class ColorScale:
    name: str
    cmap: str = "viridis"
    reverse: bool = False
    source: str = "column"          # column | parameter
    column: str = "temperature [°C]"
    stat: str = "mean"
    parameter: str = ""
    auto: bool = True
    vmin: float | None = None       # display units of the variable
    vmax: float | None = None
    log: bool = False
    label: str = ""                 # colour-bar label ("" = automatic)

    def copy(self) -> "ColorScale":
        return replace(self)

    def cmap_obj(self):
        cm = matplotlib.colormaps[self.cmap]
        return cm.reversed() if self.reverse else cm

    def value(self, s, units: dict) -> float:
        """Value of the variable for series s (nan when unavailable)."""
        if self.source == "parameter":
            v = s.params.get(self.parameter)
            try:
                return float(v)
            except (TypeError, ValueError):
                return np.nan
        from .figure_builder import segment_frame
        df = segment_frame(s.meas, s.seg)
        if self.column not in df:
            return np.nan
        x = df[self.column].to_numpy(float) * Q.scale(self.column, units)
        x = x[np.isfinite(x)]
        if not len(x):
            return np.nan
        return float({"mean": np.mean, "median": np.median, "first": lambda a: a[0],
                      "last": lambda a: a[-1], "min": np.min, "max": np.max}[self.stat](x))

    def label_text(self, units: dict) -> str:
        if self.label == "-":
            return ""
        if self.label:
            return self.label
        if self.source == "parameter":
            return self.parameter or self.name
        return Q.axis_label(self.column, units)

    def describe(self) -> str:
        var = (f"test parameter '{self.parameter}'" if self.source == "parameter"
               else f"{self.stat} of {Q.COLUMNS.get(self.column, (self.column,))[0]}")
        return f"{self.cmap}{' (reversed)' if self.reverse else ''} – {var}" + \
            (" – log" if self.log else "")


@dataclass
class CbarSpec:
    scale: str
    position: str = "right"
    thickness: float = 8.0          # px
    length: float = 0.9             # fraction of the panel height (width for 'top')

    def copy(self) -> "CbarSpec":
        return replace(self)


# ----------------------------------------------------------------------------
def resolve_scales(series: dict, specs: list, scales: dict, units: dict) -> dict:
    """name -> dict(norm, cmap, values {key: v}, vmin, vmax) for every scale
    used by a plotted series or by a colour bar. Automatic limits span the
    values of all series coloured by the scale, in every subplot."""
    used: dict[str, set] = {}
    for sp in specs:
        for key in sp.series:
            st = sp.styles.get(key)
            if st is not None and st.cscale in scales and key in series:
                used.setdefault(st.cscale, set()).add(key)
        if sp.cbar is not None and sp.cbar.scale in scales:
            used.setdefault(sp.cbar.scale, set())
    out = {}
    for name, keys in used.items():
        sc = scales[name]
        vals = {k: sc.value(series[k], units) for k in keys}
        arr = np.array([v for v in vals.values() if np.isfinite(v)], float)
        if sc.log:
            arr = arr[arr > 0]
        lo = float(arr.min()) if len(arr) else (1.0 if sc.log else 0.0)
        hi = float(arr.max()) if len(arr) else (10.0 if sc.log else 1.0)
        if not sc.auto:
            lo = sc.vmin if sc.vmin is not None and (not sc.log or sc.vmin > 0) else lo
            hi = sc.vmax if sc.vmax is not None and (not sc.log or sc.vmax > 0) else hi
        if hi == lo:
            lo, hi = (lo / 2, hi * 2) if sc.log else (lo - 0.5, hi + 0.5)
        if hi < lo:
            lo, hi = hi, lo
        norm = LogNorm(lo, hi) if sc.log else Normalize(lo, hi)
        out[name] = dict(norm=norm, cmap=sc.cmap_obj(), values=vals, vmin=lo, vmax=hi,
                         scale=sc)
    return out


def scale_color(info: dict, key) -> str:
    v = info["values"].get(key, np.nan)
    if not np.isfinite(v) or (isinstance(info["norm"], LogNorm) and v <= 0):
        return MISSING
    return matplotlib.colors.to_hex(info["cmap"](np.clip(info["norm"](v), 0, 1)))
