"""FMU variable resolution, CDL controller, and hysteresis helpers."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from cosim_config import (
    DEADBAND_K,
    FMU_PATH,
    LESSON02,
    LESSON05,
    LIVE_KEYS,
    TSET_COOL_C,
    TSET_HEAT_C,
)
from cosim_idf import kelvin


def resolve_fmu_variables(variables):
    wanted = {
        "theat": ("input", "Real", {"TSetHeat", "TSet"}),
        "tcool": ("input", "Real", {"TSetCool"}),
        "troom": ("input", "Real", {"TRoom"}),
        "heating": ("output", "Boolean", {"heating"}),
        "cooling": ("output", "Boolean", {"cooling"}),
    }

    def field(var, key):
        return var[key] if isinstance(var, dict) else getattr(var, key)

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


def heating_command(setpoint_c, room_c, previous, half_band=DEADBAND_K):
    error = setpoint_c - room_c
    if error > half_band:
        return True
    if error < -half_band:
        return False
    return bool(previous)


def cooling_command(setpoint_c, room_c, previous, half_band=DEADBAND_K):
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
        setpoint_c, setpoint_c - past, setpoint_c, setpoint_c + past, setpoint_c,
        setpoint_c - d / 2, setpoint_c - past, setpoint_c + d / 2, setpoint_c + past,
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
        setpoint_c, setpoint_c + past, setpoint_c, setpoint_c - past, setpoint_c,
        setpoint_c + d / 2, setpoint_c + past, setpoint_c - d / 2, setpoint_c - past,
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
            shutil.rmtree(self.unzip, ignore_errors=True)  # Windows keeps a DLL of the FMU until the program ends


class CdlEdgePythonController:
    """Lesson 15 / IoT edge CDL (cdl_edge.py); not the test hysteresis shim."""

    def __init__(self, half_band: float = DEADBAND_K, *, dt_s: float | None = None):
        lesson15 = Path(__file__).resolve().parent.parent / "tutorial15"
        if str(lesson15) not in sys.path:
            sys.path.insert(0, str(lesson15))
        from cdl_edge import CONTROL_DT_S, EdgeMemory, step  # noqa: WPS433

        self._step = step
        self._memory = EdgeMemory()
        self.half_band = float(half_band)
        self.dt_s = float(dt_s) if dt_s is not None else CONTROL_DT_S

    def advance(self, theat_c: float, tcool_c: float, room_c: float) -> tuple[bool, bool]:
        heat_k = kelvin(theat_c) if theat_c < 200 else theat_c
        cool_k = kelvin(tcool_c) if tcool_c < 200 else tcool_c
        zone_k = kelvin(room_c) if room_c < 200 else room_c
        return self._step(
            self._memory,
            heat_sp_k=heat_k,
            cool_sp_k=cool_k,
            zone_k=zone_k,
            band_k=self.half_band,
        )

    def close(self):
        return None


class PythonHysteresisController:
    """Test-only stand-in when OpenModelica/FMPy is unavailable."""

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
    import cosim_lib

    if mode == "cdl_edge":
        return CdlEdgePythonController(dt_s=dt), "cdl-edge"
    if mode == "python":
        _announce_python_shim("requested via --controller python")
        return cosim_lib.PythonHysteresisController(), "python-shim"
    if mode != "fmu":
        raise SystemExit("--controller must be fmu, python, or cdl_edge")
    if not fmu_path.is_file():
        raise SystemExit(f"FAIL: missing CDL FMU {fmu_path}. Run labs/tutorial02/export_fmu.py.")
    source = LESSON02 / "models" / "HeatingThermostat.mo"
    if fmu_path.resolve() == FMU_PATH.resolve() and fmu_path.stat().st_mtime_ns < source.stat().st_mtime_ns:
        raise SystemExit("The thermostat source is newer than the FMU. Run Lesson 2 again.")
    try:
        return cosim_lib.CdlFmu(fmu_path, dt), "fmu"
    except Exception as exc:
        raise SystemExit(f"FAIL: could not load CDL FMU {fmu_path} with FMPy: {exc}") from exc