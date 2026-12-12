"""Co-simulate the CDL heating thermostat FMU with the Lesson 01 EnergyPlus house.

The house (OpenStudio ideal loads, calibrated infiltration and lights) is the plant.
HeatingThermostat.fmu is the controller. At every weather-run zone timestep, after
warmup and sizing, this runner:

  1. reads ZONE ONE air temperature from the EnergyPlus Python API
  2. steps the FMU (FMPy, FMI 2.0 co-simulation) with TSet and TRoom in kelvin
  3. writes the heating setpoint schedule: 21.5 C while the CDL output is ON,
     -50 C while it is OFF, so the ideal-loads system heats only on command
  4. records the timestep and, with --udp, sends the same JSON datagram Lesson 05's
     LiveClient reads (live_stream.py)

    python labs/tutorial04/export_fmu.py
    python labs/tutorial04/run_cosim.py
    python labs/tutorial04/run_cosim.py --udp 127.0.0.1:8765

Requires the OpenStudio-bundled EnergyPlus (pyenergyplus), FMPy, and the FMU from
export_fmu.py. CI never runs this module's main().
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
LESSON01 = LABS / "tutorial01"
LESSON05 = LABS / "tutorial05"
HOUSE_JSON = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
TSET_C = float(HOUSE_JSON["heating_setpoint_c"])
DEADBAND_K = 0.5
SETPOINT_OFF_C = -50.0
ZONE_NAME = "ZONE ONE"
BUILD = ROOT / "build"
FMU_PATH = BUILD / "HeatingThermostat.fmu"
IMAGES = ROOT / "images"

# Same keys LiveClient.LiveMsg deserializes. Keep in step with live_stream.py.
LIVE_KEYS = (
    "time", "outdoor", "names", "temps", "surfNames", "surfTemps",
    "month", "day", "hour", "minute", "stepsPerHour",
    "hvacNames", "heatW", "coolW", "source",
)


def kelvin(celsius: float) -> float:
    return celsius + 273.15


def command_setpoint(heating_on: bool, tset_c: float = TSET_C) -> float:
    """Ideal-loads heating setpoint that carries out one CDL ON/OFF command.

    ON holds the upper deadband edge so the plant keeps heating until the room
    reaches the temperature where the thermostat turns off. OFF parks the
    setpoint far below the room so the plant heating rate goes to zero.
    """
    return (tset_c + DEADBAND_K) if heating_on else SETPOINT_OFF_C


def hold_setpoint(tset_c: float = TSET_C) -> float:
    """Setpoint used during sizing and warmup, before the FMU is in the loop."""
    return tset_c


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


def _replace_object_number(text: str, kind: str, value: str) -> str:
    pattern = re.compile(rf"(^\s*{kind}\s*,\s*)([0-9]+)", re.IGNORECASE | re.MULTILINE)
    if not pattern.search(text):
        raise RuntimeError(f"The house IDF has no {kind} object")
    return pattern.sub(rf"\g<1>{value}", text, count=1)


def set_run_period(text: str, end_month: int, end_day: int) -> str:
    match = re.search(r"^\s*RunPeriod,[^;]*;", text, flags=re.IGNORECASE | re.MULTILINE)
    if not match:
        raise RuntimeError("Could not find the RunPeriod in the house IDF")
    body = re.sub(r"!.*", "", match.group(0)).rstrip().rstrip(";")
    fields = [field.strip() for field in body.split(",")]
    fields[2], fields[3], fields[5], fields[6] = "1", "1", str(end_month), str(end_day)
    rewritten = "\n" + fields[0] + ",\n  " + ",\n  ".join(fields[1:]) + ";"
    return text[: match.start()] + rewritten + text[match.end() :]


def prepare_idf(source: Path, dest: Path, *, end_day: int, steps_per_hour: int) -> str:
    """Copy the Lesson 01 house and shorten the run. Returns the heating schedule name."""
    text = source.read_text(encoding="utf-8", errors="replace")
    schedule = heating_schedule_name(text)
    text = set_run_period(text, 1, end_day)
    text = _replace_object_number(text, "Timestep", str(steps_per_hour))
    outputs = [
        "Zone Mean Air Temperature",
        "Surface Inside Face Temperature",
        "Zone Air System Sensible Heating Rate",
        "Zone Air System Sensible Cooling Rate",
        "Site Outdoor Air Drybulb Temperature",
    ]
    extra = [f"Output:Variable,*,{name},Timestep;" for name in outputs if name not in text]
    if "Output:SQLite" not in text:
        extra.append("Output:SQLite,SimpleAndTabular;")
    if extra:
        text = text.rstrip() + "\n\n! Lesson 04 co-simulation outputs\n" + "\n".join(extra) + "\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="\n")
    return schedule


def resolve_fmu_variables(variables):
    """Pick TSet, TRoom and heating from an FMU model description.

    Each item needs name, causality, type, and valueReference (attribute or dict key).
    OpenModelica may prefix the class name; the leaf name is what we match.
    """
    wanted = {
        "tset": ("input", "Real", {"TSet"}),
        "troom": ("input", "Real", {"TRoom"}),
        "heating": ("output", "Boolean", {"heating"}),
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
            raise RuntimeError(f"Expected one FMU {causality} {type_name} named {sorted(aliases)}, found {len(hits)} in {names}")
        found[key] = int(field(hits[0], "valueReference"))
    return found


def live_packet(*, month, day, hour, minute, steps_per_hour, outdoor, zones, zone_temps,
                surfaces, surface_temps, hvac_names, heat_w, cool_w):
    """One JSON object in the Lesson 05 live_stream.py datagram shape."""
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
    }
    missing = [key for key in LIVE_KEYS if key not in packet]
    if missing:
        raise RuntimeError(f"Live packet is missing {missing}")
    return packet


def write_plots(rows, images: Path = IMAGES):
    """Zone temperature and the CDL command from one co-simulation CSV worth of rows."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not rows:
        raise RuntimeError("No co-simulation rows to plot")
    hours = [float(row["time_s"]) / 3600.0 for row in rows]
    images.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    axes[0].plot(hours, [float(row["outdoor_C"]) for row in rows], color="gray", linestyle="--", label="Chicago outdoor")
    axes[0].plot(hours, [float(row["zone_C"]) for row in rows], color="royalblue", linewidth=1.4, label="EnergyPlus ZONE ONE")
    axes[0].axhline(TSET_C - DEADBAND_K, color="black", linestyle="--", linewidth=0.8, label="20.5 / 21.5 C deadband")
    axes[0].axhline(TSET_C + DEADBAND_K, color="black", linestyle="--", linewidth=0.8)
    axes[0].set_ylabel("Temperature (C)")
    axes[0].set_title("Lesson 01 house with the CDL thermostat FMU (EnergyPlus plant)")
    axes[0].grid(alpha=0.3)
    axes[0].legend(loc="best")
    axes[1].step(hours, [float(row["heating"]) for row in rows], where="post", color="darkorange", label="CDL heating command")
    axes[1].set_yticks([0, 1], ["OFF", "ON"])
    axes[1].set_ylabel("Heating")
    axes[1].set_xlabel("Hours from January 1")
    axes[1].grid(alpha=0.3)
    axes[1].legend(loc="best")
    fig.tight_layout()
    fig.savefig(images / "cosim_january.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(12, 4))
    ax.step(hours, [float(row["heating"]) for row in rows], where="post", color="darkorange", label="CDL heating (0/1)")
    ax.set_xlabel("Hours from January 1")
    ax.set_ylabel("CDL command")
    ax.set_yticks([0, 1], ["OFF", "ON"])
    heat_kw = [(float(row["heat_W"]) / 1000.0 if row["heat_W"] else 0.0) for row in rows]
    ax2 = ax.twinx()
    ax2.plot(hours, heat_kw, color="firebrick", alpha=0.85, label="EnergyPlus heating (kW)")
    ax2.set_ylabel("Zone sensible heating (kW)")
    ax.set_title("CDL ON/OFF command and the EnergyPlus heating rate")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(images / "cosim_heating.png", dpi=150)
    plt.close(fig)
    return images / "cosim_january.png", images / "cosim_heating.png"


class CdlFmu:
    """FMPy wrapper. Tests do not construct this (it needs a real FMU)."""

    def __init__(self, path: Path):
        from fmpy import extract, read_model_description
        from fmpy.fmi2 import FMU2Slave

        self.path = Path(path)
        description = read_model_description(str(self.path))
        if description.coSimulation is None:
            raise RuntimeError(f"{self.path} is not an FMI co-simulation FMU")
        self.refs = resolve_fmu_variables(description.modelVariables)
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
        self.time = 0.0
        self._started = False

    def _set(self, tset_c: float, room_c: float):
        self.fmu.setReal(
            [self.refs["tset"], self.refs["troom"]],
            [kelvin(tset_c), kelvin(room_c)],
        )

    def start(self, tset_c: float, room_c: float) -> bool:
        self._set(tset_c, room_c)
        self.fmu.exitInitializationMode()
        self._started = True
        return self.heating()

    def heating(self) -> bool:
        value = self.fmu.getBoolean([self.refs["heating"]])[0]
        return bool(value)

    def advance(self, time_s: float, tset_c: float, room_c: float) -> bool:
        if not self._started:
            return self.start(tset_c, room_c)
        self._set(tset_c, room_c)
        dt = time_s - self.time
        if dt > 1e-9:
            self.fmu.doStep(currentCommunicationPoint=self.time, communicationStepSize=dt)
            self.time = time_s
        return self.heating()

    def close(self):
        try:
            self.fmu.terminate()
        finally:
            self.fmu.freeInstance()


def ensure_house_idf() -> Path:
    house = LESSON01 / "openstudio" / "house" / "house.idf"
    if house.is_file():
        return house
    sys.path.insert(0, str(LESSON01))
    from paths import epw_path, find_openstudio  # noqa: E402

    out = ROOT / "energyplus" / "house"
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(find_openstudio()), "execute_python_script", "build_model.py", "house", str(epw_path()), str(out)],
        cwd=LESSON01, check=True,
    )
    built = out / "house.idf"
    if not built.is_file():
        raise SystemExit(f"OpenStudio did not write {built}")
    return built


def energyplus_dir() -> Path:
    sys.path.insert(0, str(LESSON05))
    from lesson05_paths import bundled_energyplus_dir  # noqa: E402

    return bundled_energyplus_dir()


def run_cosim(fmu_path: Path, *, end_day: int = 7, steps_per_hour: int = 6, udp: str | None = None) -> Path:
    if not fmu_path.is_file():
        raise SystemExit(f"Missing {fmu_path}. Run: python labs/tutorial04/export_fmu.py")
    try:
        import fmpy  # noqa: F401
    except ImportError as exc:
        raise SystemExit("FMPy is not installed. pip install FMPy") from exc

    sys.path.insert(0, str(LESSON05))
    from lesson05_paths import epw_path  # noqa: E402
    from live_stream import (  # noqa: E402
        COOL_VAR, HEAT_VAR, names_from_idf, timestep_end,
    )

    source = ensure_house_idf()
    work = ROOT / "energyplus" / "cosim"
    idf = work / "house_cdl.idf"
    schedule = prepare_idf(source, idf, end_day=end_day, steps_per_hour=steps_per_hour)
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

    controller = CdlFmu(fmu_path)
    rows = []
    handles = {}
    actuator = [-1]
    errors = []
    clock = {"seconds": 0.0, "key": None}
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
        missing = [
            key for key, handle in handles.items()
            if handle < 0 and (key == "oat" or (isinstance(key, tuple) and key[0] in ("z", "s")))
        ]
        if missing:
            fail(f"Missing EnergyPlus variables: {missing}")
            return False
        return True

    def on_begin(st):
        if not api.exchange.api_data_fully_ready(st):
            return
        if actuator[0] < 0:
            actuator[0] = api.exchange.get_actuator_handle(st, "Schedule:Constant", "Schedule Value", schedule)
            if actuator[0] < 0:
                fail(f"No Schedule:Constant actuator for {schedule!r}")
                return
        if api.exchange.kind_of_sim(st) != 3 or api.exchange.warmup_flag(st):
            api.exchange.set_actuator_value(st, actuator[0], hold_setpoint())
            return
        if not ensure_handles(st):
            return
        stamp = (
            api.exchange.month(st), api.exchange.day_of_month(st),
            api.exchange.hour(st), api.exchange.zone_time_step_number(st),
        )
        if stamp == clock["key"]:
            api.exchange.set_actuator_value(st, actuator[0], pending.get("setpoint", hold_setpoint()))
            return
        clock["key"] = stamp
        n = max(1, api.exchange.num_time_steps_in_hour(st))
        clock["seconds"] += 3600.0 / n
        room_key = next(zone for zone in zones if zone.upper() == ZONE_NAME)
        room_c = api.exchange.get_variable_value(st, handles[("z", room_key)])
        try:
            heating_on = controller.advance(clock["seconds"], TSET_C, room_c)
        except Exception as exc:  # FMPy raises its own types
            fail(f"FMU step failed at {clock['seconds']:.0f} s: {exc}")
            return
        setpoint = command_setpoint(heating_on)
        api.exchange.set_actuator_value(st, actuator[0], setpoint)
        pending["heating"] = heating_on
        pending["setpoint"] = setpoint
        pending["time_s"] = clock["seconds"]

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
        packet = live_packet(
            month=api.exchange.month(st), day=api.exchange.day_of_month(st),
            hour=hh, minute=mm, steps_per_hour=n, outdoor=round(float(outdoor), 2),
            zones=zones, zone_temps=[round(float(value), 3) for value in zone_temps],
            surfaces=surfaces, surface_temps=[round(float(value), 3) for value in surface_temps],
            hvac_names=hvac_names,
            heat_w=[round(float(value), 1) for value in heat_w],
            cool_w=[round(float(value), 1) for value in cool_w],
        )
        if sock is not None:
            sock.sendto(json.dumps(packet).encode(), target)
        room_key = next(zone for zone in zones if zone.upper() == ZONE_NAME)
        room_index = zones.index(room_key)
        heat = ""
        if room_key in hvac_names:
            heat = f"{heat_w[hvac_names.index(room_key)]:.2f}"
        rows.append({
            "time_s": f"{pending['time_s']:.1f}",
            "time": packet["time"],
            "outdoor_C": f"{float(outdoor):.4f}",
            "zone_C": f"{float(zone_temps[room_index]):.4f}",
            "heating": "1" if pending["heating"] else "0",
            "setpoint_C": f"{pending['setpoint']:.2f}",
            "heat_W": heat,
        })
        pending.clear()

    api.runtime.callback_begin_zone_timestep_after_init_heat_balance(state, on_begin)
    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, on_end)
    out = work / "output"
    print(f"EnergyPlus {eplus} + {fmu_path.name} for January 1-{end_day}, {steps_per_hour} steps/hour", flush=True)
    if target:
        print(f"UDP {target[0]}:{target[1]} (Lesson 05 LiveClient)", flush=True)
    code = api.runtime.run_energyplus(state, ["-d", str(out), "-w", str(epw_path()), str(idf)])
    controller.close()
    if sock is not None:
        sock.close()
    if errors:
        raise SystemExit(errors[0])
    if code != 0:
        raise SystemExit(f"EnergyPlus failed (exit {code}); see {out / 'eplusout.err'}")
    if not rows:
        raise SystemExit("Co-simulation produced no timesteps")
    csv_path = work / "cosim.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    figures = write_plots(rows)
    on_steps = sum(row["heating"] == "1" for row in rows)
    print(f"PASS: {len(rows)} timesteps, CDL heating ON for {on_steps} of them")
    print(f"PASS: wrote {csv_path}")
    print(f"PASS: plots {figures[0].name}, {figures[1].name}")
    return csv_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fmu", type=Path, default=FMU_PATH)
    parser.add_argument("--days", type=int, default=7, help="January days to simulate (default 7)")
    parser.add_argument("--steps-per-hour", type=int, default=6)
    parser.add_argument("--udp", default="", help="host:port for Lesson 05 live datagrams, e.g. 127.0.0.1:8765")
    args = parser.parse_args(argv)
    if args.days < 1 or args.days > 31:
        raise SystemExit("--days must be from 1 to 31")
    run_cosim(args.fmu, end_day=args.days, steps_per_hour=args.steps_per_hour, udp=args.udp or None)


if __name__ == "__main__":
    main()
