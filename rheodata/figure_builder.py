"""Figure engine: draws the full report figure (all subplots) from a plain
description of the state. Used both for the on-screen preview and for the
export, so that the exported file has exactly the selected width.

Works identically for Rheonova measurements and TRIOS exports: both expose a
`summary` table with canonical column names and a list of segments.

v4 additions
- neighbour-based axis sharing: consecutive panels of a row (column) showing
  the same quantity are linked, even when a third panel shows another one;
- free subplot proportions (LayoutSpec.col_weights / row_weights);
- legend entries independent of the data names (SeriesStyle.legend,
  Series.test_label), entries can be hidden, legend font size;
- explicit plotting order (global order, optionally overridden per subplot).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd
from matplotlib.ticker import (AutoMinorLocator, LogFormatterSciNotation,
                               LogLocator, NullFormatter)

from . import quantities as Q
from .colorscales import CbarSpec, resolve_scales, scale_color
from .rheonova_io import Segment
from .styles import (GAP_FREE_H, GAP_FREE_V, GAP_SHARED, LINESTYLES, MARKERS,
                     MATLAB_STYLE)

MIN_WEIGHT = 0.05            # smallest subplot share (fraction of the sum)
Y2_ROOM = 55                 # px added right of a column holding a right y axis
CB_PAD = 8                   # px between a panel (or its right axis) and its colour bar
CB_TEXT_R = 50               # px for tick labels + label of a colour bar on the right
CB_TEXT_T = 36               # px for tick labels + label of a colour bar on top


# ----------------------------------------------------------------------------
# State description
# ----------------------------------------------------------------------------
@dataclass
class SeriesStyle:
    name: str                   # imported name (protocol step), never edited
    color: str
    marker: str = "circle"
    fill: str = "filled"
    size: float = 6.0
    line: str = "solid"
    legend: str = ""            # legend text of the series ("" = name)
    in_legend: bool = True
    cscale: str = ""            # colour scale name ("" = fixed colour)

    def copy(self) -> "SeriesStyle":
        return replace(self)


@dataclass
class Series:
    key: tuple                  # (test id, segment key)
    meas: object                # rheonova_io.Measurement | trios_io.TriosMeasurement
    seg: Segment
    alias: str                  # test name (imported)
    style: SeriesStyle
    test_label: str = ""        # legend text of the test ("" = alias)
    params: dict = field(default_factory=dict)   # test parameters (shared by the test)


INHERIT = "series"             # quantity style field taken from the series style


@dataclass
class QtyStyle:
    """One quantity plotted on a y axis, with the marker features that
    override the series style ("series" / 0 / "" = keep the series value)."""
    col: str
    marker: str = INHERIT
    fill: str = INHERIT
    size: float = 0.0
    line: str = INHERIT
    color: str = ""
    legend: str = ""            # "" = automatic symbol (when needed), "-" = nothing

    def copy(self) -> "QtyStyle":
        return QtyStyle(self.col, self.marker, self.fill, self.size, self.line,
                        self.color, self.legend)

    def resolve(self, st: SeriesStyle) -> SeriesStyle:
        return SeriesStyle(st.name, self.color or st.color,
                           st.marker if self.marker == INHERIT else self.marker,
                           st.fill if self.fill == INHERIT else self.fill,
                           self.size or st.size,
                           st.line if self.line == INHERIT else self.line,
                           st.legend, st.in_legend, st.cscale)


def default_qty_style(col: str, side: str, index: int) -> QtyStyle:
    """Distinct defaults for added quantities: 2nd left quantity open
    (G' filled, G'' open), then other shapes; right axis dashed triangles."""
    if side == "right":
        return QtyStyle(col, marker="triangle up", fill="open", line="dashed")
    if index == 0:
        return QtyStyle(col)
    if index == 1:
        return QtyStyle(col, fill="open")
    return QtyStyle(col, marker=["square", "triangle up", "diamond", "pentagon"][(index - 2) % 4])


@dataclass
class SubplotSpec:
    x: str = "shear rate [/s]"
    ys: list = field(default_factory=lambda: [QtyStyle("viscosity [Pa.s]")])   # left axis
    logx: bool = True
    logy: bool = True
    xlim: tuple = (None, None)  # display units, None = auto
    ylim: tuple = (None, None)
    series: set = field(default_factory=set)
    legend: bool = False
    legend_loc: str = "best"
    order: list | None = None   # own plotting order (None = global order)
    y2s: list = field(default_factory=list)     # right axis ([] = no right axis)
    logy2: bool = False
    y2lim: tuple = (None, None)
    styles: dict = field(default_factory=dict)  # key -> SeriesStyle of this subplot
    cbar: CbarSpec | None = None                # colour bar of this subplot

    @property
    def y(self) -> str:          # main (first) left quantity
        return self.ys[0].col

    @y.setter
    def y(self, col: str):
        self.ys[0].col = col

    @property
    def y2(self) -> str | None:
        return self.y2s[0].col if self.y2s else None

    def quantities(self):
        """(side, index, QtyStyle) of every plotted quantity."""
        return [("left", i, q) for i, q in enumerate(self.ys)] + \
               [("right", i, q) for i, q in enumerate(self.y2s)]

    def copy(self) -> "SubplotSpec":
        return SubplotSpec(self.x, [q.copy() for q in self.ys], self.logx, self.logy,
                           tuple(self.xlim), tuple(self.ylim), set(self.series), self.legend,
                           self.legend_loc, None if self.order is None else list(self.order),
                           [q.copy() for q in self.y2s], self.logy2, tuple(self.y2lim),
                           {k: st.copy() for k, st in self.styles.items()},
                           None if self.cbar is None else self.cbar.copy())


@dataclass
class LayoutSpec:
    Lx: float = 520.83
    Ly: float = 250.0
    left: float = 55
    bottom: float = 50
    right: float = 10
    top: float = 10
    rows: int = 1
    cols: int = 1
    col_weights: list = field(default_factory=list)   # [] = equal widths
    row_weights: list = field(default_factory=list)   # [] = equal heights
    share_x: bool = True
    share_y: bool = True
    letters: str = "none"       # none | top-left | top-right | bottom-left | bottom-right
    legend_mode: str = "series"  # series | test | test – series
    legend_fontsize: float | None = None   # None = tick-label size
    fontsize: float = MATLAB_STYLE["fontsize"]
    dfont: float = MATLAB_STYLE["dfont"]
    axes_lw: float = MATLAB_STYLE["axes_linewidth"]
    ticklength: float = MATLAB_STYLE["ticklength"]
    linewidth: float = MATLAB_STYLE["linewidth"]
    mew: float = MATLAB_STYLE["markeredgewidth"]

    def legend_fs(self) -> float:
        return self.legend_fontsize if self.legend_fontsize else self.fontsize - self.dfont


@dataclass
class DiscardSpec:
    show: bool = False
    use_flags: bool = True
    use_torque: bool = False
    use_nonpos: bool = False
    style: str = "red outline"


@dataclass
class TorqueLimitSpec:
    enabled: bool = False
    value: float = 1e-7         # N·m (SI)
    shade: bool = True


# ----------------------------------------------------------------------------
def segment_frame(meas, seg: Segment) -> pd.DataFrame:
    s = meas.summary
    df = s[s["step"].isin(seg.steps)].copy()
    # Rheonova: time within the protocol step from the step durations.
    # TRIOS: the export already contains it ("Step time").
    if "time in segment [s]" not in df and "actual duration [ms]" in df:
        df["time in segment [s]"] = df["actual duration [ms]"].cumsum() / 1000.0
    return df


def discard_mask(df: pd.DataFrame, d: DiscardSpec, tl: TorqueLimitSpec) -> np.ndarray:
    m = np.zeros(len(df), bool)
    if d.use_flags and "flagged" in df:
        m |= df["flagged"].to_numpy(bool)
    if d.use_torque and tl.enabled and "torque [N.m]" in df:
        m |= df["torque [N.m]"].abs().to_numpy() < tl.value
    if d.use_nonpos:
        for c in ("stress [Pa]", "viscosity [Pa.s]"):
            if c in df:
                m |= df[c].to_numpy() <= 0
    return m


def effective_order(sp: SubplotSpec, order: list | None, series: dict) -> list:
    """Plotting order of a subplot (first = bottom, last = on top)."""
    base = [k for k in (order if order is not None else list(series)) if k in series]
    base += [k for k in series if k not in base]
    if not sp.order:
        return base
    own = [k for k in sp.order if k in series]
    return own + [k for k in base if k not in own]


def legend_label(s: Series, mode: str, suffix: str = "") -> str:
    test = s.test_label or s.alias
    name = s.style.legend or s.style.name
    if mode == "test":
        lab = test
    elif mode.startswith("test"):
        lab = f"{test} – {name}"
    else:
        lab = name
    return f"{lab}, {suffix}" if suffix else lab


def qty_symbol(col: str) -> str:
    return f"${Q.COLUMNS[col][1]}$" if col in Q.COLUMNS else col


def qty_suffix(q: QtyStyle, sp: SubplotSpec) -> str:
    """Text appended to the legend entries of a quantity: its symbol when the
    subplot shows several quantities, unless written by hand ('-' = none)."""
    if q.legend == "-":
        return ""
    if q.legend:
        return q.legend
    return qty_symbol(q.col) if len(sp.ys) + len(sp.y2s) > 1 else ""


def axis_label_multi(cols: list[str], units: dict) -> str:
    """Axis label for one or several quantities: '$ G', G'' \\ [\\rm Pa] $'
    when they share their unit, otherwise the labels joined by commas."""
    cols = list(dict.fromkeys(cols))
    if not cols:
        return ""
    if len(cols) == 1:
        return Q.axis_label(cols[0], units)
    fams = {Q.family(c) for c in cols}
    if all(c in Q.COLUMNS for c in cols) and len(fams) == 1 and "none" not in fams:
        fam = fams.pop()
        syms = ", ".join(Q.COLUMNS[c][1] for c in cols)
        return rf"$ {syms} \ [{Q.unit_entry(fam, units.get(fam, ''))[1]}] $"
    return ", ".join(Q.axis_label(c, units) for c in cols)


# ----------------------------------------------------------------------------
# Layout
# ----------------------------------------------------------------------------
def links(L: LayoutSpec, specs: list[SubplotSpec]):
    """Axis links between NEIGHBOURING panels.

    ly[i] = j: panel i shares its y axis with panel j (first panel of the run
    of consecutive panels of the row that show the same quantity on the same
    scale). lx[i] = j likewise for x, runs counted upwards from the bottom
    panel of each column. A run can be as short as two panels: a third
    neighbour showing another quantity does not break the link."""
    ly, lx = {}, {}
    if L.share_y and L.cols > 1:
        for r in range(L.rows):
            for c in range(1, L.cols):
                i, p = r * L.cols + c, r * L.cols + c - 1
                if specs[i].y == specs[p].y and specs[i].logy == specs[p].logy:
                    ly[i] = ly.get(p, p)
    if L.share_x and L.rows > 1:
        for c in range(L.cols):
            for r in range(L.rows - 2, -1, -1):
                i, b = r * L.cols + c, (r + 1) * L.cols + c
                if specs[i].x == specs[b].x and specs[i].logx == specs[b].logx:
                    lx[i] = lx.get(b, b)
    return ly, lx


def _weights(w: list, n: int) -> list[float]:
    if len(w) != n or any((not np.isfinite(v)) or v <= 0 for v in w):
        return [1.0 / n] * n
    s = float(sum(w))
    return [v / s for v in w]


def grid_geometry(L: LayoutSpec, ly: dict, lx: dict, specs: list | None = None) -> dict:
    """Gaps, panel sizes (px) and hidden tick labels.

    A column boundary is narrow (shared axis, inner tick labels removed) when
    the panels on its right are linked to their left neighbour in every row;
    otherwise it keeps room for the tick labels and the axis label (the
    columns of a grid stay aligned from row to row). Same for row boundaries.
    A column holding a panel with a right y axis gets extra room on its right
    (gap or right margin) for the right tick labels and label."""
    hshared = [all((r * L.cols + c + 1) in ly and ly[r * L.cols + c + 1] <= r * L.cols + c
                   for r in range(L.rows)) for c in range(L.cols - 1)]
    vshared = [all((r * L.cols + c) in lx for c in range(L.cols)) for r in range(L.rows - 1)]
    room = [0.0] * L.cols           # extra px right of each column
    troom = [0.0] * L.rows          # extra px above each row
    for i, sp in enumerate((specs or [])[:L.rows * L.cols]):
        r, c = divmod(i, L.cols)
        rr = Y2_ROOM if sp.y2s else 0
        cb = sp.cbar
        if cb is not None and cb.position == "right":
            rr += CB_PAD + cb.thickness + CB_TEXT_R
        room[c] = max(room[c], rr)
        if cb is not None and cb.position == "top":
            troom[r] = max(troom[r], CB_PAD + cb.thickness + CB_TEXT_T)
    hg = [(GAP_SHARED if s else GAP_FREE_H) + room[c] for c, s in enumerate(hshared)]
    vg = [(GAP_SHARED if s else GAP_FREE_V) + troom[r + 1] for r, s in enumerate(vshared)]
    right = L.right + room[-1]
    top = L.top + troom[0]
    W = L.Lx - L.left - right - sum(hg)
    H = L.Ly - top - L.bottom - sum(vg)
    cw, rh = _weights(L.col_weights, L.cols), _weights(L.row_weights, L.rows)
    widths = [max(W * w, 1.0) for w in cw]
    heights = [max(H * h, 1.0) for h in rh]
    rects = []                      # px, origin bottom-left: [x0, y0, w, h]
    for r in range(L.rows):
        for c in range(L.cols):
            x0 = L.left + sum(widths[:c]) + sum(hg[:c])
            y0 = L.Ly - top - sum(heights[:r + 1]) - sum(vg[:r])
            rects.append([x0, y0, widths[c], heights[r]])
    cbars = {}                      # panel -> (x0, y0, w, h, orientation, tick side)
    for i, sp in enumerate((specs or [])[:L.rows * L.cols]):
        if sp.cbar is not None:
            cbars[i] = cbar_rect(rects[i], sp)
    hide_y = {r * L.cols + c for r in range(L.rows) for c in range(1, L.cols)
              if hshared[c - 1]}
    hide_x = {r * L.cols + c for r in range(L.rows - 1) for c in range(L.cols)
              if vshared[r]}
    return dict(hg=hg, vg=vg, W=W, H=H, cw=cw, rh=rh, widths=widths, heights=heights,
                rects_px=rects, hide_x=hide_x, hide_y=hide_y, ly=ly, lx=lx,
                right=right, top=top, y2_room=room, top_room=troom, cbars=cbars)


def cbar_rect(rect, sp) -> tuple:
    """Colour-bar position (px, origin bottom-left) next to / inside a panel."""
    x0, y0, w, h = rect
    cb = sp.cbar
    t, f = cb.thickness, min(max(cb.length, 0.05), 1.0)
    if cb.position == "right":
        cx = x0 + w + (Y2_ROOM if sp.y2s else 0) + CB_PAD
        return (cx, y0 + h * (1 - f) / 2, t, h * f, "vertical", "right")
    if cb.position == "top":
        return (x0 + w * (1 - f) / 2, y0 + h + CB_PAD, w * f, t, "horizontal", "top")
    inset = 10.0
    ch = (h - 2 * inset) * f
    right = cb.position.endswith("right")
    cx = x0 + w - inset - t if right else x0 + inset
    cy = y0 + h - inset - ch if "upper" in cb.position else y0 + inset
    return (cx, cy, t, ch, "vertical", "left" if right else "right")


def layout_geometry(L: LayoutSpec, specs: list[SubplotSpec]) -> dict:
    n = L.rows * L.cols
    specs = (list(specs) + [SubplotSpec() for _ in range(n)])[:n]
    ly, lx = links(L, specs)
    return grid_geometry(L, ly, lx, specs)


def axes_rects(L: LayoutSpec, ly: dict, lx: dict, specs=None) -> list[list[float]]:
    """Axes positions (figure fractions), row-major from the top-left panel."""
    g = grid_geometry(L, ly, lx, specs)
    return [[x0 / L.Lx, y0 / L.Ly, w / L.Lx, h / L.Ly] for x0, y0, w, h in g["rects_px"]]


def _locators(axis, log: bool):
    if log:
        axis.set_major_locator(LogLocator(base=10, numticks=99))
        axis.set_minor_locator(LogLocator(base=10, subs=np.arange(2, 10), numticks=99))
        axis.set_major_formatter(LogFormatterSciNotation())
        axis.set_minor_formatter(NullFormatter())
    else:
        axis.set_minor_locator(AutoMinorLocator())


def _style_axes(ax, L: LayoutSpec, w_px: float, h_px: float, logx: bool, logy: bool,
                twin=None, logy2: bool = False):
    tl = L.ticklength * max(w_px, h_px) * 0.75          # px -> pt
    for a in (ax, twin):
        if a is None:
            continue
        for sp in a.spines.values():
            sp.set_linewidth(L.axes_lw)
        a.tick_params(which="both", direction="in", width=L.axes_lw * 0.8,
                      labelsize=L.fontsize - L.dfont)
        a.tick_params(which="major", length=tl)
        a.tick_params(which="minor", length=tl * 0.55)
    # without right axis: ticks on the four sides (MATLAB box);
    # with right axis: the right ticks belong to the right quantity
    ax.tick_params(which="both", top=True, right=twin is None)
    if twin is not None:
        twin.tick_params(which="both", left=False, right=True)
        _locators(twin.yaxis, logy2)
    _locators(ax.xaxis, logx)
    _locators(ax.yaxis, logy)


def _plot_kw(st: SeriesStyle, L: LayoutSpec) -> dict:
    return dict(marker=MARKERS[st.marker], ls=LINESTYLES[st.line], color=st.color,
                mfc="white" if st.fill == "open" else st.color, mec=st.color, ms=st.size,
                lw=L.linewidth, mew=L.mew)


def series_style(sp: SubplotSpec, s: Series, cinfo: dict) -> SeriesStyle:
    """Visual style of series s in subplot sp: the subplot's own style (falls
    back on the series default), colour taken from its colour scale if any."""
    st = sp.styles.get(s.key) or s.style
    if st.cscale and st.cscale in cinfo:
        st = replace(st, color=scale_color(cinfo[st.cscale], s.key))
    return st


def draw_figure(fig, series: dict, subplots: list[SubplotSpec], L: LayoutSpec,
                D: DiscardSpec, T: TorqueLimitSpec, units: dict,
                order: list | None = None, scales: dict | None = None) -> list[dict]:
    """Draw everything on `fig` (cleared). Returns hit-test records.

    fig.rheo_axes / fig.rheo_twins: main axes and right-axis twins (or None)
    of every panel; every axes carries its panel index in `_rheo_panel`."""
    fig.clear()
    n = L.rows * L.cols
    specs = (list(subplots) + [SubplotSpec() for _ in range(n)])[:n]
    ly, lx = links(L, specs)
    g = grid_geometry(L, ly, lx, specs)
    cinfo = resolve_scales(series, specs, scales or {}, units)
    rects = [[x0 / L.Lx, y0 / L.Ly, w / L.Lx, h / L.Ly] for x0, y0, w, h in g["rects_px"]]
    axes = [fig.add_axes(r) for r in rects]
    hits: list[dict] = []
    for ax, sp in zip(axes, specs):
        ax.set_xscale("log" if sp.logx else "linear")
        ax.set_yscale("log" if sp.logy else "linear")
    for i, j in ly.items():
        axes[i].sharey(axes[j])
    for i, j in lx.items():
        axes[i].sharex(axes[j])
    twins = []
    for k, (ax, sp) in enumerate(zip(axes, specs)):
        ax._rheo_panel = k
        tw = None
        if sp.y2s:
            tw = ax.twinx()
            tw._rheo_panel = k
            tw.set_yscale("log" if sp.logy2 else "linear")
        twins.append(tw)
    # right axes of neighbouring panels showing the same right quantity
    if L.share_y:
        for r in range(L.rows):
            for c in range(1, L.cols):
                i, p = r * L.cols + c, r * L.cols + c - 1
                if (twins[i] is not None and twins[p] is not None
                        and specs[i].y2 == specs[p].y2 and specs[i].logy2 == specs[p].logy2):
                    twins[i].sharey(twins[p])
    fig.rheo_axes, fig.rheo_twins = axes, twins

    for k, (ax, sp) in enumerate(zip(axes, specs)):
        ax.set_gid(f"subplot{k}")
        tw = twins[k]
        sx = Q.scale(sp.x, units)
        disc_jobs, disc_label_done, in_legend = [], False, set()
        ordered = [series[key] for key in effective_order(sp, order, series)
                   if key in sp.series]
        for s in ordered:
            df = segment_frame(s.meas, s.seg)
            if sp.x not in df:
                continue
            x = df[sp.x].to_numpy(float) * sx
            disc = discard_mask(df, D, T)
            steps = df["step"].to_numpy()
            for side, qi, q in sp.quantities():
                if q.col not in df:
                    continue
                target = ax if side == "left" else tw
                y = df[q.col].to_numpy(float) * Q.scale(q.col, units)
                if not (np.isfinite(x) & np.isfinite(y)).any():
                    continue    # step without these quantities (no empty legend entry)
                ok = ~disc & np.isfinite(x) & np.isfinite(y)
                st = q.resolve(series_style(sp, s, cinfo))
                lab = legend_label(s, L.legend_mode, qty_suffix(q, sp))
                ident = (s.key[0], q.col) if L.legend_mode == "test" else (s.key, q.col)
                if not s.style.in_legend or ident in in_legend:
                    lab = "_nolegend_"
                in_legend.add(ident)
                target.plot(x[ok], y[ok], label=lab, **_plot_kw(st, L))
                hits.append(dict(ax=target, x=x[ok], y=y[ok], steps=steps[ok], series=s,
                                 discarded=False, ycol=q.col, side=side))
                if D.show and disc.any():
                    disc_jobs.append((target, st, x[disc], y[disc], steps[disc], s, q.col, side))
        for target, st, xd, yd, stp, s, ycol, side in disc_jobs:
            kw = dict(ls="None", ms=st.size)
            if D.style == "red outline":
                kw.update(marker=MARKERS[st.marker], mfc="none", mec="red", mew=1.4 * L.mew)
            elif D.style == "red cross":
                kw.update(marker="x", color="red", mew=1.4 * L.mew)
            elif D.style == "grey, open":
                kw.update(marker=MARKERS[st.marker], mfc="none", mec="0.6", mew=L.mew)
            else:
                kw.update(marker=MARKERS[st.marker], mfc="none", mec=st.color, mew=L.mew,
                          alpha=0.5)
            lab = "discarded" if not disc_label_done else "_nolegend_"
            target.plot(xd, yd, label=lab, **kw)
            disc_label_done = True
            hits.append(dict(ax=target, x=xd, y=yd, steps=stp, series=s, discarded=True,
                             ycol=ycol, side=side))

        # limits
        if any(v is not None for v in sp.xlim):
            ax.set_xlim(*sp.xlim)
        if any(v is not None for v in sp.ylim):
            ax.set_ylim(*sp.ylim)
        if tw is not None and any(v is not None for v in sp.y2lim):
            tw.set_ylim(*sp.y2lim)

        w_px, h_px = g["rects_px"][k][2], g["rects_px"][k][3]
        _style_axes(ax, L, w_px, h_px, sp.logx, sp.logy, tw, sp.logy2)
        xl = ax.set_xlabel(Q.axis_label(sp.x, units), fontsize=L.fontsize)
        yl = ax.set_ylabel(axis_label_multi([q.col for q in sp.ys], units), fontsize=L.fontsize)
        xl.set_math_fontfamily("cm"); yl.set_math_fontfamily("cm")
        if tw is not None:
            y2l = tw.set_ylabel(axis_label_multi([q.col for q in sp.y2s], units),
                                fontsize=L.fontsize)
            y2l.set_math_fontfamily("cm")
        if k in g["hide_y"]:
            ax.tick_params(labelleft=False); ax.set_ylabel("")
        if k in g["hide_x"]:
            ax.tick_params(labelbottom=False); ax.set_xlabel("")
        if sp.legend:
            hs, ls = ax.get_legend_handles_labels()
            if tw is not None:
                h2, l2 = tw.get_legend_handles_labels()
                hs, ls = hs + h2, ls + l2
            if hs:
                (tw or ax).legend(hs, ls, loc=sp.legend_loc, frameon=False,
                                  fontsize=L.legend_fs(), handlelength=1.6,
                                  borderaxespad=0.3, labelspacing=0.3)
        if L.letters != "none":
            letter = f"({chr(ord('a') + k)})"
            vpos, hpos = L.letters.split("-")
            ax.text(0.05 if hpos == "left" else 0.95, 0.94 if vpos == "top" else 0.06,
                    letter, transform=ax.transAxes, fontsize=L.fontsize,
                    ha=hpos, va="top" if vpos == "top" else "bottom")

    # colour bars
    fig.rheo_cbars = {}
    for k, (cx, cy, cw, ch, orient, side) in g["cbars"].items():
        info = cinfo.get(specs[k].cbar.scale)
        if info is None:
            continue
        fig.rheo_cbars[k] = draw_colorbar(fig, (cx / L.Lx, cy / L.Ly, cw / L.Lx, ch / L.Ly),
                                          info, orient, side, L, units)
    fig.rheo_cinfo = cinfo

    # low-torque shading, drawn once limits are final
    if T.enabled and T.shade:
        for ax, sp in zip(axes, specs):
            _shade_torque(ax, sp, series, T, units)
    return hits


def draw_colorbar(fig, rect, info: dict, orient: str, side: str, L: LayoutSpec,
                  units: dict):
    from matplotlib.cm import ScalarMappable
    cax = fig.add_axes(rect)
    sm = ScalarMappable(norm=info["norm"], cmap=info["cmap"])
    cb = fig.colorbar(sm, cax=cax, orientation=orient)
    cb.outline.set_linewidth(L.axes_lw)
    tl = L.ticklength * 60 * 0.75
    cax.tick_params(which="both", direction="in", width=L.axes_lw * 0.8,
                    labelsize=L.fontsize - L.dfont)
    cax.tick_params(which="major", length=tl)
    cax.tick_params(which="minor", length=tl * 0.55)
    if orient == "horizontal":
        cax.xaxis.set_ticks_position("top")
        cax.xaxis.set_label_position("top")
    else:
        cax.yaxis.set_ticks_position(side)
        cax.yaxis.set_label_position(side)
    cb.set_label(info["scale"].label_text(units), fontsize=L.fontsize)
    (cax.xaxis if orient == "horizontal" else cax.yaxis).label.set_math_fontfamily("cm")
    return cb


def _shade_torque(ax, sp: SubplotSpec, series: dict, T: TorqueLimitSpec, units: dict):
    fx, fy = Q.family(sp.x), Q.family(sp.y)
    ax.autoscale_view()
    xl, yl = ax.get_xlim(), ax.get_ylim()
    factors = sorted({round(s.meas.stress_per_torque, 6) for s in series.values()
                      if s.key in sp.series and np.isfinite(s.meas.stress_per_torque)})
    if not factors:
        return
    kw = dict(color="0.55", alpha=0.25, lw=0, zorder=0)

    def lim(fam, f):
        if fam == "torque":
            return T.value * Q.si_to_display("torque", units)
        return T.value * f * Q.si_to_display("stress", units)

    for f in factors:
        if sp.y in ("stress [Pa]", "torque [N.m]", "|torque| [N.m]"):
            v = lim(fy, f)
            if v > yl[0]:
                ax.axhspan(yl[0], v, **kw)
        elif sp.x in ("stress [Pa]", "torque [N.m]", "|torque| [N.m]"):
            v = lim(fx, f)
            if v > xl[0]:
                ax.axvspan(xl[0], v, **kw)
        elif fy == "viscosity" and fx == "rate":
            sig = T.value * f
            xs = (np.geomspace(*xl, 400) if sp.logx else np.linspace(*xl, 400))
            xs = xs[xs > 0]
            curve = sig / xs * Q.si_to_display("viscosity", units)
            ax.fill_between(xs, yl[0], np.maximum(curve, yl[0]), **kw)
        elif fx == "viscosity" and fy == "rate":
            sig = T.value * f
            ys = (np.geomspace(*yl, 400) if sp.logy else np.linspace(*yl, 400))
            ys = ys[ys > 0]
            curve = sig / ys * Q.si_to_display("viscosity", units)
            ax.fill_betweenx(ys, xl[0], np.maximum(curve, xl[0]), **kw)
    ax.set_xlim(xl); ax.set_ylim(yl)
