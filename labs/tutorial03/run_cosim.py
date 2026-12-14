"""Co-simulate the CDL heat+cool thermostat FMU with the Lesson 01 EnergyPlus house.

EnergyPlus is the building (plant). The CDL FMU is the only thing that decides
when heating and cooling run. Each weather-run zone timestep, after warmup and
sizing, this runner:

  1. reads ZONE ONE air temperature at t_k
  2. sets that temperature (and the heat/cool setpoints) on the FMU and calls
     doStep(t_k, dt) once, with dt = 3600 / steps_per_hour
  3. reads the Boolean heating and cooling calls the CDL block produced
  4. drives IdealLoads supply air like a single-stage air supply:
     heat call → design mass flow at ~40 C; cool call → same flow at ~12 C;
     neither → mass flow 0. DualSetpoint stays at valid house setpoints for
     sizing and warmup.

  CDL call = BAS binary output; EnergyPlus IdealLoads supply air = the equipment.

  5. at t_{k+1}, records end-of-interval temperatures and HVAC samples, then
     attaches SQL zone-timestep means

Default run: four January days and three July days to exercise both modes.

    python labs/tutorial02/export_fmu.py
    python labs/tutorial03/run_cosim.py
    python labs/tutorial03/run_cosim.py --udp 127.0.0.1:8765

Requires EnergyPlus with pyenergyplus (LESSON05_ENERGYPLUS_DIR
or OpenStudio-bundled), FMPy + FMU from export_fmu.py — or ``--controller python``
for a test-only hysteresis shim that proves the EnergyPlus side without OpenModelica.
CI never runs this module's main().
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import socket
import sqlite3
from contextlib import closing
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
LESSON01 = LABS / "tutorial01"
LESSON02 = LABS / "tutorial02"
LESSON05 = LABS / "tutorial05"
sys.path.insert(0, str(LESSON02))
from house_setpoint import load_house_setpoints, load_setpoints  # noqa: E402

# Module-level defaults always come from labs/house.json so unit tests do not
# depend on a generated g36_controls.json left behind by Lesson 0.
_HOUSE_SETPOINTS = load_house_setpoints()
TSET_HEAT_C = float(_HOUSE_SETPOINTS["heating_setpoint_c"])
TSET_COOL_C = float(_HOUSE_SETPOINTS["cooling_setpoint_c"])
TSET_C = TSET_HEAT_C  # alias for older callers / tests
DEADBAND_K = float(_HOUSE_SETPOINTS["deadband_K"])
ZONE_NAME = "ZONE ONE"
BUILD = ROOT / "build"
FMU_PATH = LESSON02 / "build" / "HeatingThermostat.fmu"
RESULTS = ROOT / "results"
IMAGES = ROOT / "images"
COSIM_PLOT_NAMES = ("cosim_january.png", "cosim_heating.png")

# IdealLoads Python-API actuators (verified via api.exchange.list_available_api_data_csv).
IDEAL_LOADS_COMPONENT = "Ideal Loads Air System"
ACTUATOR_FLOW = "Air Mass Flow Rate"  # kg/s
ACTUATOR_TEMP = "Air Temperature"  # C
ACTUATOR_HUMIDITY = "Air Humidity Ratio"  # kgWater/kgDryAir
# Fixed classroom actuator settings. Tuning the thermostat must not resize the supply.
HEAT_SUPPLY_AIR_C = 40.0
COOL_SUPPLY_AIR_C = 12.0
SUPPLY_FLOW_KG_S = 0.26332
SUPPLY_HUMIDITY_RATIO = 0.007

LIVE_KEYS = (
    "time", "outdoor", "names", "temps", "surfNames", "surfTemps",
    "month", "day", "hour", "minute", "stepsPerHour",
    "hvacNames", "heatW", "coolW", "source", "cdlHeating", "cdlCooling",
)
ALLOWED_STEPS_PER_HOUR = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)
HEAT_RATE = "Zone Air System Sensible Heating Rate"
HEAT_ENERGY = "Zone Air System Sensible Heating Energy"
COOL_RATE = "Zone Air System Sensible Cooling Rate"
COOL_ENERGY = "Zone Air System Sensible Cooling Energy"
WEATHER_ENVIRONMENT = 3
OFF_HEAT_TOLERANCE_W = 50.0
OFF_COOL_TOLERANCE_W = 50.0
DEMAND_OUTDOOR_BELOW_C = 15.0
DEMAND_OUTDOOR_ABOVE_C = 22.0
MIN_ACTUATOR_EFFECT_W = 100.0
# Validator band: setpoints ± BAND_TOLERANCE_K.
BAND_TOLERANCE_K = 1.5
BAND_FRACTION_MIN = 0.85
# All-hours temperature window reported alongside the validator band (not a fail gate).
COMFORT_REPORT_LOW_C = 20.0
COMFORT_REPORT_HIGH_C = 26.0
JOULES_PER_KWH = 3.6e6
SUPPLY_REPORTS = {
    "supply_flow_kg_s": ("System Node Mass Flow Rate", "kg/s"),
    "supply_temp_C": ("System Node Temperature", "C"),
    "supply_humidity_kg_kg": ("System Node Humidity Ratio", "kgWater/kgDryAir"),
}
CSV_FIELDS = (
    "controller", *SUPPLY_REPORTS,
    "t_start_s", "t_end_s", "time_s", "time",
    "month", "day", "hour", "minute",
    "T_in_C", "outdoor_C", "zone_C",
    "heating", "cooling",
    "heat_sample_W", "cool_sample_W",
    "heat_mean_W", "cool_mean_W",
    "heat_energy_J", "cool_energy_J",
    "heat_W",
)


def kelvin(celsius: float) -> float:
    return celsius + 273.15


def supply_air_command(
    heating_on: bool,
    cooling_on: bool,
    *,
    flow_kg_s: float | None = None,
) -> tuple[float, float]:
    """Map CDL Booleans to IdealLoads (mass flow kg/s, supply air C)."""
    if heating_on and cooling_on:
        raise ValueError("heating and cooling cannot both be ON")
    flow = SUPPLY_FLOW_KG_S if flow_kg_s is None else float(flow_kg_s)
    if heating_on:
        return flow, HEAT_SUPPLY_AIR_C
    if cooling_on:
        return flow, COOL_SUPPLY_AIR_C
    return 0.0, HEAT_SUPPLY_AIR_C


def ideal_loads_fields(idf_text: str) -> list[str]:
    """The lesson controls one IdealLoads unit and reads its supply node back."""
    objects = []
    for raw in re.sub(r"!.*", "", idf_text).split(";"):
        fields = [part.strip() for part in raw.split(",")]
        if fields[0].lower() == "zonehvac:idealloadsairsystem":
            objects.append(fields)
    if len(objects) != 1 or len(objects[0]) < 4 or not objects[0][1] or not objects[0][3]:
        raise RuntimeError("Expected exactly one named IdealLoads unit with a supply node")
    return objects[0]


def ideal_loads_unit_name(idf_text: str) -> str:
    return ideal_loads_fields(idf_text)[1]


def heating_schedule_name(idf_text: str) -> str:
    """Heating schedule referenced by ThermostatSetpoint:DualSetpoint."""
    text = re.sub(r"!.*", "", idf_text)
    for raw in text.split(";"):
        fields = [part.strip() for part in raw.strip().split(",")]
        if fields and fields[0].upper() == "THERMOSTATSETPOINT:DUALSETPOINT":
            if len(fields) < 3 or not fields[2]:
                raise RuntimeError("ThermostatSetpoint:DualSetpoint has no heating schedule")
            return fields[2]
    raise RuntimeError("The house IDF has no ThermostatSetpoint:DualSetpoint")


def cooling_schedule_name(idf_text: str) -> str:
    text = re.sub(r"!.*", "", idf_text)
    for raw in text.split(";"):
        fields = [part.strip() for part in raw.strip().split(",")]
        if fields and fields[0].upper() == "THERMOSTATSETPOINT:DUALSETPOINT":
            if len(fields) < 4 or not fields[3]:
                raise RuntimeError("ThermostatSetpoint:DualSetpoint has no cooling schedule")
            return fields[3]
    raise RuntimeError("The house IDF has no ThermostatSetpoint:DualSetpoint")


def _replace_object_number(text: str, kind: str, value: str) -> str:
    pattern = re.compile(rf"(^\s*{kind}\s*,\s*)([0-9]+)", re.IGNORECASE | re.MULTILINE)
    if not pattern.search(text):
        raise RuntimeError(f"The house IDF has no {kind} object")
    return pattern.sub(rf"\g<1>{value}", text, count=1)


def set_run_periods(text: str, periods: list[tuple[int, int, int, int]]) -> str:
    """Replace the first RunPeriod and append any extra winter/summer windows."""
    match = re.search(r"^\s*RunPeriod,[^;]*;", text, flags=re.IGNORECASE | re.MULTILINE)
    if not match:
        raise RuntimeError("Could not find the RunPeriod in the house IDF")
    blocks = []
    for i, (sm, sd, em, ed) in enumerate(periods):
        name = "Winter" if i == 0 else f"Summer{i}" if sm >= 6 else f"Period{i}"
        blocks.append(
            "\nRunPeriod,\n"
            f"  {name},\n"
            f"  {sm},\n"
            f"  {sd},\n"
            "  ,\n"
            f"  {em},\n"
            f"  {ed},\n"
            "  ,\n"
            "  Tuesday,\n"
            "  Yes,\n"
            "  Yes,\n"
            "  No,\n"
            "  Yes,\n"
            "  Yes;"
        )
    return text[: match.start()] + "\n".join(blocks) + text[match.end() :]


def set_run_period(text: str, end_month: int, end_day: int) -> str:
    """Backward-compatible single January run ending on end_day."""
    return set_run_periods(text, [(1, 1, end_month, end_day)])


def _set_schedule_constant_value(text: str, name: str, value: float) -> str:
    pattern = re.compile(
        rf"(Schedule:Constant\s*,\s*{re.escape(name)}\s*,\s*[^,]+,\s*)([^,;]+)",
        re.IGNORECASE,
    )
    if not pattern.search(text):
        raise RuntimeError(f"No Schedule:Constant named {name!r}")
    return pattern.sub(rf"\g<1>{value:g}", text, count=1)


def prepare_idf(
    source: Path,
    dest: Path,
    *,
    periods: list[tuple[int, int, int, int]],
    steps_per_hour: int,
    heat_setpoint_c: float | None = None,
    cool_setpoint_c: float | None = None,
) -> dict[str, str]:
    """Copy the Lesson 01 house; keep a valid DualSetpoint (heat < cool).

    IdealLoads availability schedules are left alone. CDL stages the unit by
    actuating IdealLoads Air Mass Flow Rate + Air Temperature at runtime.
    """
    heat_c = TSET_HEAT_C if heat_setpoint_c is None else float(heat_setpoint_c)
    cool_c = TSET_COOL_C if cool_setpoint_c is None else float(cool_setpoint_c)
    if cool_c - heat_c < 1.0:
        raise ValueError(f"cooling setpoint {cool_c} C must be at least 1 K above heating {heat_c} C")
    text = source.read_text(encoding="utf-8", errors="replace")
    heat_sp = heating_schedule_name(text)
    cool_sp = cooling_schedule_name(text)
    _, unit, _, supply_node, *_ = ideal_loads_fields(text)
    text = set_run_periods(text, periods)
    text = _replace_object_number(text, "Timestep", str(steps_per_hour))
    # Valid DualSetpoint only — EnergyPlus rejects inverted heat/cool setpoints.
    text = _set_schedule_constant_value(text, heat_sp, heat_c)
    text = _set_schedule_constant_value(text, cool_sp, cool_c)
    outputs = [
        "Zone Mean Air Temperature",
        "Surface Inside Face Temperature",
        "Zone Air System Sensible Heating Rate",
        "Zone Air System Sensible Cooling Rate",
        "Zone Air System Sensible Heating Energy",
        "Zone Air System Sensible Cooling Energy",
        "Site Outdoor Air Drybulb Temperature",
    ]
    extra = [f"Output:Variable,*,{name},Timestep;" for name in outputs if name not in text]
    for variable, _ in SUPPLY_REPORTS.values():
        extra.append(f"Output:Variable,{supply_node},{variable},Timestep;")
    if "Output:SQLite" not in text:
        extra.append("Output:SQLite,SimpleAndTabular;")
    if extra:
        text = text.rstrip() + "\n\n! Lesson 3 co-simulation outputs\n" + "\n".join(extra) + "\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="\n")
    return {
        "heating_setpoint": heat_sp,
        "cooling_setpoint": cool_sp,
        "ideal_loads_unit": unit,
        "supply_node": supply_node,
        "heat_setpoint_c": f"{heat_c:g}",
        "cool_setpoint_c": f"{cool_c:g}",
        "design_flow_kg_s": f"{SUPPLY_FLOW_KG_S:.6g}",
    }


def resolve_fmu_variables(variables):
    """Pick TSetHeat, TSetCool, TRoom, heating, cooling from an FMU description."""
    wanted = {
        "theat": ("input", "Real", {"TSetHeat", "TSet"}),
        "tcool": ("input", "Real", {"TSetCool"}),
        "troom": ("input", "Real", {"TRoom"}),
        "heating": ("output", "Boolean", {"heating"}),
        "cooling": ("output", "Boolean", {"cooling"}),
    }

    def field(var, key):
        if isinstance(var, dict):
            return var[key]
        return getattr(var, key)

    found = {}
    for key, (causality, type_name, aliases) in wanted.items():
        hits = []
        for var in variables:
            leaf = str(field(var, "name")).split(".")[-1]
            if leaf not in aliases:
                continue
            if str(field(var, "causality")) != causality or str(field(var, "type")) != type_name:
                continue
            hits.append(var)
        if len(hits) != 1:
            names = [str(field(var, "name")) for var in variables]
            raise RuntimeError(
                f"Expected one FMU {causality} {type_name} named {sorted(aliases)}, "
                f"found {len(hits)} in {names}"
            )
        if causality == "input" and field(hits[0], "unit") != "K":
            raise RuntimeError(f"Thermostat input {field(hits[0], 'name')} must use kelvin (K)")
        found[key] = int(field(hits[0], "valueReference"))
    return found


def live_packet(
    *,
    month,
    day,
    hour,
    minute,
    steps_per_hour,
    outdoor,
    zones,
    zone_temps,
    surfaces,
    surface_temps,
    hvac_names,
    heat_w,
    cool_w,
    cdl_heating="",
    cdl_cooling="",
):
    """One JSON object in the Lesson 5 live_stream.py datagram shape."""
    sys.path.insert(0, str(LESSON05))
    from live_stream import MONTHS  # noqa: E402

    stamp = f"{MONTHS[month - 1]} {day:02d} {hour:02d}:{minute:02d}"
    packet = {
        "time": stamp,
        "outdoor": outdoor,
        "names": list(zones),
        "temps": list(zone_temps),
        "surfNames": list(surfaces),
        "surfTemps": list(surface_temps),
        "month": int(month),
        "day": int(day),
        "hour": int(hour),
        "minute": int(minute),
        "stepsPerHour": int(steps_per_hour),
        "hvacNames": list(hvac_names),
        "heatW": list(heat_w),
        "coolW": list(cool_w),
        "source": "cdl-cosim",
        "cdlHeating": cdl_heating,
        "cdlCooling": cdl_cooling,
    }
    missing = [key for key in LIVE_KEYS if key not in packet]
    if missing:
        raise RuntimeError(f"Live packet is missing {missing}")
    return packet


def _fnum(row, key):
    raw = row.get(key, "")
    if raw is None or raw == "":
        raise CosimCheckError(f"Missing {key}")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise CosimCheckError(f"{key} is not a number: {raw!r}") from exc
    if not math.isfinite(value):
        raise CosimCheckError(f"{key} is not finite")
    return value


def command_step_series(rows, key="heating"):
    if not rows:
        raise CosimCheckError("No co-simulation rows")
    xs = [_fnum(row, "t_start_s") / 3600.0 for row in rows]
    ys = [_fnum(row, key) for row in rows]
    xs.append(_fnum(rows[-1], "t_end_s") / 3600.0)
    ys.append(ys[-1])
    return xs, ys


def interval_heat_series(rows, key):
    xs = [_fnum(row, "t_start_s") / 3600.0 for row in rows]
    ys = [_fnum(row, key) / 1000.0 for row in rows]
    xs.append(_fnum(rows[-1], "t_end_s") / 3600.0)
    ys.append(ys[-1])
    return xs, ys


def default_plot_dir() -> Path:
    """Generated cosim plots go under gitignored results/ (not tracked images/)."""
    return RESULTS


def write_plots(
    rows,
    images: Path | None = None,
    *,
    update_tracked: bool = False,
):
    """Zone temperature, CDL heat/cool calls, and SQL interval-mean rates.

    Default output is labs/tutorial03/results/ (gitignored). Pass
    update_tracked=True (CLI --update-images) to also copy into images/.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not rows:
        raise RuntimeError("No co-simulation rows to plot")
    if any(not str(row.get("heat_mean_W", "")).strip() for row in rows):
        raise RuntimeError("Refusing to plot heating before SQL interval means are attached")
    out_dir = default_plot_dir() if images is None else Path(images)
    if out_dir.resolve() == IMAGES.resolve() and not update_tracked:
        raise RuntimeError(
            "Refusing to write plots into tracked images/ without update_tracked=True "
            "(use --update-images, or omit images= to write under results/)"
        )
    hours = [_fnum(row, "t_end_s") / 3600.0 for row in rows]
    out_dir.mkdir(parents=True, exist_ok=True)
    heat_x, heat_y = command_step_series(rows, "heating")
    cool_x, cool_y = command_step_series(rows, "cooling")

    breaks = [i for i in range(1, len(rows)) if rows[i].get("month") != rows[i-1].get("month")]

    def mark_windows(ax):
        for i in breaks:
            ax.axvline(heat_x[i], color="black", linestyle="--", linewidth=1)
            ax.text(heat_x[i], 1.01, "  New weather period", transform=ax.get_xaxis_transform(), fontsize=8)

    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    axes[0].plot(hours, [_fnum(row, "outdoor_C") for row in rows], color="gray", linestyle="--", label="Outdoor at t_end")
    axes[0].plot(hours, [_fnum(row, "zone_C") for row in rows], color="royalblue", linewidth=1.4, label="ZONE ONE at t_end")
    axes[0].axhline(TSET_HEAT_C - DEADBAND_K, color="black", linestyle="--", linewidth=0.8, label=f"{TSET_HEAT_C:g}/{TSET_COOL_C:g} C setpoints ±{DEADBAND_K} K")
    axes[0].axhline(TSET_HEAT_C + DEADBAND_K, color="black", linestyle="--", linewidth=0.8)
    axes[0].axhline(TSET_COOL_C - DEADBAND_K, color="teal", linestyle=":", linewidth=0.8)
    axes[0].axhline(TSET_COOL_C + DEADBAND_K, color="teal", linestyle=":", linewidth=0.8)
    axes[0].set_ylabel("Temperature (C)")
    axes[0].set_title("Lesson 01 house, CDL calls → IdealLoads supply-air actuators")
    axes[0].grid(alpha=0.3)
    axes[0].legend(loc="best")
    axes[1].step(heat_x, heat_y, where="post", color="darkorange", label="CDL heating call")
    axes[1].step(cool_x, [y + 0.05 for y in cool_y], where="post", color="steelblue", label="CDL cooling call")
    mark_windows(axes[1])
    axes[1].set_yticks([0, 1], ["OFF", "ON"])
    axes[1].set_ylabel("CDL command")
    axes[1].set_xlabel("Hours from co-sim start (interval start, step held to the next start)")
    axes[1].grid(alpha=0.3)
    axes[1].legend(loc="best")
    fig.tight_layout()
    jan_path = out_dir / COSIM_PLOT_NAMES[0]
    fig.savefig(jan_path, dpi=150)
    plt.close(fig)

    rate_x, rate_y = interval_heat_series(rows, "heat_mean_W")
    fig, ax = plt.subplots(figsize=(12, 4.4))
    ax.step(heat_x, heat_y, where="post", color="darkorange", label="CDL heating (Boolean)")
    ax.step(cool_x, cool_y, where="post", color="steelblue", label="CDL cooling (Boolean)")
    mark_windows(ax)
    ax.set_xlabel("Simulated hours across separate weather periods")
    ax.set_ylabel("CDL command")
    ax.set_yticks([0, 1], ["OFF", "ON"])
    ax2 = ax.twinx()
    ax2.step(rate_x, rate_y, where="post", color="firebrick", alpha=0.9, label="SQL interval-mean heating (kW)")
    if any(str(row.get("cool_mean_W", "")).strip() for row in rows):
        cool_rate_x, cool_rate_y = interval_heat_series(rows, "cool_mean_W")
        ax2.step(cool_rate_x, cool_rate_y, where="post", color="cadetblue", alpha=0.7, label="SQL interval-mean cooling (kW)")
    ax2.set_ylabel("Sensible rate (kW)")
    ax.legend(loc="upper left")
    ax2.legend(loc="upper right")
    ax.set_title("CDL calls vs SQL interval-mean heat/cool")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    heat_path = out_dir / COSIM_PLOT_NAMES[1]
    fig.savefig(heat_path, dpi=150)
    plt.close(fig)
    paths = (jan_path, heat_path)
    if update_tracked:
        IMAGES.mkdir(parents=True, exist_ok=True)
        for path in paths:
            shutil.copy2(path, IMAGES / path.name)
        print(f"PASS: refreshed tracked images under {IMAGES}", flush=True)
    return paths


def heating_command(setpoint_c, room_c, previous, half_band=DEADBAND_K):
    """Heating hysteresis: strict inequalities; equality keeps previous."""
    error = setpoint_c - room_c
    if error > half_band:
        return True
    if error < -half_band:
        return False
    return bool(previous)


def cooling_command(setpoint_c, room_c, previous, half_band=DEADBAND_K):
    """Cooling hysteresis on (TRoom - TSetCool)."""
    error = room_c - setpoint_c
    if error > half_band:
        return True
    if error < -half_band:
        return False
    return bool(previous)


def expected_heating_plateaus(setpoint_c=TSET_HEAT_C, half_band: float | None = None):
    d = float(DEADBAND_K if half_band is None else half_band)
    past = d + 0.25
    rooms = (
        setpoint_c,
        setpoint_c - past,
        setpoint_c,
        setpoint_c + past,
        setpoint_c,
        setpoint_c - d / 2,
        setpoint_c - past,
        setpoint_c + d / 2,
        setpoint_c + past,
    )
    previous = False
    plateaus = []
    for room in rooms:
        previous = heating_command(setpoint_c, room, previous, half_band=d)
        plateaus.append((room, previous))
    return plateaus


def expected_cooling_plateaus(setpoint_c=TSET_COOL_C, half_band: float | None = None):
    d = float(DEADBAND_K if half_band is None else half_band)
    past = d + 0.25
    rooms = (
        setpoint_c,
        setpoint_c + past,
        setpoint_c,
        setpoint_c - past,
        setpoint_c,
        setpoint_c + d / 2,
        setpoint_c + past,
        setpoint_c - d / 2,
        setpoint_c - past,
    )
    previous = False
    plateaus = []
    for room in rooms:
        previous = cooling_command(setpoint_c, room, previous, half_band=d)
        plateaus.append((room, previous))
    return plateaus


def check_heating_sequence(read_command, setpoint_c=TSET_HEAT_C, half_band: float | None = None):
    for room, want in expected_heating_plateaus(setpoint_c, half_band):
        got = read_command(room)
        if isinstance(got, tuple):
            got = got[0]
        if bool(got) != want:
            raise AssertionError(f"room {room} C: heating {got}, expected {want}")


def check_cooling_sequence(read_command, setpoint_c=TSET_COOL_C, half_band: float | None = None):
    for room, want in expected_cooling_plateaus(setpoint_c, half_band):
        got = read_command(room)
        if isinstance(got, tuple):
            got = got[1]
        if bool(got) != want:
            raise AssertionError(f"room {room} C: cooling {got}, expected {want}")


class CosimCheckError(RuntimeError):
    """A co-simulation table failed a check. The message says which one."""


class FmuIntervalClock:
    """One FMI 2.0 communication interval per call, starting at t = 0."""

    def __init__(self, slave, refs, dt):
        self.slave = slave
        self.refs = refs
        self.dt = float(dt)
        if self.dt <= 0:
            raise ValueError(f"communication dt must be positive, got {dt}")
        self.time = 0.0
        self._initialized = False
        self.steps = []

    def _set(self, theat_c, tcool_c, room_c):
        self.slave.setReal(
            [self.refs["theat"], self.refs["tcool"], self.refs["troom"]],
            [kelvin(theat_c), kelvin(tcool_c), kelvin(room_c)],
        )

    def _commands(self):
        heating = bool(self.slave.getBoolean([self.refs["heating"]])[0])
        cooling = bool(self.slave.getBoolean([self.refs["cooling"]])[0])
        return heating, cooling

    def advance(self, theat_c, tcool_c, room_c):
        if not self._initialized:
            self._set(theat_c, tcool_c, room_c)
            self.slave.exitInitializationMode()
            self._initialized = True
            self.time = 0.0
        t_k = self.time
        self._set(theat_c, tcool_c, room_c)
        self.slave.doStep(currentCommunicationPoint=t_k, communicationStepSize=self.dt)
        commands = self._commands()
        self.steps.append((t_k, self.dt))
        self.time = t_k + self.dt
        return commands


def check_fmu_hysteresis(variables, half_band=DEADBAND_K):
    """Check the fixed parameters exposed by the course OpenModelica export."""
    params = {v.name: v.start for v in variables if v.causality == "parameter"}
    for block in ("hysHea", "hysCoo"):
        for key, expected in (("uLow", -half_band), ("uHigh", half_band), ("pre_y_start", False)):
            name = f"{block}.{key}"
            raw = params.get(name)
            if key == "pre_y_start":
                matches = str(raw).lower() == "false"
            else:
                matches = raw is not None and float(raw) == expected
            if not matches:
                raise RuntimeError(
                    f"FMU {name}={raw!r}, expected {expected}. Rebuild with labs/tutorial02/export_fmu.py."
                )


class CdlFmu:
    """FMPy wrapper around FmuIntervalClock. Tests inject their own slave instead."""

    def __init__(self, path: Path, dt: float):
        from fmpy import extract, read_model_description
        from fmpy.fmi2 import FMU2Slave

        self.path = Path(path)
        description = read_model_description(str(self.path))
        if description.fmiVersion != "2.0" or description.coSimulation is None:
            raise RuntimeError(f"{self.path} is not an FMI 2.0 co-simulation FMU")
        self.description = description
        self.refs = resolve_fmu_variables(description.modelVariables)
        check_fmu_hysteresis(description.modelVariables)
        self.unzip = extract(str(self.path))
        self.fmu = FMU2Slave(
            guid=description.guid,
            unzipDirectory=self.unzip,
            modelIdentifier=description.coSimulation.modelIdentifier,
            instanceName="HeatingThermostat",
        )
        self.fmu.instantiate()
        self.fmu.setupExperiment(startTime=0.0)
        self.fmu.enterInitializationMode()
        self.clock = FmuIntervalClock(self.fmu, self.refs, dt)

    def advance(self, theat_c: float, tcool_c: float, room_c: float) -> tuple[bool, bool]:
        return self.clock.advance(theat_c, tcool_c, room_c)

    def close(self):
        try:
            self.fmu.terminate()
        finally:
            self.fmu.freeInstance()
            shutil.rmtree(self.unzip)


class PythonHysteresisController:
    """Test-only stand-in matching CDL hysteresis when OpenModelica/FMU is unavailable.

    Not the lesson path — use export_fmu.py + CdlFmu on a lab machine with OpenModelica.
    Same Boolean rules as HeatingThermostat.mo / reference.HeatingThermostat.
    """

    def __init__(self, half_band: float = DEADBAND_K):
        self.half_band = float(half_band)
        self.heating = False
        self.cooling = False

    def advance(self, theat_c: float, tcool_c: float, room_c: float) -> tuple[bool, bool]:
        self.heating = heating_command(theat_c, room_c, self.heating, self.half_band)
        self.cooling = cooling_command(tcool_c, room_c, self.cooling, self.half_band)
        return self.heating, self.cooling

    def close(self):
        return None


def _announce_python_shim(reason: str) -> None:
    banner = (
        "\n"
        "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!\n"
        "  NOT the CDL FMU — PythonHysteresisController test-only shim\n"
        f"  {reason}\n"
        "  Lesson 3 path is --controller fmu (HeatingThermostat.fmu).\n"
        "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!\n"
    )
    print(banner, flush=True)


def make_controller(fmu_path: Path, dt: float, *, mode: str = "fmu"):
    """A missing or invalid FMU must never change the controller under test."""
    if mode == "python":
        _announce_python_shim("requested via --controller python")
        return PythonHysteresisController(), "python-shim"
    if mode != "fmu":
        raise SystemExit("--controller must be fmu or python")
    if not fmu_path.is_file():
        raise SystemExit(f"FAIL: missing CDL FMU {fmu_path}. Run labs/tutorial02/export_fmu.py.")
    source = LESSON02 / "models" / "HeatingThermostat.mo"
    if fmu_path.resolve() == FMU_PATH.resolve() and fmu_path.stat().st_mtime_ns < source.stat().st_mtime_ns:
        raise SystemExit("The thermostat source is newer than the FMU. Run Lesson 2 again.")
    try:
        return CdlFmu(fmu_path, dt), "fmu"
    except Exception as exc:
        raise SystemExit(f"FAIL: could not load CDL FMU {fmu_path} with FMPy: {exc}") from exc


def _dictionary_id(con, name, zone, units, type_name):
    rows = list(con.execute(
        """
        SELECT ReportDataDictionaryIndex, KeyValue, ReportingFrequency, Units, Type, TimestepType
        FROM ReportDataDictionary
        WHERE Name = ?
        """,
        (name,),
    ))
    hits = [
        row for row in rows
        if str(row[1]).strip().upper() == zone.strip().upper()
        and row[2] == "Zone Timestep"
        and row[3] == units
        and row[4] == type_name
    ]
    if len(hits) != 1:
        described = [(row[1], row[2], row[3], row[4], row[5]) for row in rows]
        raise CosimCheckError(
            f"Expected one Zone Timestep {type_name} {name!r} in {units} for {zone!r}, "
            f"found {len(hits)} (dictionary rows: {described})"
        )
    return hits[0][0]


def _series(con, dictionary_id):
    query = """
        SELECT t.TimeIndex, t.Month, t.Day, t.Hour, t.Minute, t.Interval, r.Value
        FROM ReportData r
        JOIN Time t ON r.TimeIndex = t.TimeIndex
        JOIN EnvironmentPeriods e ON t.EnvironmentPeriodIndex = e.EnvironmentPeriodIndex
        WHERE r.ReportDataDictionaryIndex = ?
          AND e.EnvironmentType = ?
          AND t.WarmupFlag = 0
        ORDER BY t.TimeIndex
    """
    out = {}
    for time_index, month, day, hour, minute, interval, value in con.execute(
        query, (dictionary_id, WEATHER_ENVIRONMENT)
    ):
        if interval is None or int(interval) <= 0:
            raise CosimCheckError(f"TimeIndex {time_index} has no positive Interval (minutes)")
        if not math.isfinite(float(value)):
            raise CosimCheckError(f"{time_index} value is not finite")
        if time_index in out:
            raise CosimCheckError(f"Duplicate SQL data at TimeIndex {time_index}")
        out[time_index] = {
            "month": int(month), "day": int(day), "hour": int(hour), "minute": int(minute),
            "interval_s": int(interval) * 60.0,
            "value": float(value),
        }
    return out


def read_zone_timestep_hvac(sql_path, zone=ZONE_NAME, *, supply_node=None):
    with closing(sqlite3.connect(sql_path)) as con:
        heat_id = _dictionary_id(con, HEAT_RATE, zone, "W", "Avg")
        heat_e = _dictionary_id(con, HEAT_ENERGY, zone, "J", "Sum")
        cool_id = _dictionary_id(con, COOL_RATE, zone, "W", "Avg")
        cool_e = _dictionary_id(con, COOL_ENERGY, zone, "J", "Sum")
        heat = _series(con, heat_id)
        heat_j = _series(con, heat_e)
        cool = _series(con, cool_id)
        cool_j = _series(con, cool_e)
        supply = {}
        if supply_node:
            for key, (variable, units) in SUPPLY_REPORTS.items():
                index = _dictionary_id(con, variable, supply_node, units, "Avg")
                supply[key] = _series(con, index)
                if set(supply[key]) != set(heat):
                    raise CosimCheckError(f"Incomplete supply node series for {variable}")
    if set(heat) != set(heat_j):
        raise CosimCheckError("Heating rate and heating energy do not share TimeIndex values")
    if set(cool) != set(heat):
        raise CosimCheckError("Cooling rate TimeIndex values do not match heating")
    if set(cool_j) != set(heat):
        raise CosimCheckError("Cooling energy TimeIndex values do not match heating")
    rows = []
    for time_index in sorted(heat):
        rate = heat[time_index]
        rows.append({
            "month": rate["month"], "day": rate["day"], "hour": rate["hour"], "minute": rate["minute"],
            "interval_s": rate["interval_s"],
            **{key: data[time_index]["value"] for key, data in supply.items()},
            "heat_mean_W": rate["value"],
            "heat_energy_J": heat_j[time_index]["value"],
            "cool_mean_W": cool[time_index]["value"],
            "cool_energy_J": cool_j[time_index]["value"],
        })
    if not rows:
        raise CosimCheckError(f"No weather-run zone-timestep heating rows for {zone}")
    return rows


def reconcile_sensible_energy(intervals, *, rate_key, energy_key, tolerance=1e-4):
    rate_j = 0.0
    energy_j = 0.0
    for i, row in enumerate(intervals):
        seconds = _fnum(row, "interval_s")
        calculated = _fnum(row, rate_key) * seconds
        reported = _fnum(row, energy_key)
        if seconds <= 0 or min(calculated, reported) < 0 or not math.isclose(
            calculated, reported, rel_tol=tolerance, abs_tol=1.0
        ):
            raise CosimCheckError(f"Interval {i}: {rate_key} gives {calculated} J vs {reported} J")
        rate_j += calculated
        energy_j += reported
    kwh_rate = rate_j / JOULES_PER_KWH
    kwh_energy = energy_j / JOULES_PER_KWH
    scale = max(abs(energy_j), 1.0)
    relative = abs(rate_j - energy_j) / scale
    if abs(rate_j - energy_j) > 1.0 and relative > tolerance:
        raise CosimCheckError(
            f"{rate_key} integrates to {kwh_rate:.6f} kWh but {energy_key} reports "
            f"{kwh_energy:.6f} kWh (relative {relative:.3e})"
        )
    return kwh_rate, kwh_energy, relative


def merge_sql_hvac(rows, intervals):
    by_stamp = {(row["month"], row["day"], row["hour"], row["minute"]): row for row in intervals}
    if len(by_stamp) != len(intervals):
        raise CosimCheckError("SQL heating rows repeat a month/day/hour/minute stamp")
    for row in rows:
        stamp = (int(row["month"]), int(row["day"]), int(row["hour"]), int(row["minute"]))
        sql = by_stamp.pop(stamp, None)
        if sql is None:
            raise CosimCheckError(f"No SQL zone-timestep row at {stamp}")
        if abs(sql["interval_s"] - (_fnum(row, "t_end_s") - _fnum(row, "t_start_s"))) > 1.0:
            raise CosimCheckError(
                f"SQL interval {sql['interval_s']} s does not match the co-sim step at {stamp}"
            )
        for key in SUPPLY_REPORTS:
            row[key] = sql[key]
        row["heat_mean_W"] = f"{sql['heat_mean_W']:.4f}"
        row["heat_energy_J"] = f"{sql['heat_energy_J']:.4f}"
        row["cool_mean_W"] = "" if sql["cool_mean_W"] is None else f"{sql['cool_mean_W']:.4f}"
        row["cool_energy_J"] = "" if sql["cool_energy_J"] is None else f"{sql['cool_energy_J']:.4f}"
    if by_stamp:
        raise CosimCheckError("SQL contains unmatched zone timesteps")
    return rows


def verify_feedback(rows):
    """Each new measurement must be the prior result, except after a new warmup."""
    for prior, current in zip(rows, rows[1:]):
        if prior["month"] == current["month"]:
            # These columns are both recorded to four decimal places.
            if abs(_fnum(prior, "zone_C") - _fnum(current, "T_in_C")) > 0.0001:
                raise CosimCheckError(f"{current['time']}: controller input differs from prior room result")


def verify_supply(row, design_flow):
    """Check measured node conditions. Temperature and humidity are undefined at zero flow."""
    flow, temp = supply_air_command(_flag(row, "heating"), _flag(row, "cooling"), flow_kg_s=design_flow)
    targets = {"supply_flow_kg_s": (flow, 1e-5)}
    if flow:
        targets["supply_temp_C"] = (temp, 0.01)
        targets["supply_humidity_kg_kg"] = (SUPPLY_HUMIDITY_RATIO, 1e-6)
    for key, (expected, tolerance) in targets.items():
        actual = _fnum(row, key)
        if abs(actual - expected) > tolerance:
            raise CosimCheckError(f"{row['time']}: {key} measured {actual}, commanded {expected}")


def _flag(row, key):
    raw = str(row.get(key, "")).strip()
    if raw in ("1", "1.0", "True", "true"):
        return True
    if raw in ("0", "0.0", "False", "false"):
        return False
    raise CosimCheckError(f"{key} command is not 0 or 1: {raw!r}")


def period_day_count(periods: list[tuple[int, int, int, int]]) -> int:
    total = 0
    for sm, sd, em, ed in periods:
        if sm != em:
            raise CosimCheckError("Each run period must stay inside one calendar month")
        total += ed - sd + 1
    return total


def validate_cosim_rows(
    rows,
    *,
    n_days,
    steps_per_hour,
    off_tolerance_W=OFF_HEAT_TOLERANCE_W,
    off_cool_tolerance_W=OFF_COOL_TOLERANCE_W,
    require_heating_actuator: bool = True,
    require_cooling_actuator: bool = True,
    heat_setpoint_c: float | None = None,
    cool_setpoint_c: float | None = None,
):
    """Check the co-simulation table. Returns a summary dict.

    By default both heating and cooling actuators must be exercised (ON under
    demand delivers heat/cool, OFF stays near zero). Unit tests that only cover
    one season can set require_cooling_actuator=False (or heating) explicitly.
    """
    heat_sp = TSET_HEAT_C if heat_setpoint_c is None else float(heat_setpoint_c)
    cool_sp = TSET_COOL_C if cool_setpoint_c is None else float(cool_setpoint_c)
    if steps_per_hour not in ALLOWED_STEPS_PER_HOUR:
        raise CosimCheckError(f"steps_per_hour must be one of {ALLOWED_STEPS_PER_HOUR}")
    if n_days < 1:
        raise CosimCheckError("n_days must be at least 1")
    expected = n_days * 24 * steps_per_hour
    if len(rows) != expected:
        raise CosimCheckError(f"Expected {expected} rows, found {len(rows)} (truncated or extra)")
    dt = 3600.0 / steps_per_hour
    for i, row in enumerate(rows):
        t0 = _fnum(row, "t_start_s")
        t1 = _fnum(row, "t_end_s")
        if abs(t0 - i * dt) > 1e-6 or abs(t1 - t0 - dt) > 1e-6:
            raise CosimCheckError(f"Row {i} is not the uniform grid point {i * dt:g} plus {dt:g} s")
        _fnum(row, "T_in_C")
        _fnum(row, "zone_C")
        _fnum(row, "outdoor_C")
        _fnum(row, "heat_sample_W")
        heat_on = _flag(row, "heating")
        cool_on = _flag(row, "cooling")
        if heat_on and cool_on:
            raise CosimCheckError(f"Row {i}: heating and cooling both ON")
        for mode, on, tolerance in (("heat", heat_on, off_tolerance_W),
                                    ("cool", cool_on, off_cool_tolerance_W)):
            delivered = _fnum(row, f"{mode}_mean_W")
            if delivered < 0 or (on and delivered < MIN_ACTUATOR_EFFECT_W):
                raise CosimCheckError(f"Ignored {mode}ing actuator or invalid delivery at row {i}: {delivered} W")
            if not on and delivered > tolerance:
                raise CosimCheckError(f"Row {i}: {mode}ing OFF delivered {delivered:.1f} W, above {tolerance:g} W")

    heat_on_rows = [row for row in rows if _flag(row, "heating")]
    cool_on_rows = [row for row in rows if _flag(row, "cooling")]
    # Every ON and OFF interval has already passed the delivery check above.
    heated = len(heat_on_rows) < len(rows) and any(
        _fnum(r, "outdoor_C") < DEMAND_OUTDOOR_BELOW_C and _fnum(r, "T_in_C") < heat_sp
        for r in heat_on_rows
    )
    cooled = len(cool_on_rows) < len(rows) and any(
        _fnum(r, "outdoor_C") > DEMAND_OUTDOOR_ABOVE_C and _fnum(r, "T_in_C") > cool_sp
        for r in cool_on_rows
    )
    if require_heating_actuator and not heated:
        raise CosimCheckError("Heating actuator was not exercised (need ON in cold weather and OFF)")
    if require_cooling_actuator and not cooled:
        raise CosimCheckError("Cooling actuator was not exercised (need ON in warm weather and OFF)")

    low = heat_sp - BAND_TOLERANCE_K
    high = cool_sp + BAND_TOLERANCE_K
    in_band = sum(1 for row in rows if low <= _fnum(row, "zone_C") <= high)
    band_fraction = in_band / len(rows)
    if band_fraction < BAND_FRACTION_MIN:
        raise CosimCheckError(
            f"Room stayed in [{low:.1f}, {high:.1f}] C for only {band_fraction:.1%} of "
            f"timesteps (need >= {BAND_FRACTION_MIN:.0%})"
        )
    comfort_in = sum(
        1
        for row in rows
        if COMFORT_REPORT_LOW_C <= _fnum(row, "zone_C") <= COMFORT_REPORT_HIGH_C
    )
    comfort_fraction = comfort_in / len(rows)

    switches = 0
    previous = (_flag(rows[0], "heating"), _flag(rows[0], "cooling"))
    for prior, row in zip(rows, rows[1:]):
        state = (_flag(row, "heating"), _flag(row, "cooling"))
        if state != previous and prior.get("month") == row.get("month"):
            switches += 1
        previous = state
    zone = [_fnum(row, "zone_C") for row in rows]
    heat_on_seconds = sum((_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in heat_on_rows)
    cool_on_seconds = sum((_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in cool_on_rows)
    total_seconds = _fnum(rows[-1], "t_end_s") - _fnum(rows[0], "t_start_s")
    heat_j = sum(_fnum(row, "heat_mean_W") * (_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in rows)
    cool_j = sum(_fnum(row, "cool_mean_W") * (_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in rows)
    return {
        "rows": len(rows),
        "switches": switches,
        "room_min_C": min(zone),
        "room_max_C": max(zone),
        "band_low_C": low,
        "band_high_C": high,
        "band_fraction": band_fraction,
        "comfort_low_C": COMFORT_REPORT_LOW_C,
        "comfort_high_C": COMFORT_REPORT_HIGH_C,
        "comfort_fraction": comfort_fraction,
        "heat_kWh": heat_j / JOULES_PER_KWH,
        "cool_kWh": cool_j / JOULES_PER_KWH,
        "command_on_fraction": heat_on_seconds / total_seconds if total_seconds else 0.0,
        "cooling_on_fraction": cool_on_seconds / total_seconds if total_seconds else 0.0,
        "actuator": "changed" if heated else "not exercised",
        "cool_actuator": "changed" if cooled else "not exercised",
        "simultaneous_heat_cool": sum(_flag(r, "cooling") for r in heat_on_rows),
        "heat_off_rows": len(rows) - len(heat_on_rows),
        "cool_off_rows": len(rows) - len(cool_on_rows),
    }


def energyplus_error_summary(err_path: Path, *, max_lines: int = 40) -> str:
    """Return Severe/Fatal lines from eplusout.err (or a short note if missing)."""
    if not err_path.is_file():
        return f"(no error file at {err_path})"
    lines = err_path.read_text(encoding="utf-8", errors="replace").splitlines()
    interesting = [
        line for line in lines
        if "** Severe **" in line or "** Fatal **" in line or line.strip().startswith("Fatal")
    ]
    if not interesting:
        interesting = lines[-max_lines:]
    return "\n".join(interesting[-max_lines:])


def ensure_house_idf() -> Path:
    """Rebuild from the current Lesson 1 inputs, even after an earlier standalone run."""
    sys.path.insert(0, str(LESSON01))
    from paths import epw_path, find_openstudio  # noqa: E402

    out = ROOT / "energyplus" / "house"
    out.mkdir(parents=True, exist_ok=True)
    (out / "house.idf").unlink(missing_ok=True)
    subprocess.run(
        [str(find_openstudio()), "execute_python_script", "build_model.py", "house", str(epw_path()), str(out)],
        cwd=LESSON01, check=True,
    )
    built = out / "house.idf"
    if not built.is_file():
        raise SystemExit(f"OpenStudio did not write {built}")
    return built


def energyplus_dir() -> Path:
    # Use the engine that matches OpenStudio’s IDF, independently of Lesson 0.
    sys.path.insert(0, str(LESSON05))
    from viewer_paths import bundled_energyplus_dir  # noqa: E402

    return bundled_energyplus_dir()


def default_periods(*, winter_days: int = 4, summer_days: int = 3) -> list[tuple[int, int, int, int]]:
    """January 1..winter_days and July 1..summer_days (same total days as an old 7-day Jan run)."""
    if winter_days < 1 or summer_days < 1:
        raise ValueError("winter_days and summer_days must be at least 1")
    return [(1, 1, 1, winter_days), (7, 1, 7, summer_days)]


def run_cosim(
    fmu_path: Path,
    *,
    periods: list[tuple[int, int, int, int]] | None = None,
    end_day: int | None = None,
    steps_per_hour: int = 6,
    udp: str | None = None,
    controller_mode: str = "fmu",
    update_images: bool = False,
) -> Path:
    global TSET_HEAT_C, TSET_COOL_C, TSET_C
    if controller_mode == "python" and (udp or update_images):
        raise SystemExit("The test shim cannot publish CDL live data or update lesson images")
    # Do not leave an earlier CSV looking like the result of a failed rerun.
    work = ROOT / "energyplus" / "cosim"
    csv_path = work / ("cosim.csv" if controller_mode == "fmu" else "cosim_python_shim.csv")
    csv_path.unlink(missing_ok=True)
    # Prefer Lesson 0 G36 results when present; module defaults stay house.json for tests.
    runtime_setpoints = load_setpoints()
    TSET_HEAT_C = float(runtime_setpoints["heating_setpoint_c"])
    TSET_COOL_C = float(runtime_setpoints["cooling_setpoint_c"])
    TSET_C = TSET_HEAT_C
    design_flow = SUPPLY_FLOW_KG_S
    print(
        f"Setpoints heat={TSET_HEAT_C:g} C / cool={TSET_COOL_C:g} C "
        f"({runtime_setpoints['source']})",
        flush=True,
    )
    print(
        f"IdealLoads supply: heat {HEAT_SUPPLY_AIR_C:.0f} C / cool {COOL_SUPPLY_AIR_C:.0f} C "
        f"at {design_flow:.4f} kg/s, humidity ratio {SUPPLY_HUMIDITY_RATIO:g} kg/kg when on",
        flush=True,
    )
    if steps_per_hour not in ALLOWED_STEPS_PER_HOUR:
        raise SystemExit(f"--steps-per-hour must be one of {ALLOWED_STEPS_PER_HOUR}")
    if end_day is not None:
        periods = [(1, 1, 1, end_day)]
    if periods is None:
        periods = default_periods()
    n_days = period_day_count(periods)

    sys.path.insert(0, str(LESSON05))
    from viewer_paths import epw_path  # noqa: E402
    from live_stream import (  # noqa: E402
        COOL_VAR, HEAT_VAR, names_from_idf, timestep_end,
    )

    source = ensure_house_idf()
    idf = work / "house_cdl.idf"
    schedules = prepare_idf(
        source,
        idf,
        periods=periods,
        steps_per_hour=steps_per_hour,
        heat_setpoint_c=TSET_HEAT_C,
        cool_setpoint_c=TSET_COOL_C,
    )
    ideal_unit = schedules["ideal_loads_unit"]
    zones, surfaces = names_from_idf(idf)
    if not any(name.upper() == ZONE_NAME for name in zones):
        raise SystemExit(f"{idf} has no {ZONE_NAME} zone")

    eplus = energyplus_dir()
    sys.path.insert(0, str(eplus))
    from pyenergyplus.api import EnergyPlusAPI  # noqa: E402

    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    api.runtime.set_console_output_status(state, False)
    for zone in zones:
        api.exchange.request_variable(state, "Zone Mean Air Temperature", zone)
        api.exchange.request_variable(state, HEAT_VAR, zone)
        api.exchange.request_variable(state, COOL_VAR, zone)
    for surface in surfaces:
        api.exchange.request_variable(state, "Surface Inside Face Temperature", surface)
    api.exchange.request_variable(state, "Site Outdoor Air Drybulb Temperature", "Environment")

    target = None
    sock = None
    if udp:
        host, _, port = udp.rpartition(":")
        target = (host or "127.0.0.1", int(port or "8765"))
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    dt = 3600.0 / steps_per_hour
    controller, controller_label = make_controller(fmu_path, dt, mode=controller_mode)
    last_environment = None
    previous_calls = (False, False)
    rows = []
    handles = {}
    flow_act = [-1]
    temp_act = [-1]
    humid_act = [-1]
    errors = []
    clock = {"index": 0, "key": None}
    pending = {}

    def fail(message):
        errors.append(message)
        print("ERROR:", message, flush=True)
        api.runtime.stop_simulation(state)

    def ensure_handles(st):
        if handles:
            return True
        for zone in zones:
            handles[("z", zone)] = api.exchange.get_variable_handle(st, "Zone Mean Air Temperature", zone)
            handles[("h", zone)] = api.exchange.get_variable_handle(st, HEAT_VAR, zone)
            handles[("c", zone)] = api.exchange.get_variable_handle(st, COOL_VAR, zone)
        for surface in surfaces:
            handles[("s", surface)] = api.exchange.get_variable_handle(st, "Surface Inside Face Temperature", surface)
        handles["oat"] = api.exchange.get_variable_handle(st, "Site Outdoor Air Drybulb Temperature", "Environment")
        room_key = next(zone for zone in zones if zone.upper() == ZONE_NAME)
        missing = [
            key for key, handle in handles.items()
            if handle < 0 and (
                key == "oat"
                or (isinstance(key, tuple) and key[0] in ("z", "s"))
                or key in (("h", room_key), ("c", room_key))
            )
        ]
        if missing:
            fail(f"Missing EnergyPlus variables: {missing}")
            return False
        return True

    def ensure_actuators(st):
        if min(flow_act[0], temp_act[0], humid_act[0]) >= 0:
            return True
        flow_act[0] = api.exchange.get_actuator_handle(
            st, IDEAL_LOADS_COMPONENT, ACTUATOR_FLOW, ideal_unit
        )
        temp_act[0] = api.exchange.get_actuator_handle(
            st, IDEAL_LOADS_COMPONENT, ACTUATOR_TEMP, ideal_unit
        )
        humid_act[0] = api.exchange.get_actuator_handle(
            st, IDEAL_LOADS_COMPONENT, ACTUATOR_HUMIDITY, ideal_unit
        )
        if min(flow_act[0], temp_act[0], humid_act[0]) < 0:
            # Dump IdealLoads rows from the API catalog to help debug name mismatches.
            try:
                catalog = api.exchange.list_available_api_data_csv(st)
                text = catalog.decode("utf-8", errors="replace") if isinstance(catalog, (bytes, bytearray)) else str(catalog)
                ideal_lines = [line for line in text.splitlines() if "Ideal Loads" in line]
                hint = "\n".join(ideal_lines[:12]) or "(no Ideal Loads rows in API catalog)"
            except Exception as exc:  # noqa: BLE001
                hint = f"(could not list API data: {exc})"
            fail(
                f"No IdealLoads actuators for {ideal_unit!r} "
                f"({IDEAL_LOADS_COMPONENT!r} / {ACTUATOR_FLOW!r} + {ACTUATOR_TEMP!r} + {ACTUATOR_HUMIDITY!r}). "
                f"API catalog Ideal Loads rows:\n{hint}"
            )
            return False
        return True

    def apply_supply(st, flow_kg_s: float, temp_c: float):
        api.exchange.set_actuator_value(st, flow_act[0], float(flow_kg_s))
        api.exchange.set_actuator_value(st, temp_act[0], float(temp_c))
        if flow_kg_s > 0:
            api.exchange.set_actuator_value(st, humid_act[0], SUPPLY_HUMIDITY_RATIO)
        else:
            api.exchange.reset_actuator(st, humid_act[0])

    def on_begin(st):
        nonlocal controller, last_environment, previous_calls
        if not api.exchange.api_data_fully_ready(st):
            return
        if not ensure_actuators(st):
            return
        # Sizing / warmup: leave IdealLoads under DualSetpoint (do not override).
        if api.exchange.kind_of_sim(st) != 3 or api.exchange.warmup_flag(st):
            api.exchange.reset_actuator(st, flow_act[0])
            api.exchange.reset_actuator(st, temp_act[0])
            api.exchange.reset_actuator(st, humid_act[0])
            return
        if not ensure_handles(st):
            return
        stamp = (
            api.exchange.month(st), api.exchange.day_of_month(st),
            api.exchange.hour(st), api.exchange.zone_time_step_number(st),
            api.exchange.current_environment_num(st),
        )
        if stamp == clock["key"]:
            apply_supply(
                st,
                pending.get("flow_kg_s", 0.0),
                pending.get("supply_C", HEAT_SUPPLY_AIR_C),
            )
            return
        clock["key"] = stamp
        n = api.exchange.num_time_steps_in_hour(st)
        if n != steps_per_hour:
            fail(f"EnergyPlus is using {n} steps/hour; the controller cadence is {steps_per_hour}")
            return
        t_k = clock["index"] * dt
        room_key = next(zone for zone in zones if zone.upper() == ZONE_NAME)
        room_c = api.exchange.get_variable_value(st, handles[("z", room_key)])
        if not math.isfinite(room_c):
            fail(f"Non-finite zone temperature at t_k={t_k:.0f} s")
            return
        try:
            # July follows a separate warmup. No thermostat memory crosses that gap.
            environment = stamp[-1]
            if last_environment is not None and last_environment != environment:
                controller.close()
                controller, _ = make_controller(fmu_path, dt, mode=controller_mode)
                previous_calls = (False, False)
            last_environment = environment
            heating_on, cooling_on = controller.advance(TSET_HEAT_C, TSET_COOL_C, room_c)
            # Independent check on the actual input before CSV rounding. Only the FMU drives the plant.
            expected = (heating_command(TSET_HEAT_C, room_c, previous_calls[0]),
                        cooling_command(TSET_COOL_C, room_c, previous_calls[1]))
            if (heating_on, cooling_on) != expected:
                raise CosimCheckError(f"Calls {(heating_on, cooling_on)} at {room_c} C, expected {expected}")
            previous_calls = heating_on, cooling_on
            flow_kg_s, supply_c = supply_air_command(heating_on, cooling_on, flow_kg_s=design_flow)
        except (Exception, SystemExit) as exc:
            fail(f"Controller step failed at t_k={t_k:.0f} s: {exc}")
            return
        apply_supply(st, flow_kg_s, supply_c)
        pending["heating"] = heating_on
        pending["cooling"] = cooling_on
        pending["flow_kg_s"] = flow_kg_s
        pending["supply_C"] = supply_c
        pending["t_start_s"] = t_k
        pending["T_in_C"] = room_c
        clock["index"] += 1

    def on_end(st):
        if errors or not pending or api.exchange.kind_of_sim(st) != 3 or api.exchange.warmup_flag(st):
            return
        if not ensure_handles(st):
            return
        n = max(1, api.exchange.num_time_steps_in_hour(st))
        hh, mm = timestep_end(api.exchange.hour(st), api.exchange.zone_time_step_number(st), n)
        outdoor = api.exchange.get_variable_value(st, handles["oat"])
        zone_temps = [api.exchange.get_variable_value(st, handles[("z", zone)]) for zone in zones]
        surface_temps = [api.exchange.get_variable_value(st, handles[("s", surface)]) for surface in surfaces]
        hvac_names, heat_w, cool_w = [], [], []
        for zone in zones:
            if handles[("h", zone)] < 0 or handles[("c", zone)] < 0:
                continue
            hvac_names.append(zone)
            heat_w.append(api.exchange.get_variable_value(st, handles[("h", zone)]))
            cool_w.append(api.exchange.get_variable_value(st, handles[("c", zone)]))
        room_key = next(zone for zone in zones if zone.upper() == ZONE_NAME)
        if room_key not in hvac_names:
            fail(f"No sensible heating sample for {room_key}")
            return
        heat_sample = heat_w[hvac_names.index(room_key)]
        cool_sample = cool_w[hvac_names.index(room_key)]
        if not math.isfinite(heat_sample) or not math.isfinite(cool_sample):
            fail("Non-finite HVAC sample at the end of the zone timestep")
            return
        packet = live_packet(
            month=api.exchange.month(st), day=api.exchange.day_of_month(st),
            hour=hh, minute=mm, steps_per_hour=n, outdoor=round(float(outdoor), 2),
            zones=zones, zone_temps=[round(float(value), 3) for value in zone_temps],
            surfaces=surfaces, surface_temps=[round(float(value), 3) for value in surface_temps],
            hvac_names=hvac_names,
            heat_w=[round(float(value), 1) for value in heat_w],
            cool_w=[round(float(value), 1) for value in cool_w],
            cdl_heating="ON" if pending["heating"] else "OFF",
            cdl_cooling="ON" if pending["cooling"] else "OFF",
        )
        if sock is not None:
            sock.sendto(json.dumps(packet).encode(), target)
        room_index = zones.index(room_key)
        t_start = pending["t_start_s"]
        t_end = t_start + dt
        rows.append({
            "t_start_s": f"{t_start:.1f}",
            "t_end_s": f"{t_end:.1f}",
            "time_s": f"{t_end:.1f}",
            "time": packet["time"],
            "controller": controller_label,
            "month": str(packet["month"]),
            "day": str(packet["day"]),
            "hour": str(packet["hour"]),
            "minute": str(packet["minute"]),
            "T_in_C": f"{pending['T_in_C']:.4f}",
            "outdoor_C": f"{float(outdoor):.4f}",
            "zone_C": f"{float(zone_temps[room_index]):.4f}",
            "heating": "1" if pending["heating"] else "0",
            "cooling": "1" if pending["cooling"] else "0",
            "heat_sample_W": f"{heat_sample:.4f}",
            "cool_sample_W": f"{cool_sample:.4f}",
            "heat_mean_W": "",
            "cool_mean_W": "",
            "heat_energy_J": "",
            "cool_energy_J": "",
            "heat_W": f"{heat_sample:.4f}",
        })
        pending.clear()

    api.runtime.callback_begin_zone_timestep_after_init_heat_balance(state, on_begin)
    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, on_end)
    out = work / "output"
    period_note = ", ".join(f"{sm}/{sd}-{em}/{ed}" for sm, sd, em, ed in periods)
    print(
        f"EnergyPlus {eplus} + {controller_label}, periods {period_note}, "
        f"{steps_per_hour} steps/hour; heat={TSET_HEAT_C:g} C cool={TSET_COOL_C:g} C",
        flush=True,
    )
    if target:
        print(f"UDP {target[0]}:{target[1]} (Lesson 5 LiveClient)", flush=True)
    err_path = out / "eplusout.err"
    sql_path = out / "eplusout.sql"
    sql_path.unlink(missing_ok=True)
    err_path.unlink(missing_ok=True)
    code = api.runtime.run_energyplus(state, ["-d", str(out), "-w", str(epw_path()), str(idf)])
    if sock is not None:
        sock.close()
    api.state_manager.delete_state(state)
    if errors or code != 0:
        # Surface EnergyPlus Severe/Fatal lines before FMU teardown can mask them.
        print("EnergyPlus error summary:", flush=True)
        print(energyplus_error_summary(err_path), flush=True)
    try:
        controller.close()
    except Exception as exc:
        if not errors and code == 0:
            raise SystemExit(f"Controller teardown failed: {exc}") from exc
        print(f"WARNING: FMU close failed: {exc}", flush=True)
    if errors:
        raise SystemExit(errors[0])
    if code != 0:
        raise SystemExit(
            f"EnergyPlus failed (exit {code}); see {err_path}\n"
            f"{energyplus_error_summary(err_path)}"
        )
    if not err_path.exists():
        raise SystemExit("Missing EnergyPlus end-of-run diagnostics")
    diagnostics = err_path.read_text(errors="replace")
    if "Completed Successfully" not in diagnostics or re.search(r"\*\*\s*(Severe|Fatal)\s*\*\*", diagnostics):
        raise SystemExit(f"EnergyPlus run incomplete or severe errors reported. Inspect {err_path}")
    print(diagnostics.strip().splitlines()[-1])
    if not rows:
        raise SystemExit("Co-simulation produced no timesteps")
    if not sql_path.is_file():
        raise SystemExit(f"EnergyPlus did not write {sql_path}")
    try:
        intervals = read_zone_timestep_hvac(sql_path, supply_node=schedules["supply_node"])
        merge_sql_hvac(rows, intervals)
        verify_feedback(rows)
        for row in rows:
            verify_supply(row, design_flow)
        heat_kwh, heat_sql_kwh, heat_rel = reconcile_sensible_energy(
            intervals, rate_key="heat_mean_W", energy_key="heat_energy_J",
        )
        cool_kwh, cool_sql_kwh, cool_rel = reconcile_sensible_energy(
            intervals, rate_key="cool_mean_W", energy_key="cool_energy_J",
        )
        months = {period[0] for period in periods}
        if {int(row["month"]) for row in rows} != months:
            raise CosimCheckError("Weather windows do not match requested months")
        summary = validate_cosim_rows(
            rows,
            n_days=n_days,
            steps_per_hour=steps_per_hour,
            require_heating_actuator=True,
            require_cooling_actuator=(7 in months) or (6 in months) or (8 in months),
            heat_setpoint_c=TSET_HEAT_C,
            cool_setpoint_c=TSET_COOL_C,
        )
    except CosimCheckError as exc:
        raise SystemExit(f"Co-simulation check failed: {exc}") from exc
    if abs(summary["heat_kWh"] - heat_kwh) > 1e-6:
        raise SystemExit("Row heating total does not match the SQL rate integral")
    if abs(summary["cool_kWh"] - cool_kwh) > 1e-6:
        raise SystemExit("Row cooling total does not match the SQL rate integral")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CSV_FIELDS))
        writer.writeheader()
        writer.writerows(rows)
    figures = write_plots(rows, update_tracked=update_images) if controller_mode == "fmu" else None
    print(f"PASS: {summary['rows']} timesteps on a uniform {dt:.0f} s grid ({n_days} days)")
    print("PASS: finite room and HVAC data, each window feeds room results into the next controller step")
    print(
        f"PASS: {controller_label} calls match hysteresis and measured IdealLoads supply air "
        f"({IDEAL_LOADS_COMPONENT!r} {ACTUATOR_FLOW!r}+{ACTUATOR_TEMP!r}+{ACTUATOR_HUMIDITY!r} on {ideal_unit!r}; "
        f"controller={controller_label})"
    )
    print(
        f"PASS: heating OFF <= {OFF_HEAT_TOLERANCE_W:.0f} W; "
        f"cooling OFF <= {OFF_COOL_TOLERANCE_W:.0f} W"
    )
    print(
        f"PASS: simultaneous heat+cool timesteps = {summary['simultaneous_heat_cool']} "
        "(must be 0)"
    )
    print(
        f"Observed heating actuator effect {summary['actuator']}; "
        f"cooling actuator effect {summary['cool_actuator']}"
    )
    print(f"Observed switches {summary['switches']}")
    print(
        f"PASS: room {summary['room_min_C']:.2f} to {summary['room_max_C']:.2f} C; "
        f"validator band [{summary['band_low_C']:.1f}, {summary['band_high_C']:.1f}] C "
        f"(setpoints ±{BAND_TOLERANCE_K} K) {summary['band_fraction']:.1%}; "
        f"all-hours screen [{summary['comfort_low_C']:.0f}, {summary['comfort_high_C']:.0f}] C "
        f"{summary['comfort_fraction']:.1%}"
    )
    for month in sorted(months):
        temps = [_fnum(row, "zone_C") for row in rows if int(row["month"]) == month]
        outside = sum(not COMFORT_REPORT_LOW_C <= temp <= COMFORT_REPORT_HIGH_C for temp in temps)
        print(f"Month {month}: {outside}/{len(temps)} ({outside/len(temps):.1%}) outside "
              f"20–26 C, min {min(temps):.2f} C, max {max(temps):.2f} C")
    print(f"PASS: sensible heating {heat_kwh:.4f} kWh (SQL energy {heat_sql_kwh:.4f} kWh)")
    print(f"PASS: sensible cooling {cool_kwh:.4f} kWh (SQL energy {cool_sql_kwh:.4f} kWh)")
    print(
        f"Observed heating ON fraction {summary['command_on_fraction']:.4f}; "
        f"cooling ON fraction {summary['cooling_on_fraction']:.4f}"
    )
    print(f"PASS: wrote {csv_path}")
    if figures:
        print(f"PASS: plots under {figures[0].parent}: {figures[0].name}, {figures[1].name}")
    return csv_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fmu", type=Path, default=FMU_PATH)
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="If set, run only January 1..DAYS (legacy single-period mode).",
    )
    parser.add_argument("--winter-days", type=int, default=4, help="January days (default 4)")
    parser.add_argument("--summer-days", type=int, default=3, help="July days (default 3)")
    parser.add_argument(
        "--steps-per-hour", "--cadence", type=int, default=6,
        help="Zone timesteps per hour. Sets both the EnergyPlus zone timestep and the "
             "FMU communication interval (6 = 10 min, 12 = 5 min).",
    )
    parser.add_argument("--udp", default="", help="host:port for Lesson 5 live datagrams, e.g. 127.0.0.1:8765")
    parser.add_argument(
        "--controller",
        choices=("fmu", "python"),
        default="fmu",
        help="fmu requires HeatingThermostat.fmu (default). python is an explicit test-only CI shim.",
    )
    parser.add_argument(
        "--update-images",
        action="store_true",
        help="Also copy cosim_*.png into tracked labs/tutorial03/images/ "
             "(default writes only to gitignored results/)",
    )
    args = parser.parse_args(argv)
    common = dict(
        steps_per_hour=args.steps_per_hour,
        udp=args.udp or None,
        controller_mode=args.controller,
        update_images=args.update_images,
    )
    if args.days is not None:
        if args.days < 1 or args.days > 31:
            raise SystemExit("--days must be from 1 to 31")
        run_cosim(args.fmu, end_day=args.days, **common)
    else:
        if args.winter_days < 1 or args.summer_days < 1:
            raise SystemExit("--winter-days and --summer-days must be at least 1")
        run_cosim(
            args.fmu,
            periods=default_periods(winter_days=args.winter_days, summer_days=args.summer_days),
            **common,
        )


if __name__ == "__main__":
    main()
