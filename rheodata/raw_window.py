"""Raw-data window: plots the 1 kHz acquisition of one or several steps
(Rheonova only; TRIOS exports contain no raw acquisition)."""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox,
    QLabel, QMainWindow, QPushButton, QSplitter, QTextEdit, QVBoxLayout, QWidget,
    QApplication,
)

from .rheonova_io import Measurement, sliding_slope
from .styles import PALETTE

# panel id -> (label, y-axis label)
PANELS = {
    "motor": ("Motor angular position", r"Motor angle $\theta_m$ (rad)"),
    "sensor": ("Torque-sensor angular position", r"Sensor angle $\theta_s$ (rad)"),
    "omega": ("Angular speed dθm/dt (derived)", r"$\Omega$ (rad s$^{-1}$)"),
    "gdot": ("Shear rate (derived)", r"$\dot{\gamma}$ (s$^{-1}$)"),
    "strain": ("Strain γ(t) (derived)", r"$\gamma$ (%)"),
    "stress": ("Stress σ(t) (derived from sensor)", r"$\sigma$ (Pa)"),
    "temp": ("Temperature", r"$T$ (°C)"),
}
DEFAULT_PANELS = ("motor", "sensor", "gdot")
DEFAULT_PANELS_OSC = ("motor", "sensor", "strain", "stress")

# summary columns listed in the step information
INFO_COLUMNS = ("expected speed [rad/s]", "actual speed [rad/s]", "shear rate [/s]",
                "stress [Pa]", "viscosity [Pa.s]",
                "imposed frequency [Hz]", "frequency [Hz]",
                "imposed displacement amplitude [rad]", "strain amplitude [%]",
                "stress amplitude [Pa]", "storage modulus [Pa]", "loss modulus [Pa]",
                "tan delta [-]", "torque [N.m]", "signal/noise [-]",
                "actual duration [ms]", "duration [ms]")


class RawDataWindow(QMainWindow):
    def __init__(self, meas: Measurement | None = None, parent=None):
        super().__init__(None)   # independent top-level window
        self.meas = meas
        # entries: (measurement, step, label)
        self.steps: list[tuple[Measurement, int, str]] = []
        self.resize(1100, 800)
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        ctrl = QWidget()
        cl = QVBoxLayout(ctrl)

        g = QGroupBox("Panels")
        gl = QVBoxLayout(g)
        self.chk_panels = {}
        for k, (lab, _) in PANELS.items():
            c = QCheckBox(lab)
            c.setChecked(k in DEFAULT_PANELS)
            c.toggled.connect(self.replot)
            gl.addWidget(c)
            self.chk_panels[k] = c
        self.chk_panels["strain"].setToolTip(
            "γ = (θm − θs)·γ/θ, centred on its mean for oscillation steps (relative to the "
            "step start otherwise). γ/θ is deduced from the summary (strain / deformation "
            "amplitude, or shear rate / angular speed).")
        self.chk_panels["stress"].setToolTip(
            "σ = k·(θs − ⟨θs⟩)·σ/M, with the sensor torsion constant k = torque / sensor "
            "amplitude and σ/M deduced from the summary (oscillation tests only). Raw sensor "
            "signal: no inertia correction, so at high frequency its amplitude can differ "
            "from the easyRheo value.")
        cl.addWidget(g)

        g = QGroupBox("Options")
        gl = QGridLayout(g)
        gl.addWidget(QLabel("Derivative window"), 0, 0)
        self.sp_win = QDoubleSpinBox()
        self.sp_win.setRange(1, 100000); self.sp_win.setValue(200)
        self.sp_win.setDecimals(0); self.sp_win.setSuffix(" ms")
        self.sp_win.setToolTip("Width of the centred moving linear fit used to "
                               "differentiate the motor angle (encoder is quantised).")
        self.sp_win.editingFinished.connect(self.replot)
        gl.addWidget(self.sp_win, 0, 1)
        self.chk_ref = QCheckBox("Reference lines (summary / log values)")
        self.chk_ref.setChecked(True)
        self.chk_ref.toggled.connect(self.replot)
        gl.addWidget(self.chk_ref, 1, 0, 1, 2)
        self.chk_window = QCheckBox("Shade averaging window (assumed: last N samples)")
        self.chk_window.setToolTip(
            "N = 'Num. samples treated' from measurement.log. easyRheo does not "
            "state which samples are averaged; the last N are assumed here.")
        self.chk_window.toggled.connect(self.replot)
        gl.addWidget(self.chk_window, 2, 0, 1, 2)
        self.chk_offset = QCheckBox("Motor angle relative to step start")
        self.chk_offset.setChecked(True)
        self.chk_offset.toggled.connect(self.replot)
        gl.addWidget(self.chk_offset, 3, 0, 1, 2)
        self.chk_fit = QCheckBox("Overlay first-harmonic fit (γ, σ; oscillation)")
        self.chk_fit.setChecked(True)
        self.chk_fit.setToolTip(
            "Least-squares sine at the measured frequency (summary), fitted over the "
            "whole step. Separates the response from the torque-sensor resonance.")
        self.chk_fit.toggled.connect(self.replot)
        gl.addWidget(self.chk_fit, 4, 0, 1, 2)
        cl.addWidget(g)

        b = QPushButton("Export raw data (CSV)…"); b.clicked.connect(self.export_raw)
        cl.addWidget(b)
        b = QPushButton("Export figure…"); b.clicked.connect(self.export_fig)
        cl.addWidget(b)

        self.info = QTextEdit(); self.info.setReadOnly(True)
        cl.addWidget(QLabel("Step information"))
        cl.addWidget(self.info, 1)

        self.fig = Figure(layout="constrained")
        self.canvas = FigureCanvas(self.fig)
        self.toolbar = NavigationToolbar(self.canvas, self)
        right = QWidget(); rv = QVBoxLayout(right)
        rv.addWidget(self.toolbar); rv.addWidget(self.canvas, 1)

        split = QSplitter()
        split.addWidget(ctrl); split.addWidget(right)
        split.setSizes([330, 800])
        self.setCentralWidget(split)

    # --------------------------------------------------------------- data
    def add_step(self, step: int, seg_label: str, meas: Measurement | None = None):
        meas = meas or self.meas
        if any(m is meas and s == step for m, s, _ in self.steps):
            return
        if not os.path.exists(meas.raw_path(step)):
            self.info.append(f"<b>Raw file for step {step} not found.</b>")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            meas.read_raw(step)
        finally:
            QApplication.restoreOverrideCursor()
        if not self.steps and self._is_osc(meas, step):     # first step: suitable panels
            for k, c in self.chk_panels.items():
                c.blockSignals(True)
                c.setChecked(k in DEFAULT_PANELS_OSC)
                c.blockSignals(False)
        self.meas = self.meas or meas
        self.steps.append((meas, step, seg_label))
        names = ", ".join(self._tag(m, s) for m, s, _ in self.steps)
        self.setWindowTitle(f"Raw data – {names}")
        self._update_info()
        self.replot()

    @staticmethod
    def _is_osc(meas: Measurement, step: int) -> bool:
        r = meas.step_row(step)
        f = r.get("imposed frequency [Hz]", r.get("frequency [Hz]", np.nan))
        return pd.notna(f) and f > 0

    def _tag(self, meas: Measurement, step: int) -> str:
        """Short name of a step; prefixed by the test when several tests are open."""
        if len({id(m) for m, _, _ in self.steps}) > 1:
            return f"{meas.alias} – step {step}"
        return f"step {step}"

    def _derived(self, meas: Measurement, step: int) -> pd.DataFrame:
        df = meas.read_raw(step)
        t = df.iloc[:, 0].to_numpy(float)
        th = df.iloc[:, 1].to_numpy(float)
        ths = df.iloc[:, 2].to_numpy(float)
        om = sliding_slope(t, th, self.sp_win.value() / 1000.0)
        osc = self._is_osc(meas, step)
        gpo = getattr(meas, "gamma_per_omega", np.nan)
        defo = th - ths
        defo = defo - (np.nanmean(defo) if osc else defo[0]) if len(defo) else defo
        k = getattr(meas, "torque_per_sensor_angle", np.nan)
        spt = getattr(meas, "stress_per_torque", np.nan)
        stress = ((ths - np.nanmean(ths)) * k * spt if osc and len(ths)
                  else np.full(len(t), np.nan))
        out = pd.DataFrame({
            "time [s]": t,
            "motor angle [rad]": th,
            "sensor angle [rad]": ths,
            "temperature [°C]": df.iloc[:, 3].to_numpy(float) if df.shape[1] > 3 else np.nan,
            "angular speed (derived) [rad/s]": om,
            "shear rate (derived) [/s]": om * gpo,
            "strain (derived) [%]": defo * gpo * 100.0,
            "stress (derived) [Pa]": stress,
        })
        return out

    @staticmethod
    def harmonic_fit(t: np.ndarray, y: np.ndarray, f: float):
        """First-harmonic least-squares fit y ≈ a·sin(ωt) + b·cos(ωt) + c.
        Returns (fitted curve, amplitude) or (None, nan)."""
        ok = np.isfinite(t) & np.isfinite(y)
        if not (np.isfinite(f) and f > 0) or ok.sum() < 10:
            return None, np.nan
        w = 2 * np.pi * f
        A = np.column_stack([np.sin(w * t), np.cos(w * t), np.ones_like(t)])
        p = np.linalg.lstsq(A[ok], y[ok], rcond=None)[0]
        return A @ p, float(np.hypot(p[0], p[1]))

    def _update_info(self):
        lines = []
        for meas, step, lab in self.steps:
            r = meas.step_row(step)
            lg = meas.log.get(step, {})
            lines.append(f"<b>{meas.alias} – step {step}</b> – {lab}")
            for c in INFO_COLUMNS:
                if c in r.index and pd.notna(r[c]):
                    lines.append(f"&nbsp;&nbsp;{c}: {r[c]:.5g}")
            for key, name, unit in (("num_samples", "samples averaged (log)", ""),
                                    ("average_angle", "average angle (log)", " rad"),
                                    ("angle_correction", "angle correction (log)", " rad"),
                                    ("phase_rad", "phase (log)", " rad"),
                                    ("deformation_amplitude", "deformation amplitude (log)",
                                     " rad"),
                                    ("corrected_gap_mm", "corrected gap (log)", " mm"),
                                    ("quality_factor_pct", "acquisition quality (log)", " %")):
                if key in lg:
                    lines.append(f"&nbsp;&nbsp;{name}: {lg[key]:.5g}{unit}")
            if r["flags"]:
                lines.append(f"&nbsp;&nbsp;<span style='color:red'>flags: {r['flags']}</span>")
            for w in lg.get("warnings", []):
                lines.append(f"&nbsp;&nbsp;<span style='color:#c60'>⚠ {w}</span>")
            lines.append("")
        self.info.setHtml("<br>".join(lines))

    # --------------------------------------------------------------- plot
    def replot(self, *_):
        self.fig.clear()
        panels = [k for k, c in self.chk_panels.items() if c.isChecked()]
        if not panels or not self.steps:
            self.canvas.draw_idle()
            return
        axes = self.fig.subplots(len(panels), 1, sharex=True, squeeze=False)[:, 0]
        multi = len(self.steps) > 1
        for j, (meas, step, lab) in enumerate(self.steps):
            col = PALETTE[j % len(PALETTE)] if multi else "k"
            d = self._derived(meas, step)
            r = meas.step_row(step)
            lg = meas.log.get(step, {})
            t = d["time [s]"].to_numpy()
            series = {
                "motor": d["motor angle [rad]"].to_numpy()
                         - (d["motor angle [rad]"].iloc[0] if self.chk_offset.isChecked() else 0),
                "sensor": d["sensor angle [rad]"].to_numpy(),
                "omega": d["angular speed (derived) [rad/s]"].to_numpy(),
                "gdot": d["shear rate (derived) [/s]"].to_numpy(),
                "strain": d["strain (derived) [%]"].to_numpy(),
                "stress": d["stress (derived) [Pa]"].to_numpy(),
                "temp": d["temperature [°C]"].to_numpy(),
            }
            g0 = r.get("strain amplitude [%]", np.nan)
            s0 = r.get("stress amplitude [Pa]", np.nan)
            # (value, legend name, line style)
            refs = {
                "omega": [(r.get("actual speed [rad/s]"), "actual speed", "--"),
                          (r.get("expected speed [rad/s]"), "imposed speed", ":")],
                "gdot": [(r.get("shear rate [/s]"), "summary shear rate", "--")],
                "sensor": [(lg.get("average_angle"), "average angle (log)", "--"),
                           (lg.get("angle_correction"), "angle correction (log)", ":")],
                "strain": [(g0, "± summary strain amplitude", "--"), (-g0, None, "--")],
                "stress": [(s0, "± summary stress amplitude", "--"), (-s0, None, "--")],
                "temp": [(r.get("temperature [°C]"), "summary temperature", "--")],
            }
            for ax, k in zip(axes, panels):
                ax.plot(t, series[k], color=col, lw=0.8,
                        label=self._tag(meas, step) if multi else None)
                if k in ("strain", "stress") and self.chk_fit.isChecked() \
                        and self._is_osc(meas, step):
                    fit, a = self.harmonic_fit(t, series[k], r.get("frequency [Hz]", np.nan))
                    if fit is not None:
                        unit = "%" if k == "strain" else "Pa"
                        ax.plot(t, fit, color=col if multi else "tab:blue", lw=1.4,
                                label=None if multi else f"first harmonic, amplitude {a:.3g} {unit}")
                if self.chk_ref.isChecked():
                    for val, name, ls in refs.get(k, []):
                        if val is not None and np.isfinite(val):
                            ax.axhline(val, color=col if multi else "tab:red", ls=ls, lw=1,
                                       label=None if (multi or name is None) else name)
                if self.chk_window.isChecked() and "num_samples" in lg and len(t):
                    n = int(lg["num_samples"])
                    if 0 < n <= len(t):
                        ax.axvspan(t[-n], t[-1], color=col if multi else "tab:blue",
                                   alpha=0.08, lw=0)
        for ax, k in zip(axes, panels):
            ax.set_ylabel(PANELS[k][1])
            if ax.get_legend_handles_labels()[0]:
                ax.legend(fontsize=8, frameon=False, loc="best")
        if self.chk_offset.isChecked() and "motor" in panels:
            axes[panels.index("motor")].set_ylabel(r"$\theta_m-\theta_m(0)$ (rad)")
        axes[-1].set_xlabel("Time within step (s)")
        if not multi:
            meas, step, lab = self.steps[0]
            axes[0].set_title(f"{meas.alias} – step {step} – {lab}", fontsize=10)
        self.canvas.draw_idle()

    # ------------------------------------------------------------- export
    def export_raw(self):
        if not self.steps:
            return
        frames = []
        for meas, step, lab in self.steps:
            d = self._derived(meas, step)
            d.insert(0, "step", step)
            d.insert(0, "test", meas.alias)
            frames.append(d)
        out = pd.concat(frames, ignore_index=True)
        names = "_".join(f"{s:03d}" for _, s, _ in self.steps)
        start = os.path.join(self.meas.folder, f"{self.meas.name}_raw_step{names}.csv")
        path, filt = QFileDialog.getSaveFileName(
            self, "Export raw data", start,
            "CSV, comma-separated (*.csv);;Text, tab-separated (*.txt)")
        if path:
            out.to_csv(path, sep="\t" if filt.startswith("Text") else ",", index=False)

    def export_fig(self):
        if not self.steps:
            return
        names = "_".join(f"{s:03d}" for _, s, _ in self.steps)
        start = os.path.join(self.meas.folder, f"{self.meas.name}_raw_step{names}.png")
        path, _ = QFileDialog.getSaveFileName(
            self, "Export figure", start, "PNG (*.png);;PDF (*.pdf);;SVG (*.svg)")
        if path:
            self.fig.savefig(path, dpi=300, bbox_inches="tight")
