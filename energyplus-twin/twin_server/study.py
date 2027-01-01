"""Whole simulations outside the live runs: a year for a calibration check, or several variants for a comparison.

Each case is one engine process with its own folder. Its result is stored under the hash of everything it depended on, so the same case
is computed once. The active model and the live runs are never touched.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import multiprocessing
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import idf, model, validate
from .engine_log import engine_log
from .workdir import WorkDir

METERS = {"electricity": "Electricity:Facility", "gas": "NaturalGas:Facility", "heating": "Heating:Electricity", "cooling": "Cooling:Electricity", "fans": "Fans:Electricity",
          "heating_load": "Heating:EnergyTransfer", "cooling_load": "Cooling:EnergyTransfer", "hvac": "Electricity:HVAC"}
# EnergyPlus 26.1 answers "not found" for the first meter in its list, which can be the one of the facility. These add up to it.
FACILITY = {"electricity": ("Electricity:Building", "Electricity:HVAC", "Electricity:Plant", "ExteriorLights:Electricity", "ExteriorEquipment:Electricity"),
            "gas": ("NaturalGas:Building", "NaturalGas:HVAC", "NaturalGas:Plant", "ExteriorEquipment:NaturalGas")}
# Only with `detail`: the other fuels of a building, and the hours that a zone missed its setpoint with the tolerances of the model.
FUELS = {"district_heating": "DistrictHeatingWater:Facility", "district_heating_steam": "DistrictHeatingSteam:Facility", "district_cooling": "DistrictCooling:Facility", "propane": "Propane:Facility",
         "fuel_oil_1": "FuelOilNo1:Facility", "fuel_oil_2": "FuelOilNo2:Facility", "diesel": "Diesel:Facility", "coal": "Coal:Facility"}
UNMET = {"heating": "Zone Heating Setpoint Not Met Time", "cooling": "Zone Cooling Setpoint Not Met Time", "heating_occupied": "Zone Heating Setpoint Not Met While Occupied Time", "cooling_occupied": "Zone Cooling Setpoint Not Met While Occupied Time"}
J_PER_KWH = 3.6e6
DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
TIMEOUT_S = 1800
ON_W = 50.0  # HVAC electricity above this counts as running
VERSION = 2  # part of the cache key; raise it when the meaning of a result changes


def period_text(text: str, start: tuple[int, int] = (1, 1), days: int = 365, steps: int | None = None) -> str:
    """The model for this period: its own time step unless steps is given. Only run control changes."""
    m = idf.Model(text)
    m = m.without("RunPeriod", *{i.kind for i in m.items if i.kind.casefold().startswith("output:")})
    begin = sum(DAYS[:start[0] - 1]) + start[1] - 1
    if begin + days > 365:
        raise ValueError("the period must end in the year in which it begins")
    end = begin + days - 1
    month = next(i for i in range(12) if end < sum(DAYS[:i + 1]))
    control = m.one("SimulationControl")
    if control is None:
        m = m.append("SimulationControl", ["No", "No", "No", "No", "Yes"])
    else:
        for index, value in ((3, "No"), (4, "Yes")):
            m = m.set(m.one("SimulationControl"), index, value)
    m = m.append("RunPeriod", ["Study", *start, model.MODEL_YEAR, month + 1, end - sum(DAYS[:month]) + 1, model.MODEL_YEAR, "", "Yes", "Yes", "No", "Yes", "Yes"])
    if steps:
        step = m.one("Timestep")
        m = m.set(step, 0, steps) if step else m.append("Timestep", [steps])
    return m.text


def peak_memory_mb() -> float | None:
    """Largest memory of this process so far."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), *((n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "e", "f"))]
            counters, kernel = Counters(), ctypes.WinDLL("kernel32")
            counters.cb = ctypes.sizeof(counters)
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            return round(counters.peak / 1e6, 1) if kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb) else None
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3), 1)
    except (ImportError, OSError, AttributeError):
        return None


def series_of(text: str) -> dict[str, list[str]]:
    """What a study records every hour: air temperature and humidity of each zone, and the supply air of each air loop."""
    m = idf.Model(text)
    out = {f"zone_temperature_k|{z.get(0)}": ["Zone Mean Air Temperature", z.get(0)] for z in m.all("Zone")}
    out |= {f"humidity_pct|{z.get(0)}": ["Zone Air Relative Humidity", z.get(0)] for z in m.all("Zone")}
    # AirLoopHVAC: name, controllers, managers, flow, branches, connectors, supply inlet, demand outlet, demand inlet, supply outlet.
    lists = {i.get(0).casefold(): i.get(1) for i in m.all("NodeList")}
    out |= {f"supply_temperature_k|{a.get(0)}": ["System Node Temperature", lists.get(a.get(9).casefold(), a.get(9))] for a in m.all("AirLoopHVAC") if a.get(9)}
    return out


class _Thermostats:
    """The CDL thermostat as an FMU for every controlled zone, once in each zone step, with the setpoints of the model's own schedules. EnergyPlus is
    read and set here, and the FMU decides in between. Each zone has an instance of its own, because the FMU remembers its last call."""

    def __init__(self, ex: Any, shared: Any, control: Mapping[str, Any], folder: str):
        self.ex, self.shared, self.zones, self.enable = ex, shared, control["zones"], control["enable"]
        self.fmus = shared.instances(control["fmu"], len(self.zones), control["step_s"], folder)
        self.memory = [dict(shared.IDLE) for _ in self.zones]
        self.handles: list[dict[str, int]] = []
        self.switch, self.count = -1, 0

    def _find(self, s: Any) -> None:
        for z in self.zones:
            h = {"zone": self.ex.get_variable_handle(s, "Zone Mean Air Temperature", z["zone"]), "heat": self.ex.get_variable_handle(s, "Schedule Value", z["heating_schedule"]),
                 "cool": self.ex.get_variable_handle(s, "Schedule Value", z["cooling_schedule"]), "to_heat": self.ex.get_actuator_handle(s, "Zone Temperature Control", "Heating Setpoint", z["zone"]),
                 "to_cool": self.ex.get_actuator_handle(s, "Zone Temperature Control", "Cooling Setpoint", z["zone"])}
            missing = [k for k, v in h.items() if v < 0]
            if missing:
                raise ValueError(f"EnergyPlus has no {', '.join(missing)} for the thermostat of {z['zone']}")
            self.handles.append(h)
        if self.enable:
            self.switch = self.ex.get_actuator_handle(s, *self.enable)
            if self.switch < 0:
                raise ValueError(f"EnergyPlus has no actuator {self.enable[2]}")

    def __call__(self, s: Any, warmup: bool) -> None:
        if not self.handles:
            self._find(s)
        read, on = self.ex.get_variable_value, 0
        for n, h in enumerate(self.handles):
            heat, cool = read(s, h["heat"]), read(s, h["cool"])
            self.memory[n] = self.fmus[n].decide(self.memory[n], heat, cool, read(s, h["zone"]))
            sent = self.shared.commands(self.memory[n], heat, cool)
            self.ex.set_actuator_value(s, h["to_heat"], sent["heating_setpoint_c"])
            self.ex.set_actuator_value(s, h["to_cool"], sent["cooling_setpoint_c"])
            on |= sent["unit_enable"]
        if self.switch >= 0:
            self.ex.set_actuator_value(s, self.switch, on)
        self.count += not warmup


def _engine(conn, energyplus: str, idf_path: str, epw: str, out: str, series: dict[str, list[str]], control: Mapping[str, Any] | None = None, detail: Mapping[str, Any] | None = None, tell: bool = False) -> None:
    for name in [n for n in os.environ if n.startswith("TWIN_")]:
        del os.environ[name]
    sys.path.insert(0, energyplus)
    from pyenergyplus.api import EnergyPlusAPI

    api = EnergyPlusAPI()
    ex = api.exchange
    state = api.state_manager.new_state()
    api.runtime.set_console_output_status(state, False)
    for variable, key in series.values():
        ex.request_variable(state, variable, key)
    meters = {**METERS, **(FUELS if detail else {})}
    unmet = {f"{what}|{zone}": [variable, zone] for zone in detail["zones"] for what, variable in UNMET.items()} if detail else {}
    for variable, key in unmet.values():
        ex.request_variable(state, variable, key)
    decide = None
    if control:
        import importlib.util

        spec = importlib.util.spec_from_file_location("shared_thermostat", control["file"])
        shared = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shared)
        for z in control["zones"]:
            for variable, key in (("Zone Mean Air Temperature", z["zone"]), ("Schedule Value", z["heating_schedule"]), ("Schedule Value", z["cooling_schedule"])):
                ex.request_variable(state, variable, key)
        decide = _Thermostats(ex, shared, control, os.path.join(os.path.dirname(idf_path), "fmu"))  # goes with the work folder of this run
    handles: dict[str, Any] = {}
    hourly: dict[str, list[float]] = {}
    monthly = {name: [0.0] * 12 for name in meters}
    window = {"sum": {}, "steps": 0, "at": 0, "peak": {}}
    missed: dict[str, float] = {}
    system = [0, 1e9]  # system steps of the period, and the shortest in minutes
    peaks: dict[str, list[float]] = {}
    part: dict[str, float] = {}
    count = [0, 0]
    starts = [0, False]
    problem = [""]

    def end(s) -> None:
        try:
            if ex.warmup_flag(s) or ex.kind_of_sim(s) != 3 or not ex.api_data_fully_ready(s):
                return
            if not handles:
                found = {n: [h] if (h := ex.get_meter_handle(s, m)) >= 0 else [] for n, m in meters.items()}
                for n, names in FACILITY.items():
                    found[n] = found[n] or [h for m in names if (h := ex.get_meter_handle(s, m)) >= 0]
                handles["meters"] = {n: h for n, h in found.items() if h}
                handles["unmet"] = {n: h for n, (v, k) in unmet.items() if (h := ex.get_variable_handle(s, v, k)) >= 0}
                handles["series"] = {n: h for n, (v, k) in series.items() if (h := ex.get_variable_handle(s, v, k)) >= 0}
            per_hour = ex.num_time_steps_in_hour(s)
            month = ex.month(s) - 1
            for n, h in handles["meters"].items():
                joule = sum(ex.get_meter_value(s, one) for one in h)
                monthly[n][month] += joule
                part[n] = part.get(n, 0.0) + joule
                window["sum"][n] = window["sum"].get(n, 0.0) + joule
                peak = peaks.setdefault(n, [0.0, 0])
                watt = joule * per_hour / 3600
                if watt > peak[0]:
                    peak[0], peak[1] = watt, count[0]
                if n == "hvac":
                    starts[0] += watt > ON_W and not starts[1]
                    starts[1] = watt > ON_W
            window["steps"] += 1
            if detail and window["steps"] * 60 >= detail["window_minutes"] * per_hour:
                for n, joule in window["sum"].items():
                    watt = joule / (window["steps"] * 3600 / per_hour)
                    if watt > window["peak"].get(n, (0.0, 0))[0]:
                        window["peak"][n] = (watt, window["at"])
                window["at"] += 1
                window["steps"], window["sum"] = 0, {}
            for n, h in handles["unmet"].items():
                missed[n] = missed.get(n, 0.0) + ex.get_variable_value(s, h)
            for z, h in handles["series"].items():
                part[z] = part.get(z, 0.0) + ex.get_variable_value(s, h) / per_hour
            count[0] += 1
            count[1] = per_hour
            if count[0] % per_hour == 0:
                for n, v in part.items():
                    hourly.setdefault(n, []).append(round(v / J_PER_KWH, 6) if n in meters else round(v, 5))
                part.clear()
                if tell and count[0] % (24 * per_hour) == 0:
                    conn.send(count[0] // (24 * per_hour))
        except Exception as exc:  # noqa: BLE001 - an exception must not cross into EnergyPlus
            problem[0] = f"{type(exc).__name__}: {exc}"
            api.runtime.stop_simulation(s)

    def begin(s) -> None:
        try:
            if ex.api_data_fully_ready(s) and ex.kind_of_sim(s) == 3:
                decide(s, ex.warmup_flag(s))
        except Exception as exc:  # noqa: BLE001 - an exception must not cross into EnergyPlus
            problem[0] = f"{type(exc).__name__}: {exc}"
            api.runtime.stop_simulation(s)

    def substep(s) -> None:
        if not ex.warmup_flag(s) and ex.kind_of_sim(s) == 3:
            system[0] += 1
            system[1] = min(system[1], 60 * ex.system_time_step(s))

    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, end)
    if detail:
        api.runtime.callback_end_system_timestep_after_hvac_reporting(state, substep)
    if decide:
        api.runtime.callback_begin_zone_timestep_after_init_heat_balance(state, begin)
    code = api.runtime.run_energyplus(state, ["-w", epw, "-d", out, idf_path])
    present = list(handles.get("meters", ()))
    conn.send({"code": code, "error": problem[0], "hourly": hourly, "monthly_kwh": {n: [round(v / J_PER_KWH, 6) for v in monthly[n]] for n in present},
               "peak_w": {n: {"w": round(p[0], 2), "step": p[1]} for n, p in peaks.items()}, "steps": count[0], "steps_per_hour": count[1],
               "hvac_starts": starts[0] if "hvac" in present else None, "memory_mb": peak_memory_mb(), "decisions": decide.count if decide else None,
               **({"window_peak_w": {n: {"w": round(w, 2), "window": at} for n, (w, at) in ({n: (0.0, None) for n in present} | window["peak"] if window["at"] else {}).items()}, "unmet_h": {n: round(h, 4) for n, h in missed.items()},
                   "system_steps": system[0], "shortest_system_step_minutes": round(system[1], 3) if system[0] else None} if detail else {})})
    conn.close()


def simulate(text: str, weather: bytes, root: Path, timeout: float = TIMEOUT_S, stop: threading.Event | None = None,
             control: Mapping[str, Any] | None = None, detail: Mapping[str, Any] | None = None, days: Callable[[int], None] | None = None) -> dict[str, Any]:
    """Run a prepared text to its end. `days` is told how many days are done. With `control` the shared CDL thermostat decides instead of the model (see annual.py). The answer holds hourly series, monthly energy, peaks, messages and the time it took."""
    validate.require_safe(text)
    series = series_of(text)
    began = time.perf_counter()
    with WorkDir("study") as work:
        (work / "model.idf").write_bytes(text.encode("utf-8"))
        (work / "weather.epw").write_bytes(weather)
        context = multiprocessing.get_context("spawn")
        ours, theirs = context.Pipe(duplex=False)
        process = context.Process(target=_engine, daemon=True, args=(theirs, str(root), str(work / "model.idf"), str(work / "weather.epw"), str(work / "out"), series, control, detail, days is not None))
        process.start()
        theirs.close()
        answer, ended = None, False
        try:
            while time.perf_counter() - began < timeout and not (stop and stop.is_set()):
                if ours.poll(0.25):
                    got = ours.recv()
                    if isinstance(got, int):
                        days(got)
                        continue
                    answer = got
                    break
        except (EOFError, OSError):  # the other end closed without an answer; Windows reports it either way
            ended = True
            process.join(10)
        finally:
            if answer is None:
                process.kill()
            process.join(10)
            ours.close()
            code = process.exitcode
        err = work / "out" / "eplusout.err"
        log = engine_log(err.read_text(encoding="utf-8", errors="replace")) if err.is_file() else None
        eio = work / "out" / "eplusout.eio"
        report = eio.read_text(encoding="utf-8", errors="replace") if detail and eio.is_file() else None
    if answer is None:
        if stop and stop.is_set():
            raise RuntimeError("the simulation was cancelled")
        raise RuntimeError(f"the simulation process ended without a result (exit code {code}). Something outside stopped it, or it crashed" if ended
                           else f"the simulation took longer than {timeout:g} s and was stopped")
    if answer["code"] or answer["error"]:
        first = next((m["message"] for m in (log or {}).get("messages", ()) if m["severity"] != "warning"), "")
        raise RuntimeError(answer["error"] or f"EnergyPlus failed: {first}")
    runtime = time.perf_counter() - began
    minutes = answer["steps"] * 60 / max(answer["steps_per_hour"], 1)
    return {**{k: v for k, v in answer.items() if k not in ("code", "error")}, "series": [n for n in series if n in answer["hourly"]], "runtime_s": round(runtime, 2),
            "ms_per_simulated_minute": round(1000 * runtime / max(minutes, 1), 4), "log": log, **({"eio": report} if detail else {})}


# --- cache and parallel cases ----------------------------------------------------------------------
_memory: dict[str, dict[str, Any]] = {}
_memory_lock = threading.Lock()
MEMORY = 64


def case_key(text: str, weather: bytes, engine: Mapping[str, Any], detail: Mapping[str, Any] | None = None) -> str:
    """Everything the result depends on. Comments and spaces of the text do not count."""
    doc = [VERSION, idf.fingerprint(idf.parse(text)), hashlib.sha256(weather).hexdigest(), engine["version"], engine.get("build"), engine.get("schema_sha256"), *([detail] if detail else [])]
    return hashlib.sha256(json.dumps(doc).encode()).hexdigest()


def run_cases(cases: Iterable[tuple[str, str]], weather: bytes, adapter: Any, workers: int | None = None, stop: threading.Event | None = None,
              progress: Any = None, detail: Mapping[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """name -> result, or {"error": ...}. Equal cases are computed once."""
    engine = adapter.build()
    cases = list(cases)
    keys = {name: case_key(text, weather, engine, detail) for name, text in cases}
    texts = {keys[name]: text for name, text in cases}
    results: dict[str, dict[str, Any]] = {}
    with _memory_lock:
        for key in texts:
            if key in _memory:
                results[key] = {**_memory[key], "from_cache": True}

    def one(key: str) -> tuple[str, dict[str, Any]]:
        if stop and stop.is_set():
            return key, {"error": "cancelled"}
        try:
            return key, {**simulate(texts[key], weather, adapter.root, stop=stop, detail=detail), "from_cache": False}
        except (RuntimeError, ValueError, OSError) as exc:
            return key, {"error": str(exc)[:600]}

    todo = [k for k in texts if k not in results]
    with concurrent.futures.ThreadPoolExecutor(workers or max(1, min(4, (os.cpu_count() or 2) // 2))) as pool:
        for done in concurrent.futures.as_completed([pool.submit(one, k) for k in todo]):
            key, result = done.result()
            results[key] = result
            if "error" not in result:
                with _memory_lock:
                    _memory[key] = result
                    while len(_memory) > MEMORY:
                        _memory.pop(next(iter(_memory)))
            if progress:
                progress(len(results), len(texts))
    return {name: {**results[keys[name]], "case_sha256": keys[name]} for name, _ in cases}


# --- numbers ---------------------------------------------------------------------------------------
def score(measured: list[float], modeled: list[float], p: int = 1) -> dict[str, Any]:
    """NMBE and CV(RMSE) in percent. Positive bias means that the model is too low. p is the number of adjusted parameters."""
    n = len(measured)
    if n != len(modeled) or n <= p:
        raise ValueError("measured and modelled values need the same length, above the number of parameters")
    mean = sum(measured) / n
    if mean == 0 or not all(math.isfinite(v) for v in (*measured, *modeled)):
        raise ValueError("measured values must be finite with a mean above zero")
    error = [m - s for m, s in zip(measured, modeled)]
    return {"nmbe_pct": round(100 * sum(error) / ((n - p) * mean), 4), "cvrmse_pct": round(100 * math.sqrt(sum(e * e for e in error) / (n - p)) / mean, 4), "n": n, "p": p}


def differences(base: Mapping[str, Any], other: Mapping[str, Any]) -> dict[str, Any]:
    """How far a variant is from the reference, in units an engineer can judge."""
    out: dict[str, Any] = {"energy": {}, "peak": {}, "zone_temperature_k": {}, "humidity_pct": {}, "supply_temperature_k": {}}
    share = lambda a, b, least: round(100 * (b - a) / a, 3) if None not in (a, b) and abs(a) >= least else None  # no percentage of almost nothing
    gap = lambda a, b, digits: round(b - a, digits) if None not in (a, b) else None
    for name in dict.fromkeys((*base["monthly_kwh"], *other["monthly_kwh"])):
        a, b = (None if name not in r["monthly_kwh"] else sum(r["monthly_kwh"][name]) for r in (base, other))  # a meter that is not there is no zero
        out["energy"][name] = {"reference_kwh": None if a is None else round(a, 2), "kwh": None if b is None else round(b, 2), "difference_kwh": gap(a, b, 3), "difference_pct": share(a, b, 1)}
    for name in dict.fromkeys((*base["peak_w"], *other["peak_w"])):
        a, b = (r["peak_w"].get(name, {}).get("w") for r in (base, other))
        if max(a or 0, b or 0) >= ON_W:
            out["peak"][name] = {"reference_w": a, "w": b, "difference_w": gap(a, b, 2), "difference_pct": share(a, b, ON_W)}
    for name in base["series"]:
        kind, _, where = name.partition("|")
        if len(base["hourly"].get(name, ())) != len(other["hourly"].get(name, ())):
            continue  # hours that are missing on one side would shift the rest
        gap = [y - x for x, y in zip(base["hourly"].get(name, ()), other["hourly"].get(name, ()))]
        if gap:
            out[kind][where] = {"max": round(max(map(abs, gap)), 4), "mae": round(sum(map(abs, gap)) / len(gap), 4), "rmse": round(math.sqrt(sum(g * g for g in gap) / len(gap)), 4),
                                "bias": round(sum(gap) / len(gap), 4)}
    return out
