"""
Readers for Rheonova / easyRheo measurement folders.

A measurement folder contains:
    all_steps_<id>.csv   one summary line per step (averaged values)
    add_data_<id>.csv    measurement metadata (key;value)
    measurement.log      easyRheo log (per-step details, warnings)
    stepNNN.csv          raw 1 kHz acquisition for each step

All files are ';'-separated and latin-1 encoded.
"""
from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

ENCODING = "latin-1"

# Flag columns of all_steps: any non-empty cell marks the point as discarded
FLAG_COLUMNS = ["motor error", "coder error", "temp. error", "stop",
                "comput. error", "artefacts"]


def _clean_col(c: str) -> str:
    """Normalise header text (degree sign is often mangled)."""
    c = c.strip().replace("�", "°").replace("Â°", "°")
    return c


# --------------------------------------------------------------------------
# Summary / metadata / log
# --------------------------------------------------------------------------
def read_metadata(path: str) -> dict:
    meta = {}
    with open(path, encoding=ENCODING) as f:
        for line in f:
            parts = line.rstrip("\n").split(";")
            if parts and parts[0]:
                meta[_clean_col(parts[0])] = ";".join(p for p in parts[1:] if p)
    return meta


def read_summary(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, sep=";", encoding=ENCODING, dtype=str,
                     keep_default_na=False)
    df.columns = [_clean_col(c) for c in df.columns]
    flag_cols = [c for c in FLAG_COLUMNS if c in df.columns]
    for c in df.columns:
        if c in flag_cols or c in ("test type", "step type"):
            continue
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["step"] = df["step"].astype(int)

    # Human-readable list of flags raised for each step
    def _flags(row):
        return " | ".join(f"{c}: {row[c]}" for c in flag_cols if str(row[c]).strip())
    df["flags"] = df.apply(_flags, axis=1) if flag_cols else ""
    df["flagged"] = df["flags"].str.len() > 0
    df = df.drop(columns=flag_cols)

    # Derived quantities useful for plotting
    if "actual duration [ms]" in df.columns:
        df["executed"] = df["actual duration [ms]"] > 0
        t_end = df["actual duration [ms]"].fillna(0).cumsum() / 1000.0
        df["time (end of step) [s]"] = t_end
    else:
        df["executed"] = True
    if "torque [N.m]" in df.columns:
        df["|torque| [N.m]"] = df["torque [N.m]"].abs()
    return df


def read_log(path: str) -> dict[int, dict]:
    """Parse the per-step blocks of measurement.log.

    Returns {step: {"num_samples":…, "average_angle":…, "angle_correction":…,
                    "ramp_duration_s":…, "warnings":[…]}}
    """
    out: dict[int, dict] = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding=ENCODING) as f:
        txt = f.read()
    parts = re.split(r"\tStep (\d+)\s*\n", txt)
    num = r"([-+\d.eE]+)"
    for i in range(1, len(parts), 2):
        step = int(parts[i])
        block = parts[i + 1]
        d: dict = {"warnings": []}
        for key, pat in [("num_samples", r"Num\. samples treated:\s+" + num),
                         ("average_angle", r"Average angle:\s+" + num),
                         ("angle_correction", r"Angle correction:\s+" + num),
                         ("ramp_duration_s", r"ramp duration:\s+" + num)]:
            m = re.search(pat, block)
            if m:
                d[key] = float(m.group(1))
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


def segment_protocol(df: pd.DataFrame, speed_col: str = "expected speed [rad/s]",
                     rel_tol: float = 1e-3) -> list[Segment]:
    """Split the step list into blocks separated by rest (zero-speed) steps,
    and classify each block from its imposed speed: constant, increasing or
    decreasing. Steps that were never executed are left out."""
    blocks: list[list[int]] = []
    current: list[int] = []
    for _, r in df.iterrows():
        rest = not (abs(r[speed_col]) > 0)
        if rest:
            if current:
                blocks.append(current)
            current = []
            continue
        if not r.get("executed", True):
            continue
        current.append(int(r["step"]))
    if current:
        blocks.append(current)

    names = {"constant": "Continuous shear",
             "up": "Flow curve (increasing shear rate)",
             "down": "Flow curve (decreasing shear rate)",
             "mixed": "Mixed block"}
    speeds = df.set_index("step")[speed_col]
    segs = []
    for i, steps in enumerate(blocks):
        v = speeds.loc[steps].to_numpy(float)
        if len(v) < 2 or np.all(np.abs(v - v[0]) <= rel_tol * abs(v[0])):
            kind = "constant"
        else:
            dv = np.diff(v)
            if np.all(dv >= -rel_tol * np.abs(v[:-1])):
                kind = "up"
            elif np.all(dv <= rel_tol * np.abs(v[:-1])):
                kind = "down"
            else:
                kind = "mixed"
        key = chr(ord("a") + i) if i < 26 else f"s{i}"
        segs.append(Segment(key, f"{key}. {names[kind]}", kind, steps))
    return segs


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
        self.summary = read_summary(self.summary_path)
        self.log = read_log(os.path.join(folder, "measurement.log"))
        self.segments = segment_protocol(self.summary)
        self._raw_cache: dict[int, pd.DataFrame] = {}

        # Geometry factors deduced from the summary itself (no assumption on
        # geometry): shear rate / angular speed and stress / torque.
        s = self.summary
        ok = (s["actual speed [rad/s]"] != 0) & (s["shear rate [/s]"] != 0)
        self.gamma_per_omega = float(np.median(
            s.loc[ok, "shear rate [/s]"] / s.loc[ok, "actual speed [rad/s]"])) if ok.any() else np.nan
        ok = (s["torque [N.m]"] != 0) & (s["stress [Pa]"] != 0)
        self.stress_per_torque = float(np.median(
            s.loc[ok, "stress [Pa]"] / s.loc[ok, "torque [N.m]"])) if ok.any() else np.nan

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
        return [self.folder, "Rheonova / easyRheo"] + [
            f"{k}: {md[k]}" for k in ("Date - time", "Geometries", "Real gap (mm)",
                                      "Temp. setpoint (°C)", "Test procedure") if k in md]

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
