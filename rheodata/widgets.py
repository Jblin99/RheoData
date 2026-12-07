"""Small reusable widgets of the main window: colour button and palette
dialog, marker-size stepper, marker / line-style / colormap preview icons and
the drag-sortable data tree."""
from __future__ import annotations

import re

import matplotlib
import numpy as np
from matplotlib.markers import MarkerStyle
from matplotlib.path import Path
from PySide6.QtCore import QPointF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QIcon, QImage, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QColorDialog, QDialog,
                               QDialogButtonBox, QFileDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QToolButton, QTreeWidget, QVBoxLayout,
                               QWidget)

from .styles import LINESTYLES, MARKERS, PALETTE

# Standard categorical palettes offered as basic colours
PALETTES = {
    "Okabe–Ito (colour-blind safe)": PALETTE,
    "MATLAB (lines)": ["#0072bd", "#d95319", "#edb120", "#7e2f8e", "#77ac30", "#4dbeee",
                       "#a2142f"],
    "Python (matplotlib tab10)": [matplotlib.colors.to_hex(c)
                                  for c in matplotlib.colormaps["tab10"].colors],
    "Greys": ["#000000", "#404040", "#737373", "#a6a6a6", "#d9d9d9", "#ffffff"],
}

# matplotlib dash patterns, in units of the line width
DASHES = {"--": [3.7, 1.6], ":": [1.0, 1.65], "-.": [6.4, 1.6, 1.0, 1.6]}


# ----------------------------------------------------------------------------
class ColorButton(QToolButton):
    """White button showing a colour swatch (readable whatever the colour)."""

    def __init__(self, color: str, on_change):
        super().__init__()
        self._on_change = on_change
        self.setIconSize(QSize(26, 14))
        self.setStyleSheet("QToolButton {background-color: white; border: 1px solid #aaa;"
                           " border-radius: 3px; padding: 2px;}"
                           "QToolButton:hover {border: 1px solid #333;}")
        self.set_color(color)
        self.clicked.connect(self._pick)

    def set_color(self, color: str):
        self.color = color
        pm = QPixmap(26, 14)
        pm.fill(QColor(color))
        p = QPainter(pm)
        p.setPen(QColor("#444"))
        p.drawRect(0, 0, 25, 13)
        p.end()
        self.setIcon(QIcon(pm))
        self.setToolTip(color)

    def _pick(self):
        c = PaletteDialog.get_color(self.color, self)
        if c:
            self.set_color(c)
            self._on_change(c)


# ----------------------------------------------------------------------------
def parse_color_text(text: str) -> list[str]:
    """Colours from a text file: one colour per line, '#RRGGBB' or three
    numbers (R G B, separated by spaces, tabs, commas or semicolons) in 0–1 or
    0–255 (detected from the whole file). Lines starting with % or // are
    comments (MATLAB writematrix / dlmwrite output is accepted)."""
    hexes, rows = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("%", "//")):
            continue
        m = re.fullmatch(r"#?([0-9a-fA-F]{6})", line.split()[0])
        if m and not re.fullmatch(r"[0-9.]+", line.split()[0]):
            hexes.append(("hex", "#" + m.group(1).lower()))
            continue
        try:
            nums = [float(v) for v in re.split(r"[\s,;]+", line) if v]
        except ValueError:
            continue
        if len(nums) >= 3:
            rows.append(nums[:3])
            hexes.append(("rgb", len(rows) - 1))
    scale = 255.0 if rows and max(max(r) for r in rows) > 1.0 else 1.0
    out = []
    for kind, v in hexes:
        if kind == "hex":
            out.append(v)
        else:
            r, g, b = (min(max(c / scale, 0.0), 1.0) for c in rows[v])
            out.append(matplotlib.colors.to_hex((r, g, b)))
    return out


class _Swatch(QToolButton):
    def __init__(self, color: str, size: int = 22):
        super().__init__()
        self.color = color
        self.setFixedSize(size, size)
        self.setCheckable(True)
        self.setToolTip(color)
        self.setStyleSheet(f"QToolButton {{background: {color}; border: 1px solid #888;"
                           f" border-radius: 2px;}}"
                           f"QToolButton:checked {{border: 3px solid #1f6fd1;}}"
                           f"QToolButton:hover {{border: 2px solid #333;}}")


class PaletteDialog(QDialog):
    """Colour picker: standard palettes (Okabe–Ito, MATLAB, matplotlib) as basic
    colours, an unlimited list of custom colours kept between sessions, import /
    export of the custom colours as RGB text files."""
    COLS = 12

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Colour")
        self.settings = QSettings("RheoData", "RheoData")
        self.custom: list[str] = [c for c in (self.settings.value("custom_colors", []) or [])
                                  if QColor(c).isValid()]
        self.sel_custom = None
        self.swatches: list[_Swatch] = []
        v = QVBoxLayout(self)
        for name, cols in PALETTES.items():
            v.addWidget(QLabel(f"<b>{name}</b>"))
            h = QHBoxLayout(); h.setSpacing(3)
            for c in cols:
                h.addWidget(self._swatch(c))
            h.addStretch(1)
            v.addLayout(h)
        v.addWidget(QLabel("<b>Custom colours</b> (kept between sessions)"))
        self.custom_grid = QGridLayout(); self.custom_grid.setSpacing(3)
        self.custom_grid.setColumnStretch(self.COLS, 1)
        v.addLayout(self.custom_grid)
        h = QHBoxLayout()
        for txt, fn, tip in (("Add…", self._add, "Pick a new colour and add it to the list"),
                             ("Add current", self._add_current, "Add the current colour"),
                             ("Remove", self._remove, "Remove the selected custom colour"),
                             ("Import .txt…", self._import,
                              "Append colours from a text file: one colour per line, R G B "
                              "(0–1 or 0–255) or #RRGGBB"),
                             ("Export .txt…", self._export,
                              "Save the custom colours as R G B (0–1), one per line "
                              "(readmatrix in MATLAB, numpy.loadtxt in Python)")):
            b = QPushButton(txt); b.setToolTip(tip); b.clicked.connect(fn)
            h.addWidget(b)
        v.addLayout(h)
        h = QHBoxLayout()
        h.addWidget(QLabel("Current"))
        self.preview = QLabel(); self.preview.setFixedSize(46, 22)
        h.addWidget(self.preview)
        self.ed_hex = QLineEdit(); self.ed_hex.setMaximumWidth(90)
        self.ed_hex.editingFinished.connect(lambda: self._set(self.ed_hex.text().strip()))
        h.addWidget(self.ed_hex)
        b = QPushButton("More…"); b.clicked.connect(self._more)
        h.addWidget(b); h.addStretch(1)
        v.addLayout(h)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._rebuild_custom()
        self._set(color)

    # -------------------------------------------------------------- helpers
    def _swatch(self, c: str, custom_index: int | None = None) -> _Swatch:
        sw = _Swatch(c)
        sw.clicked.connect(lambda _=False, c=c, i=custom_index: self._choose(c, i))
        sw.mouseDoubleClickEvent = lambda e: self.accept()
        self.swatches.append(sw)
        return sw

    def _choose(self, c, i):
        self.sel_custom = i
        self._set(c)

    def _set(self, c: str):
        if not QColor(c).isValid():
            self.ed_hex.setText(self.color)
            return
        self.color = QColor(c).name()
        self.ed_hex.setText(self.color)
        self.preview.setStyleSheet(f"background: {self.color}; border: 1px solid #555;")
        for sw in self.swatches:
            sw.setChecked(sw.color.lower() == self.color.lower())

    def _rebuild_custom(self):
        while self.custom_grid.count():
            w = self.custom_grid.takeAt(0).widget()
            if w is not None:
                if w in self.swatches:
                    self.swatches.remove(w)
                w.hide(); w.setParent(None); w.deleteLater()
        if not self.custom:
            self.custom_grid.addWidget(QLabel("<i>none yet</i>"), 0, 0)
        for i, c in enumerate(self.custom):
            self.custom_grid.addWidget(self._swatch(c, i), i // self.COLS, i % self.COLS)
        self.settings.setValue("custom_colors", list(self.custom))

    def _append(self, cols):
        for c in cols:
            if c.lower() not in (x.lower() for x in self.custom):
                self.custom.append(c)
        self._rebuild_custom()
        self._set(self.color)

    def _add(self):
        c = QColorDialog.getColor(QColor(self.color), self, "New custom colour")
        if c.isValid():
            self._set(c.name())
            self._append([c.name()])

    def _add_current(self):
        self._append([self.color])

    def _remove(self):
        if self.sel_custom is not None and self.sel_custom < len(self.custom):
            del self.custom[self.sel_custom]
            self.sel_custom = None
            self._rebuild_custom()
            self._set(self.color)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import colours",
                                              self.settings.value("last_dir", ""),
                                              "Text (*.txt *.csv *.dat);;All files (*)")
        if not path:
            return
        try:
            cols = parse_color_text(open(path, encoding="utf-8-sig", errors="replace").read())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Import colours", str(e))
            return
        if not cols:
            QMessageBox.information(self, "Import colours", "No colour found in this file.")
            return
        self._append(cols)

    def _export(self):
        if not self.custom:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export colours", "RheoData_colours.txt",
                                              "Text (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write("% R G B (0-1), RheoData custom colours\n")
            for c in self.custom:
                r, g, b = matplotlib.colors.to_rgb(c)
                f.write(f"{r:.4f}\t{g:.4f}\t{b:.4f}\n")

    def _more(self):
        c = QColorDialog.getColor(QColor(self.color), self, "Colour")
        if c.isValid():
            self._set(c.name())

    @staticmethod
    def get_color(color: str, parent=None) -> str | None:
        d = PaletteDialog(color, parent)
        return d.color if d.exec() == QDialog.Accepted else None


def cmap_icon(name: str, reverse: bool = False, w: int = 90, h: int = 14) -> QIcon:
    """Icon previewing a colormap (or a categorical palette)."""
    if name.startswith("Okabe"):
        cols = [QColor(c) for c in PALETTE]
        img = QImage(w, h, QImage.Format_RGB32)
        for x in range(w):
            c = cols[min(int(x / w * len(cols)), len(cols) - 1)]
            for y in range(h):
                img.setPixelColor(x, y, c)
    else:
        base = name.split(" ")[0]
        rev = reverse or name.endswith("(reversed)")
        cm = matplotlib.colormaps[base]
        rgba = (cm(np.linspace(1, 0, w) if rev else np.linspace(0, 1, w))[:, :3] * 255)
        img = QImage(w, h, QImage.Format_RGB32)
        for x in range(w):
            c = QColor(int(rgba[x, 0]), int(rgba[x, 1]), int(rgba[x, 2]))
            for y in range(h):
                img.setPixelColor(x, y, c)
    pm = QPixmap.fromImage(img)
    p = QPainter(pm); p.setPen(QColor("#666")); p.drawRect(0, 0, w - 1, h - 1); p.end()
    return QIcon(pm)


# ----------------------------------------------------------------------------
class SizeStepper(QWidget):
    """[−] 6.0 [+] : marker size with its value always visible."""
    valueChanged = Signal(float)

    def __init__(self, value: float, lo: float = 1.0, hi: float = 30.0, step: float = 0.5,
                 auto: str | None = None, auto_start: float = 6.0):
        """auto: text shown for the value 0 (= 'take the series value'),
        reached by stepping below `lo`; stepping up from it gives auto_start."""
        super().__init__()
        self.lo, self.hi, self.step, self._v = lo, hi, step, value
        self.auto, self.auto_start = auto, auto_start
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(1)
        self.b_minus, self.b_plus = QToolButton(), QToolButton()
        for b, txt, d in ((self.b_minus, "−", -1), (self.b_plus, "+", 1)):
            b.setText(txt)
            b.setAutoRepeat(True)
            b.setFixedSize(18, 20)
            b.clicked.connect(lambda _=False, d=d: self._step(d))
        self.lbl = QLabel()
        self.lbl.setAlignment(Qt.AlignCenter)
        self.lbl.setFixedWidth(34)
        self.lbl.setStyleSheet("background: white; border: 1px solid #bbb; border-radius: 2px;")
        h.addWidget(self.b_minus); h.addWidget(self.lbl); h.addWidget(self.b_plus)
        self._show()

    def value(self) -> float:
        return self._v

    def _step(self, d: int):
        if self.auto is not None:
            if self._v == 0:
                if d > 0:
                    self.setValue(self.auto_start)
                return
            if d < 0 and self._v - self.step < self.lo:
                self.setValue(0.0)
                return
        self.setValue(self._v + d * self.step)

    def setValue(self, v: float):
        if not (self.auto is not None and v == 0):
            v = min(max(round(v / self.step) * self.step, self.lo), self.hi)
        if v == self._v:
            return
        self._v = v
        self._show()
        self.valueChanged.emit(v)

    def _show(self):
        if self.auto is not None and self._v == 0:
            self.lbl.setText(self.auto)
            self.setToolTip("Marker size of the series (press + to set one)")
        else:
            self.lbl.setText(f"{self._v:g}")
            self.setToolTip(f"Marker size {self._v:g} pt")

    def wheelEvent(self, e):
        self._step(1 if e.angleDelta().y() > 0 else -1)


# ----------------------------------------------------------------------------
def _mpl_path_to_qt(path: Path, cx: float, cy: float, s: float) -> QPainterPath:
    qp = QPainterPath()
    for verts, code in path.iter_segments(simplify=False, curves=True):
        pts = [QPointF(cx + verts[i] * s, cy - verts[i + 1] * s)
               for i in range(0, len(verts), 2)]
        if code == Path.MOVETO:
            qp.moveTo(pts[0])
        elif code == Path.LINETO:
            qp.lineTo(pts[0])
        elif code == Path.CURVE3:
            qp.quadTo(pts[0], pts[1])
        elif code == Path.CURVE4:
            qp.cubicTo(pts[0], pts[1], pts[2])
        elif code == Path.CLOSEPOLY:
            qp.closeSubpath()
    return qp


def marker_icon(name: str, color: str = "#333333", filled: bool = True, px: int = 18) -> QIcon:
    """Icon of a marker shape as matplotlib draws it."""
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    code = MARKERS.get(name, "None")
    if code not in ("None", None):
        ms = MarkerStyle(code)
        path = ms.get_path().transformed(ms.get_transform())
        qp = _mpl_path_to_qt(path, px / 2, px / 2, px - 5)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 1.3))
        p.setBrush(QColor(color) if filled else QColor("white"))
        p.drawPath(qp)
        p.end()
    return QIcon(pm)


def line_icon(name: str, color: str = "#333333", w: int = 40, h: int = 14) -> QIcon:
    """Icon of a line pattern (solid, dashed, dotted, dash-dot, none)."""
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    ls = LINESTYLES.get(name, "None")
    if ls != "None":
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color), 1.8)
        pen.setCapStyle(Qt.FlatCap)
        if ls in DASHES:
            pen.setDashPattern(DASHES[ls])
        p.setPen(pen)
        p.drawLine(2, h // 2, w - 2, h // 2)
        p.end()
    return QIcon(pm)


# ----------------------------------------------------------------------------
class SeriesTree(QTreeWidget):
    """Data tree whose rows can be dragged to change the plotting order.

    The tree does not move items itself (item widgets would be lost): it emits
    moveRequested(source data, target data, after) and the main window
    reorders its model and rebuilds the tree. Tests move among tests, series
    within their own test."""
    moveRequested = Signal(object, object, bool)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)

    def dropEvent(self, e):
        src = self.currentItem()
        tgt = self.itemAt(e.position().toPoint())
        e.setDropAction(Qt.IgnoreAction)
        e.ignore()                          # never let Qt move the items
        if src is None or tgt is None or src is tgt:
            return
        pos = self.dropIndicatorPosition()
        after = pos != QAbstractItemView.AboveItem
        self.moveRequested.emit(src.data(0, Qt.UserRole), tgt.data(0, Qt.UserRole), after)
