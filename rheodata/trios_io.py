"""
Reader for TA Instruments TRIOS text exports (ARES-G3, DHR, ...).

TRIOS "Export > Text file" with all steps in a single file produces:

    Filename            <name>
    Instrument name     Ares G3 SN#...
    Operator / rundate / Sample name / Geometry name
    Procedure name      <step 1>
                        <step 2> ...          (continuation lines start with a tab)
    proceduresegments   Step Rate Test#Flow Sweep Test#...
    [step]
    Sweep - 1                                  (step title, " - n" = procedure step n)
    Step time   Stress   Shear rate ...        (column names, tab-separated)
    s           Pa       1/s        ...        (units)
    12.0000     1.36e-3  0.100001   ...        (data)
    <blank line>
    [step]
    ...

The proprietary binary .tri file cannot be read; export it to text from TRIOS.

Each [step] block becomes one protocol segment (series). Values are converted
to the canonical columns used by the Rheonova reader (stress [Pa], torque [N.m],
...), so that tests from both instruments share the same axes, units and
figure engine. Columns with no canonical equivalent are kept as "Name [unit]".
"""
from __future__ import annotations

import codecs
import math
import os
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .rheonova_io import Segment

# --------------------------------------------------------------------------
# Units: unit string -> (dimension, factor to SI)
# --------------------------------------------------------------------------
_G = 9.80665
UNIT_SI: dict[str, tuple[str, float]] = {
    "Pa": ("stress", 1.0), "kPa": ("stress", 1e3), "MPa": ("stress", 1e6),
    "GPa": ("stress", 1e9), "mPa": ("stress", 1e-3), "dyn/cm²": ("stress", 0.1),
    "dyn/cm2": ("stress", 0.1),
    "Pa.s": ("viscosity", 1.0), "mPa.s": ("viscosity", 1e-3), "kPa.s": ("viscosity", 1e3),
    "cP": ("viscosity", 1e-3), "P": ("viscosity", 0.1),
    "N.m": ("torque", 1.0), "mN.m": ("torque", 1e-3), "µN.m": ("torque", 1e-6),
    "nN.m": ("torque", 1e-9), "g.cm": ("torque", _G * 1e-5),
    "N": ("force", 1.0), "mN": ("force", 1e-3), "µN": ("force", 1e-6),
    "g": ("force", _G * 1e-3), "gf": ("force", _G * 1e-3),
    "s": ("time", 1.0), "ms": ("time", 1e-3), "min": ("time", 60.0), "h": ("time", 3600.0),
    "1/s": ("rate", 1.0),
    "rad/s": ("angvel", 1.0), "rpm": ("angvel", 2 * math.pi / 60),
    "Hz": ("freq", 1.0),
    "%": ("dimless", 1e-2), "": ("dimless", 1.0), "-": ("dimless", 1.0),
    "°C": ("temp", 1.0),
    "m": ("length", 1.0), "mm": ("length", 1e-3), "µm": ("length", 1e-6),
    "rad": ("angle", 1.0), "mrad": ("angle", 1e-3), "µrad": ("angle", 1e-6),
    "°": ("angle", math.pi / 180), "deg": ("angle", math.pi / 180),
    "Pa.s²": ("psi", 1.0),
}


def _norm_unit(u: str) -> str:
    u = u.strip().replace("·", ".").replace("μ", "µ").replace("µ", "µ")
    u = u.replace("s^-1", "1/s").replace("s-1", "1/s").replace("s⁻¹", "1/s")
    u = u.replace("Pa.s^2", "Pa.s²").replace("Pa.s2", "Pa.s²")
    return u


# TRIOS column name (lower case) -> (canonical column, canonical unit)
CANONICAL: dict[str, tuple[str, str]] = {
    "step time": ("time in segment [s]", "s"),
    "time": ("time [s]", "s"),
    "shear rate": ("shear rate [/s]", "1/s"),
    "stress": ("stress [Pa]", "Pa"),
    "viscosity": ("viscosity [Pa.s]", "Pa.s"),
    "torque": ("torque [N.m]", "N.m"),
    "velocity": ("actual speed [rad/s]", "rad/s"),
    "temperature": ("temperature [°C]", "°C"),
    "strain": ("strain [%]", "%"),
    "normal force": ("normal force [N]", "N"),
    "axial force": ("normal force [N]", "N"),
    "normal stress coefficient": ("normal stress coefficient [Pa.s²]", "Pa.s²"),
    "normal stress difference": ("N1 [Pa]", "Pa"),
    "first normal stress difference": ("N1 [Pa]", "Pa"),
    "gap": ("gap [mm]", "mm"),
    "storage modulus": ("storage modulus [Pa]", "Pa"),
    "loss modulus": ("loss modulus [Pa]", "Pa"),
    "complex modulus": ("complex modulus [Pa]", "Pa"),
    "complex viscosity": ("complex viscosity [Pa.s]", "Pa.s"),
    "tan(delta)": ("tan delta [-]", ""),
    "tan delta": ("tan delta [-]", ""),
    "phase angle": ("phase angle [°]", "°"),
    "angular frequency": ("angular frequency [rad/s]", "rad/s"),
    "frequency": ("frequency [Hz]", "Hz"),
    "oscillation strain": ("strain amplitude [%]", "%"),
    "oscillation stress": ("stress amplitude [Pa]", "Pa"),
    "oscillation torque": ("torque amplitude [N.m]", "N.m"),
    "oscillation displacement": ("displacement amplitude [rad]", "rad"),
    "displacement": ("displacement [rad]", "rad"),
}


def canonical_column(name: str, unit: str) -> tuple[str, float]:
    """Return (column name, factor) turning raw TRIOS values into the column."""
    u = _norm_unit(unit)
    target = CANONICAL.get(re.sub(r"[\s_]+", " ", name.strip().lower()))
    if target and u in UNIT_SI and target[1] in UNIT_SI:
        d_raw, f_raw = UNIT_SI[u]
        d_can, f_can = UNIT_SI[target[1]]
        if d_raw == d_can:
            return target[0], f_raw / f_can
    return (f"{name.strip()} [{unit.strip()}]" if unit.strip() else name.strip()), 1.0


# --------------------------------------------------------------------------
# Text decoding & file detection
# --------------------------------------------------------------------------
def read_text(path: str) -> str:
    raw = open(path, "rb").read()
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        txt = raw.decode("utf-16")
    elif raw[:200].count(b"\x00") > 20:          # UTF-16 without BOM
        txt = raw.decode("utf-16-le", errors="replace")
    else:
        try:
            txt = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = raw.decode("cp1252", errors="replace")
    return txt.replace("\r\n", "\n").replace("\r", "\n")


def is_trios_export(path: str) -> bool:
    """True for a TRIOS multi-step text export (not for already split files)."""
    if not path.lower().endswith((".txt", ".csv")):
        return False
    try:
        head = read_text(path)[:20000]
    except OSError:
        return False
    return "[step]" in head and head.lstrip().lower().startswith("filename")


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
@dataclass
class TriosBlock:
    title: str                        # e.g. "Sweep - 1"
    names: list[str]
    units: list[str]
    rows: list[str] = field(default_factory=list)   # raw data lines (exact text)
    index: int | None = None          # procedure step number from the title

    def array(self) -> np.ndarray:
        n = len(self.names)
        out = np.full((len(self.rows), n), np.nan)
        for i, line in enumerate(self.rows):
            for j, cell in enumerate(line.split("\t")[:n]):
                try:
                    out[i, j] = float(cell.replace(",", ".")) if cell.strip() else np.nan
                except ValueError:
                    pass
        return out


def _is_numeric_row(cells: list[str]) -> bool:
    ok = 0
    for c in cells:
        try:
            float(c.replace(",", "."))
            ok += 1
        except ValueError:
            pass
    return ok >= max(1, len([c for c in cells if c.strip()]) // 2)


def _parse_block(lines: list[str], default_title: str) -> TriosBlock | None:
    lines = [l for l in lines if l.strip() != '"']        # quotes left by MATLAB writematrix
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return None
    title = default_title
    if "\t" not in lines[0]:                              # title line
        title = lines.pop(0).strip()
    if not lines:
        return None
    names = [c.strip() for c in lines.pop(0).split("\t")]
    units = [""] * len(names)
    if lines and not _is_numeric_row(lines[0].split("\t")):
        units = [c.strip() for c in lines.pop(0).split("\t")]
        units += [""] * (len(names) - len(units))
    rows = []
    for l in lines:
        if not l.strip():
            break
        rows.append(l)
    m = re.search(r"-\s*(\d+)\s*$", title)
    return TriosBlock(title, names, units[:len(names)], rows, int(m.group(1)) if m else None)


def parse_trios_text(txt: str, default_title: str = "Step") -> tuple[dict, list[TriosBlock]]:
    parts = re.split(r"^\[step\]\s*$", txt, flags=re.M)
    header, bodies = parts[0], parts[1:]
    meta: dict[str, str] = {}
    last = None
    if bodies:
        for line in header.split("\n"):
            if not line.strip():
                continue
            if line.startswith("\t") and last:          # continuation of previous key
                meta[last] += " | " + line.strip()
                continue
            k, _, v = line.partition("\t")
            last = k.strip()
            meta[last] = v.strip()
    else:                                               # single block, no metadata
        bodies = [header]
    blocks = [b for b in (_parse_block(body.split("\n"), default_title) for body in bodies) if b]
    return meta, blocks


# --------------------------------------------------------------------------
# Geometry: stress / torque factor from the geometry name
# --------------------------------------------------------------------------
def geometry_stress_factor(name: str) -> float:
    """σ/M for cone-plate (CPxx: 3/2πR³) or parallel plates (PPxx: 2/πR³,
    stress at the rim, TRIOS convention). xx = diameter in mm."""
    m = re.search(r"\b(CP|PP|cone|plate)\s*-?\s*(\d+(?:[.,]\d+)?)", name or "", re.I)
    if not m:
        return np.nan
    R = float(m.group(2).replace(",", ".")) / 2000.0
    kind = m.group(1).lower()
    if kind in ("cp", "cone"):
        return 3.0 / (2.0 * math.pi * R ** 3)
    return 2.0 / (math.pi * R ** 3)


# --------------------------------------------------------------------------
# Segment classification
# --------------------------------------------------------------------------
# (column, name when increasing, name when decreasing, minimal ratio or span)
SWEEP_VARIABLES = [
    ("angular frequency [rad/s]", "Frequency sweep (increasing ω)",
     "Frequency sweep (decreasing ω)", "ratio"),
    ("strain amplitude [%]", "Amplitude sweep (increasing strain)",
     "Amplitude sweep (decreasing strain)", "ratio"),
    ("stress amplitude [Pa]", "Amplitude sweep (increasing stress)",
     "Amplitude sweep (decreasing stress)", "ratio"),
    ("shear rate [/s]", "Flow curve (increasing shear rate)",
     "Flow curve (decreasing shear rate)", "ratio"),
    ("temperature [°C]", "Temperature ramp (heating)",
     "Temperature ramp (cooling)", "span"),
    ("stress [Pa]", "Flow curve (increasing stress)",
     "Flow curve (decreasing stress)", "ratio"),
]


def _trend(v: np.ndarray, mode: str) -> int:
    """+1 increasing sweep, -1 decreasing, 0 not a sweep."""
    v = v[np.isfinite(v)]
    if len(v) < 3:
        return 0
    if mode == "ratio":
        if not (np.all(v > 0) or np.all(v < 0)):
            return 0
        a = np.abs(v)
        if a.max() / a.min() < 2.0:
            return 0
    elif np.ptp(v) < 2.0:
        return 0
    d = np.sign(np.diff(v))
    d = d[d != 0]
    if len(d) == 0:
        return 0
    frac = np.mean(d > 0)
    if frac >= 0.85:
        return 1
    if frac <= 0.15:
        return -1
    return 0


# hints from the step title / procedure name -> variable tried first
HINTS = [("temperature", "temperature [°C]"), ("frequency", "angular frequency [rad/s]"),
         ("amplitude", "strain amplitude [%]"), ("amplitude", "stress amplitude [Pa]"),
         ("flow", "shear rate [/s]"), ("sweep", "shear rate [/s]")]


def classify(df: pd.DataFrame, title: str, procedure: str = "") -> tuple[str, str]:
    text = f"{title} {procedure}".lower()
    first = [c for h, c in HINTS if h in text]
    order = sorted(SWEEP_VARIABLES, key=lambda v: (v[0] not in first,
                                                   first.index(v[0]) if v[0] in first else 0))
    for col, up, down, mode in order:
        if col in df:
            t = _trend(df[col].to_numpy(float), mode)
            if t:
                return ("up", up) if t > 0 else ("down", down)
    base = re.sub(r"\s*-\s*\d+\s*$", "", title).strip() or "Step"
    return "constant", base


# --------------------------------------------------------------------------
# Measurement container (same interface as rheonova_io.Measurement)
# --------------------------------------------------------------------------
class TriosMeasurement:
    kind = "TRIOS"
    has_raw = False

    def __init__(self, path: str):
        self.source = os.path.normpath(path)
        self.folder = os.path.dirname(self.source)
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.metadata, self.blocks = parse_trios_text(read_text(path), self.name)
        if not self.blocks:
            raise ValueError("No data block found (expected a TRIOS text export "
                             "with [step] sections).")
        self.log: dict = {}
        self.procedure = [p for p in self.metadata.get("proceduresegments", "").split("#") if p]
        self.alias = self.metadata.get("Filename", self.name) or self.name

        frames, self.segments = [], []
        n0 = 0
        t_offset = 0.0
        used_keys = set()
        idx = [b.index for b in self.blocks]
        proc_ok = (len(self.procedure) == len(self.blocks)
                   and idx == list(range(1, len(self.blocks) + 1)))
        for i, b in enumerate(self.blocks):
            arr = b.array()
            cols: dict[str, np.ndarray] = {}
            for j, (nm, un) in enumerate(zip(b.names, b.units)):
                col, f = canonical_column(nm, un)
                while col in cols:
                    col += "'"
                cols[col] = arr[:, j] * f
            df = pd.DataFrame(cols)
            df = df.dropna(how="all")
            if df.empty:
                continue
            npts = len(df)
            df.insert(0, "step", np.arange(n0 + 1, n0 + npts + 1))
            df["point [-]"] = np.arange(1, npts + 1)
            if "time [s]" not in df and "time in segment [s]" in df:
                ts = df["time in segment [s]"].to_numpy(float)
                df["time [s]"] = ts + t_offset
                t_offset += np.nanmax(ts) if np.isfinite(ts).any() else 0.0
            # The procedure list of the header is only trusted when it matches
            # the exported blocks one to one (it can be stale in TRIOS files).
            proc = (self.procedure[b.index - 1]
                    if proc_ok and b.index and 0 < b.index <= len(self.procedure) else "")
            kind, label = classify(df, b.title, proc)
            key = chr(ord("a") + i) if i < 26 else f"s{i}"
            while key in used_keys:
                key += "'"
            used_keys.add(key)
            seg = Segment(key, f"{key}. {label}", kind, df["step"].tolist())
            seg.title, seg.procedure = b.title, proc
            self.segments.append(seg)
            df["TRIOS step"] = b.title
            frames.append(df)
            n0 += npts
        s = pd.concat(frames, ignore_index=True)

        # Geometry factors: measured when torque and stress are both exported,
        # else from the geometry name (CP/PP + diameter)
        self.stress_per_torque = np.nan
        if "torque [N.m]" in s and "stress [Pa]" in s:
            ok = (s["torque [N.m]"].abs() > 0) & s["stress [Pa]"].notna()
            r = (s.loc[ok, "stress [Pa]"] / s.loc[ok, "torque [N.m]"]).to_numpy(float)
            r = r[np.isfinite(r) & (r > 0)]
            if len(r):
                self.stress_per_torque = float(np.median(r))
        if not np.isfinite(self.stress_per_torque):
            self.stress_per_torque = geometry_stress_factor(self.metadata.get("Geometry name", ""))
        self.torque_derived = False
        if np.isfinite(self.stress_per_torque) and "stress [Pa]" in s:
            calc = s["stress [Pa]"] / self.stress_per_torque
            if "torque [N.m]" in s:
                s["torque [N.m]"] = s["torque [N.m]"].fillna(calc)   # steps lacking torque
                self.torque_derived = bool(calc[s["torque [N.m]"].isna()].any())
            else:
                s["torque [N.m]"] = calc
                self.torque_derived = True
        if "torque [N.m]" in s:
            s["|torque| [N.m]"] = s["torque [N.m]"].abs()
        self.gamma_per_omega = np.nan
        if "shear rate [/s]" in s and "actual speed [rad/s]" in s:
            ok = (s["actual speed [rad/s]"].abs() > 0)
            r = (s.loc[ok, "shear rate [/s]"] / s.loc[ok, "actual speed [rad/s]"]).to_numpy(float)
            r = r[np.isfinite(r) & (r > 0)]
            if len(r):
                self.gamma_per_omega = float(np.median(r))
        s["flags"] = ""
        s["flagged"] = False
        s["executed"] = True
        self.summary = s

    # -- interface shared with the Rheonova Measurement ---------------------
    def numeric_columns(self) -> list[str]:
        return [c for c in self.summary.columns
                if pd.api.types.is_numeric_dtype(self.summary[c])
                and c not in ("flagged", "executed", "step")]

    def step_row(self, step: int) -> pd.Series:
        return self.summary.set_index("step").loc[step]

    def point_name(self, step: int) -> str:
        r = self.step_row(step)
        return f"{r['TRIOS step']}, point {int(r['point [-]'])}"

    def info_lines(self) -> list[str]:
        md = self.metadata
        out = [self.source, "TA Instruments TRIOS export"]
        for k in ("Instrument name", "rundate", "Operator", "Sample name", "Geometry name"):
            if md.get(k):
                out.append(f"{k}: {md[k]}")
        if self.procedure:
            out.append("Procedure (header): " + " → ".join(self.procedure))
        if np.isfinite(self.stress_per_torque):
            out.append(f"σ/M factor: {self.stress_per_torque:.5g} Pa/(N·m)"
                       + (" (torque derived from stress)" if self.torque_derived else ""))
        return out

    def segment_tooltip(self, seg: Segment) -> str:
        t = f"TRIOS step: {getattr(seg, 'title', '')}"
        if getattr(seg, "procedure", ""):
            t += f"\nProcedure step: {seg.procedure}"
        return t + f"\n{len(seg.steps)} points"

    def raw_path(self, step: int) -> str:
        return ""

    # -- splitting (replacement of the MATLAB Data_extraction_TRIOS script) --
    def export_steps(self, out_dir: str | None = None) -> list[str]:
        """Write one tab-separated file per [step] block, named
        '<file>_<step title>.txt'. Header = column names with spaces replaced
        by '_' (MATLAB readtable-friendly), no units line, original numbers."""
        out_dir = out_dir or self.folder
        written = []
        for b in self.blocks:
            safe = re.sub(r'[\\/:*?"<>|]', "_", b.title)
            path = os.path.join(out_dir, f"{self.name}_{safe}.txt")
            names = [re.sub(r"\s+", "_", n.strip()) for n in b.names]
            with open(path, "w", encoding="utf-8", newline="\r\n") as f:
                f.write("\t".join(names) + "\n")
                for r in b.rows:
                    f.write(r.rstrip("\n") + "\n")
            written.append(path)
        return written


def find_trios_exports(root: str) -> list[str]:
    out = []
    for dp, _, files in os.walk(root):
        for fn in files:
            p = os.path.join(dp, fn)
            if fn.lower().endswith(".txt") and is_trios_export(p):
                out.append(p)
    return sorted(out)
