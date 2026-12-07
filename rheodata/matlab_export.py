"""Export of the current figure as an editable MATLAB script (TRIOS data).

The script re-reads the TRIOS text exports with import_trios.m (MATLAB
companion function of RheoData), picks the same steps and columns, applies the
same display units, styles, layout (pixel positions of every axes), shared
axes, limits, legends, panel letters and low-torque shading, so that the
figure can be completed by hand in MATLAB.

Values that do not exist as such in the TRIOS file (torque derived from the
stress with the geometry factor, experiment time rebuilt from step times) are
computed in the script from the file columns; anything else is written as
numbers in the script.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import shutil
import sys

import numpy as np

from . import quantities as Q
from .colorscales import resolve_scales
from .figure_builder import (series_style, axis_label_multi, discard_mask, effective_order,
                             layout_geometry, legend_label, qty_suffix, segment_frame)
from .trios_io import canonical_column

MARKER_M = {"circle": "o", "square": "s", "triangle up": "^", "triangle down": "v",
            "diamond": "d", "pentagon": "p", "hexagon": "h", "star": "*",
            "plus": "+", "cross": "x", "point": ".", "none": "none"}
LINE_M = {"none": "none", "solid": "-", "dashed": "--", "dotted": ":", "dash-dot": "-."}
LOC_M = {"best": "best", "upper right": "northeast", "upper left": "northwest",
         "lower left": "southwest", "lower right": "southeast", "center left": "west",
         "center right": "east", "lower center": "south", "upper center": "north",
         "center": "best"}


# ----------------------------------------------------------------------------
def used_keys(series: dict, subplots: list) -> list:
    return [k for k in series if any(k in sp.series for sp in subplots)]


def trios_only(series: dict, subplots: list) -> bool:
    keys = used_keys(series, subplots)
    return bool(keys) and all(getattr(series[k].meas, "kind", "") == "TRIOS" for k in keys)


def find_import_trios() -> str | None:
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [os.path.join(here, "matlab", "import_trios.m"),
             os.path.join(here, "..", "matlab", "import_trios.m")]
    if hasattr(sys, "_MEIPASS"):
        cands.append(os.path.join(sys._MEIPASS, "matlab", "import_trios.m"))
    return next((os.path.normpath(c) for c in cands if os.path.isfile(c)), None)


# ----------------------------------------------------------------------------
def _s(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _rgb(color: str) -> str:
    c = color.lstrip("#")
    return "[" + " ".join(f"{int(c[i:i + 2], 16) / 255:.4g}" for i in (0, 2, 4)) + "]"


def _num(v) -> str:
    return "NaN" if v is None or not np.isfinite(v) else f"{v:.10g}"


def _vec(v: np.ndarray, logical: bool = False) -> str:
    items = [("true" if b else "false") for b in v] if logical else [_num(x) for x in v]
    lines = ["; ".join(items[i:i + 8]) for i in range(0, len(items), 8)]
    return "[" + "; ...\n     ".join(lines) + "]"


def _mul(expr: str, f: float) -> str:
    return expr if abs(f - 1.0) < 1e-12 else f"{expr} * {f:.10g}"


def _block_map(meas) -> dict:
    """segment key -> index (1-based) of the TRIOS [step] block it comes from."""
    out, j = {}, 0
    for sg in meas.segments:
        while j < len(meas.blocks) and meas.blocks[j].title != getattr(sg, "title", None):
            j += 1
        out[sg.key] = j + 1 if j < len(meas.blocks) else None
        j += 1
    return out


def _block_columns(block) -> dict:
    """canonical column -> (MATLAB column index, factor to canonical, name, unit)"""
    cols = {}
    for j, (nm, un) in enumerate(zip(block.names, block.units)):
        col, f = canonical_column(nm, un)
        while col in cols:
            col += "'"
        cols[col] = (j + 1, f, nm, un)
    return cols


def _column_expr(meas, seg, cols: dict, col: str, sc: float):
    """MATLAB expression (table D of the step) giving `col` times `sc`, or None."""
    def ref(c):
        j, f, nm, un = cols[c]
        return f"D{{:, {j}}}", f, f"{nm} [{un}]" if un else nm
    if col in cols:
        e, f, what = ref(col)
        return _mul(e, f * sc), what
    if col == "point [-]":
        return "(1:height(D))'", "point number"
    if col in ("torque [N.m]", "|torque| [N.m]"):
        if "torque [N.m]" in cols:
            e, f, what = ref("torque [N.m]")
        elif "stress [Pa]" in cols and np.isfinite(meas.stress_per_torque):
            e, f, what = ref("stress [Pa]")
            f /= meas.stress_per_torque
            what += f" / {meas.stress_per_torque:.6g} (geometry factor σ/M)"
        else:
            return None
        e = _mul(e, f * sc)
        return (f"abs({e})", f"|{what}|") if col.startswith("|") else (e, what)
    if col == "time [s]" and "time in segment [s]" in cols:
        df = segment_frame(meas, seg)
        off = np.nanmedian((df["time [s]"] - df["time in segment [s]"]).to_numpy(float))
        e, f, what = ref("time in segment [s]")
        return f"({_mul(e, f)} + {off:.10g})" + ("" if sc == 1 else f" * {sc:.10g}"), \
            f"{what} + {off:g} s (start of the step)"
    return None


def _disc_expr(meas, seg, cols: dict, D, T) -> str:
    conds = []
    if D.use_torque and T.enabled:
        et = _column_expr(meas, seg, cols, "torque [N.m]", 1.0)
        if et:
            conds.append(f"abs({et[0]}) < {T.value:.6g}")
    if D.use_nonpos:
        for c in ("stress [Pa]", "viscosity [Pa.s]"):
            if c in cols:
                conds.append(f"{_column_expr(meas, seg, cols, c, 1.0)[0]} <= 0")
    if not conds:
        return "false(size(x))"
    return " | ".join(f"({c})" for c in conds) + "   % discarded points"


def _disc_style(D, st) -> str:
    if D.style == "red outline":
        return (f"'Marker', {_s(MARKER_M[st.marker])}, 'MarkerFaceColor', 'none', "
                f"'MarkerEdgeColor', 'r', 'LineWidth', 1.4*mew")
    if D.style == "red cross":
        return "'Marker', 'x', 'Color', 'r', 'LineWidth', 1.4*mew"
    if D.style == "grey, open":
        return (f"'Marker', {_s(MARKER_M[st.marker])}, 'MarkerFaceColor', 'none', "
                f"'MarkerEdgeColor', [0.6 0.6 0.6], 'LineWidth', mew")
    return (f"'Marker', {_s(MARKER_M[st.marker])}, 'MarkerFaceColor', 'none', "
            f"'MarkerEdgeColor', [{_rgb(st.color)[1:-1]}] * 0.5 + 0.5, 'LineWidth', mew")


GREEK_TEX = {"γ̇": r"$\dot{\gamma}$", "ω": r"$\omega$", "γ": r"$\gamma$", "η": r"$\eta$",
             "σ": r"$\sigma$", "δ": r"$\delta$", "τ": r"$\tau$", "Ω": r"$\Omega$",
             "µ": r"$\mu$", "μ": r"$\mu$", "°": r"$^{\circ}$", "→": r"$\rightarrow$",
             "′": "'", "″": "''"}


def _latex_safe(text: str) -> str:
    """Plain parts of a label made valid for MATLAB's LaTeX interpreter."""
    parts = text.split("$")
    for i in range(0, len(parts), 2):          # outside $...$
        p = parts[i].replace("\\", "\\textbackslash ").replace("–", "--")
        for u, tex in GREEK_TEX.items():
            p = p.replace(u, tex)
        for ch in "_%&#":
            p = p.replace(ch, "\\" + ch)
        parts[i] = p
    return "$".join(parts)


def _side_end(w, sp, side: str, units: dict, g: dict, k: int):
    """Scale and label of one y axis (the active yyaxis side)."""
    qs = sp.ys if side == "left" else sp.y2s
    log = sp.logy if side == "left" else sp.logy2
    w(f"set(a, 'YScale', {_s('log' if log else 'linear')});")
    yl = axis_label_multi([q.col for q in qs], units)
    if side == "left" and k in g["hide_y"]:
        w("a.YTickLabel = {};             % shared y axis")
    else:
        w(f"ylabel(a, {_s(yl)}, 'Interpreter', {_s('latex' if '$' in yl else 'none')}, "
          f"'FontSize', fs);")


# ----------------------------------------------------------------------------
def build_script(name: str, series: dict, subplots: list, L, D, T, units: dict,
                 order: list | None, fmt_name: str, scales: dict | None = None) -> str:
    n = L.rows * L.cols
    specs = subplots[:n]
    g = layout_geometry(L, specs)
    cinfo = resolve_scales(series, specs, scales or {}, units)
    keys = used_keys(series, specs)
    files = []
    for k in keys:
        src = series[k].meas.source
        if src not in files:
            files.append(src)
    out: list[str] = []
    w = out.append
    w(f"%% {name} – RheoData figure, generated {_dt.datetime.now():%Y-%m-%d %H:%M}")
    w("% Rebuilds the RheoData figure from the TA Instruments TRIOS text exports.")
    w("% Needs import_trios.m (RheoData MATLAB companion) on the MATLAB path or in")
    w("% the folder of this script. Each block below draws one subplot: edit freely.")
    w("clear; close all;")
    w("")
    w("%% Data files (TRIOS text exports, UTF-8)")
    w("files = { ...")
    for f in files:
        w(f"    {_s(f)}")
    w("    };")
    w("S = cell(size(files));")
    w("for i = 1:numel(files)")
    w("    S{i} = import_trios(files{i});")
    w("end")
    w("")
    w(f"%% Figure: format {fmt_name}, Lx = {L.Lx:g} px, Ly = {L.Ly:g} px (1 px = 1/96 in)")
    w(f"Lx = {L.Lx:g};  Ly = {L.Ly:g};")
    w(f"fs = {L.fontsize:g};  dfont = {L.dfont:g};          % label / tick-label font sizes (pt)")
    w(f"alw = {L.axes_lw:g};  tl = {L.ticklength:g};        % axes line width, tick length")
    w(f"lw = {L.linewidth:g};  mew = {L.mew:g};             % data line width, marker edge width")
    w(f"lfs = {L.legend_fs():g};                           % legend font size")
    w("fig = figure('Units', 'pixels', 'Position', [100 100 Lx Ly], 'Color', 'w');")
    w("% axes positions [x0 y0 width height] in px, row by row from the top-left panel")
    w("pos = [ ...")
    for x0, y0, wd, ht in g["rects_px"]:
        w(f"    {x0:.3f} {y0:.3f} {wd:.3f} {ht:.3f}")
    w("    ];")
    w(f"ax = gobjects(1, {n});")
    w(f"for k = 1:{n}")
    w("    ax(k) = axes(fig, 'Units', 'pixels', 'Position', pos(k, :));")
    w("    hold(ax(k), 'on');")
    w("end")
    w("")

    bmaps = {}
    for k, sp in enumerate(specs):
        letter = chr(ord("a") + k)
        has2 = bool(sp.y2s)
        sx = Q.scale(sp.x, units)
        # plotted (side, series, quantity) in drawing order: left axis first
        entries = []
        for side, qs in (("left", sp.ys), ("right", sp.y2s)):
            for key in effective_order(sp, order, series):
                if key not in sp.series:
                    continue
                s = series[key]
                df = segment_frame(s.meas, s.seg)
                if sp.x not in df:
                    continue
                xs = df[sp.x].to_numpy(float)
                for q in qs:
                    if q.col in df and (np.isfinite(xs) &
                                        np.isfinite(df[q.col].to_numpy(float))).any():
                        entries.append((side, s, q, df))
        labels = [legend_label(s, L.legend_mode, qty_suffix(q, sp)) for _, s, q, _ in entries]
        latex = any("$" in lab for lab in labels)

        title = ", ".join(Q.display_name(q.col, units) for q in sp.ys)
        if has2:
            title += " | right: " + ", ".join(Q.display_name(q.col, units) for q in sp.y2s)
        w(f"%% ({letter}) {title} vs {Q.display_name(sp.x, units)}")
        w(f"a = ax({k + 1});  h = gobjects(0);  lab = {{}};")
        in_leg, disc_done, cur_side, cur_series = set(), False, None, None
        done = set()
        for (side, s, q, df), lab in zip(entries, labels):
            meas, seg = s.meas, s.seg
            if side != cur_side:
                if cur_side is not None:
                    _side_end(w, sp, cur_side, units, g, k)
                    done.add(cur_side)
                if has2:
                    w(f"yyaxis(a, {_s(side)});")
                cur_side, cur_series = side, None
            if id(meas) not in bmaps:
                bmaps[id(meas)] = _block_map(meas)
            bidx = bmaps[id(meas)].get(seg.key)
            block = meas.blocks[bidx - 1] if bidx else None
            cols = _block_columns(block) if block else {}
            ex = _column_expr(meas, seg, cols, sp.x, sx) if block else None
            ey = _column_expr(meas, seg, cols, q.col, Q.scale(q.col, units)) if block else None
            disc_py = discard_mask(df, D, T)
            if s.key != cur_series:
                w(f"% {s.alias} – {s.style.name}")
                if ex:
                    w(f"D = pick_step(S{{{files.index(meas.source) + 1}}}, {bidx}, {_s(seg.title)});")
                    w(f"x = {ex[0]};   % {ex[1]}")
                    w("disc = " + _disc_expr(meas, seg, cols, D, T) + ";")
                cur_series = s.key
            if ex and ey:
                w(f"y = {ey[0]};   % {ey[1]}")
                xv, yv, dv = "x", "y", "disc"
            else:
                w("% (values computed by RheoData, not available as such in the TRIOS file)")
                w(f"xq = {_vec(df[sp.x].to_numpy(float) * sx)};")
                w(f"yq = {_vec(df[q.col].to_numpy(float) * Q.scale(q.col, units))};")
                w(f"dq = {_vec(disc_py, logical=True)};")
                xv, yv, dv = "xq", "yq", "dq"
            st = q.resolve(series_style(sp, s, cinfo))
            w(f"ok = ~{dv} & isfinite({xv}) & isfinite({yv});")
            face = _s("w") if st.fill == "open" else _rgb(st.color)
            w(f"p = plot(a, {xv}(ok), {yv}(ok), 'LineStyle', {_s(LINE_M[st.line])}, "
              f"'Marker', {_s(MARKER_M[st.marker])}, 'Color', {_rgb(st.color)}, ...")
            w(f"    'MarkerFaceColor', {face}, 'MarkerEdgeColor', {_rgb(st.color)}, "
              f"'MarkerSize', {st.size:g}, 'LineWidth', lw);")
            ident = (s.key[0], q.col) if L.legend_mode == "test" else (s.key, q.col)
            if s.style.in_legend and ident not in in_leg:
                w(f"h(end+1) = p;  lab{{end+1}} = {_s(_latex_safe(lab) if latex else lab)};")
            in_leg.add(ident)
            if D.show and disc_py.any():
                w(f"pd = plot(a, {xv}({dv}), {yv}({dv}), 'LineStyle', 'none', "
                  f"{_disc_style(D, st)}, 'MarkerSize', {st.size:g});")
                if not disc_done:
                    w("h(end+1) = pd;  lab{end+1} = 'discarded';")
                    disc_done = True
        if cur_side is not None:
            _side_end(w, sp, cur_side, units, g, k)
            done.add(cur_side)
        for side in ("left", "right") if has2 else ("left",):
            if side not in done:                  # axis without plotted data
                if has2:
                    w(f"yyaxis(a, {_s(side)});")
                _side_end(w, sp, side, units, g, k)
        if has2:
            w("yyaxis(a, 'left');")
        w(f"set(a, 'XScale', {_s('log' if sp.logx else 'linear')});")
        w("style_axes(a, fs, dfont, alw, tl);")
        xl = Q.axis_label(sp.x, units)
        if k in g["hide_x"]:
            w("a.XTickLabel = {};             % shared x axis")
        else:
            w(f"xlabel(a, {_s(xl)}, 'Interpreter', {_s('latex' if '$' in xl else 'none')}, "
              f"'FontSize', fs);")
        if sp.legend:
            w("if ~isempty(h)")
            w(f"    legend(a, h, lab, 'Location', {_s(LOC_M.get(sp.legend_loc, 'best'))}, "
              f"'Box', 'off', 'FontSize', lfs, ...")
            w(f"        'Interpreter', {_s('latex' if latex else 'none')});")
            w("end")
        if L.letters != "none":
            vpos, hpos = L.letters.split("-")
            w(f"text(a, {0.05 if hpos == 'left' else 0.95}, {0.94 if vpos == 'top' else 0.06}, "
              f"'({letter})', 'Units', 'normalized', 'FontSize', fs, "
              f"'HorizontalAlignment', {_s(hpos)}, "
              f"'VerticalAlignment', {_s('top' if vpos == 'top' else 'bottom')});")
        w("")

    # shared axes and limits
    ly = {i: j for i, j in g["ly"].items() if not specs[i].y2s and not specs[j].y2s}
    if ly or g["lx"]:
        w("%% Shared axes (same quantity in neighbouring panels)")
        for i, j in sorted(ly.items()):
            w(f"linkaxes([ax({j + 1}) ax({i + 1})], 'y');")
        for i, j in sorted(g["lx"].items()):
            w(f"linkaxes([ax({j + 1}) ax({i + 1})], 'x');")
        if len(ly) < len(g["ly"]):
            w("% (y ranges of panels with a right axis are not linked: set them with ylim)")
        w("")
    lim_lines = []
    for k, sp in enumerate(specs):
        for nm, lim, side in (("xlim", sp.xlim, None), ("ylim", sp.ylim, "left"),
                              ("ylim", sp.y2lim, "right")):
            if side == "right" and not sp.y2s:
                continue
            if any(v is not None for v in lim):
                lo = "-inf" if lim[0] is None else _num(lim[0])
                hi = "inf" if lim[1] is None else _num(lim[1])
                pre = f"yyaxis(ax({k + 1}), {_s(side)});  " if side and sp.y2s else ""
                lim_lines.append(f"{pre}{nm}(ax({k + 1}), [{lo} {hi}]);")
        if sp.y2s and any(l.startswith(f"yyaxis(ax({k + 1}), 'right')") for l in lim_lines):
            lim_lines.append(f"yyaxis(ax({k + 1}), 'left');")
    if lim_lines:
        w("%% Axis limits (display units)")
        out.extend(lim_lines)
        w("")

    cb_lines = []
    cmap_vars: dict = {}
    for k, (cx, cy, cw, ch, orient, side) in sorted(g["cbars"].items()):
        info = cinfo.get(specs[k].cbar.scale)
        if info is None:
            continue
        sc = info["scale"]
        if sc.name not in cmap_vars:
            var = f"cmap{len(cmap_vars) + 1}"
            cmap_vars[sc.name] = var
            rgb = info["cmap"](np.linspace(0, 1, 64))[:, :3]
            cb_lines.append(f"% colour scale '{sc.name}': {sc.describe()}")
            cb_lines.append(f"{var} = [ ...")
            cb_lines += [f"    {r:.4f} {g_:.4f} {b:.4f}" for r, g_, b in rgb]
            cb_lines.append("    ];")
        var = cmap_vars[sc.name]
        loc = "northoutside" if orient == "horizontal" else "eastoutside"
        axloc = "in" if (orient == "vertical" and side == "left") else "out"
        lab = sc.label_text(units)
        cb_lines += [
            f"% ({chr(ord('a') + k)}) colour bar, {specs[k].cbar.position}",
            f"pa = ax({k + 1}).Position;",
            f"colormap(ax({k + 1}), {var});",
            f"caxis(ax({k + 1}), [{info['vmin']:.6g} {info['vmax']:.6g}]);",
        ]
        if sc.log:
            cb_lines.append(f"set(ax({k + 1}), 'ColorScale', 'log');")
        cb_lines += [
            f"cb = colorbar(ax({k + 1}), {_s(loc)});",
            f"cb.Units = 'pixels';  cb.Position = [{cx:.3f} {cy:.3f} {cw:.3f} {ch:.3f}];",
            f"ax({k + 1}).Position = pa;          % colorbar() shrinks the axes: restore",
            f"set(cb, 'AxisLocation', {_s(axloc)}, 'TickDirection', 'in', 'LineWidth', alw, "
            f"'FontName', 'Arial', 'FontSize', fs - dfont);",
        ]
        if lab:
            cb_lines.append(f"cb.Label.String = {_s(lab)};  cb.Label.Interpreter = "
                            f"{_s('latex' if '$' in lab else 'none')};  cb.Label.FontSize = fs;")
    if cb_lines:
        w("%% Colour bars (series colours computed from the colour scales by RheoData)")
        out.extend(cb_lines)
        w("")

    if T.enabled and T.shade:
        tl_lines = []
        for k, sp in enumerate(specs):
            fx, fy = Q.family(sp.x), Q.family(sp.y)
            facs = sorted({round(series[key].meas.stress_per_torque, 6) for key in sp.series
                           if key in series and np.isfinite(series[key].meas.stress_per_torque)})
            if sp.y2s and facs:
                tl_lines.append(f"yyaxis(ax({k + 1}), 'left');")
            for f in facs:
                def lim(fam):
                    if fam == "torque":
                        return T.value * Q.si_to_display("torque", units)
                    return T.value * f * Q.si_to_display("stress", units)
                if sp.y in ("stress [Pa]", "torque [N.m]", "|torque| [N.m]"):
                    tl_lines.append(f"shade_band(ax({k + 1}), 'y', {lim(fy):.6g});")
                elif sp.x in ("stress [Pa]", "torque [N.m]", "|torque| [N.m]"):
                    tl_lines.append(f"shade_band(ax({k + 1}), 'x', {lim(fx):.6g});")
                elif fy == "viscosity" and fx == "rate":
                    c = T.value * f * Q.si_to_display("viscosity", units)
                    tl_lines.append(f"shade_curve(ax({k + 1}), 'y', {c:.6g});  % eta = c / rate")
                elif fx == "viscosity" and fy == "rate":
                    c = T.value * f * Q.si_to_display("viscosity", units)
                    tl_lines.append(f"shade_curve(ax({k + 1}), 'x', {c:.6g});  % eta = c / rate")
        if tl_lines:
            w(f"%% Low-torque limit M_min = {T.value:g} N.m (grey area)")
            w("drawnow;")
            out.extend(tl_lines)
            w("")

    w("%% Export (uncomment)")
    w(f"% exportgraphics(fig, {_s(name + '.pdf')}, 'ContentType', 'vector');")
    w("")
    w("%% ---------------------------------------------------------------- helpers")
    w(HELPERS)
    return "\n".join(out) + "\n"


HELPERS = r"""function D = pick_step(Steps, idx, title)
% Data table of a TRIOS step: index given by RheoData, checked with the title.
    if idx <= numel(Steps) && strcmp(Steps(idx).Title, title)
        D = Steps(idx).Data;
        return
    end
    k = find(strcmp({Steps.Title}, title), 1);
    if isempty(k)
        error('pick_step:notFound', 'Step "%s" not found.', title);
    end
    D = Steps(k).Data;
end

function style_axes(a, fs, dfont, alw, tl)
% MATLAB thesis style: ticks inside on four sides, minor ticks, padded limits,
% black rulers (also for a right y axis created with yyaxis).
    set(a, 'Box', 'on', 'TickDir', 'in', 'LineWidth', alw, 'FontName', 'Arial', ...
        'FontSize', fs - dfont, 'TickLength', [tl tl], 'Layer', 'top', ...
        'LabelFontSizeMultiplier', fs / (fs - dfont));
    a.XAxis.MinorTick = 'on';
    for k = 1:numel(a.YAxis)
        a.YAxis(k).MinorTick = 'on';
        a.YAxis(k).Color = 'k';
    end
    try                                                     % R2021a+
        a.XLimitMethod = 'padded';
        if numel(a.YAxis) > 1
            yyaxis(a, 'right');  a.YLimitMethod = 'padded';
            yyaxis(a, 'left');
        end
        a.YLimitMethod = 'padded';
    catch
    end
end

function it = legend_interpreter(lab)
    if any(contains(lab, '$'))
        it = 'latex';
    else
        it = 'none';
    end
end

function shade_band(a, ax, v)
% Grey band from the lower axis limit up to v (x or y).
    xl = xlim(a);  yl = ylim(a);
    if ax == 'y' && v > yl(1)
        p = patch(a, [xl(1) xl(2) xl(2) xl(1)], [yl(1) yl(1) v v], [0.55 0.55 0.55]);
    elseif ax == 'x' && v > xl(1)
        p = patch(a, [xl(1) v v xl(1)], [yl(1) yl(1) yl(2) yl(2)], [0.55 0.55 0.55]);
    else
        return
    end
    set(p, 'FaceAlpha', 0.25, 'EdgeColor', 'none', 'HandleVisibility', 'off');
    uistack(p, 'bottom');  xlim(a, xl);  ylim(a, yl);
end

function shade_curve(a, ax, c)
% Grey area below eta = c / shear rate (ax = 'y': eta on y, rate on x).
    xl = xlim(a);  yl = ylim(a);
    if ax == 'y'
        r = logspace(log10(max(xl(1), eps)), log10(xl(2)), 400);
        e = max(c ./ r, yl(1));
        p = patch(a, [r fliplr(r)], [e yl(1) * ones(size(r))], [0.55 0.55 0.55]);
    else
        r = logspace(log10(max(yl(1), eps)), log10(yl(2)), 400);
        e = max(c ./ r, xl(1));
        p = patch(a, [e xl(1) * ones(size(r))], [r fliplr(r)], [0.55 0.55 0.55]);
    end
    set(p, 'FaceAlpha', 0.25, 'EdgeColor', 'none', 'HandleVisibility', 'off');
    uistack(p, 'bottom');  xlim(a, xl);  ylim(a, yl);
end"""


def valid_script_path(path: str) -> str:
    """MATLAB runs a script only if its name is a valid identifier."""
    d, base = os.path.split(path)
    name = re.sub(r"\W", "_", os.path.splitext(base)[0], flags=re.ASCII) or "RheoData_figure"
    if not name[0].isalpha():
        name = "Fig_" + name
    return os.path.join(d, name[:63] + ".m")


def write_script(path: str, *args, copy_import: bool = True, **kw) -> list[str]:
    path = valid_script_path(path)
    name = os.path.splitext(os.path.basename(path))[0]
    txt = build_script(name, *args, **kw)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)
    written = [path]
    src = find_import_trios()
    dst = os.path.join(os.path.dirname(path), "import_trios.m")
    if copy_import and src and not os.path.exists(dst):
        shutil.copyfile(src, dst)
        written.append(dst)
    return written
