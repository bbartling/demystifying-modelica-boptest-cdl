"""Point map and supervisory controller for BOPTEST bestest_hydronic_heat_pump.

The test case is a single-zone house with an air-source heat pump and radiant floor heating
(heating only). Its baseline controller is a PI loop on the zone operative temperature setpoint.
The Lesson 2 CDL thermostat supervises that setpoint through BOPTEST's overwrite input oveTSet_u:
  CDL heating call ON  -> oveTSet_u = heating setpoint (house.json 21 degC), activate 1
  CDL heating call OFF -> oveTSet_u = setback (default 16 degC), activate 1
  released             -> oveTSet_activate = 0, the baseline controller's own setpoint returns
BOPTEST units are kelvin and seconds; the Unity viewer and the course use degC.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from cdl_thermostat import HeatingThermostat

TESTCASE = "bestest_hydronic_heat_pump"
HOUSE = Path(__file__).resolve().parents[1] / "house.json"

ZONE_K = "reaTZon_y"            # zone operative temperature [K]
OUTDOOR_K = "weaSta_reaWeaTDryBul_y"
SUPPLY_K = "reaTSup_y"          # supply water temperature to the radiant floor [K]
HP_POWER_W = "reaPHeaPum_y"     # heat pump electrical power [W]
FAN_POWER_W = "reaPFan_y"
PUMP_POWER_W = "reaPPumEmi_y"
FLOOR_HEAT_W = "reaQFloHea_y"   # floor heating thermal power to the zone [W]
BASELINE_SET_K = "reaTSetHea_y"
SETPOINT_U = "oveTSet_u"
SETPOINT_ACTIVATE = "oveTSet_activate"
TREND_POINTS = [ZONE_K, OUTDOOR_K, SUPPLY_K, HP_POWER_W, FLOOR_HEAT_W, SETPOINT_U]


def k_to_c(k: float) -> float:
    return k - 273.15


def c_to_k(c: float) -> float:
    return c + 273.15


def house_setpoints() -> tuple[float, float]:
    data = json.loads(HOUSE.read_text(encoding="utf-8"))
    return float(data["heating_setpoint_c"]), float(data["cooling_setpoint_c"])


@dataclass
class Supervisor:
    """CDL thermostat -> BOPTEST setpoint overwrite. mode: cdl | baseline | setback."""

    heat_sp_c: float
    cool_sp_c: float
    setback_c: float = 16.0
    mode: str = "cdl"                 # the plant only heats, so the cooling call is advisory in every mode
    thermostat: HeatingThermostat = field(default_factory=HeatingThermostat)
    heating: bool = False
    cooling: bool = False

    def __post_init__(self):
        if self.mode not in ("cdl", "baseline", "setback"):
            raise ValueError(f"unknown mode {self.mode!r}")

    def command(self, sample: dict) -> dict:
        zone_c = k_to_c(float(sample[ZONE_K]))
        self.heating, self.cooling = self.thermostat.step(self.heat_sp_c, self.cool_sp_c, zone_c)
        if self.mode == "baseline":
            return {SETPOINT_ACTIVATE: 0}
        target = self.setback_c if self.mode == "setback" else (self.heat_sp_c if self.heating else self.setback_c)
        return {SETPOINT_U: round(c_to_k(target), 2), SETPOINT_ACTIVATE: 1}


def sim_clock(seconds: float) -> dict:
    """BOPTEST time is seconds from the start of the model year (365 days, no leap day)."""
    seconds = int(seconds)
    day_of_year, rest = divmod(seconds, 86400)
    hour, minute = divmod(rest // 60, 60)
    month_days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    month = 1
    day = day_of_year
    for n in month_days:
        if day < n:
            break
        day -= n
        month += 1
    return {"month": month, "day": day + 1, "hour": hour, "minute": minute}


def to_live_msg(sample: dict, supervisor: Supervisor | None, status_source: str = "boptest") -> dict:
    """Map one BOPTEST advance sample into the /api/live JSON that the Lesson 5 Unity viewer polls."""
    clock = sim_clock(sample["time"])
    zone_c = round(k_to_c(float(sample[ZONE_K])), 3)
    floor_w = sample.get(FLOOR_HEAT_W)  # signed; a missing value stays missing
    loads = [] if floor_w is None else [round(float(floor_w), 1)]
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    call = lambda name: "" if supervisor is None else "ON" if getattr(supervisor, name) else "OFF"
    return {
        "time": f"BOPTEST {months[clock['month'] - 1]} {clock['day']:02d} {clock['hour']:02d}:{clock['minute']:02d}",
        "outdoor": round(k_to_c(float(sample[OUTDOOR_K])), 3),
        "names": ["ZONE ONE"],
        "temps": [zone_c],
        "surfNames": [],
        "surfTemps": [],
        **clock,
        "stepsPerHour": 4,
        "hvacNames": ["ZONE ONE"] if loads else [],
        "heatW": loads,
        "coolW": [0.0] if loads else [],  # the viewer needs a number; this plant has no cooling
        "coolingStatus": "unsupported",
        "cdlHeating": call("heating"),
        "cdlCooling": call("cooling"),
        "source": status_source,
    }
