"""RheoData v4 main window.

Tests can be Rheonova measurement folders or TA Instruments TRIOS text
exports; both are split into their protocol segments (series) and share the
same figure engine. The figure follows the report formats (WideFigure /
Figure / MarginFigure) and can be divided into a grid of subplots, each with
its own axes, its own selection of overlaid series and, optionally, its own
plotting order. Subplot proportions are edited by hand on a schematic of the
figure; legend entries are edited separately from the imported names.
"""
from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QScrollArea, QSpinBox, QSplitter, QTabWidget, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import matlab_export as ME
from . import quantities as Q
from .figure_builder import (INHERIT, DiscardSpec, LayoutSpec, Series, SeriesStyle,
                             SubplotSpec, TorqueLimitSpec, default_qty_style,
                             discard_mask, draw_figure, effective_order,
                             layout_geometry, legend_label, segment_frame)
from .layout_editor import LayoutEditor
from .raw_window import RawDataWindow
from .rheonova_io import Measurement
from .styles import (COLORMAPS, DEFAULT_SEG_STYLE, FILLS, FORMATS, LINESTYLES,
                     MARKERS, MATLAB_STYLE, PALETTE, PX_PER_INCH, apply_rc,
                     colors_from_map)
from .trios_io import TriosMeasurement, find_trios_exports, is_trios_export
from .colorscales import (CB_POSITIONS, COLORMAPS_CONT, MISSING, STATS, CbarSpec,
                          ColorScale, scale_color)
from .widgets import (ColorButton, SeriesTree, SizeStepper, cmap_icon, line_icon,
                      marker_icon)

apply_rc()
VIRTUAL_COLS = ["time in segment [s]"]
TRIOS_FILTER = "TRIOS text export (*.txt);;All files (*)"
UNIT_TIP = ("Display unit of this quantity (applies to every subplot showing a quantity "
            "of the same kind, and to the data export)")


def load_measurement(path: str):
    """Rheonova folder (or one of its files) -> Measurement; TRIOS text
    export -> TriosMeasurement."""
    if os.path.isdir(path):
        return Measurement(path)
    base = os.path.basename(path).lower()
    if base.startswith(("all_steps_", "add_data_")) or base == "measurement.log":
        return Measurement(os.path.dirname(path))
    if path.lower().endswith(".tri"):
        raise ValueError("TRIOS .tri files are a proprietary binary format.\n"
                         "In TRIOS, export the experiment to a text file "
                         "(all steps in one file) and open that .txt file.")
    return TriosMeasurement(path)


def _float_or_none(text: str):
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _fmt(v):
    return "" if v is None else f"{v:g}"


def _scrolled(w: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidget(w)
    return sa


def _italic(text: str) -> QLabel:
    lab = QLabel(f"<i>{text}</i>")
    lab.setWordWrap(True)
    return lab


# ----------------------------------------------------------------------------
class MainWindow(QMainWindow):
    C_NAME, C_N, C_COLOR, C_CBY, C_MARKER, C_FILL, C_SIZE, C_LINE = range(8)

    def __init__(self, paths: list[str] | None = None):
        super().__init__()
        self.setWindowTitle("RheoData v4 – Rheonova & TA Instruments (TRIOS) post-processing")
        self.resize(1560, 920)
        self.setAcceptDrops(True)
        self.settings = QSettings("RheoData", "RheoData")

        self.tests: dict[int, dict] = {}       # tid -> {meas, alias, label, color, expanded}
        self.series: dict[tuple, Series] = {}  # (tid, segkey) -> Series
        self.order: list[tuple] = []           # global plotting order (last = on top)
        self.scales: dict[str, ColorScale] = {}  # colour scales (Colours tab)
        self._icon_refresh: dict = {}
        self.param_names: list[str] = []       # test parameters typed by the user
        self._next_tid = 0
        self.layout_spec = LayoutSpec(**FORMATS["Figure"])
        self.subplots: list[SubplotSpec] = [SubplotSpec()]
        self.active = 0
        self.discard = DiscardSpec()
        self.torque = TorqueLimitSpec()
        self.units = Q.default_units()
        self.zoom = 1.5
        self.raw_windows: list[RawDataWindow] = []
        self.hits: list[dict] = []
        self._sync = False                     # guard against signal loops

        self.canvas = None
        self._build_ui()
        self._build_menu()
        self._make_canvas()
        self._load_subplot_controls()
        for p in paths or []:
            self.add_test(p, refresh=False)
        self._refresh_all()

    # ======================================================================
    # UI construction
    # ======================================================================
    def _build_ui(self):
        tabs = QTabWidget()
        tabs.addTab(_scrolled(self._tab_data()), "Data")
        tabs.addTab(_scrolled(self._tab_subplot()), "Subplot")
        tabs.addTab(_scrolled(self._tab_legend()), "Legend")
        tabs.addTab(_scrolled(self._tab_colours()), "Colours")
        tabs.addTab(_scrolled(self._tab_figure()), "Figure")
        tabs.addTab(_scrolled(self._tab_points()), "Points")
        self.tabs = tabs

        exp = QGroupBox("Export")
        g = QGridLayout(exp)
        b = QPushButton("Export figure…"); b.clicked.connect(self.export_figure)
        g.addWidget(b, 0, 0)
        g.addWidget(QLabel("dpi (PNG/TIFF)"), 0, 1)
        self.sp_dpi = QSpinBox(); self.sp_dpi.setRange(72, 2400); self.sp_dpi.setValue(600)
        g.addWidget(self.sp_dpi, 0, 2)
        b = QPushButton("Export plotted data…"); b.clicked.connect(self.export_data)
        g.addWidget(b, 1, 0)
        self.chk_export_disc = QCheckBox("include discarded points")
        self.chk_export_disc.setChecked(True)
        g.addWidget(self.chk_export_disc, 1, 1, 1, 2)
        self.b_matlab = QPushButton("Export MATLAB script…")
        self.b_matlab.clicked.connect(self.export_matlab)
        g.addWidget(self.b_matlab, 2, 0)
        self.lbl_matlab = QLabel()
        self.lbl_matlab.setStyleSheet("color:#777;")
        g.addWidget(self.lbl_matlab, 2, 1, 1, 2)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 4, 4)
        lv.addWidget(tabs, 1)
        lv.addWidget(exp)
        left.setMinimumWidth(720)

        # preview
        self.preview_host = QWidget()
        self.preview_layout = QVBoxLayout(self.preview_host)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setStyleSheet("QScrollArea {background: #d9d9d9;}")
        self.scroll.setWidgetResizable(False)
        self.lbl_size = QLabel()
        self.lbl_size.setStyleSheet("color: #555;")
        self.toolbar_host = QHBoxLayout()
        self.preview_layout.addLayout(self.toolbar_host)
        self.preview_layout.addWidget(self.scroll, 1)
        self.preview_layout.addWidget(self.lbl_size)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.preview_host)
        split.setStretchFactor(1, 1)
        split.setSizes([760, 800])
        self.setCentralWidget(split)
        self.statusBar().showMessage("Add a Rheonova measurement folder or a TRIOS text "
                                     "export to start (drag & drop works too).")

    # ------------------------------------------------------------------ Data
    def _tab_data(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        b = QPushButton("Add Rheonova folder…"); b.clicked.connect(self.add_test_dialog)
        h.addWidget(b)
        b = QPushButton("Add TRIOS file(s)…"); b.clicked.connect(self.add_trios_dialog)
        b.setToolTip("TA Instruments TRIOS text export, all steps in one file "
                     "(Filename / Instrument name header, then [step] sections).")
        h.addWidget(b)
        b = QPushButton("Add all tests below a folder…"); b.clicked.connect(self.add_tests_below)
        b.setToolTip("Recursive search for Rheonova folders (all_steps_*.csv) and "
                     "TRIOS text exports.")
        h.addWidget(b)
        b = QPushButton("Remove test"); b.clicked.connect(self.remove_selected_test)
        h.addWidget(b)
        v.addLayout(h)

        # subplot selector
        h = QHBoxLayout()
        h.addWidget(QLabel("<b>Series shown in subplot</b>"))
        self.sp_btn_host = QHBoxLayout()
        self.sp_btn_host.setSpacing(2)
        h.addLayout(self.sp_btn_host)
        h.addStretch(1)
        self.lbl_sp_axes = QLabel()
        self.lbl_sp_axes.setStyleSheet("color:#555;")
        h.addWidget(self.lbl_sp_axes)
        v.addLayout(h)
        self.sp_btn_group = QButtonGroup(self)
        self.sp_btn_group.setExclusive(True)
        self.sp_btn_group.idClicked.connect(self._set_active)

        self.tree = SeriesTree()
        self.tree.setColumnCount(8)
        self.tree.setHeaderLabels(["Test / protocol step", "N", "Colour", "Colour by",
                                   "Marker", "Fill", "Size", "Line"])
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.tree.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(self.C_NAME, QHeaderView.Stretch)
        hh.setMinimumSectionSize(24)
        for c, wd in ((self.C_N, 34), (self.C_COLOR, 44), (self.C_CBY, 104),
                      (self.C_MARKER, 138),
                      (self.C_FILL, 72), (self.C_SIZE, 76), (self.C_LINE, 124)):
            hh.setSectionResizeMode(c, QHeaderView.Fixed)
            self.tree.setColumnWidth(c, wd)
        self.tree.itemChanged.connect(self._tree_changed)
        self.tree.moveRequested.connect(self._move_requested)
        self.tree.itemExpanded.connect(lambda it: self._expanded(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._expanded(it, False))
        v.addWidget(self.tree, 1)

        h = QHBoxLayout()
        for txt, fn, tip in (("Select all", self._check_all, "Show every series in this subplot"),
                             ("Unselect all", self._uncheck_all, "Hide every series in this subplot"),
                             ("Reverse order", self._reverse_order,
                              "Reverse the order of the tests (last plotted = on top)")):
            b = QPushButton(txt); b.setToolTip(tip); b.clicked.connect(fn)
            h.addWidget(b)
        self.chk_order_all = QCheckBox("Reordering applies to all subplots")
        self.chk_order_all.setChecked(True)
        self.chk_order_all.setToolTip("Unticked: dragging rows or 'Reverse order' changes only "
                                      "the plotting order of the active subplot.")
        h.addWidget(self.chk_order_all)
        h.addStretch(1)
        v.addLayout(h)

        h = QHBoxLayout()
        self.chk_style_all = QCheckBox("Style changes apply to all subplots")
        self.chk_style_all.setToolTip(
            "Unticked (default): colour, colour scale, marker, fill, size and line set here "
            "apply to the selected subplot only, so that each subplot keeps its own styles "
            "(e.g. categorical colours in one, a colour scale in the next).")
        h.addWidget(self.chk_style_all)
        b = QPushButton("Copy these styles to all subplots")
        b.clicked.connect(self._copy_styles_to_all)
        h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)

        h = QHBoxLayout()
        h.addWidget(QLabel("Colour tests from"))
        self.cb_cmap = QComboBox(); self.cb_cmap.setIconSize(QSize(70, 12))
        for name in COLORMAPS:
            self.cb_cmap.addItem(cmap_icon(name, w=70, h=12), name)
        h.addWidget(self.cb_cmap, 1)
        b = QPushButton("Apply"); b.clicked.connect(self.recolour_tests)
        b.setToolTip("One fixed colour per test, sampled from the palette or colormap")
        h.addWidget(b)
        v.addLayout(h)
        v.addWidget(_italic(
            "Checkboxes = series shown in the selected subplot. Drag a test (or a step within "
            "its test) to change the plotting order: the lowest row is drawn on top. "
            "'Colour by': fixed colour, or a colour scale (Colours tab) computed from a "
            "variable. Legend texts are edited in the Legend tab. Click a Rheonova point on the graph "
            "to open its raw data (Ctrl+click adds it to the last raw-data window). Folders "
            "and TRIOS .txt files can be dropped on the window."))
        return w

    # --------------------------------------------------------------- Subplot
    def _tab_subplot(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        h.addWidget(QLabel("Active subplot"))
        self.cb_active = QComboBox()
        self.cb_active.currentIndexChanged.connect(self._active_changed)
        h.addWidget(self.cb_active, 1)
        v.addLayout(h)
        v.addWidget(_italic("Click a panel of the preview or of the layout schematic "
                            "(Figure tab) to make it active."))

        g = QGroupBox("X axis"); f = QGridLayout(g)
        self.cb_x, self.cb_xu = QComboBox(), QComboBox()
        self.chk_logx = QCheckBox("log")
        self.ed_xmin, self.ed_xmax = QLineEdit(), QLineEdit()
        self.cb_x.currentIndexChanged.connect(self._subplot_controls_changed)
        self.cb_xu.setMinimumWidth(80)
        self.cb_xu.setToolTip(UNIT_TIP)
        self.cb_xu.currentTextChanged.connect(self._axis_unit_changed)
        self.chk_logx.toggled.connect(self._subplot_controls_changed)
        for e in (self.ed_xmin, self.ed_xmax):
            e.editingFinished.connect(self._subplot_controls_changed)
        f.addWidget(self.cb_x, 0, 0, 1, 4)
        f.addWidget(self.cb_xu, 0, 4)
        f.addWidget(self.chk_logx, 0, 5)
        self._limit_row(f, 1, self.ed_xmin, self.ed_xmax)
        f.setColumnStretch(1, 1)
        v.addWidget(g)

        # y axes: one row per quantity, each with its own marker features
        self.qty_host, self.chk_logy_side, self.ed_ylim = {}, {}, {}
        for side, title in (("left", "Left Y axis"), ("right", "Right Y axis")):
            g = QGroupBox(title); gv = QVBoxLayout(g)
            gv.setSpacing(3)
            if side == "right":
                g.setCheckable(True)
                g.setChecked(False)
                g.toggled.connect(self._right_axis_toggled)
                self.grp_right = g
            host = QVBoxLayout(); host.setSpacing(2)
            gv.addLayout(host)
            self.qty_host[side] = host
            f = QGridLayout()
            b = QPushButton("+ Add quantity")
            b.setToolTip("Plot another quantity on this axis (e.g. G'' next to G')")
            b.clicked.connect(lambda _=False, sd=side: self._add_quantity(sd))
            f.addWidget(b, 0, 0, 1, 2)
            lg = QCheckBox("log"); lg.toggled.connect(self._subplot_controls_changed)
            f.addWidget(lg, 0, 5)
            e0, e1 = QLineEdit(), QLineEdit()
            for e in (e0, e1):
                e.editingFinished.connect(self._subplot_controls_changed)
            self._limit_row(f, 1, e0, e1)
            f.setColumnStretch(1, 1)
            gv.addLayout(f)
            self.chk_logy_side[side], self.ed_ylim[side] = lg, (e0, e1)
            v.addWidget(g)
        self.chk_logy = self.chk_logy_side["left"]
        self.ed_ymin, self.ed_ymax = self.ed_ylim["left"]

        h = QHBoxLayout()
        b = QPushButton("Use preview view (toolbar zoom) as limits")
        b.clicked.connect(self._limits_from_view)
        h.addWidget(b)
        b = QPushButton("Reset limits to auto")
        b.clicked.connect(self._limits_auto)
        h.addWidget(b)
        v.addLayout(h)

        g = QGroupBox("Colour bar of this subplot"); f = QGridLayout(g)
        g.setCheckable(True); g.setChecked(False)
        g.toggled.connect(self._cbar_changed)
        self.grp_cbar = g
        self.cb_cbar_scale = QComboBox(); self.cb_cbar_scale.setIconSize(QSize(50, 10))
        self.cb_cbar_pos = QComboBox(); self.cb_cbar_pos.addItems(CB_POSITIONS)
        self.sp_cbar_t = QDoubleSpinBox(); self.sp_cbar_t.setRange(3, 60)
        self.sp_cbar_t.setDecimals(1); self.sp_cbar_t.setSuffix(" px"); self.sp_cbar_t.setValue(8)
        self.sp_cbar_l = QDoubleSpinBox(); self.sp_cbar_l.setRange(0.1, 1.0)
        self.sp_cbar_l.setDecimals(2); self.sp_cbar_l.setSingleStep(0.05)
        self.sp_cbar_l.setValue(0.9)
        for wdg in (self.cb_cbar_scale, self.cb_cbar_pos):
            wdg.currentIndexChanged.connect(self._cbar_changed)
        for wdg in (self.sp_cbar_t, self.sp_cbar_l):
            wdg.valueChanged.connect(self._cbar_changed)
        f.addWidget(QLabel("Scale"), 0, 0); f.addWidget(self.cb_cbar_scale, 0, 1)
        f.addWidget(QLabel("Position"), 0, 2); f.addWidget(self.cb_cbar_pos, 0, 3)
        f.addWidget(QLabel("Thickness"), 1, 0); f.addWidget(self.sp_cbar_t, 1, 1)
        f.addWidget(QLabel("Length"), 1, 2); f.addWidget(self.sp_cbar_l, 1, 3)
        lab = _italic("Length = fraction of the panel height (width for 'top'). Both can be "
                      "dragged on the layout schematic (Figure tab).")
        f.addWidget(lab, 2, 0, 1, 4)
        v.addWidget(g)

        g = QGroupBox("Legend of this subplot"); f = QHBoxLayout(g)
        self.chk_sp_legend = QCheckBox("Show legend")
        self.chk_sp_legend.toggled.connect(self._subplot_controls_changed)
        self.cb_legend_loc = QComboBox()
        self.cb_legend_loc.addItems(["best", "upper right", "upper left", "lower left",
                                     "lower right", "center left", "center right",
                                     "lower center", "upper center", "center"])
        self.cb_legend_loc.currentIndexChanged.connect(self._subplot_controls_changed)
        f.addWidget(self.chk_sp_legend); f.addWidget(QLabel("location"))
        f.addWidget(self.cb_legend_loc, 1)
        v.addWidget(g)

        b = QPushButton("Copy these axes settings to all subplots")
        b.clicked.connect(self._copy_axes_to_all)
        v.addWidget(b)
        b = QPushButton("Copy this series selection to all subplots")
        b.clicked.connect(self._copy_series_to_all)
        v.addWidget(b)
        v.addStretch(1)
        return w

    # ---------------------------------------------------------------- Legend
    def _tab_legend(self):
        w = QWidget(); v = QVBoxLayout(w)
        g = QGroupBox("Entries"); f = QFormLayout(g)
        self.cb_legend_mode = QComboBox()
        self.cb_legend_mode.addItems(["series", "test", "test – series"])
        self.cb_legend_mode.currentTextChanged.connect(self._legend_changed)
        f.addRow("One entry per", self.cb_legend_mode)
        h = QHBoxLayout()
        self.chk_legend_fs = QCheckBox("same as tick labels")
        self.chk_legend_fs.setChecked(True)
        self.sp_legend_fs = QDoubleSpinBox(); self.sp_legend_fs.setRange(4, 30)
        self.sp_legend_fs.setDecimals(1); self.sp_legend_fs.setSingleStep(0.5)
        self.sp_legend_fs.setSuffix(" pt")
        self.sp_legend_fs.setValue(MATLAB_STYLE["fontsize"] - MATLAB_STYLE["dfont"])
        self.sp_legend_fs.setEnabled(False)
        self.chk_legend_fs.toggled.connect(self._legend_changed)
        self.sp_legend_fs.valueChanged.connect(self._legend_changed)
        h.addWidget(self.sp_legend_fs); h.addWidget(self.chk_legend_fs); h.addStretch(1)
        f.addRow("Font size", h)
        v.addWidget(g)

        self.legend_tree = QTreeWidget()
        self.legend_tree.setColumnCount(3)
        self.legend_tree.setHeaderLabels(["Test / protocol step (imported name)",
                                          "Legend text", "Entry shown"])
        self.legend_tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.legend_tree.itemDoubleClicked.connect(self._legend_edit)
        self.legend_tree.itemChanged.connect(self._legend_item_changed)
        lh = self.legend_tree.header()
        for c in range(3):
            lh.setSectionResizeMode(c, QHeaderView.Stretch)
        v.addWidget(self.legend_tree, 1)
        h = QHBoxLayout()
        b = QPushButton("Reset all legend texts"); b.clicked.connect(self._legend_reset)
        h.addWidget(b); h.addStretch(1)
        v.addLayout(h)
        v.addWidget(_italic(
            "Double-click the <b>Legend text</b> column to write an entry (empty = imported "
            "name; LaTeX between $…$ is allowed). Untick a step to leave it out of the legend. "
            "Test texts are used in the 'test' and 'test – series' modes. Show / location of "
            "each legend: Subplot tab."))
        return w

    # ---------------------------------------------------------------- Figure
    def _tab_figure(self):
        w = QWidget(); v = QVBoxLayout(w)
        g = QGroupBox("Report format"); f = QFormLayout(g)
        self.cb_format = QComboBox(); self.cb_format.addItems(list(FORMATS))
        self.cb_format.setCurrentText("Figure")
        self.cb_format.currentTextChanged.connect(self._format_changed)
        f.addRow("Format", self.cb_format)
        self.lbl_width = QLabel()
        f.addRow("Width (fixed)", self.lbl_width)
        self.sp_Ly = QDoubleSpinBox(); self.sp_Ly.setRange(60, 3000); self.sp_Ly.setDecimals(1)
        self.sp_Ly.setSuffix(" px"); self.sp_Ly.setValue(self.layout_spec.Ly)
        self.sp_Ly.editingFinished.connect(self._layout_changed)
        f.addRow("Height Ly", self.sp_Ly)
        v.addWidget(g)

        g = QGroupBox("Subplot grid"); f = QGridLayout(g)
        self.sp_rows = QSpinBox(); self.sp_rows.setRange(1, 4)
        self.sp_cols = QSpinBox(); self.sp_cols.setRange(1, 4)
        self.sp_rows.valueChanged.connect(self._grid_changed)
        self.sp_cols.valueChanged.connect(self._grid_changed)
        f.addWidget(QLabel("Rows"), 0, 0); f.addWidget(self.sp_rows, 0, 1)
        f.addWidget(QLabel("Columns"), 0, 2); f.addWidget(self.sp_cols, 0, 3)
        self.chk_share_y = QCheckBox("Share Y between neighbours")
        self.chk_share_x = QCheckBox("Share X between neighbours")
        self.chk_share_y.setChecked(True); self.chk_share_x.setChecked(True)
        self.chk_share_y.setToolTip(
            "Neighbouring panels of a row showing the same Y quantity get the same Y range "
            "(even if a third panel shows another quantity). When this holds in every row "
            "for a column boundary, inner tick labels are removed and the gap is reduced.")
        self.chk_share_x.setToolTip("Same as 'Share Y' for neighbouring panels of a column.")
        for c in (self.chk_share_x, self.chk_share_y):
            c.toggled.connect(self._layout_changed)
        f.addWidget(self.chk_share_y, 1, 0, 1, 2); f.addWidget(self.chk_share_x, 1, 2, 1, 2)
        f.addWidget(QLabel("Panel letters"), 2, 0)
        self.cb_letters = QComboBox()
        self.cb_letters.addItems(["none", "top-left", "top-right", "bottom-left",
                                  "bottom-right"])
        self.cb_letters.currentTextChanged.connect(self._layout_changed)
        f.addWidget(self.cb_letters, 2, 1, 1, 3)
        v.addWidget(g)

        g = QGroupBox("Layout"); gv = QVBoxLayout(g)
        self.layout_editor = LayoutEditor(lambda: (self.layout_spec, self.subplots, self.active))
        self.layout_editor.liveChanged.connect(self._layout_live)
        self.layout_editor.edited.connect(self._layout_edited)
        self.layout_editor.panelClicked.connect(self._set_active)
        gv.addWidget(self.layout_editor)
        h = QHBoxLayout()
        self.lbl_ratios = QLabel(); self.lbl_ratios.setStyleSheet("color:#444;")
        h.addWidget(self.lbl_ratios, 1)
        b = QPushButton("Equal sizes"); b.clicked.connect(self._equal_sizes)
        h.addWidget(b)
        gv.addLayout(h)
        gv.addWidget(_italic(
            "Drag the bottom edge to change the figure height (subplots scale linearly). "
            "Drag a dotted boundary to resize the two neighbouring columns or rows: figure "
            "size, margins and gaps are kept. Sizes are fractions of the sum of the subplot "
            "widths / heights (margins and gaps excluded). Green edges = shared axis."))
        v.addWidget(g)

        self.b_advanced = QToolButton()
        self.b_advanced.setText("Advanced graphical features (margins, graphic style)")
        self.b_advanced.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.b_advanced.setArrowType(Qt.RightArrow)
        self.b_advanced.setCheckable(True)
        self.b_advanced.setStyleSheet("QToolButton {border: none; font-weight: bold;}")
        self.b_advanced.toggled.connect(self._toggle_advanced)
        v.addWidget(self.b_advanced)
        self.advanced = QWidget(); av = QVBoxLayout(self.advanced)
        av.setContentsMargins(0, 0, 0, 0)

        g = QGroupBox("Margins (px, outer frame of the figure)"); f = QGridLayout(g)
        self.sp_margin = {}
        for i, k in enumerate(("left", "bottom", "right", "top")):
            sp = QSpinBox(); sp.setRange(0, 400)
            sp.valueChanged.connect(self._layout_changed)
            self.sp_margin[k] = sp
            f.addWidget(QLabel(k), i // 2, 2 * (i % 2)); f.addWidget(sp, i // 2, 2 * (i % 2) + 1)
        av.addWidget(g)

        g = QGroupBox("Graphic style (MATLAB defaults)"); f = QGridLayout(g)
        self.sp_style = {}
        items = [("fontsize", "Label font size (pt)", 4, 30, 1),
                 ("dfont", "Tick labels: font size −", 0, 10, 1),
                 ("ticklength", "Tick length (fraction)", 0, 0.2, 3),
                 ("axes_lw", "Axes line width (pt)", 0.1, 5, 2),
                 ("linewidth", "Data line width (pt)", 0, 5, 2),
                 ("mew", "Marker edge width (pt)", 0.1, 5, 2)]
        for i, (k, lab, lo, hi, dec) in enumerate(items):
            sp = QDoubleSpinBox(); sp.setRange(lo, hi); sp.setDecimals(dec)
            sp.setSingleStep(0.005 if k == "ticklength" else 0.5 if dec else 1)
            sp.setValue(getattr(self.layout_spec, k))
            sp.valueChanged.connect(self._layout_changed)
            self.sp_style[k] = sp
            f.addWidget(QLabel(lab), i, 0); f.addWidget(sp, i, 1)
        b = QPushButton("Reset style to MATLAB defaults"); b.clicked.connect(self._reset_style)
        f.addWidget(b, len(items), 0, 1, 2)
        av.addWidget(g)
        self.advanced.setVisible(False)
        v.addWidget(self.advanced)

        h = QHBoxLayout()
        h.addWidget(QLabel("Preview zoom"))
        self.cb_zoom = QComboBox()
        self.cb_zoom.addItems(["100 %", "125 %", "150 %", "200 %", "250 %", "300 %"])
        self.cb_zoom.setCurrentText("150 %")
        self.cb_zoom.currentTextChanged.connect(self._zoom_changed)
        h.addWidget(self.cb_zoom, 1)
        v.addLayout(h)
        v.addStretch(1)
        self._apply_format_to_controls("Figure")
        return w

    # ---------------------------------------------------------------- Points
    def _tab_points(self):
        w = QWidget(); v = QVBoxLayout(w)

        g = QGroupBox("Low-torque limit"); f = QGridLayout(g)
        self.chk_tl = QCheckBox("Minimum torque limit")
        self.chk_tl.toggled.connect(self._points_changed)
        self.ed_tl = QLineEdit(); self.ed_tl.setMaximumWidth(110)
        self.ed_tl.editingFinished.connect(self._points_changed)
        self.cb_tl_unit = QComboBox()
        self.cb_tl_unit.addItems([u[0] for u in Q.UNITS["torque"]])
        self.cb_tl_unit.setCurrentText(self.units["torque"])
        self.cb_tl_unit.currentTextChanged.connect(lambda u: self._set_unit("torque", u))
        self.chk_tl_shade = QCheckBox("Grey area below the limit on the graphs")
        self.chk_tl_shade.setChecked(True)
        self.chk_tl_shade.toggled.connect(self._points_changed)
        f.addWidget(self.chk_tl, 0, 0); f.addWidget(self.ed_tl, 0, 1)
        f.addWidget(self.cb_tl_unit, 0, 2)
        f.addWidget(self.chk_tl_shade, 1, 0, 1, 3)
        f.addWidget(_italic("The limit is converted with each test's own stress/torque "
                            "factor (σ = F·M). It is drawn for stress or torque axes, "
                            "and for η(γ̇) as the line η = F·M<sub>min</sub>/γ̇. "
                            "For TRIOS files without a torque column, F comes from the "
                            "geometry name (CPxx: 3/2πR³, PPxx: 2/πR³)."), 2, 0, 1, 3)
        v.addWidget(g)

        g = QGroupBox("Discarded points"); gv = QVBoxLayout(g)
        self.chk_show_disc = QCheckBox("Show discarded points on graph")
        self.chk_show_disc.toggled.connect(self._points_changed)
        gv.addWidget(self.chk_show_disc)
        self.disc_panel = QWidget(); f = QFormLayout(self.disc_panel)
        f.setContentsMargins(18, 0, 0, 0)
        self.chk_flags = QCheckBox("Instrument flags (min. torque, abort, …)")
        self.chk_flags.setChecked(True)
        self.chk_disc_tl = QCheckBox("Below the minimum torque limit")
        self.chk_nonpos = QCheckBox("Non-positive stress or viscosity")
        self.cb_disc_style = QComboBox()
        self.cb_disc_style.addItems(["red outline", "red cross", "grey, open",
                                     "same style, faded"])
        for c in (self.chk_flags, self.chk_disc_tl, self.chk_nonpos):
            c.toggled.connect(self._points_changed)
        self.cb_disc_style.currentIndexChanged.connect(self._points_changed)
        f.addRow(QLabel("Points are discarded if:"))
        f.addRow(self.chk_flags); f.addRow(self.chk_disc_tl); f.addRow(self.chk_nonpos)
        f.addRow("Highlight", self.cb_disc_style)
        gv.addWidget(self.disc_panel)
        self.lbl_disc_summary = QLabel(); self.lbl_disc_summary.setWordWrap(True)
        self.lbl_disc_summary.setStyleSheet("color:#666;")
        gv.addWidget(self.lbl_disc_summary)
        self.disc_panel.setVisible(False)
        v.addWidget(g)
        v.addWidget(_italic("Display units are chosen next to each axis quantity "
                            "(Subplot tab)."))
        v.addStretch(1)
        self._update_tl_field()
        self._update_disc_summary()
        return w

    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        for text, sc, fn in [("&Add Rheonova folder…", QKeySequence.Open, self.add_test_dialog),
                             ("Add &TRIOS file(s)…", QKeySequence("Ctrl+T"),
                              self.add_trios_dialog),
                             ("Add all tests &below a folder…", None, self.add_tests_below),
                             (None, None, None),
                             ("&Split TRIOS export into step files…", None,
                              self.split_trios_dialog),
                             (None, None, None),
                             ("Export &figure…", QKeySequence("Ctrl+E"), self.export_figure),
                             ("Export &data…", QKeySequence("Ctrl+Shift+E"), self.export_data),
                             ("Export &MATLAB script…", QKeySequence("Ctrl+M"),
                              self.export_matlab),
                             (None, None, None),
                             ("&Quit", QKeySequence.Quit, self.close)]:
            if text is None:
                m.addSeparator(); continue
            a = QAction(text, self)
            if sc is not None:
                a.setShortcut(sc)
            a.triggered.connect(fn); m.addAction(a)

    # ======================================================================
    # Preview canvas
    # ======================================================================
    def _make_canvas(self):
        L = self.layout_spec
        fig = Figure(figsize=(L.Lx / PX_PER_INCH, L.Ly / PX_PER_INCH),
                     dpi=PX_PER_INCH * self.zoom)
        canvas = FigureCanvas(fig)
        canvas.setFixedSize(int(round(L.Lx * self.zoom)), int(round(L.Ly * self.zoom)))
        canvas.mpl_connect("button_press_event", self._on_click)
        canvas.mpl_connect("motion_notify_event", self._on_hover)
        if self.canvas is not None:
            self.toolbar.setParent(None)
            self.toolbar.deleteLater()
        self.fig, self.canvas = fig, canvas
        self.toolbar = NavigationToolbar(canvas, self)
        self.toolbar_host.addWidget(self.toolbar)
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(canvas)
        self._update_size_label()

    def _update_size_label(self):
        L = self.layout_spec
        self.lbl_size.setText(f"{self.cb_format.currentText()}: {L.Lx:g} × {L.Ly:g} px  "
                              f"=  {L.Lx * 0.75:.1f} × {L.Ly * 0.75:.1f} pt  "
                              f"({L.Lx / PX_PER_INCH * 2.54:.2f} × "
                              f"{L.Ly / PX_PER_INCH * 2.54:.2f} cm) – preview at "
                              f"{self.zoom * 100:.0f} %")

    def replot(self, *_):
        if self.canvas is None:
            return
        self.hits = draw_figure(self.fig, self.series, self.subplots, self.layout_spec,
                                self.discard, self.torque, self.units, order=self.order,
                                scales=self.scales)
        self._refresh_swatches()
        self._update_scale_range()
        if not self.series:
            self.fig.text(0.5, 0.5, "Add a test (Rheonova folder or TRIOS file)",
                          ha="center", va="center", color="0.5")
        axes = getattr(self.fig, "rheo_axes", [])
        n = len(axes)
        if n > 1 and 0 <= self.active < n:      # preview-only frame on active panel
            bb = axes[self.active].get_position()
            self.fig.add_artist(Rectangle((bb.x0 - 0.004, bb.y0 - 0.006), bb.width + 0.008,
                                          bb.height + 0.012, transform=self.fig.transFigure,
                                          fill=False, ec="#3b8ede", lw=1.2, ls="--",
                                          zorder=100))
        self.canvas.draw_idle()
        self.layout_editor.refresh()
        self._update_ratio_label()
        self._update_matlab_button()
        nh = sum(int(np.sum(((h["ax"].get_xscale() == "log") & (h["x"] <= 0)) |
                            ((h["ax"].get_yscale() == "log") & (h["y"] <= 0))))
                 for h in self.hits)
        msg = f"{len(self.tests)} test(s) loaded"
        if nh:
            msg += f"  –  {nh} point(s) ≤ 0 hidden by log axes"
        self.statusBar().showMessage(msg)

    def _refresh_all(self):
        self._load_subplot_controls()
        self._rebuild_legend_tree()
        self._rebuild_param_table()
        self._load_scale_editor()
        self.replot()

    # ======================================================================
    # Tests and series
    # ======================================================================
    def add_test_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Rheonova measurement folder",
                                             self.settings.value("last_dir", ""))
        if d:
            self.settings.setValue("last_dir", os.path.dirname(d))
            self.add_test(d)

    def add_trios_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "TRIOS text export(s)",
                                                self.settings.value("last_dir", ""),
                                                TRIOS_FILTER)
        if files:
            self.settings.setValue("last_dir", os.path.dirname(files[0]))
            for f in files:
                self.add_test(f, refresh=False)
            self._refresh_all()

    def add_tests_below(self):
        d = QFileDialog.getExistingDirectory(self, "Folder containing tests",
                                             self.settings.value("last_dir", ""))
        if not d:
            return
        self.settings.setValue("last_dir", d)
        self._add_below(d)

    def _add_below(self, d: str):
        found = sorted({os.path.dirname(p) for p in
                        glob.glob(os.path.join(d, "**", "all_steps_*.csv"), recursive=True)})
        found += find_trios_exports(d)
        if not found:
            QMessageBox.information(self, "No test found",
                                    "No Rheonova folder (all_steps_*.csv) and no TRIOS "
                                    "text export below this folder.")
            return
        for f in found:
            self.add_test(f, quiet=True, refresh=False)
        self._refresh_all()

    # drag & drop of folders / files
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if not p:
                continue
            if os.path.isdir(p) and not glob.glob(os.path.join(p, "all_steps_*.csv")):
                self._add_below(p)
            else:
                self.add_test(p, refresh=False)
        self._refresh_all()

    def add_test(self, path: str, quiet: bool = False, refresh: bool = True):
        path = os.path.normpath(path)
        try:
            meas = load_measurement(path)
        except Exception as e:  # noqa: BLE001
            if not quiet:
                QMessageBox.critical(self, "Cannot read test", f"{path}\n\n{e}")
            else:
                self.statusBar().showMessage(f"Skipped {path}: {e}", 6000)
            return
        if any(t["meas"].source == meas.source for t in self.tests.values()):
            self.statusBar().showMessage("Test already loaded.", 4000)
            return
        if isinstance(meas, TriosMeasurement) and not is_trios_export(path):
            self.statusBar().showMessage(
                "File read as a single step (no TRIOS [step] header found).", 6000)
        tid = self._next_tid
        self._next_tid += 1
        color = PALETTE[tid % len(PALETTE)]
        self.tests[tid] = dict(meas=meas, alias=meas.alias, label="", color=color,
                               expanded=True, params={})
        for seg in meas.segments:
            key = (tid, seg.key)
            d = DEFAULT_SEG_STYLE.get(seg.kind, DEFAULT_SEG_STYLE["mixed"])
            st = SeriesStyle(seg.label, color, d["marker"], d["fill"],
                             MATLAB_STYLE["markersize"], d["line"])
            self.series[key] = Series(key, meas, seg, meas.alias, st,
                                      params=self.tests[tid]["params"])
            self.order.append(key)
            for sp in self.subplots:            # new series shown everywhere
                sp.series.add(key)
                sp.styles[key] = st.copy()      # each subplot has its own style
        if refresh:
            self._refresh_all()

    def remove_selected_test(self):
        it = self.tree.currentItem()
        if it is None:
            return
        if it.parent() is not None:
            it = it.parent()
        tid = it.data(0, Qt.UserRole)[1]
        keys = [k for k in self.series if k[0] == tid]
        for k in keys:
            del self.series[k]
            for sp in self.subplots:
                sp.series.discard(k)
                sp.styles.pop(k, None)
                if sp.order:
                    sp.order = [o for o in sp.order if o != k]
        self.order = [k for k in self.order if k[0] != tid]
        del self.tests[tid]
        QTimer.singleShot(0, self._refresh_all)

    # ------------------------------------------------------------ data tree
    def _display_order(self, i: int | None = None) -> list:
        sp = self.subplots[self.active if i is None else i]
        return effective_order(sp, self.order, self.series)

    @staticmethod
    def _groups(order: list) -> list[tuple[int, list]]:
        groups: dict[int, list] = {}
        for k in order:
            groups.setdefault(k[0], []).append(k)
        return list(groups.items())

    def _rebuild_tree(self):
        self._sync = True
        self._icon_refresh = {}
        self.tree.clear()
        sel = self.subplots[self.active].series
        for tid, keys in self._groups(self._display_order()):
            t = self.tests[tid]
            top = QTreeWidgetItem([t["alias"], str(len(keys))])
            top.setData(0, Qt.UserRole, ("test", tid))
            top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable |
                         Qt.ItemIsAutoTristate | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
            top.setToolTip(0, "\n".join(t["meas"].info_lines()))
            self.tree.addTopLevelItem(top)
            for key in keys:
                s = self.series[key]
                it = QTreeWidgetItem(top, [s.style.name, str(len(s.seg.steps))])
                it.setData(0, Qt.UserRole, ("series", key))
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable |
                            Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
                it.setToolTip(0, t["meas"].segment_tooltip(s.seg))
                it.setCheckState(0, Qt.Checked if key in sel else Qt.Unchecked)
                self._series_widgets(it, key)
            first = self._vis(keys[0]) if keys else None
            cb = ColorButton(first.color if first else t["color"],
                             lambda c, tid=tid: self._test_color(tid, c))
            cb.setToolTip("Fixed colour of all the steps of this test")
            self.tree.setItemWidget(top, self.C_COLOR, cb)
            cby = self._cby_combo(first.cscale if first else "")
            cby.setToolTip("Colour all the steps of this test with a fixed colour or a scale")
            cby.currentTextChanged.connect(lambda txt, tid=tid: self._test_cscale(tid, txt))
            self.tree.setItemWidget(top, self.C_CBY, cby)
            top.setExpanded(t.get("expanded", True))
        self._sync = False
        self._refresh_swatches()

    def _expanded(self, it, state):
        if not self._sync and it.parent() is None:
            kind, tid = it.data(0, Qt.UserRole)
            if tid in self.tests:
                self.tests[tid]["expanded"] = state

    # ---------------------------------------------------------- styles
    def _vis(self, key, i: int | None = None):
        """Visual style of series `key` in subplot i (active by default)."""
        sp = self.subplots[self.active if i is None else i]
        if key not in sp.styles:
            sp.styles[key] = self.series[key].style.copy()
        return sp.styles[key]

    def _style_targets(self) -> list:
        return (list(range(len(self.subplots))) if self.chk_style_all.isChecked()
                else [self.active])

    def _set_style(self, keys, **attrs):
        for i in self._style_targets():
            for k in keys:
                st = self._vis(k, i)
                for a, v in attrs.items():
                    setattr(st, a, v)

    def _cby_combo(self, current: str) -> QComboBox:
        cb = QComboBox()
        cb.addItem("fixed")
        for name, sc in self.scales.items():
            cb.addItem(cmap_icon(sc.cmap, sc.reverse, w=28, h=10), name)
        cb.setIconSize(QSize(28, 10))
        cb.setCurrentText(current if current in self.scales else "fixed")
        cb.setFixedWidth(100)
        return cb

    def _series_widgets(self, it, key):
        st = self._vis(key)
        cbm = QComboBox(); cbm.setIconSize(QSize(16, 16))
        cbl = QComboBox(); cbl.setIconSize(QSize(36, 12))

        def refresh_icons():
            c = self._shown_color(key)
            for i, m in enumerate(MARKERS):
                cbm.setItemIcon(i, marker_icon(m, c, st.fill == "filled"))
            for i, ls in enumerate(LINESTYLES):
                cbl.setItemIcon(i, line_icon(ls, c))

        def setter(attr, icons=False):
            def f(val):
                self._set_style([key], **{attr: val})
                if attr == "color":
                    self._set_style([key], cscale="")
                    cby.blockSignals(True); cby.setCurrentText("fixed"); cby.blockSignals(False)
                if icons:
                    refresh_icons()
                self.replot()
            return f

        def set_scale(txt):
            self._set_style([key], cscale="" if txt == "fixed" else txt)
            self.replot()
            refresh_icons()

        cbm.addItems(list(MARKERS)); cbl.addItems(list(LINESTYLES))
        cbm.setCurrentText(st.marker); cbl.setCurrentText(st.line)
        cbm.setFixedWidth(132); cbl.setFixedWidth(118)
        cbm.currentTextChanged.connect(setter("marker"))
        cbl.currentTextChanged.connect(setter("line"))
        cbtn = ColorButton(st.color, setter("color", True))
        self.tree.setItemWidget(it, self.C_COLOR, cbtn)
        cby = self._cby_combo(st.cscale)
        cby.currentTextChanged.connect(set_scale)
        self.tree.setItemWidget(it, self.C_CBY, cby)
        self.tree.setItemWidget(it, self.C_MARKER, cbm)
        cb = QComboBox(); cb.addItems(FILLS); cb.setCurrentText(st.fill)
        cb.setFixedWidth(68)
        cb.currentTextChanged.connect(setter("fill", True))
        self.tree.setItemWidget(it, self.C_FILL, cb)
        sz = SizeStepper(st.size)
        sz.valueChanged.connect(setter("size"))
        self.tree.setItemWidget(it, self.C_SIZE, sz)
        self.tree.setItemWidget(it, self.C_LINE, cbl)
        refresh_icons()
        self._icon_refresh[key] = refresh_icons

    def _shown_color(self, key) -> str:
        """Colour actually drawn in the active subplot (fixed or from its scale)."""
        st = self._vis(key)
        info = getattr(self.fig, "rheo_cinfo", {}) if self.canvas is not None else {}
        if st.cscale and st.cscale in info:
            return scale_color(info[st.cscale], key)
        return st.color

    def _refresh_swatches(self):
        """Colour buttons of scale-coloured series show their computed colour."""
        info = getattr(self.fig, "rheo_cinfo", {}) if self.canvas is not None else {}
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                it = top.child(j)
                key = it.data(0, Qt.UserRole)[1]
                btn = self.tree.itemWidget(it, self.C_COLOR)
                if btn is None or key not in self.series:
                    continue
                st = self._vis(key)
                if st.cscale:
                    c = scale_color(info[st.cscale], key) if st.cscale in info else MISSING
                    if c != btn.color and key in self._icon_refresh:
                        self._icon_refresh[key]()
                    btn.set_color(c)
                    v = info[st.cscale]["values"].get(key) if st.cscale in info else None
                    btn.setToolTip(f"Colour from scale '{st.cscale}'"
                                   + (f" (value {v:.4g})" if v is not None and np.isfinite(v)
                                      else " (no value)") + ". Click to set a fixed colour.")
                elif btn.color != st.color:
                    btn.set_color(st.color)

    def _test_keys(self, tid) -> list:
        return [k for k in self.order if k[0] == tid]

    def _test_color(self, tid, color):
        self.tests[tid]["color"] = color
        self._set_style(self._test_keys(tid), color=color, cscale="")
        QTimer.singleShot(0, self._rebuild_tree)      # refresh swatches and icons
        self.replot()

    def _test_cscale(self, tid, txt):
        if self._sync:
            return
        self._set_style(self._test_keys(tid), cscale="" if txt == "fixed" else txt)
        QTimer.singleShot(0, self._rebuild_tree)
        self.replot()

    def recolour_tests(self):
        tids = [tid for tid, _ in self._groups(self.order)]
        for tid, c in zip(tids, colors_from_map(self.cb_cmap.currentText(), len(tids))):
            self.tests[tid]["color"] = c
            self._set_style(self._test_keys(tid), color=c, cscale="")
        self._rebuild_tree()
        self.replot()

    def _copy_styles_to_all(self):
        src = self.subplots[self.active]
        for k in self.series:
            st = self._vis(k)
            for sp in self.subplots:
                if sp is not src:
                    sp.styles[k] = st.copy()
        self.statusBar().showMessage("Styles of this subplot copied to all subplots.", 4000)
        self.replot()

    def _tree_changed(self, item, column):
        if self._sync or column != 0:
            return
        kind, ident = item.data(0, Qt.UserRole)
        if kind != "series":
            return
        sel = self.subplots[self.active].series
        if item.checkState(0) == Qt.Checked:
            sel.add(ident)
        else:
            sel.discard(ident)
        self.replot()

    def _set_checks(self, keys: set):
        self.subplots[self.active].series = set(keys)
        self._rebuild_tree()
        self.replot()

    def _check_all(self):
        self._set_checks(set(self.series))

    def _uncheck_all(self):
        self._set_checks(set())

    # ------------------------------------------------------------- ordering
    def _move_requested(self, src, tgt, after: bool):
        groups = self._groups(self._display_order())
        gd = dict(groups)
        skind, sid = src
        tkind, tident = tgt
        if skind == "test":
            ttid = tident if tkind == "test" else tident[0]
            if ttid == sid:
                return
            ids = [t for t, _ in groups]
            ids.remove(sid)
            ids.insert(ids.index(ttid) + (1 if after else 0), sid)
            groups = [(t, gd[t]) for t in ids]
        else:
            keys = gd[sid[0]]
            if tkind == "test":
                if tident != sid[0]:
                    self.statusBar().showMessage("A step stays in its own test.", 4000)
                    return
                keys.remove(sid); keys.insert(0, sid)
            else:
                if tident[0] != sid[0]:
                    self.statusBar().showMessage("A step stays in its own test.", 4000)
                    return
                if tident == sid:
                    return
                keys.remove(sid)
                keys.insert(keys.index(tident) + (1 if after else 0), sid)
        self._apply_order([k for _, ks in groups for k in ks])

    def _reverse_order(self):
        groups = self._groups(self._display_order())[::-1]
        self._apply_order([k for _, ks in groups for k in ks])

    def _apply_order(self, new: list):
        if self.chk_order_all.isChecked():
            self.order = new
            for sp in self.subplots:
                sp.order = None
        else:
            self.subplots[self.active].order = new
        QTimer.singleShot(0, self._after_order_change)

    def _after_order_change(self):
        self._rebuild_tree()
        self._rebuild_legend_tree()
        self.replot()

    # ======================================================================
    # Colour scales, colour bars and test parameters
    # ======================================================================
    def _tab_colours(self):
        w = QWidget(); v = QVBoxLayout(w)
        g = QGroupBox("Colour scales"); gv = QVBoxLayout(g)
        h = QHBoxLayout()
        self.lst_scales = QListWidget(); self.lst_scales.setMaximumHeight(120)
        self.lst_scales.setIconSize(QSize(60, 10))
        self.lst_scales.currentRowChanged.connect(lambda _r: self._load_scale_editor())
        h.addWidget(self.lst_scales, 1)
        bv = QVBoxLayout()
        for txt, fn in (("New scale", self._scale_new), ("Duplicate", self._scale_dup),
                        ("Remove", self._scale_remove)):
            b = QPushButton(txt); b.clicked.connect(fn); bv.addWidget(b)
        bv.addStretch(1)
        h.addLayout(bv)
        gv.addLayout(h)

        self.scale_editor = QWidget(); f = QGridLayout(self.scale_editor)
        f.setContentsMargins(0, 0, 0, 0)
        self.ed_sc_name = QLineEdit()
        self.ed_sc_name.editingFinished.connect(self._scale_renamed)
        self.cb_sc_cmap = QComboBox(); self.cb_sc_cmap.setIconSize(QSize(80, 12))
        for name in COLORMAPS_CONT:
            self.cb_sc_cmap.addItem(cmap_icon(name, w=80, h=12), name)
        self.chk_sc_rev = QCheckBox("reversed")
        self.cb_sc_source = QComboBox()
        self.cb_sc_source.addItems(["data quantity of the series", "test parameter"])
        self.cb_sc_col = QComboBox()
        self.cb_sc_stat = QComboBox(); self.cb_sc_stat.addItems(STATS)
        self.cb_sc_stat.setToolTip("Value of the series: statistic of the quantity over "
                                   "the protocol step, in display units")
        self.cb_sc_param = QComboBox()
        self.chk_sc_auto = QCheckBox("auto limits")
        self.ed_sc_min, self.ed_sc_max = QLineEdit(), QLineEdit()
        for e in (self.ed_sc_min, self.ed_sc_max):
            e.setMaximumWidth(90); e.setPlaceholderText("auto")
        self.cb_sc_log = QComboBox(); self.cb_sc_log.addItems(["linear", "log"])
        self.ed_sc_label = QLineEdit(); self.ed_sc_label.setPlaceholderText(
            "automatic (axis label of the quantity, or parameter name); '-' = none")
        self.lbl_sc_range = QLabel(); self.lbl_sc_range.setStyleSheet("color:#555;")
        r = 0
        f.addWidget(QLabel("Name"), r, 0); f.addWidget(self.ed_sc_name, r, 1, 1, 3); r += 1
        f.addWidget(QLabel("Colormap"), r, 0); f.addWidget(self.cb_sc_cmap, r, 1, 1, 2)
        f.addWidget(self.chk_sc_rev, r, 3); r += 1
        f.addWidget(QLabel("Variable"), r, 0); f.addWidget(self.cb_sc_source, r, 1, 1, 3); r += 1
        f.addWidget(QLabel("   quantity"), r, 0); f.addWidget(self.cb_sc_col, r, 1, 1, 2)
        f.addWidget(self.cb_sc_stat, r, 3); r += 1
        f.addWidget(QLabel("   parameter"), r, 0); f.addWidget(self.cb_sc_param, r, 1, 1, 3); r += 1
        f.addWidget(QLabel("Limits"), r, 0); f.addWidget(self.chk_sc_auto, r, 1)
        hl = QHBoxLayout(); hl.addWidget(QLabel("min")); hl.addWidget(self.ed_sc_min)
        hl.addWidget(QLabel("max")); hl.addWidget(self.ed_sc_max); hl.addStretch(1)
        f.addLayout(hl, r, 2, 1, 2); r += 1
        f.addWidget(QLabel("Scale"), r, 0); f.addWidget(self.cb_sc_log, r, 1)
        f.addWidget(self.lbl_sc_range, r, 2, 1, 2); r += 1
        f.addWidget(QLabel("Bar label"), r, 0); f.addWidget(self.ed_sc_label, r, 1, 1, 3)
        f.setColumnStretch(2, 1)
        for wdg in (self.cb_sc_cmap, self.cb_sc_source, self.cb_sc_col, self.cb_sc_stat,
                    self.cb_sc_param, self.cb_sc_log):
            wdg.currentIndexChanged.connect(self._scale_edited)
        for wdg in (self.chk_sc_rev, self.chk_sc_auto):
            wdg.toggled.connect(self._scale_edited)
        for wdg in (self.ed_sc_min, self.ed_sc_max, self.ed_sc_label):
            wdg.editingFinished.connect(self._scale_edited)
        gv.addWidget(self.scale_editor)
        h = QHBoxLayout()
        b = QPushButton("Colour the series of the selected subplot with this scale")
        b.clicked.connect(self._scale_apply_subplot)
        h.addWidget(b)
        b = QPushButton("Show its colour bar")
        b.setToolTip("Colour bar of this scale in the selected subplot (position and size: "
                     "Subplot tab or layout schematic)")
        b.clicked.connect(self._scale_show_bar)
        h.addWidget(b)
        gv.addLayout(h)
        gv.addWidget(_italic(
            "A colour scale gives each series a colour computed from a variable: a quantity "
            "of the series (e.g. mean temperature of the step, or time) or a test parameter "
            "typed below (e.g. concentration). Choose it per series in the 'Colour by' "
            "column of the Data tab: fixed colours and colour scales can be mixed in a "
            "subplot. Series without value are grey."))
        v.addWidget(g)

        g = QGroupBox("Test parameters"); gv = QVBoxLayout(g)
        self.tbl_params = QTableWidget()
        self.tbl_params.itemChanged.connect(self._param_changed)
        self.tbl_params.setMinimumHeight(140)
        gv.addWidget(self.tbl_params)
        h = QHBoxLayout()
        for txt, fn in (("Add parameter…", self._param_add), ("Rename…", self._param_rename),
                        ("Remove", self._param_remove)):
            b = QPushButton(txt); b.clicked.connect(fn); h.addWidget(b)
        h.addStretch(1)
        gv.addLayout(h)
        gv.addWidget(_italic("One column per parameter (name with its unit, e.g. "
                             "'c [wt%]'), one value per test; decimal point or comma."))
        v.addWidget(g)
        v.addStretch(1)
        return w

    # ---- scales list / editor
    def _current_scale(self) -> ColorScale | None:
        it = self.lst_scales.currentItem()
        return self.scales.get(it.text()) if it is not None else None

    def _rebuild_scale_list(self, select: str | None = None):
        cur = select or (self.lst_scales.currentItem().text()
                         if self.lst_scales.currentItem() else None)
        self.lst_scales.blockSignals(True)
        self.lst_scales.clear()
        for name, sc in self.scales.items():
            it = QListWidgetItem(cmap_icon(sc.cmap, sc.reverse, w=60, h=10), name)
            it.setToolTip(sc.describe())
            self.lst_scales.addItem(it)
            if name == cur:
                self.lst_scales.setCurrentItem(it)
        if self.lst_scales.currentRow() < 0 and self.lst_scales.count():
            self.lst_scales.setCurrentRow(0)
        self.lst_scales.blockSignals(False)
        self.cb_cbar_scale.blockSignals(True)
        cur_bar = self.cb_cbar_scale.currentText()
        self.cb_cbar_scale.clear()
        for name, sc in self.scales.items():
            self.cb_cbar_scale.addItem(cmap_icon(sc.cmap, sc.reverse, w=50, h=10), name)
        self.cb_cbar_scale.setCurrentText(cur_bar)
        self.cb_cbar_scale.blockSignals(False)
        self._load_scale_editor()

    def _load_scale_editor(self):
        sc = self._current_scale()
        self.scale_editor.setEnabled(sc is not None)
        was = self._sync
        self._sync = True
        cols = self._columns() if self.tests else list(Q.COLUMNS)
        self.cb_sc_col.clear()
        for c in cols:
            self.cb_sc_col.addItem(Q.COLUMNS[c][0] if c in Q.COLUMNS else c, c)
        self.cb_sc_param.clear()
        self.cb_sc_param.addItems(self.param_names)
        if sc is not None:
            self.ed_sc_name.setText(sc.name)
            self.cb_sc_cmap.setCurrentText(sc.cmap)
            self.chk_sc_rev.setChecked(sc.reverse)
            self.cb_sc_source.setCurrentIndex(1 if sc.source == "parameter" else 0)
            i = self.cb_sc_col.findData(sc.column)
            if i < 0:
                self.cb_sc_col.addItem(sc.column, sc.column); i = self.cb_sc_col.count() - 1
            self.cb_sc_col.setCurrentIndex(i)
            self.cb_sc_stat.setCurrentText(sc.stat)
            self.cb_sc_param.setCurrentText(sc.parameter)
            self.chk_sc_auto.setChecked(sc.auto)
            self.ed_sc_min.setText(_fmt(sc.vmin)); self.ed_sc_max.setText(_fmt(sc.vmax))
            self.cb_sc_log.setCurrentIndex(1 if sc.log else 0)
            self.ed_sc_label.setText(sc.label)
            par = sc.source == "parameter"
            self.cb_sc_col.setEnabled(not par); self.cb_sc_stat.setEnabled(not par)
            self.cb_sc_param.setEnabled(par)
            self.ed_sc_min.setEnabled(not sc.auto); self.ed_sc_max.setEnabled(not sc.auto)
        self._sync = was
        self._update_scale_range()

    def _update_scale_range(self):
        sc = self._current_scale()
        info = getattr(self.fig, "rheo_cinfo", {}).get(sc.name) if sc else None
        self.lbl_sc_range.setText("" if info is None else
                                  f"range used: {info['vmin']:.4g} – {info['vmax']:.4g}")

    def _scale_edited(self, *_):
        sc = self._current_scale()
        if self._sync or sc is None:
            return
        old_cmap = (sc.cmap, sc.reverse)
        sc.cmap = self.cb_sc_cmap.currentText()
        sc.reverse = self.chk_sc_rev.isChecked()
        sc.source = "parameter" if self.cb_sc_source.currentIndex() == 1 else "column"
        sc.column = self.cb_sc_col.currentData() or sc.column
        sc.stat = self.cb_sc_stat.currentText()
        sc.parameter = self.cb_sc_param.currentText()
        sc.auto = self.chk_sc_auto.isChecked()
        sc.vmin = _float_or_none(self.ed_sc_min.text())
        sc.vmax = _float_or_none(self.ed_sc_max.text())
        sc.log = self.cb_sc_log.currentIndex() == 1
        sc.label = self.ed_sc_label.text().strip()
        if sc.source == "parameter" and not sc.parameter and not self.param_names:
            self.statusBar().showMessage("Add a test parameter first (table below).", 5000)
        if (sc.cmap, sc.reverse) != old_cmap:
            QTimer.singleShot(0, lambda: (self._rebuild_scale_list(), self._rebuild_tree()))
        else:
            QTimer.singleShot(0, self._load_scale_editor)
        self.replot()

    def _unique_scale_name(self, base: str) -> str:
        name, i = base, 2
        while name in self.scales:
            name, i = f"{base} {i}", i + 1
        return name

    def _scale_new(self):
        cols = self._columns() if self.tests else []
        col = next((c for c in ("temperature [°C]", "time [s]") if c in cols), "temperature [°C]")
        name = self._unique_scale_name("Scale")
        self.scales[name] = ColorScale(name, column=col,
                                       source="parameter" if self.param_names and
                                       col not in cols else "column",
                                       parameter=self.param_names[0] if self.param_names else "")
        self._rebuild_scale_list(select=name)
        self._rebuild_tree()

    def _scale_dup(self):
        sc = self._current_scale()
        if sc is None:
            return
        new = sc.copy()
        new.name = self._unique_scale_name(sc.name)
        self.scales[new.name] = new
        self._rebuild_scale_list(select=new.name)
        self._rebuild_tree()

    def _scale_remove(self):
        sc = self._current_scale()
        if sc is None:
            return
        del self.scales[sc.name]
        for sp in self.subplots:
            for st in sp.styles.values():
                if st.cscale == sc.name:
                    st.cscale = ""
            if sp.cbar is not None and sp.cbar.scale == sc.name:
                sp.cbar = None
        self._rebuild_scale_list()
        self._load_subplot_controls()
        self.replot()

    def _scale_renamed(self):
        sc = self._current_scale()
        new = self.ed_sc_name.text().strip()
        if sc is None or not new or new == sc.name:
            return
        if new in self.scales:
            self.ed_sc_name.setText(sc.name)
            return
        old = sc.name
        sc.name = new
        self.scales = {(new if k == old else k): v for k, v in self.scales.items()}
        for sp in self.subplots:
            for st in sp.styles.values():
                if st.cscale == old:
                    st.cscale = new
            if sp.cbar is not None and sp.cbar.scale == old:
                sp.cbar.scale = new
        self._rebuild_scale_list(select=new)
        self._load_subplot_controls()
        self.replot()

    def _scale_apply_subplot(self):
        sc = self._current_scale()
        if sc is None:
            return
        self._set_style(list(self.subplots[self.active].series), cscale=sc.name)
        self._rebuild_tree()
        self.replot()

    def _scale_show_bar(self):
        sc = self._current_scale()
        if sc is None:
            return
        sp = self.subplots[self.active]
        if sp.cbar is None:
            sp.cbar = CbarSpec(sc.name)
        else:
            sp.cbar.scale = sc.name
        self._load_cbar_controls()
        self.replot()

    # ---- colour bar of the active subplot
    def _load_cbar_controls(self):
        sp = self.subplots[self.active]
        cb = sp.cbar
        was = self._sync
        self._sync = True
        self.grp_cbar.setChecked(cb is not None)
        if cb is not None:
            self.cb_cbar_scale.setCurrentText(cb.scale)
            self.cb_cbar_pos.setCurrentText(cb.position)
            self.sp_cbar_t.setValue(cb.thickness)
            self.sp_cbar_l.setValue(cb.length)
        self._sync = was

    def _cbar_changed(self, *_):
        if self._sync:
            return
        sp = self.subplots[self.active]
        if not self.grp_cbar.isChecked():
            sp.cbar = None
        elif not self.scales:
            self.statusBar().showMessage("Define a colour scale first (Colours tab).", 5000)
            self._sync = True
            self.grp_cbar.setChecked(False)
            self._sync = False
            return
        else:
            name = self.cb_cbar_scale.currentText() or next(iter(self.scales))
            sp.cbar = CbarSpec(name, self.cb_cbar_pos.currentText(), self.sp_cbar_t.value(),
                               self.sp_cbar_l.value())
        self.replot()

    # ---- test parameters
    def _rebuild_param_table(self):
        t = self.tbl_params
        was = self._sync
        self._sync = True
        t.clear()
        tids = [tid for tid, _ in self._groups(self.order)]
        t.setRowCount(len(tids))
        t.setColumnCount(len(self.param_names))
        t.setHorizontalHeaderLabels(self.param_names)
        t.setVerticalHeaderLabels([self.tests[tid]["alias"] for tid in tids])
        for r, tid in enumerate(tids):
            for c, name in enumerate(self.param_names):
                v = self.tests[tid]["params"].get(name)
                it = QTableWidgetItem("" if v is None else f"{v:g}")
                it.setData(Qt.UserRole, tid)
                t.setItem(r, c, it)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._sync = was

    def _param_changed(self, item):
        if self._sync:
            return
        tid = item.data(Qt.UserRole)
        name = self.param_names[item.column()]
        txt = item.text().strip()
        v = _float_or_none(txt)
        if v is None:
            self.tests[tid]["params"].pop(name, None)
            if txt:
                self.statusBar().showMessage(f"'{txt}' is not a number.", 4000)
                self._sync = True; item.setText(""); self._sync = False
        else:
            self.tests[tid]["params"][name] = v
        self.replot()

    def _param_add(self):
        name, ok = QInputDialog.getText(self, "New test parameter",
                                        "Name (with unit, e.g. c [wt%]):")
        name = name.strip()
        if ok and name and name not in self.param_names:
            self.param_names.append(name)
            self._rebuild_param_table()
            self._load_scale_editor()

    def _param_rename(self):
        c = self.tbl_params.currentColumn()
        if c < 0:
            return
        old = self.param_names[c]
        new, ok = QInputDialog.getText(self, "Rename parameter", "New name:", text=old)
        new = new.strip()
        if not ok or not new or new == old or new in self.param_names:
            return
        self.param_names[c] = new
        for t in self.tests.values():
            if old in t["params"]:
                t["params"][new] = t["params"].pop(old)
        for sc in self.scales.values():
            if sc.parameter == old:
                sc.parameter = new
        self._rebuild_param_table()
        self._load_scale_editor()
        self.replot()

    def _param_remove(self):
        c = self.tbl_params.currentColumn()
        if c < 0:
            return
        name = self.param_names.pop(c)
        for t in self.tests.values():
            t["params"].pop(name, None)
        self._rebuild_param_table()
        self._load_scale_editor()
        self.replot()

    # ======================================================================
    # Legend
    # ======================================================================
    def _rebuild_legend_tree(self):
        self._sync = True
        lt = self.legend_tree
        lt.clear()
        mode = self.layout_spec.legend_mode
        for tid, keys in self._groups(self.order):
            t = self.tests[tid]
            top = QTreeWidgetItem([t["alias"], t["label"], ""])
            top.setData(0, Qt.UserRole, ("test", tid))
            top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
            lt.addTopLevelItem(top)
            for key in keys:
                s = self.series[key]
                it = QTreeWidgetItem(top, [s.style.name, s.style.legend,
                                           legend_label(s, mode)])
                it.setData(0, Qt.UserRole, ("series", key))
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable |
                            Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked if s.style.in_legend else Qt.Unchecked)
                it.setForeground(2, Qt.darkGray)
            top.setExpanded(True)
        self._sync = False

    def _update_legend_preview(self):
        self._sync = True
        mode = self.layout_spec.legend_mode
        for i in range(self.legend_tree.topLevelItemCount()):
            top = self.legend_tree.topLevelItem(i)
            for j in range(top.childCount()):
                it = top.child(j)
                s = self.series[it.data(0, Qt.UserRole)[1]]
                it.setText(2, legend_label(s, mode) if s.style.in_legend else "(hidden)")
        self._sync = False

    def _legend_edit(self, item, column):
        if column == 1:
            self.legend_tree.editItem(item, 1)

    def _legend_item_changed(self, item, column):
        if self._sync:
            return
        kind, ident = item.data(0, Qt.UserRole)
        if column == 1:
            text = item.text(1).strip()
            if kind == "test":
                self.tests[ident]["label"] = text
                for s in self.series.values():
                    if s.key[0] == ident:
                        s.test_label = text
            else:
                self.series[ident].style.legend = text
        elif column == 0 and kind == "series":
            self.series[ident].style.in_legend = item.checkState(0) == Qt.Checked
        else:
            return
        self._update_legend_preview()
        self.replot()

    def _legend_reset(self):
        for t in self.tests.values():
            t["label"] = ""
        for s in self.series.values():
            s.test_label, s.style.legend, s.style.in_legend = "", "", True
        self._rebuild_legend_tree()
        self._update_legend_preview()
        self.replot()

    def _legend_changed(self, *_):
        L = self.layout_spec
        L.legend_mode = self.cb_legend_mode.currentText()
        self.sp_legend_fs.setEnabled(not self.chk_legend_fs.isChecked())
        L.legend_fontsize = None if self.chk_legend_fs.isChecked() else self.sp_legend_fs.value()
        self._update_legend_preview()
        self.replot()

    # ======================================================================
    # Subplots
    # ======================================================================
    def _sp_name(self, i):
        r, c = divmod(i, self.layout_spec.cols)
        return f"({chr(ord('a') + i)}) – row {r + 1}, col {c + 1}"

    def _columns(self) -> list[str]:
        cols = []
        for t in self.tests.values():
            for c in t["meas"].numeric_columns():
                if c not in cols:
                    cols.append(c)
        cols += [c for c in VIRTUAL_COLS if c not in cols]
        known = [c for c in Q.COLUMNS if c in cols or c in VIRTUAL_COLS]
        return known + [c for c in cols if c not in known]

    def _qty_combo(self, col: str) -> QComboBox:
        cb = QComboBox()
        for c in (self._columns() if self.tests else list(Q.COLUMNS)):
            cb.addItem(Q.COLUMNS[c][0] if c in Q.COLUMNS else c, c)
        i = cb.findData(col)
        if i < 0:
            cb.addItem(col, col); i = cb.count() - 1
        cb.setCurrentIndex(i)
        return cb

    def _fill_axis_combos(self):
        cb = self.cb_x
        cb.blockSignals(True)
        cb.clear()
        for c in (self._columns() if self.tests else list(Q.COLUMNS)):
            cb.addItem(Q.COLUMNS[c][0] if c in Q.COLUMNS else c, c)
        cb.blockSignals(False)

    def _fill_unit_combo(self, cb: QComboBox, col: str):
        fam = Q.family(col)
        cb.blockSignals(True)
        cb.clear()
        cb.addItems([u[0] for u in Q.UNITS.get(fam, Q.UNITS["none"])])
        cb.setCurrentText(self.units.get(fam, cb.itemText(0)))
        cb.setEnabled(cb.count() > 1)
        cb.blockSignals(False)

    @staticmethod
    def _limit_row(f: QGridLayout, row: int, e0: QLineEdit, e1: QLineEdit):
        for e in (e0, e1):
            e.setPlaceholderText("auto")
            e.setMaximumWidth(90)
        f.addWidget(QLabel("  min"), row, 1); f.addWidget(e0, row, 2)
        f.addWidget(QLabel("max"), row, 3); f.addWidget(e1, row, 4)

    def _sp_title(self, sp) -> str:
        def nm(c):
            return Q.COLUMNS.get(c, (c,))[0]
        t = ", ".join(nm(q.col) for q in sp.ys)
        if sp.y2s:
            t += " | " + ", ".join(nm(q.col) for q in sp.y2s)
        return f"{t} vs {nm(sp.x)}"

    def _rebuild_sp_buttons(self):
        while self.sp_btn_host.count():
            item = self.sp_btn_host.takeAt(0)
            b = item.widget()
            if b is not None:
                self.sp_btn_group.removeButton(b)
                b.hide()
                b.setParent(None)
                b.deleteLater()
        for i, sp in enumerate(self.subplots):
            b = QToolButton()
            b.setText(f"({chr(ord('a') + i)})")
            b.setCheckable(True)
            b.setChecked(i == self.active)
            b.setToolTip(f"{self._sp_name(i)}\n{self._sp_title(sp)}")
            b.setStyleSheet("QToolButton:checked {background: #3b8ede; color: white; "
                            "font-weight: bold;}")
            self.sp_btn_group.addButton(b, i)
            self.sp_btn_host.addWidget(b)
        self.lbl_sp_axes.setText(self._sp_title(self.subplots[self.active]))

    # ------------------------------------------------- y quantities (rows)
    def _clear_layout(self, lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide(); w.setParent(None); w.deleteLater()

    def _rebuild_qty_rows(self):
        sp = self.subplots[self.active]
        for side, lst in (("left", sp.ys), ("right", sp.y2s)):
            host = self.qty_host[side]
            self._clear_layout(host)
            for i, q in enumerate(lst):
                host.addWidget(self._qty_row(side, i, q, len(lst)))

    def _qty_row(self, side: str, i: int, q, n: int) -> QWidget:
        """Two-line editor of one plotted quantity: what (quantity, unit) and how
        (marker, fill, size, line, colour, legend suffix; 'series' = as in the
        Data tab)."""
        row = QFrame()
        row.setFrameShape(QFrame.StyledPanel)
        row.setStyleSheet("QFrame {background: #fafafa;}")
        g = QGridLayout(row)
        g.setContentsMargins(4, 3, 4, 3)
        g.setHorizontalSpacing(4); g.setVerticalSpacing(2)

        def changed(attr, conv=lambda v: v, icons=False):
            def f(val):
                setattr(q, attr, conv(val))
                if icons:
                    refresh_icons()
                self.replot()
            return f

        cq = self._qty_combo(q.col)
        cq.currentIndexChanged.connect(lambda _i, cq=cq: self._qty_col_changed(side, i, cq))
        cu = QComboBox(); cu.setMinimumWidth(76); cu.setToolTip(UNIT_TIP)
        self._fill_unit_combo(cu, q.col)
        cu.currentTextChanged.connect(lambda u, c=q.col: u and self._set_unit(Q.family(c), u))
        rm = QToolButton(); rm.setText("✕"); rm.setToolTip("Remove this quantity")
        rm.setEnabled(not (side == "left" and n == 1))
        rm.clicked.connect(lambda: self._remove_quantity(side, i))
        g.addWidget(cq, 0, 0, 1, 5); g.addWidget(cu, 0, 5); g.addWidget(rm, 0, 6)

        color = q.color or "#333333"
        cm = QComboBox(); cm.setIconSize(QSize(16, 16)); cm.setFixedWidth(118)
        cm.setToolTip("Marker ('series' = marker of each series, Data tab)")
        cl = QComboBox(); cl.setIconSize(QSize(30, 12)); cl.setFixedWidth(104)
        cl.setToolTip("Line ('series' = line of each series)")

        def refresh_icons():
            c = q.color or "#333333"
            for k, m in enumerate([INHERIT] + list(MARKERS)):
                cm.setItemIcon(k, marker_icon(m, c, q.fill != "open"))
            for k, ls in enumerate([INHERIT] + list(LINESTYLES)):
                cl.setItemIcon(k, line_icon(ls, c, w=30))

        cm.addItems([INHERIT] + list(MARKERS)); cl.addItems([INHERIT] + list(LINESTYLES))
        refresh_icons()
        cm.setCurrentText(q.marker); cl.setCurrentText(q.line)
        cm.currentTextChanged.connect(changed("marker"))
        cl.currentTextChanged.connect(changed("line"))
        cf = QComboBox(); cf.addItems([INHERIT] + FILLS); cf.setCurrentText(q.fill)
        cf.setFixedWidth(68); cf.setToolTip("Fill ('series' = fill of each series)")
        cf.currentTextChanged.connect(changed("fill", icons=True))
        sz = SizeStepper(q.size, auto="ser.", auto_start=MATLAB_STYLE["markersize"])
        sz.valueChanged.connect(changed("size"))
        ccol = QCheckBox(); ccol.setChecked(bool(q.color))
        ccol.setToolTip("Own colour for this quantity (unticked = colour of each series)")
        cbtn = ColorButton(color, lambda c: (setattr(q, "color", c), ccol.setChecked(True),
                                             refresh_icons(), self.replot()))
        cbtn.setEnabled(bool(q.color))

        def own_color(on):
            cbtn.setEnabled(on)
            q.color = cbtn.color if on else ""
            refresh_icons()
            self.replot()
        ccol.toggled.connect(own_color)
        el = QLineEdit(q.legend); el.setMaximumWidth(80)
        el.setPlaceholderText("auto")
        el.setToolTip("Text added to the legend entries of this quantity. Empty = its "
                      "symbol when the subplot shows several quantities; '-' = nothing.")
        el.editingFinished.connect(lambda: changed("legend")(el.text().strip()))
        for k, wdg in enumerate((cm, cf, sz, cl)):
            g.addWidget(wdg, 1, k)
        hc = QHBoxLayout(); hc.setSpacing(1); hc.addWidget(ccol); hc.addWidget(cbtn)
        g.addLayout(hc, 1, 4)
        g.addWidget(el, 1, 5, 1, 2)
        g.setColumnStretch(4, 1)
        return row

    def _qty_col_changed(self, side, i, cb):
        if self._sync:
            return
        sp = self.subplots[self.active]
        lst = sp.ys if side == "left" else sp.y2s
        if i >= len(lst):
            return
        lst[i].col = cb.currentData()
        if i == 0:                      # limits of another quantity are meaningless
            if side == "left":
                sp.ylim = (None, None)
            else:
                sp.y2lim = (None, None)
        QTimer.singleShot(0, self._after_qty_change)

    def _after_qty_change(self):
        self._load_subplot_controls()
        self.replot()

    def _default_qty(self, side: str) -> str:
        sp = self.subplots[self.active]
        cols = self._columns() if self.tests else list(Q.COLUMNS)
        used = [q.col for q in sp.ys + sp.y2s]
        if side == "right":
            prefs = ["tan delta [-]", "phase angle [°]", "temperature [°C]"]
        else:
            pairs = {"storage modulus [Pa]": "loss modulus [Pa]",
                     "loss modulus [Pa]": "storage modulus [Pa]",
                     "complex modulus [Pa]": "complex viscosity [Pa.s]",
                     "stress [Pa]": "viscosity [Pa.s]", "viscosity [Pa.s]": "stress [Pa]"}
            prefs = [pairs.get(sp.y, "")] + [c for c in cols if Q.family(c) == Q.family(sp.y)]
        for c in prefs + cols:
            if c in cols and c not in used and c != sp.x:
                return c
        return cols[0]

    def _add_quantity(self, side: str):
        sp = self.subplots[self.active]
        lst = sp.ys if side == "left" else sp.y2s
        lst.append(default_qty_style(self._default_qty(side), side, len(lst)))
        if side == "right" and not self.grp_right.isChecked():
            self._sync = True
            self.grp_right.setChecked(True)
            self._sync = False
        QTimer.singleShot(0, self._after_qty_change)

    def _remove_quantity(self, side: str, i: int):
        sp = self.subplots[self.active]
        lst = sp.ys if side == "left" else sp.y2s
        if i < len(lst) and not (side == "left" and len(lst) == 1):
            del lst[i]
            if i == 0:
                if side == "left":
                    sp.ylim = (None, None)
                else:
                    sp.y2lim = (None, None)
        QTimer.singleShot(0, self._after_qty_change)

    def _right_axis_toggled(self, on: bool):
        if self._sync:
            return
        sp = self.subplots[self.active]
        if on and not sp.y2s:
            sp.y2s.append(default_qty_style(self._default_qty("right"), "right", 0))
        elif not on:
            sp.y2s.clear()
            sp.y2lim = (None, None)
        QTimer.singleShot(0, self._after_qty_change)

    # ------------------------------------------------------------------
    def _load_subplot_controls(self):
        self._sync = True
        self.cb_active.blockSignals(True)
        self.cb_active.clear()
        for i in range(len(self.subplots)):
            self.cb_active.addItem(self._sp_name(i))
        self.cb_active.setCurrentIndex(self.active)
        self.cb_active.blockSignals(False)
        self._fill_axis_combos()
        sp = self.subplots[self.active]
        self.cb_x.setCurrentIndex(max(self.cb_x.findData(sp.x), 0))
        self._fill_unit_combo(self.cb_xu, sp.x)
        self.chk_logx.setChecked(sp.logx)
        self.chk_logy_side["left"].setChecked(sp.logy)
        self.chk_logy_side["right"].setChecked(sp.logy2)
        self.grp_right.setChecked(bool(sp.y2s))
        self.ed_xmin.setText(_fmt(sp.xlim[0])); self.ed_xmax.setText(_fmt(sp.xlim[1]))
        for side, lim in (("left", sp.ylim), ("right", sp.y2lim)):
            e0, e1 = self.ed_ylim[side]
            e0.setText(_fmt(lim[0])); e1.setText(_fmt(lim[1]))
        self.chk_sp_legend.setChecked(sp.legend)
        self.cb_legend_loc.setCurrentText(sp.legend_loc)
        self._rebuild_qty_rows()
        self._load_cbar_controls()
        self._sync = False
        self._rebuild_sp_buttons()
        self._rebuild_tree()

    def _subplot_controls_changed(self, *_):
        if self._sync:
            return
        sp = self.subplots[self.active]
        old_x = sp.x
        sp.x = self.cb_x.currentData() or sp.x
        sp.logx = self.chk_logx.isChecked()
        sp.logy = self.chk_logy_side["left"].isChecked()
        sp.logy2 = self.chk_logy_side["right"].isChecked()
        if sp.x != old_x:          # limits of another quantity are meaningless
            self.ed_xmin.clear(); self.ed_xmax.clear()
            self._fill_unit_combo(self.cb_xu, sp.x)
        sp.xlim = (_float_or_none(self.ed_xmin.text()), _float_or_none(self.ed_xmax.text()))
        e0, e1 = self.ed_ylim["left"]
        sp.ylim = (_float_or_none(e0.text()), _float_or_none(e1.text()))
        e0, e1 = self.ed_ylim["right"]
        sp.y2lim = (_float_or_none(e0.text()), _float_or_none(e1.text()))
        sp.legend = self.chk_sp_legend.isChecked()
        sp.legend_loc = self.cb_legend_loc.currentText()
        if sp.x != old_x:
            self._rebuild_sp_buttons()
        self.replot()

    def _axis_unit_changed(self, unit):
        if self._sync or not unit:
            return
        self._set_unit(Q.family(self.subplots[self.active].x), unit)

    def _set_unit(self, fam: str, unit: str):
        if self.units.get(fam) == unit:
            return
        old = dict(self.units)
        self.units[fam] = unit
        # keep user-defined limits physically identical
        for sp in self.subplots:
            for attr, col in (("xlim", sp.x), ("ylim", sp.y), ("y2lim", sp.y2)):
                if col is None:
                    continue
                f = Q.scale(col, self.units) / Q.scale(col, old)
                lim = getattr(sp, attr)
                setattr(sp, attr, tuple(None if v is None else v * f for v in lim))
        for sc in self.scales.values():
            if sc.source == "column" and Q.family(sc.column) == fam:
                f = Q.scale(sc.column, self.units) / Q.scale(sc.column, old)
                sc.vmin = None if sc.vmin is None else sc.vmin * f
                sc.vmax = None if sc.vmax is None else sc.vmax * f
        self._update_tl_field()
        QTimer.singleShot(0, self._after_qty_change)

    def _set_active(self, i):
        if i < 0 or i >= len(self.subplots):
            return
        self.active = i
        self._load_subplot_controls()
        self.replot()

    def _active_changed(self, i):
        if i < 0 or self._sync:
            return
        self._set_active(i)

    def _panel_axes(self, i: int):
        axes = getattr(self.fig, "rheo_axes", [])
        twins = getattr(self.fig, "rheo_twins", [])
        if i >= len(axes):
            return None, None
        return axes[i], twins[i]

    def _limits_from_view(self):
        ax, tw = self._panel_axes(self.active)
        if ax is None:
            return
        sp = self.subplots[self.active]
        sp.xlim, sp.ylim = tuple(ax.get_xlim()), tuple(ax.get_ylim())
        if tw is not None:
            sp.y2lim = tuple(tw.get_ylim())
        self._load_subplot_controls()
        self.replot()

    def _limits_auto(self):
        sp = self.subplots[self.active]
        sp.xlim = sp.ylim = sp.y2lim = (None, None)
        self._load_subplot_controls()
        self.replot()

    def _copy_axes_to_all(self):
        a = self.subplots[self.active]
        for sp in self.subplots:
            if sp is a:
                continue
            sp.x, sp.logx, sp.logy, sp.logy2 = a.x, a.logx, a.logy, a.logy2
            sp.ys = [q.copy() for q in a.ys]
            sp.y2s = [q.copy() for q in a.y2s]
            sp.xlim, sp.ylim, sp.y2lim = tuple(a.xlim), tuple(a.ylim), tuple(a.y2lim)
        self._rebuild_sp_buttons()
        self.replot()

    def _copy_series_to_all(self):
        a = self.subplots[self.active]
        for sp in self.subplots:
            sp.series = set(a.series)
        self.replot()

    def _grid_changed(self, *_):
        L = self.layout_spec
        if L.rows != self.sp_rows.value():
            L.row_weights = []
        if L.cols != self.sp_cols.value():
            L.col_weights = []
        L.rows, L.cols = self.sp_rows.value(), self.sp_cols.value()
        n = L.rows * L.cols
        while len(self.subplots) < n:
            new = self.subplots[-1].copy()
            new.xlim = new.ylim = (None, None)
            new.legend = False
            new.cbar = None
            self.subplots.append(new)
        del self.subplots[n:]
        self.active = min(self.active, n - 1)
        self._load_subplot_controls()
        self.replot()

    # ======================================================================
    # Figure format, layout & style
    # ======================================================================
    def _apply_format_to_controls(self, name):
        F = FORMATS[name]
        self._sync = True
        self.sp_Ly.setValue(F["Ly"])
        for k in ("left", "bottom", "right", "top"):
            self.sp_margin[k].setValue(int(F[k]))
        self.lbl_width.setText(f"Lx = {F['Lx']:g} px  ({F['Lx'] * 0.75:.2f} pt, "
                               f"{F['Lx'] / PX_PER_INCH * 2.54:.2f} cm)")
        self._sync = False

    def _format_changed(self, name):
        self._apply_format_to_controls(name)
        self.layout_spec.Lx = FORMATS[name]["Lx"]
        self._layout_changed()

    def _layout_changed(self, *_):
        if self._sync:
            return
        L = self.layout_spec
        resize = (L.Ly != self.sp_Ly.value()) or (L.Lx != FORMATS[self.cb_format.currentText()]["Lx"])
        L.Lx = FORMATS[self.cb_format.currentText()]["Lx"]
        L.Ly = self.sp_Ly.value()
        for k, sp in self.sp_margin.items():
            setattr(L, k, sp.value())
        for k, sp in self.sp_style.items():
            setattr(L, k, sp.value())
        L.share_x, L.share_y = self.chk_share_x.isChecked(), self.chk_share_y.isChecked()
        L.letters = self.cb_letters.currentText()
        if resize or self.canvas is None:
            self._make_canvas()
        self.replot()

    def _layout_live(self):
        """During a drag on the layout schematic (no replot)."""
        self._sync = True
        self.sp_Ly.setValue(self.layout_spec.Ly)
        self._sync = False
        self._update_ratio_label()

    def _layout_edited(self, kind):
        self._sync = True
        self.sp_Ly.setValue(self.layout_spec.Ly)
        self._sync = False
        if kind == "cbar":
            self._load_cbar_controls()
        if kind == "height":
            self._make_canvas()
        self.replot()

    def _equal_sizes(self):
        self.layout_spec.col_weights = []
        self.layout_spec.row_weights = []
        self.replot()

    def _update_ratio_label(self):
        g = layout_geometry(self.layout_spec, self.subplots)
        self.lbl_ratios.setText("Column widths: " + " · ".join(f"{w:.3f}" for w in g["cw"]) +
                                "     Row heights: " + " · ".join(f"{h:.3f}" for h in g["rh"]))

    def _toggle_advanced(self, on):
        self.advanced.setVisible(on)
        self.b_advanced.setArrowType(Qt.DownArrow if on else Qt.RightArrow)

    def _reset_style(self):
        self._sync = True
        for k, key in (("fontsize", "fontsize"), ("dfont", "dfont"),
                       ("ticklength", "ticklength"), ("axes_lw", "axes_linewidth"),
                       ("linewidth", "linewidth"), ("mew", "markeredgewidth")):
            self.sp_style[k].setValue(MATLAB_STYLE[key])
        self._sync = False
        self._layout_changed()

    def _zoom_changed(self, text):
        self.zoom = float(text.split()[0]) / 100
        self._make_canvas()
        self.replot()

    # ======================================================================
    # Points
    # ======================================================================
    def _update_tl_field(self):
        self.cb_tl_unit.blockSignals(True)
        self.cb_tl_unit.setCurrentText(self.units["torque"])
        self.cb_tl_unit.blockSignals(False)
        self.ed_tl.setText(f"{self.torque.value * Q.si_to_display('torque', self.units):g}")

    def _update_disc_summary(self):
        crit = [n for n, c in (("instrument flags", self.chk_flags),
                               ("below torque limit", self.chk_disc_tl),
                               ("non-positive σ or η", self.chk_nonpos)) if c.isChecked()]
        if self.chk_disc_tl.isChecked() and not self.chk_tl.isChecked():
            crit[crit.index("below torque limit")] += " (limit disabled)"
        self.lbl_disc_summary.setText(
            "" if self.chk_show_disc.isChecked() else
            "Discarded points are hidden. Active criteria: " + (", ".join(crit) or "none"))

    def _points_changed(self, *_):
        v = _float_or_none(self.ed_tl.text())
        if v is not None and v > 0:
            self.torque.value = v / Q.si_to_display("torque", self.units)
        self.torque.enabled = self.chk_tl.isChecked()
        self.torque.shade = self.chk_tl_shade.isChecked()
        d = self.discard
        d.show = self.chk_show_disc.isChecked()
        self.disc_panel.setVisible(d.show)
        d.use_flags = self.chk_flags.isChecked()
        d.use_torque = self.chk_disc_tl.isChecked()
        d.use_nonpos = self.chk_nonpos.isChecked()
        d.style = self.cb_disc_style.currentText()
        self._update_disc_summary()
        self.replot()

    # ======================================================================
    # Interaction
    # ======================================================================
    def _nearest(self, event, tol_px: float = 8.0):
        if event.inaxes is None:
            return None
        best, bestd = None, tol_px
        panel = getattr(event.inaxes, "_rheo_panel", None)
        for h in self.hits:            # left and right axes of the hovered panel
            if getattr(h["ax"], "_rheo_panel", -1) != panel or len(h["x"]) == 0:
                continue
            with np.errstate(invalid="ignore", divide="ignore"):
                pts = h["ax"].transData.transform(np.column_stack([h["x"], h["y"]]))
            d = np.hypot(pts[:, 0] - event.x, pts[:, 1] - event.y)
            d[~np.isfinite(d)] = np.inf
            i = int(np.argmin(d))
            if d[i] < bestd:
                best, bestd = (h, i), d[i]
        return best

    def _point_text(self, h, i) -> str:
        s = h["series"]
        step = int(h["steps"][i])
        row = s.meas.step_row(step)
        sp = self.subplots[h["ax"]._rheo_panel]
        tip = (f"{s.alias}\n{s.style.name} – {s.meas.point_name(step)}"
               + (" (discarded)" if h["discarded"] else "") + "\n"
               f"{Q.display_name(sp.x, self.units)} = {h['x'][i]:.4g}\n"
               f"{Q.display_name(h['ycol'], self.units)} = {h['y'][i]:.4g}"
               + ("  (right axis)" if h.get("side") == "right" else ""))
        tq = row.get("torque [N.m]", np.nan)
        if pd.notna(tq):
            derived = " (from σ)" if getattr(s.meas, "torque_derived", False) else ""
            tip += (f"\ntorque = {tq * Q.si_to_display('torque', self.units):.3g} "
                    f"{self.units['torque']}{derived}")
        if row.get("flags", ""):
            tip += f"\nflags: {row['flags']}"
        return tip

    def _on_hover(self, event):
        hit = self._nearest(event)
        self.canvas.setToolTip("" if hit is None else self._point_text(*hit))

    def _on_click(self, event):
        if event.button != 1 or self.toolbar.mode or event.inaxes is None:
            return
        hit = self._nearest(event)
        if hit is None:
            # select the clicked panel as active subplot
            i = getattr(event.inaxes, "_rheo_panel", -1)
            if 0 <= i < len(self.subplots) and i != self.active:
                self._set_active(i)
            return
        h, i = hit
        s = h["series"]
        step = int(h["steps"][i])
        if not s.meas.has_raw:
            self.statusBar().showMessage(
                self._point_text(h, i).replace("\n", "  |  ")
                + "   (TRIOS exports contain no raw acquisition)", 10000)
            return
        ctrl = event.key in ("control", "ctrl") or bool(
            event.guiEvent is not None and event.guiEvent.modifiers() & Qt.ControlModifier)
        self.raw_windows = [w for w in self.raw_windows if w.isVisible()]
        label = f"{s.style.name}"
        if ctrl and self.raw_windows:
            self.raw_windows[-1].add_step(step, label, s.meas)
            self.raw_windows[-1].raise_()
        else:
            w = RawDataWindow(s.meas)
            w.add_step(step, label, s.meas)
            w.show()
            self.raw_windows.append(w)

    # ======================================================================
    # TRIOS utilities
    # ======================================================================
    def split_trios_dialog(self):
        """One clean tab-separated file per [step] block (replaces the MATLAB
        Data_extraction_TRIOS script)."""
        files, _ = QFileDialog.getOpenFileNames(
            self, "TRIOS text export(s) to split", self.settings.value("last_dir", ""),
            TRIOS_FILTER)
        if not files:
            return
        written, errors = [], []
        for f in files:
            try:
                written += TriosMeasurement(f).export_steps()
            except Exception as e:  # noqa: BLE001
                errors.append(f"{os.path.basename(f)}: {e}")
        msg = f"{len(written)} step file(s) written next to the export(s):\n\n" + \
              "\n".join(os.path.basename(w) for w in written[:30])
        if len(written) > 30:
            msg += "\n…"
        if errors:
            msg += "\n\nErrors:\n" + "\n".join(errors)
        QMessageBox.information(self, "Split TRIOS export", msg)

    # ======================================================================
    # Export
    # ======================================================================
    def _default_dir(self):
        d = self.settings.value("export_dir", "")
        if d:
            return d
        return next((t["meas"].folder for t in self.tests.values()), "")

    def export_figure(self):
        if not self.series:
            return
        L = self.layout_spec
        name = f"Fig_{self.cb_format.currentText()}.svg"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export figure", os.path.join(self._default_dir(), name),
            "SVG (*.svg);;PDF (*.pdf);;PNG (*.png);;EPS (*.eps);;TIFF (*.tif)")
        if not path:
            return
        self.settings.setValue("export_dir", os.path.dirname(path))
        fig = Figure(figsize=(L.Lx / PX_PER_INCH, L.Ly / PX_PER_INCH))
        draw_figure(fig, self.series, self.subplots, L, self.discard, self.torque,
                    self.units, order=self.order, scales=self.scales)
        # no bbox_inches='tight': the exported width must stay exactly Lx
        fig.savefig(path, dpi=self.sp_dpi.value())
        self.statusBar().showMessage(
            f"Saved {path}  ({L.Lx * 0.75:.2f} × {L.Ly * 0.75:.2f} pt)", 6000)

    def export_frames(self) -> pd.DataFrame | None:
        used = [k for k in self.order if any(k in sp.series for sp in self.subplots)]
        if not used:
            return None
        frames = []
        for k in used:
            s = self.series[k]
            df = segment_frame(s.meas, s.seg)
            df["discarded"] = discard_mask(df, self.discard, self.torque)
            if not self.chk_export_disc.isChecked():
                df = df[~df["discarded"]]
            drop = ["executed", "flagged"]
            if s.meas.kind == "TRIOS":            # internal running index, no meaning
                drop += ["step", "flags"]
            df = df.drop(columns=[c for c in drop if c in df])
            df = df.dropna(axis=1, how="all")          # TRIOS steps with fewer columns
            for c in df.columns:
                if c in Q.COLUMNS and Q.family(c) != "none":
                    df[c] = df[c] * Q.scale(c, self.units)
            df = df.rename(columns={c: Q.display_name(c, self.units) for c in df.columns
                                    if c in Q.COLUMNS})
            df.insert(0, "legend", legend_label(s, self.layout_spec.legend_mode))
            df.insert(0, "series", s.style.name)
            df.insert(0, "test", s.alias)
            frames.append(df)
        return pd.concat(frames, ignore_index=True)

    def export_data(self):
        out = self.export_frames()
        if out is None:
            return
        path, filt = QFileDialog.getSaveFileName(
            self, "Export data", os.path.join(self._default_dir(), "RheoData_series.csv"),
            "CSV, comma-separated (*.csv);;Text, tab-separated (*.txt);;"
            "CSV, semicolon + decimal comma (Excel FR) (*.csv)")
        if not path:
            return
        self.settings.setValue("export_dir", os.path.dirname(path))
        if filt.startswith("Text"):
            out.to_csv(path, sep="\t", index=False, encoding="utf-8-sig")
        elif "semicolon" in filt:
            out.to_csv(path, sep=";", decimal=",", index=False, encoding="utf-8-sig")
        else:
            out.to_csv(path, index=False, encoding="utf-8-sig")
        self.statusBar().showMessage(f"Data saved: {path}", 5000)

    def _update_matlab_button(self):
        ok = ME.trios_only(self.series, self.subplots[:self.layout_spec.rows *
                                                       self.layout_spec.cols])
        self.b_matlab.setEnabled(ok)
        self.lbl_matlab.setText("" if ok else "TRIOS data only (uses import_trios.m)")

    def export_matlab(self):
        n = self.layout_spec.rows * self.layout_spec.cols
        if not ME.trios_only(self.series, self.subplots[:n]):
            QMessageBox.information(self, "MATLAB script",
                                    "The MATLAB export is available when every plotted series "
                                    "comes from a TRIOS text export (read with import_trios.m).")
            return
        name = f"Fig_{self.cb_format.currentText()}.m"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export MATLAB script", os.path.join(self._default_dir(), name),
            "MATLAB script (*.m)")
        if not path:
            return
        self.settings.setValue("export_dir", os.path.dirname(path))
        try:
            written = ME.write_script(path, self.series, self.subplots, self.layout_spec,
                                      self.discard, self.torque, self.units,
                                      order=self.order, fmt_name=self.cb_format.currentText(),
                                      scales=self.scales)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "MATLAB script", f"Export failed:\n{e}")
            return
        msg = "Written: " + ", ".join(os.path.basename(w) for w in written)
        if os.path.normcase(written[0]) != os.path.normcase(os.path.splitext(path)[0] + ".m"):
            msg += "  (name changed: MATLAB script names must be valid identifiers)"
        if len(written) == 1 and not os.path.exists(
                os.path.join(os.path.dirname(written[0]), "import_trios.m")):
            msg += "  – put import_trios.m on the MATLAB path"
        self.statusBar().showMessage(msg, 10000)
