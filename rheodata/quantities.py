"""Physical quantities, display units and axis labels.

Every plottable column (Rheonova summary or TRIOS export, both readers use the
same canonical column names) is described by:
    name     friendly name shown in the GUI
    symbol   LaTeX symbol used in the axis label (MATLAB-style "$ \\eta \\ [\\rm Pa \\cdot s] $")
    qty      quantity family (selects the unit list)
    native   factor converting the stored value to the SI unit of the family
"""
from __future__ import annotations

import math

# family -> list of (unit name shown in GUI, LaTeX unit, factor: 1 display unit = factor * SI)
UNITS: dict[str, list[tuple[str, str, float]]] = {
    "viscosity": [("Pa·s", r"\rm Pa \cdot s", 1.0), ("mPa·s", r"\rm mPa \cdot s", 1e-3)],
    "stress": [("Pa", r"\rm Pa", 1.0), ("mPa", r"\rm mPa", 1e-3),
               ("kPa", r"\rm kPa", 1e3), ("MPa", r"\rm MPa", 1e6)],
    "torque": [("N·m", r"\rm N \cdot m", 1.0), ("mN·m", r"\rm mN \cdot m", 1e-3),
               ("µN·m", r"\mu \rm N \cdot m", 1e-6), ("nN·m", r"\rm nN \cdot m", 1e-9)],
    "time": [("s", r"\rm s", 1.0), ("ms", r"\rm ms", 1e-3), ("min", r"\rm min", 60.0),
             ("h", r"\rm h", 3600.0)],
    "rate": [("1/s", r"\rm s^{-1}", 1.0)],
    "angular speed": [("rad/s", r"\rm rad \cdot s^{-1}", 1.0)],
    "angle": [("rad", r"\rm rad", 1.0), ("mrad", r"\rm mrad", 1e-3),
              ("µrad", r"\mu \rm rad", 1e-6), ("°", r"^{\circ}", math.pi / 180)],
    "temperature": [("°C", r"\rm ^{\circ}C", 1.0)],
    "strain": [("%", r"\%", 1e-2), ("–", r"-", 1.0)],
    "normal force": [("N", r"\rm N", 1.0), ("mN", r"\rm mN", 1e-3), ("µN", r"\mu \rm N", 1e-6)],
    "length": [("mm", r"\rm mm", 1e-3), ("µm", r"\mu \rm m", 1e-6)],
    "frequency": [("Hz", r"\rm Hz", 1.0)],
    "N1 coefficient": [("Pa·s²", r"\rm Pa \cdot s^{2}", 1.0)],
    "none": [("–", "", 1.0)],
}

# column -> (name, LaTeX symbol, family, native-to-SI factor)
COLUMNS: dict[str, tuple[str, str, str, float]] = {
    "shear rate [/s]": ("Shear rate", r"\dot{\gamma}", "rate", 1.0),
    "stress [Pa]": ("Shear stress", r"\sigma", "stress", 1.0),
    "viscosity [Pa.s]": ("Viscosity", r"\eta", "viscosity", 1.0),
    "torque [N.m]": ("Torque", r"M", "torque", 1.0),
    "|torque| [N.m]": ("|Torque|", r"|M|", "torque", 1.0),
    "actual speed [rad/s]": ("Angular speed", r"\Omega", "angular speed", 1.0),
    "expected speed [rad/s]": ("Imposed angular speed", r"\Omega_0", "angular speed", 1.0),
    "temperature [°C]": ("Temperature", r"T", "temperature", 1.0),
    "time (end of step) [s]": ("Time (end of step)", r"t", "time", 1.0),
    "time in segment [s]": ("Time in protocol step", r"t", "time", 1.0),
    "time [s]": ("Time (experiment)", r"t", "time", 1.0),
    "duration [ms]": ("Step duration (set)", r"\Delta t", "time", 1e-3),
    "actual duration [ms]": ("Step duration (actual)", r"\Delta t", "time", 1e-3),
    "signal/noise [-]": ("Signal / noise", r"S/N", "none", 1.0),
    "angle correction [rad]": ("Angle correction", r"\theta_c", "angle", 1.0),
    "step": ("Step number", r"\rm step", "none", 1.0),
    # --- Rheonova oscillation (easyRheo) ---------------------------------
    "imposed frequency [Hz]": ("Imposed frequency", r"f_0", "frequency", 1.0),
    "imposed displacement amplitude [rad]": ("Imposed displacement amplitude",
                                             r"\theta_{0,\rm set}", "angle", 1.0),
    "motor amplitude [rad]": ("Motor oscillation amplitude", r"\theta_{m,0}", "angle", 1.0),
    "sensor amplitude [rad]": ("Torque-sensor oscillation amplitude", r"\theta_{s,0}",
                               "angle", 1.0),
    # --- TA Instruments TRIOS quantities (also Rheonova oscillation) ------
    "point [-]": ("Point number", r"n", "none", 1.0),
    "strain [%]": ("Strain", r"\gamma", "strain", 1e-2),
    "normal force [N]": ("Normal force", r"F_N", "normal force", 1.0),
    "normal stress coefficient [Pa.s²]": ("Normal stress coefficient", r"\Psi_1",
                                          "N1 coefficient", 1.0),
    "N1 [Pa]": ("First normal stress difference", r"N_1", "stress", 1.0),
    "gap [mm]": ("Gap", r"h", "length", 1e-3),
    "storage modulus [Pa]": ("Storage modulus", r"G'", "stress", 1.0),
    "loss modulus [Pa]": ("Loss modulus", r"G''", "stress", 1.0),
    "complex modulus [Pa]": ("Complex modulus", r"|G^*|", "stress", 1.0),
    "complex viscosity [Pa.s]": ("Complex viscosity", r"|\eta^*|", "viscosity", 1.0),
    "tan delta [-]": ("tan δ", r"\tan \delta", "none", 1.0),
    "phase angle [°]": ("Phase angle", r"\delta", "angle", math.pi / 180),
    "angular frequency [rad/s]": ("Angular frequency", r"\omega", "angular speed", 1.0),
    "frequency [Hz]": ("Frequency", r"f", "frequency", 1.0),
    "strain amplitude [%]": ("Strain amplitude", r"\gamma_0", "strain", 1e-2),
    "stress amplitude [Pa]": ("Stress amplitude", r"\sigma_0", "stress", 1.0),
    "torque amplitude [N.m]": ("Torque amplitude", r"M_0", "torque", 1.0),
    "displacement [rad]": ("Angular displacement", r"\theta", "angle", 1.0),
    "displacement amplitude [rad]": ("Displacement amplitude", r"\theta_0", "angle", 1.0),
}


def default_units() -> dict[str, str]:
    return {fam: lst[0][0] for fam, lst in UNITS.items()}


def unit_entry(family: str, unit: str):
    for e in UNITS.get(family, UNITS["none"]):
        if e[0] == unit:
            return e
    return UNITS.get(family, UNITS["none"])[0]


def family(col: str) -> str:
    return COLUMNS.get(col, (col, col, "none", 1.0))[2]


def scale(col: str, units: dict[str, str]) -> float:
    """Factor turning stored values of `col` into the selected display unit."""
    name, sym, fam, native = COLUMNS.get(col, (col, col, "none", 1.0))
    return native / unit_entry(fam, units.get(fam, ""))[2]


def si_to_display(fam: str, units: dict[str, str]) -> float:
    return 1.0 / unit_entry(fam, units.get(fam, ""))[2]


def display_name(col: str, units: dict[str, str]) -> str:
    """Name used in combo boxes and exported headers, e.g. 'Viscosity [mPa·s]'."""
    if col not in COLUMNS:
        return col
    name, sym, fam, native = COLUMNS[col]
    u = unit_entry(fam, units.get(fam, ""))[0]
    return f"{name} [{u}]" if fam != "none" else name


def axis_label(col: str, units: dict[str, str]) -> str:
    """MATLAB-thesis style label: '$ \\eta \\ [\\rm Pa \\cdot s] $'."""
    if col not in COLUMNS:
        return col
    name, sym, fam, native = COLUMNS[col]
    if fam == "none":
        return f"$ {sym} $" if sym.startswith("\\") or len(sym) < 6 else name
    u = unit_entry(fam, units.get(fam, ""))[1]
    return rf"$ {sym} \ [{u}] $"
