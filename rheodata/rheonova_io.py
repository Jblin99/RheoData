"""
Readers for Rheonova / easyRheo measurement folders.

A measurement folder contains:
    all_steps_<id>.csv   one summary line per step (averaged values)
    add_data_<id>.csv    measurement metadata (key;value)
    results_<id>.csv     test-level results (oscillation tests; key;value;unit)
    measurement.log      easyRheo log (per-step details, warnings)
    stepNNN.csv          raw 1 kHz acquisition for each step

All files are ';'-separated and latin-1 encoded.

Two kinds of steps are handled, possibly in the same procedure:
  - rotation (flow) steps: expected/actual speed, shear rate, stress, viscosity;
  - oscillation steps (frequency sweep, amplitude sweep, time sweep): imposed
    amplitude and frequency, strain, stress, elastic and viscous moduli.
Oscillation columns are renamed to the canonical names also used by the
TRIOS reader (storage modulus [Pa], strain amplitude [%], ...), so that tests
from both instruments share axes, units and the figure engine.
"""
from __future__ import annotations

import glob
import math
import os
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

ENCODING = "latin-1"

# Flag columns of all_steps: any non-empty cell marks the point as discarded
FLAG_COLUMNS = ["motor error", "coder error", "temp. error", "stop",
                "comput. error", "artefacts"]

# Oscillation summary columns (easyRheo name -> canonical name)
OSC_RENAME = {
    "amplitude [rad]": "imposed displacement amplitude [rad]",
    "frequency [Hz]": "imposed frequency [Hz]",
    "actual frequency [Hz]": "frequency [Hz]",
    "strain [%]": "strain amplitude [%]",
    "stress [Pa]": "stress amplitude [Pa]",
    "elastic modulus [Pa]": "storage modulus [Pa]",
    "viscous modulus [Pa]": "loss modulus [Pa]",
    "tan(delta) [-]": "tan delta [-]",
    "motor [rad]": "motor amplitude [rad]",
    "coder [rad]": "sensor amplitude [rad]",
}
OSC_MARKERS = ("elastic modulus [Pa]", "viscous modulus [Pa]", "actual frequency [Hz]")


def _clean_col(c: str) -> str:
    """Normalise header text (degree sign is often mangled)."""
    c = c.strip().replace("�", "°").replace("Â°", "°")
    return c


def is_oscillation_summary(columns) -> bool:
    return any(c in columns for c in OSC_MARKERS)


# --------------------------------------------------------------------------
# Summary / metadata / results / log
# --------------------------------------------------------------------------
def read_metadata(path: str) -> dict:
    meta = {}
    with open(path, encoding=ENCODING) as f:
        for line in f:
            parts = line.rstrip("\n").split(";")
            if parts and parts[0]:
                meta[_clean_col(parts[0])] = ";".join(p for p in parts[1:] if p)
    return meta


def read_results(path: str) -> list[tuple[str, str, str]]:
    """results_<id>.csv: 'key;value;unit' lines (oscillation tests)."""
    out = []
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding=ENCODING) as f:
        for line in f:
            parts = [p.strip() for p in line.rstrip("\n").split(";")]
            if parts and parts[0]:
                out.append((_clean_col(parts[0]), parts[1] if len(parts) > 1 else "",
                            parts[2] if len(parts) > 2 else ""))
    return out


def _oscillation_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename oscillation columns to canonical names and add derived ones."""
    df = df.rename(columns={k: v for k, v in OSC_RENAME.items() if k in df.columns})
    if "frequency [Hz]" not in df and "imposed frequency [Hz]" in df:
        df["frequency [Hz]"] = df["imposed frequency [Hz]"]
    if "frequency [Hz]" in df:
        df["angular frequency [rad/s]"] = 2 * math.pi * df["frequency [Hz]"]
    if "storage modulus [Pa]" in df and "loss modulus [Pa]" in df:
        g1, g2 = df["storage modulus [Pa]"], df["loss modulus [Pa]"]
        df["complex modulus [Pa]"] = np.hypot(g1, g2)
        df["phase angle [°]"] = np.degrees(np.arctan2(g2, g1))
        if "angular frequency [rad/s]" in df:
            with np.errstate(divide="ignore", invalid="ignore"):
                df["complex viscosity [Pa.s]"] = (df["complex modulus [Pa]"]
                                                  / df["angular frequency [rad/s]"])
    if "motor amplitude [rad]" in df and "sensor amplitude [rad]" in df:
        # deformation amplitude of the sample (= motor - torque sensor, as in the log)
        df["displacement amplitude [rad]"] = (df["motor amplitude [rad]"]
                                              - df["sensor amplitude [rad]"])
    return df


def read_summary(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, sep=";", encoding=ENCODING, dtype=str,
                     keep_default_na=False)
    df.columns = [_clean_col(c) for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]
    flag_cols = [c for c in FLAG_COLUMNS if c in df.columns]
    for c in df.columns:
        if c in flag_cols or c in ("test type", "step type"):
            continue
        df[c] = pd.to_numeric(df[c].str.replace(",", "."), errors="coerce")
    df["step"] = df["step"].astype(int)

    # Human-readable list of flags raised for each step
    def _flags(row):
        return " | ".join(f"{c}: {row[c]}" for c in flag_cols if str(row[c]).strip())
    df["flags"] = df.apply(_flags, axis=1) if flag_cols else ""
    df["flagged"] = df["flags"].str.len() > 0
    df = df.drop(columns=flag_cols)

    if is_oscillation_summary(df.columns):
        df = _oscillation_columns(df)

    # Derived quantities useful for plotting
    if "actual duration [ms]" in df.columns:
        df["executed"] = df["actual duration [ms]"] > 0
        dur = df["actual duration [ms]"]
    else:
        # oscillation summaries only give the set duration; a step that was
        # not run has no result
        res = [c for c in ("storage modulus [Pa]", "stress amplitude [Pa]",
                           "stress [Pa]") if c in df.columns]
        df["executed"] = df[res[0]].notna() if res else True
        dur = df["duration [ms]"].where(df["executed"]) if "duration [ms]" in df else None
    if dur is not None:
        df["time (end of step) [s]"] = dur.fillna(0).cumsum() / 1000.0
    if "torque [N.m]" in df.columns:
        df["|torque| [N.m]"] = df["torque [N.m]"].abs()
    return df


_LOG_FIELDS = [
    ("num_samples", r"Num\. samples treated:"),
    ("average_angle", r"Average angle:"),
    ("angle_correction", r"Angle correction:"),
    ("ramp_duration_s", r"ramp duration:"),
    # oscillation steps
    ("frequency_used_hz", r"Frequency used for calculations:"),
    ("motor_amplitude", r"Motor oscillation amplitude:"),
    ("sensor_amplitude", r"Torque sensor osc\. amplitude:"),
    ("deformation_amplitude", r"Deformation amplitude:"),
    ("phase_rad", r"Phase:"),
    ("corrected_gap_mm", r"Corrected gap:"),
    ("quality_factor_pct", r"Acquisition quality factor:"),
]


def read_log(path: str) -> dict[int, dict]:
    """Parse the per-step blocks of measurement.log.

    Returns {step: {"num_samples":…, "average_angle":…, "angle_correction":…,
                    "ramp_duration_s":…, oscillation fields…, "warnings":[…]}}
    """
    out: dict[int, dict] = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding=ENCODING) as f:
        txt = f.read()
    parts = re.split(r"\tStep (\d+)\s*\n", txt)
    num = r"\s+([-+\d.eE]+)"
    for i in range(1, len(parts), 2):
        step = int(parts[i])
        block = parts[i + 1]
        d: dict = {"warnings": []}
        for key, pat in _LOG_FIELDS:
            m = re.search(pat + num, block)
            if m:
                try:
                    d[key] = float(m.group(1))
                except ValueError:
                    pass
        for line in block.splitlines():
            if line.startswith("WARN"):
                d["warnings"].append(line.split("\t")[-1].strip())
        out[step] = d
    return out


# --------------------------------------------------------------------------
# Segmentation of the protocol
# --------------------------------------------------------------------------
@dataclass
class Segment:
    key: str                    # unique id, e.g. "a"
    label: str                  # e.g. "a. Continuous shear"
    kind: str                   # "constant" | "up" | "down" | "mixed"
    steps: list[int] = field(default_factory=list)


def _trend(v: np.ndarray, rel_tol: float) -> str:
    """constant | up | down | mixed for a list of imposed values."""
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if len(v) < 2 or np.all(np.abs(v - v[0]) <= rel_tol * abs(v[0])):
        return "constant"
    dv = np.diff(v)
    if np.all(dv >= -rel_tol * np.abs(v[:-1])):
        return "up"
    if np.all(dv <= rel_tol * np.abs(v[:-1])):
        return "down"
    return "mixed"


FLOW_NAMES = {"constant": "Continuous shear",
              "up": "Flow curve (increasing shear rate)",
              "down": "Flow curve (decreasing shear rate)",
              "mixed": "Mixed block"}


def _osc_label(df: pd.DataFrame, steps: list[int], rel_tol: float) -> tuple[str, str]:
    """Kind and name of an oscillation block, from its IMPOSED frequency and
    amplitude (clean set values, unlike the measured ones)."""
    rows = df.set_index("step").loc[steps]
    fcol = next((c for c in ("imposed frequency [Hz]", "frequency [Hz]") if c in rows), None)
    acol = next((c for c in ("imposed displacement amplitude [rad]", "strain amplitude [%]")
                 if c in rows), None)
    tf = _trend(rows[fcol].to_numpy(float), rel_tol) if fcol else "constant"
    ta = _trend(rows[acol].to_numpy(float), rel_tol) if acol else "constant"
    if tf in ("up", "down") and ta == "constant":
        return tf, ("Frequency sweep (increasing f)" if tf == "up"
                    else "Frequency sweep (decreasing f)")
    if ta in ("up", "down") and tf == "constant":
        return ta, ("Amplitude sweep (increasing strain)" if ta == "up"
                    else "Amplitude sweep (decreasing strain)")
    if tf == "constant" and ta == "constant":
        return "constant", "Oscillation (time sweep)" if len(steps) > 1 else "Oscillation"
    return "mixed", "Oscillation (mixed block)"


def segment_protocol(df: pd.DataFrame, speed_col: str = "expected speed [rad/s]",
                     rel_tol: float = 1e-3) -> list[Segment]:
    """Split the step list into blocks and classify each block.

    Rotation steps: blocks are separated by rest (zero-speed) steps and
    classified from the imposed speed (constant, increasing, decreasing).
    Oscillation steps (finite imposed frequency): consecutive steps of the same
    test type form one block, classified as frequency sweep, amplitude sweep or
    time sweep from the imposed frequency and amplitude. Steps that were never
    executed are left out."""
    fcol = next((c for c in ("imposed frequency [Hz]", "frequency [Hz]") if c in df), None)
    blocks: list[tuple[str, list[int]]] = []      # (mode, steps)
    mode, current = None, []

    def close():
        nonlocal current
        if current:
            blocks.append((mode, current))
        current = []

    for _, r in df.iterrows():
        f = r[fcol] if fcol else np.nan
        if pd.notna(f) and f > 0:
            m = "osc:" + str(r.get("test type", ""))
        elif speed_col in df and pd.notna(r[speed_col]) and abs(r[speed_col]) > 0:
            m = "flow"
        else:                                      # rest / unknown step: block boundary
            close()
            mode = None
            continue
        if not r.get("executed", True):
            continue
        if m != mode:
            close()
            mode = m
        current.append(int(r["step"]))
    close()

    speeds = df.set_index("step")[speed_col] if speed_col in df else None
    segs = []
    for i, (m, steps) in enumerate(blocks):
        if m == "flow":
            kind = _trend(speeds.loc[steps].to_numpy(float), rel_tol)
            name = FLOW_NAMES[kind]
        else:
            kind, name = _osc_label(df, steps, rel_tol)
        key = chr(ord("a") + i) if i < 26 else f"s{i}"
        segs.append(Segment(key, f"{key}. {name}", kind, steps))
    return segs


def _median_ratio(num: pd.Series, den: pd.Series) -> float:
    ok = (num != 0) & (den != 0) & num.notna() & den.notna()
    if not ok.any():
        return np.nan
    r = (num[ok] / den[ok]).to_numpy(float)
    r = r[np.isfinite(r)]
    return float(np.median(r)) if len(r) else np.nan


# --------------------------------------------------------------------------
# Measurement container
# --------------------------------------------------------------------------
class Measurement:
    kind = "Rheonova"
    has_raw = True

    def __init__(self, folder: str):
        self.folder = folder
        self.source = os.path.normpath(folder)
        summ = glob.glob(os.path.join(folder, "all_steps_*.csv"))
        if not summ:
            raise FileNotFoundError("No all_steps_*.csv file in this folder.")
        self.summary_path = summ[0]
        self.name = os.path.basename(self.summary_path)[len("all_steps_"):-4]
        meta = glob.glob(os.path.join(folder, "add_data_*.csv"))
        self.metadata = read_metadata(meta[0]) if meta else {}
        self.alias = self.metadata.get("Measure ID", self.name)
        res = glob.glob(os.path.join(folder, "results_*.csv"))
        self.results = read_results(res[0]) if res else []
        self.summary = read_summary(self.summary_path)
        self.oscillation = is_oscillation_summary(self.summary.columns) or \
            "storage modulus [Pa]" in self.summary.columns
        self.log = read_log(os.path.join(folder, "measurement.log"))
        if "displacement amplitude [rad]" in self.summary:
            # easyRheo's own deformation amplitude (phase-aware) when logged
            logged = self.summary["step"].map(
                lambda k: self.log.get(k, {}).get("deformation_amplitude", np.nan))
            self.summary["displacement amplitude [rad]"] = logged.fillna(
                self.summary["displacement amplitude [rad]"])
        self.segments = segment_protocol(self.summary)
        if not self.segments:
            raise ValueError("No executed step found in all_steps file.")
        self._raw_cache: dict[int, pd.DataFrame] = {}

        # Geometry factors deduced from the summary itself (no assumption on
        # geometry). gamma_per_omega = shear rate / angular speed, which is
        # also strain / angle (γ̇/Ω = γ/θ, e.g. R/h for parallel plates);
        # stress_per_torque = σ/M.
        s = self.summary
        self.gamma_per_omega = np.nan
        if "shear rate [/s]" in s and "actual speed [rad/s]" in s:
            self.gamma_per_omega = _median_ratio(s["shear rate [/s]"],
                                                 s["actual speed [rad/s]"])
        if not np.isfinite(self.gamma_per_omega) and "strain amplitude [%]" in s:
            ang = next((c for c in ("displacement amplitude [rad]", "motor amplitude [rad]",
                                    "imposed displacement amplitude [rad]") if c in s), None)
            if ang:
                self.gamma_per_omega = _median_ratio(s["strain amplitude [%]"] / 100.0, s[ang])
        self.stress_per_torque = np.nan
        if "torque [N.m]" in s:
            stress = next((c for c in ("stress [Pa]", "stress amplitude [Pa]") if c in s), None)
            if stress:
                self.stress_per_torque = _median_ratio(s[stress], s["torque [N.m]"])
        # torsion constant of the torque sensor: torque / sensor angle
        self.torque_per_sensor_angle = (
            _median_ratio(s["torque [N.m]"], s["sensor amplitude [rad]"])
            if "torque [N.m]" in s and "sensor amplitude [rad]" in s else np.nan)

    def numeric_columns(self) -> list[str]:
        cols = [c for c in self.summary.columns
                if pd.api.types.is_numeric_dtype(self.summary[c])
                and c not in ("flagged", "executed")]
        return cols

    def step_row(self, step: int) -> pd.Series:
        return self.summary.set_index("step").loc[step]

    def point_name(self, step: int) -> str:
        return f"step {step}"

    def info_lines(self) -> list[str]:
        md = self.metadata
        out = [self.folder, "Rheonova / easyRheo"
               + (" – oscillation" if self.oscillation else "")]
        out += [f"{k}: {md[k]}" for k in ("Date - time", "Geometries", "Real gap (mm)",
                                          "Temp. setpoint (°C)", "Test procedure") if k in md]
        gaps = sorted({v["corrected_gap_mm"] for v in self.log.values()
                       if "corrected_gap_mm" in v})
        if gaps:
            out.append("Corrected gap (log): " + ", ".join(f"{g:g}" for g in gaps) + " mm")
        out += [f"{k}: {v} {u}".rstrip() for k, v, u in self.results]
        return out

    def segment_tooltip(self, seg: Segment) -> str:
        return f"steps {seg.steps[0]}–{seg.steps[-1]}"

    def raw_path(self, step: int) -> str:
        return os.path.join(self.folder, f"step{step:03d}.csv")

    def read_raw(self, step: int) -> pd.DataFrame:
        if step in self._raw_cache:
            return self._raw_cache[step]
        df = read_raw_step(self.raw_path(step))
        # Derived signals
        t = df.iloc[:, 0].to_numpy(float)
        df.attrs["dt"] = float(np.median(np.diff(t))) if len(t) > 1 else 1e-3
        self._raw_cache[step] = df
        if len(self._raw_cache) > 12:          # keep memory reasonable
            self._raw_cache.pop(next(iter(self._raw_cache)))
        return df


def read_raw_step(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, sep=";", encoding=ENCODING, comment="#")
    df.columns = [_clean_col(c) for c in df.columns]
    return df.apply(pd.to_numeric, errors="coerce")


def sliding_slope(t: np.ndarray, y: np.ndarray, window_s: float) -> np.ndarray:
    """Local derivative dy/dt from a centred moving least-squares fit over
    `window_s` seconds. Robust to the angular-encoder quantisation."""
    n = len(t)
    if n < 3:
        return np.full(n, np.nan)
    dt = np.median(np.diff(t))
    w = max(3, int(round(window_s / dt)) | 1)   # odd number of samples
    if w >= n:
        w = n - 1 if (n - 1) % 2 else n - 2
    h = w // 2
    # cumulative sums for O(n) moving regression
    c1 = np.concatenate([[0], np.cumsum(t)])
    c2 = np.concatenate([[0], np.cumsum(y)])
    c3 = np.concatenate([[0], np.cumsum(t * t)])
    c4 = np.concatenate([[0], np.cumsum(t * y)])
    out = np.full(n, np.nan)
    i = np.arange(h, n - h)
    a, b = i - h, i + h + 1
    m = w
    st, sy = c1[b] - c1[a], c2[b] - c2[a]
    stt, sty = c3[b] - c3[a], c4[b] - c4[a]
    den = m * stt - st * st
    with np.errstate(invalid="ignore", divide="ignore"):
        out[i] = (m * sty - st * sy) / den
    return out
