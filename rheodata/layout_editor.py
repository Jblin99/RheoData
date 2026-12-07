"""Schematic, hand-editable view of the figure layout (Figure tab).

The figure is drawn to scale: outer margins, gaps and subplot windows.
    - dragging the bottom edge changes the figure height Ly (width fixed by the
      format); every subplot height scales linearly, margins and gaps stay;
    - dragging a boundary between two columns (rows) resizes the two
      neighbouring subplot columns (rows) only: the figure size, the margins
      and the gaps are unchanged and the grid stays aligned;
    - while dragging, arrows show the dimensionless size of every subplot:
      width (height) of its column (row) divided by the sum of the subplot
      widths (heights), i.e. without margins and gaps;
    - clicking a subplot makes it the active subplot.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPen,
                           QPolygonF)
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import quantities as Q
from .figure_builder import MIN_WEIGHT, layout_geometry

PAD = 22
MAX_SCALE = 1.0
ARROW = QColor("#1f6fd1")


def _short(col: str) -> str:
    return Q.COLUMNS[col][0] if col in Q.COLUMNS else col


def _qty(sp) -> str:
    left = ", ".join(_short(q.col) for q in sp.ys)
    return left + (" | right: " + ", ".join(_short(q.col) for q in sp.y2s) if sp.y2s else "")


class LayoutEditor(QWidget):
    liveChanged = Signal()          # during a drag (no replot needed)
    edited = Signal(str)            # "height" | "weights", on mouse release
    panelClicked = Signal(int)

    def __init__(self, state_fn):
        """state_fn() -> (LayoutSpec, list[SubplotSpec], active index)"""
        super().__init__()
        self.state_fn = state_fn
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._drag = None
        self._press_panel = None
        self.refresh()

    # ------------------------------------------------------------ geometry
    def _frame(self):
        L, specs, active = self.state_fn()
        g = layout_geometry(L, specs)
        if self._drag is not None:
            s = self._drag["scale"]
        else:
            s = min(max(self.width() - 2 * PAD, 50) / L.Lx, MAX_SCALE)
        ox = (self.width() - L.Lx * s) / 2
        oy = PAD
        return L, specs, active, g, s, ox, oy

    def refresh(self):
        L, specs, active, g, s, ox, oy = self._frame()
        self.setFixedHeight(int(L.Ly * s + 2 * PAD + 6))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._drag is None:
            L, *_ = self.state_fn()
            s = min(max(self.width() - 2 * PAD, 50) / L.Lx, MAX_SCALE)
            h = int(L.Ly * s + 2 * PAD + 6)
            if h != self.height():
                self.setFixedHeight(h)

    def _hit(self, pos):
        L, specs, active, g, s, ox, oy = self._frame()
        X, Y = pos.x(), pos.y()
        def wy(yb):
            return oy + (L.Ly - yb) * s
        fx0, fx1, fy1 = ox, ox + L.Lx * s, oy + L.Ly * s
        if fx0 <= X <= fx1 and abs(Y - fy1) <= 6:
            return "bottom", None
        for k, (cx, cy, cw, ch, orient, side) in g["cbars"].items():
            X0, X1, Yt, Yb = ox + cx * s, ox + (cx + cw) * s, wy(cy + ch), wy(cy)
            tol = 4
            if not (X0 - tol <= X <= X1 + tol and Yt - tol <= Y <= Yb + tol):
                continue
            if orient == "vertical":
                outer = X1 if side == "right" else X0      # movable long edge
                if abs(X - outer) <= tol:
                    return "cb_thick", k
                if abs(Y - Yt) <= tol or abs(Y - Yb) <= tol:
                    return "cb_len", k
            else:
                if abs(Y - Yt) <= tol:
                    return "cb_thick", k
                if abs(X - X0) <= tol or abs(X - X1) <= tol:
                    return "cb_len", k
            return "cbar", k
        R = g["rects_px"]
        top_plot, bot_plot = wy(L.Ly - g["top"]), wy(L.bottom)
        left_plot, right_plot = ox + L.left * s, ox + (L.Lx - g["right"]) * s
        for c in range(L.cols - 1):
            xm = R[c][0] + R[c][2] + g["hg"][c] / 2
            if abs(X - (ox + xm * s)) <= max(5, g["hg"][c] * s / 2) and top_plot <= Y <= bot_plot:
                return "col", c
        for r in range(L.rows - 1):
            ym = R[r * L.cols][1] - g["vg"][r] / 2
            if abs(Y - wy(ym)) <= max(5, g["vg"][r] * s / 2) and left_plot <= X <= right_plot:
                return "row", r
        for i, (x0, y0, w, h) in enumerate(R):
            if ox + x0 * s <= X <= ox + (x0 + w) * s and wy(y0 + h) <= Y <= wy(y0):
                return "panel", i
        return None, None

    # ------------------------------------------------------------- mouse
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        kind, idx = self._hit(e.position())
        L, specs, active, g, s, ox, oy = self._frame()
        if kind in ("bottom", "col", "row", "cb_len", "cb_thick"):
            self._drag = dict(kind=kind, idx=idx, X0=e.position().x(), Y0=e.position().y(),
                              Ly0=L.Ly, cw0=list(g["cw"]), rh0=list(g["rh"]),
                              W=g["W"], H=g["H"], scale=s, ox=ox, oy=oy,
                              Lymin=g["top"] + L.bottom + sum(g["vg"]) + 15 * L.rows)
            if kind.startswith("cb"):
                self._drag.update(cb=g["cbars"][idx], rect=g["rects_px"][idx])
            self.update()
        elif kind in ("panel", "cbar"):
            self._press_panel = idx

    def mouseMoveEvent(self, e):
        d = self._drag
        if d is None:
            kind, idx = self._hit(e.position())
            vert = kind and kind.startswith("cb_") and self._cb_vertical(idx)
            cur = {"bottom": Qt.SizeVerCursor, "row": Qt.SizeVerCursor,
                   "col": Qt.SizeHorCursor, "panel": Qt.PointingHandCursor,
                   "cbar": Qt.PointingHandCursor}.get(kind, Qt.ArrowCursor)
            if kind == "cb_len":
                cur = Qt.SizeVerCursor if vert else Qt.SizeHorCursor
            elif kind == "cb_thick":
                cur = Qt.SizeHorCursor if vert else Qt.SizeVerCursor
            self.setCursor(cur)
            self.setToolTip(self._panel_tip(idx) if kind in ("panel", "cbar") else
                            {"bottom": "Drag to change the figure height Ly",
                             "col": "Drag to resize the neighbouring columns",
                             "row": "Drag to resize the neighbouring rows",
                             "cb_len": "Drag to change the colour-bar length",
                             "cb_thick": "Drag to change the colour-bar thickness"
                             }.get(kind, ""))
            return
        L, *_ = self.state_fn()
        s = d["scale"]
        dx = (e.position().x() - d["X0"]) / s
        dy = (e.position().y() - d["Y0"]) / s
        if d["kind"].startswith("cb_"):
            self._drag_cbar(d, e.position(), L)
        elif d["kind"] == "bottom":
            L.Ly = round(min(max(d["Ly0"] + dy, d["Lymin"]), 3000.0), 1)
        elif d["kind"] == "col":
            w, c = list(d["cw0"]), d["idx"]
            tot = w[c] + w[c + 1]
            w[c] = min(max(w[c] + dx / d["W"], MIN_WEIGHT), tot - MIN_WEIGHT)
            w[c + 1] = tot - w[c]
            L.col_weights = w
        else:
            h, r = list(d["rh0"]), d["idx"]
            tot = h[r] + h[r + 1]
            h[r] = min(max(h[r] + dy / d["H"], MIN_WEIGHT), tot - MIN_WEIGHT)
            h[r + 1] = tot - h[r]
            L.row_weights = h
        self.setFixedHeight(int(L.Ly * s + 2 * PAD + 6))
        self.update()
        self.liveChanged.emit()

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            kind = self._drag["kind"]
            self._drag = None
            self.refresh()
            self.edited.emit("height" if kind == "bottom" else
                             "cbar" if kind.startswith("cb_") else "weights")
            return
        if self._press_panel is not None:
            kind, idx = self._hit(e.position())
            if kind in ("panel", "cbar") and idx == self._press_panel:
                self.panelClicked.emit(idx)
            self._press_panel = None

    def _cb_vertical(self, k) -> bool:
        L, specs, *_ = self.state_fn()
        return k < len(specs) and specs[k].cbar is not None and specs[k].cbar.position != "top"

    def _drag_cbar(self, d, pos, L):
        """Colour-bar length (fraction of the panel side) or thickness (px)."""
        _, specs, _ = self.state_fn()
        cb = specs[d["idx"]].cbar
        cx, cy, cw, ch, orient, side = d["cb"]
        px0, py0, pw, ph = d["rect"]
        s, ox, oy = d["scale"], d["ox"], d["oy"]
        X = (pos.x() - ox) / s                     # figure px
        Y = L.Ly - (pos.y() - oy) / s
        if d["kind"] == "cb_thick":
            if orient == "horizontal":
                t = Y - cy
            elif side == "right":
                t = X - cx
            else:                                   # inside right: ticks on the left
                t = (cx + cw) - X
            cb.thickness = round(min(max(t, 3.0), 60.0), 1)
            return
        if cb.position == "right":
            f = 2 * abs(Y - (py0 + ph / 2)) / ph
        elif cb.position == "top":
            f = 2 * abs(X - (px0 + pw / 2)) / pw
        else:
            inner = ph - 20
            f = ((py0 + ph - 10 - Y) if "upper" in cb.position else (Y - py0 - 10)) / inner
        cb.length = round(min(max(f, 0.1), 1.0), 3)

    def _panel_tip(self, i):
        L, specs, active, g, *_ = self._frame()
        r, c = divmod(i, L.cols)
        sp = specs[i] if i < len(specs) else None
        txt = f"({chr(ord('a') + i)})  width {g['cw'][c]:.3f}, height {g['rh'][r]:.3f}"
        txt += f"\n{g['widths'][c]:.1f} × {g['heights'][r]:.1f} px"
        if sp is not None:
            txt += f"\n{_qty(sp)} vs {_short(sp.x)}"
        return txt + "\nClick to make it the active subplot"

    # ------------------------------------------------------------- paint
    def paintEvent(self, e):
        L, specs, active, g, s, ox, oy = self._frame()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        def wy(yb):
            return oy + (L.Ly - yb) * s
        # figure
        fig = QRectF(ox, oy, L.Lx * s, L.Ly * s)
        p.setPen(QPen(QColor("#777"), 1))
        p.setBrush(QColor("#f4f4f4"))
        p.drawRect(fig)
        # subplot windows
        f = QFont(self.font()); f.setPointSizeF(max(7.0, f.pointSizeF() - 1))
        p.setFont(f)
        for i, (x0, y0, w, h) in enumerate(g["rects_px"]):
            rr = QRectF(ox + x0 * s, wy(y0 + h), w * s, h * s)
            p.setPen(QPen(QColor("#3b8ede") if i == active else QColor("#555"),
                          2 if i == active else 1, Qt.DashLine if i == active else Qt.SolidLine))
            p.setBrush(QColor("#ffffff"))
            p.drawRect(rr)
            p.setPen(QColor("#444"))
            label = f"({chr(ord('a') + i)})"
            if i < len(specs) and rr.width() > 70 and rr.height() > 34:
                label += f"\n{_qty(specs[i])}\nvs {_short(specs[i].x)}"
            if self._drag is None:
                p.drawText(rr.adjusted(4, 3, -4, -3), Qt.AlignLeft | Qt.AlignTop, label)
            # hidden tick labels: show where axes are shared
            p.setPen(QPen(QColor("#2a9d55"), 2))
            if i in g["hide_y"]:
                p.drawLine(QPointF(rr.left(), rr.top() + 4), QPointF(rr.left(), rr.bottom() - 4))
            if i in g["hide_x"]:
                p.drawLine(QPointF(rr.left() + 4, rr.bottom()), QPointF(rr.right() - 4, rr.bottom()))
        # boundary handles
        R = g["rects_px"]
        p.setPen(QPen(QColor("#999"), 1, Qt.DotLine))
        for c in range(L.cols - 1):
            xm = ox + (R[c][0] + R[c][2] + g["hg"][c] / 2) * s
            p.drawLine(QPointF(xm, wy(L.Ly - g["top"])), QPointF(xm, wy(L.bottom)))
        for r in range(L.rows - 1):
            ym = wy(R[r * L.cols][1] - g["vg"][r] / 2)
            p.drawLine(QPointF(ox + L.left * s, ym), QPointF(ox + (L.Lx - g["right"]) * s, ym))
        # colour bars
        for k, (cx, cy, cw, ch, orient, side) in g["cbars"].items():
            rr = QRectF(ox + cx * s, wy(cy + ch), max(cw * s, 2), max(ch * s, 2))
            grad = QLinearGradient(rr.bottomLeft(), rr.topLeft() if orient == "vertical"
                                   else rr.bottomRight())
            for t, c in ((0.0, "#440154"), (0.5, "#21918c"), (1.0, "#fde725")):
                grad.setColorAt(t, QColor(c))
            p.setPen(QPen(QColor("#333"), 1))
            p.setBrush(QBrush(grad))
            p.drawRect(rr)
            if self._drag is not None and self._drag["kind"].startswith("cb_") \
                    and self._drag["idx"] == k:
                cb = specs[k].cbar
                _tag(p, QPointF(rr.center().x() + (0 if orient == "horizontal" else 34),
                                rr.center().y() - (14 if orient == "horizontal" else 0)),
                     f"t = {cb.thickness:g} px, L = {cb.length:.2f}")
        # bottom-edge grip
        gx, gy = fig.center().x(), fig.bottom()
        p.setPen(QPen(QColor("#666"), 1))
        p.setBrush(QColor("#ddd"))
        p.drawRoundedRect(QRectF(gx - 18, gy - 3, 36, 6), 2, 2)
        # size text
        p.setPen(QColor("#555"))
        p.drawText(QRectF(ox, gy + 2, L.Lx * s, PAD - 2), Qt.AlignRight | Qt.AlignVCenter,
                   f"{L.Lx:g} × {L.Ly:.1f} px")
        if self._drag is not None and not self._drag["kind"].startswith("cb_"):
            self._paint_dimensions(p, L, g, s, ox, wy)
        p.end()

    def _paint_dimensions(self, p, L, g, s, ox, wy):
        f = QFont(self.font()); f.setBold(True)
        p.setFont(f)
        for i, (x0, y0, w, h) in enumerate(g["rects_px"]):
            r, c = divmod(i, L.cols)
            X0, X1 = ox + x0 * s, ox + (x0 + w) * s
            Yt, Yb = wy(y0 + h), wy(y0)
            ya = Yt + 0.38 * (Yb - Yt)
            xa = X0 + 0.22 * (X1 - X0)
            _arrow(p, QPointF(X0 + 2, ya), QPointF(X1 - 2, ya))
            _arrow(p, QPointF(xa, Yt + 2), QPointF(xa, Yb - 2))
            _tag(p, QPointF((X0 + X1) / 2 + 10, ya), f"{g['cw'][c]:.3f}")
            _tag(p, QPointF(xa, Yt + 0.72 * (Yb - Yt)), f"{g['rh'][r]:.3f}")
        if self._drag["kind"] == "bottom":
            _tag(p, QPointF(ox + L.Lx * s / 2, wy(0) - 12), f"Ly = {L.Ly:.1f} px")


def _arrow(p, a: QPointF, b: QPointF):
    p.setPen(QPen(ARROW, 1.4))
    p.drawLine(a, b)
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    p.setBrush(ARROW)
    for tip, th in ((b, ang), (a, ang + math.pi)):
        pts = [tip] + [QPointF(tip.x() - 7 * math.cos(th + d), tip.y() - 7 * math.sin(th + d))
                       for d in (0.4, -0.4)]
        p.drawPolygon(QPolygonF(pts))


def _tag(p, c: QPointF, text: str):
    fm = p.fontMetrics()
    w, h = fm.horizontalAdvance(text) + 8, fm.height() + 2
    r = QRectF(c.x() - w / 2, c.y() - h / 2, w, h)
    p.setPen(QPen(ARROW, 1))
    p.setBrush(QBrush(QColor(255, 255, 255, 235)))
    p.drawRoundedRect(r, 3, 3)
    p.setPen(ARROW)
    p.drawText(r, Qt.AlignCenter, text)
