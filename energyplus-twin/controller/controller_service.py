"""One controller for the Lesson 14 twin server: the Lesson 2 CDL thermostat, or a compiled Modelica/CDL FMU.

  python controller_service.py --run --url http://127.0.0.1:5010 --minutes 1440      # loop: decide, advance one minute
  python controller_service.py --serve --port 5020                                   # HTTP: GET /health, POST /step
  python controller_service.py --serve --backend fmu --fmu heating_thermostat.fmu    # the same, decided by an FMU

--backend cdl (default) is the thermostat of thermostat_core.js, written here in standard-library Python. The tests run
vectors.json through both, so the two can not drift. --backend fmu loads an FMI 2.0 co-simulation FMU with FMPy, which is
imported only then: inputs TSetHeat, TSetCool and TRoom in kelvin, outputs heating and cooling, as in Lesson 2.
The server address can also come from TWIN_URL. Any language that can send JSON can use POST /step.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BAND_K = 0.5  # HeatingThermostat.mo: on above +0.5 K, off below -0.5 K, otherwise keep the last call
MARGIN_K = 2.0  # a call opens the setpoint by this much: full capacity, yet the house stays safe if the controller goes away
LIMITS_C = {"low": 12, "high": 32, "gap": 1}
MINUTES_TO_PROVE = 2  # a call must have held this long before the unit is judged
POWER_ON_W = 100
POWER_OFF_W = 20
IDLE = {"heating": False, "cooling": False}


class ControllerError(Exception):
    """A request or a setting the controller can not use. The message says why."""


def thermostat(memory: dict, heat_c: float, cool_c: float, zone_c: float, band_k: float = BAND_K) -> dict:
    u_heat, u_cool = heat_c - zone_c, zone_c - cool_c
    return {"heating": True if u_heat > band_k else False if u_heat < -band_k else bool(memory.get("heating")),
            "cooling": True if u_cool > band_k else False if u_cool < -band_k else bool(memory.get("cooling"))}


def commands(call: dict, heat_c: float, cool_c: float, fan: str = "auto") -> dict:
    return {"heating_setpoint_c": heat_c + (MARGIN_K if call["heating"] else -MARGIN_K),
            "cooling_setpoint_c": cool_c + (-MARGIN_K if call["cooling"] else MARGIN_K),
            "unit_enable": 1 if call["heating"] or call["cooling"] else 0, "fan_override": 1 if fan == "on" else None}


def prove_response(applied: dict, held_minutes: float, points: dict) -> dict | None:
    if held_minutes < MINUTES_TO_PROVE:
        return None
    heat, cool = points["heating_power_w"], points["cooling_power_w"]
    # JavaScript Math.round rounds halves up; Python round() rounds halves to even.
    rounded = lambda w: math.floor(w + 0.5)
    if applied["heating"]:
        return {"ok": heat > POWER_ON_W, "text": f"heating call, unit at {rounded(heat)} W"}
    if applied["cooling"]:
        return {"ok": cool > POWER_ON_W, "text": f"cooling call, unit at {rounded(cool)} W"}
    return {"ok": heat + cool < POWER_OFF_W, "text": f"no call, unit at {rounded(heat + cool)} W"}


class CdlBackend:
    name = "cdl"

    def decide(self, memory: dict, heat_c: float, cool_c: float, zone_c: float) -> dict:
        return thermostat(memory, heat_c, cool_c, zone_c)

    def close(self) -> None:
        pass


class FmuBackend:
    """The Lesson 2 thermostat as a compiled FMU. It keeps its own hysteresis memory between steps."""

    name = "fmu"
    PORTS = {"theat": ("input", "Real", {"TSetHeat", "TSet"}), "tcool": ("input", "Real", {"TSetCool"}),
             "troom": ("input", "Real", {"TRoom"}), "heating": ("output", "Boolean", {"heating"}),
             "cooling": ("output", "Boolean", {"cooling"})}

    def __init__(self, path: str | Path | None, dt: float = 60.0, like: "FmuBackend | None" = None, folder: str | None = None):
        """`like`: another instance of the same FMU. Its unpacked files are used again, so that a hundred rooms do not unpack it a hundred times.
        `folder`: unpack there, and leave it to the caller to delete it."""
        if not path:
            raise ControllerError("--backend fmu needs --fmu <file> (or FMU_PATH)")
        self.path = Path(path)
        if not self.path.is_file():
            raise ControllerError(f"FMU not found: {self.path}. The one of this repository is controller/heating_thermostat.fmu")
        try:
            from fmpy import extract, read_model_description
            from fmpy.fmi2 import FMU2Slave
        except ImportError as exc:
            raise ControllerError("--backend fmu needs FMPy: pip install fmpy (the controller-fmu image has it)") from exc
        self.description = description = like.description if like else read_model_description(str(self.path))
        if description.fmiVersion != "2.0" or description.coSimulation is None:
            raise ControllerError(f"{self.path} is not an FMI 2.0 co-simulation FMU")
        self.refs = self._ports(description.modelVariables)
        self.dt, self.time, self.started = dt, 0.0, False
        self.owner = like is None and folder is None
        self.unzip = like.unzip if like else extract(str(self.path), folder)
        self.fmu = FMU2Slave(guid=description.guid, unzipDirectory=self.unzip, modelIdentifier=description.coSimulation.modelIdentifier,
                             instanceName="controller")
        self.fmu.instantiate()
        self.fmu.setupExperiment(startTime=0.0)
        self.fmu.enterInitializationMode()

    @classmethod
    def _ports(cls, variables) -> dict:
        found = {}
        for key, (causality, kind, names) in cls.PORTS.items():
            hits = [v for v in variables if str(v.name).split(".")[-1] in names and v.causality == causality and v.type == kind]
            if len(hits) != 1:
                raise ControllerError(f"the FMU needs exactly one {causality} {kind} named {' or '.join(sorted(names))}, found {len(hits)}")
            if causality == "input" and hits[0].unit != "K":
                raise ControllerError(f"FMU input {hits[0].name} must be in kelvin (K)")
            found[key] = hits[0].valueReference
        return found

    def decide(self, memory: dict, heat_c: float, cool_c: float, zone_c: float) -> dict:
        self.fmu.setReal([self.refs["theat"], self.refs["tcool"], self.refs["troom"]], [c + 273.15 for c in (heat_c, cool_c, zone_c)])
        if not self.started:
            self.fmu.exitInitializationMode()
            self.started = True
        self.fmu.doStep(currentCommunicationPoint=self.time, communicationStepSize=self.dt)
        self.time += self.dt
        heating, cooling = (bool(self.fmu.getBoolean([self.refs[k]])[0]) for k in ("heating", "cooling"))
        return {"heating": heating, "cooling": cooling}

    def close(self) -> None:
        import shutil

        try:
            self.fmu.terminate()
        finally:
            self.fmu.freeInstance()
            if self.owner:
                shutil.rmtree(self.unzip, ignore_errors=True)


def instances(path: str | Path, count: int, dt: float = 60.0, folder: str | None = None) -> list[FmuBackend]:
    """One FMU for each room, each with a memory of its own."""
    first = FmuBackend(path, dt, folder=folder)
    return [first, *(FmuBackend(path, dt, first) for _ in range(count - 1))]


def make_backend(backend: str, fmu: str | None = None):
    if backend == "cdl":
        return CdlBackend()
    if backend == "fmu":
        return FmuBackend(fmu)
    raise ControllerError(f"unknown backend {backend!r}: use cdl or fmu")


def number(body: dict, key: str, default=None) -> float:
    if key not in body or body[key] is None:
        if default is None:
            raise ControllerError(f"{key} is required")
        return default
    try:
        value = float(body[key])
    except (TypeError, ValueError):
        raise ControllerError(f"{key} must be a number") from None
    if not math.isfinite(value):
        raise ControllerError(f"{key} must be a number")
    return value


def step(body: dict, backend=None) -> dict:
    """One decision: state/memory + setpoints + zone temperature (+ fan, + held_minutes and points) -> memory, commands, prove."""
    backend = backend or CdlBackend()
    memory = body.get("memory", body.get("state")) or dict(IDLE)
    if not isinstance(memory, dict):
        raise ControllerError("memory must be an object with heating and cooling")
    heat, cool, zone = number(body, "heat_sp_c", 20.0), number(body, "cool_sp_c", 22.0), number(body, "zone_temp_c")
    fan = str(body.get("fan") or "auto")
    if fan not in ("auto", "on"):
        raise ControllerError("fan must be auto or on")
    call = backend.decide(memory, heat, cool, zone)
    answer = {"backend": backend.name, "memory": call, "commands": commands(call, heat, cool, fan)}
    if body.get("held_minutes") is not None and body.get("points"):
        answer["prove"] = prove_response(call, number(body, "held_minutes"), body["points"])
    return answer


def serve(backend, host: str, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code: int, data: dict) -> None:
            raw = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.split("?")[0] == "/health":
                self.reply(200, {"ok": True, "backend": backend.name})
            else:
                self.reply(404, {"error": "use GET /health or POST /step"})

        def do_POST(self):
            if self.path.split("?")[0] != "/step":
                return self.reply(404, {"error": "use POST /step"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not isinstance(body, dict):
                    raise ControllerError("the body must be a JSON object")
                self.reply(200, step(body, backend))
            except (ControllerError, ValueError) as exc:
                self.reply(400, {"error": str(exc)})

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"controller ({backend.name}) listening on {host}:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def request(url: str, body: dict | None = None, method: str | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}, method=method), timeout=60) as r:
        return json.load(r)


def _in_compose_container() -> bool:
    return os.environ.get("CONTROLLER_COMPOSE", "").strip().lower() in ("1", "true", "yes")


def twin_controller_id(backend) -> str:
    """How this process relates to the twin run. Sidecars use external clock + their controller_id; only the twin server applies cdl_python in-process."""
    if backend.name == "cdl":
        return "cdl_compose"
    if backend.name == "fmu":
        return "fmu_compose" if _in_compose_container() else "fmu_native"
    return "energyplus_builtin"


def run(backend, url: str, minutes: int, start: str, heat: float, cool: float, fan: str) -> int:
    runs = url.rstrip("/") + "/api/runs"
    controller_id = twin_controller_id(backend)
    for attempt in range(60):  # the twin container may still be starting
        try:
            run_id = request(runs, {
                "clock_mode": "external", "step_seconds": 60, "duration_s": minutes * 60, "controller_id": controller_id,
                "config": {"start_at": start},
            })["run_id"]
            break
        except urllib.error.URLError as exc:
            if isinstance(exc, urllib.error.HTTPError) or attempt == 59:
                raise
            time.sleep(2)
    try:
        while (status := request(f"{runs}/{run_id}"))["status"] != "ready":
            if status["status"] == "failed":
                raise ControllerError("the house did not start: " + str(status["error_text"]))
            time.sleep(0.2)
        if status.get("step_seconds") != 60:
            raise ControllerError("the twin did not accept the 60 s communication step")
        zone = next(v["value"] for v in request(f"{runs}/{run_id}/values?point=zone_temp_c"))
        memory, changed_at, checks = dict(IDLE), 0, {"passed": 0, "failed": 0}
        zones, calls, begin, done = [], 0, time.perf_counter(), 0
        for minute in range(minutes):
            answer = step({"memory": memory, "heat_sp_c": heat, "cool_sp_c": cool, "zone_temp_c": zone, "fan": fan}, backend)
            if answer["memory"] != memory:
                changed_at = minute
            memory = answer["memory"]
            result = request(f"{runs}/{run_id}/advance", {"wait": True, "inputs": answer["commands"]})
            if result.get("state") == "failed":
                raise ControllerError("step failed: " + str(result.get("error_text")))
            points = result["result"]["points"]
            zone = points["zone_temp_c"]
            zones.append(zone)
            calls += memory["heating"] or memory["cooling"]
            done = minute + 1
            seen = prove_response(memory, done - changed_at, points)
            if seen:
                checks["passed" if seen["ok"] else "failed"] += 1
            if result["result"].get("finished"):
                break
        took = time.perf_counter() - begin
        verdict = "PASS" if checks["failed"] == 0 else "CHECK"
        print(f"{verdict}: {done} simulated minutes in {took:.1f} s, zone {min(zones):.1f} to {max(zones):.1f} C, "
              f"unit called {100 * calls / max(done, 1):.0f} % of the time, unit check {checks['passed']} passed / {checks['failed']} failed "
              f"(backend {backend.name}, twin controller_id {controller_id})", flush=True)
        return 0 if checks["failed"] == 0 else 1
    finally:
        try:
            request(f"{runs}/{run_id}/stop", {})
        except (urllib.error.URLError, OSError):
            pass


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="HTTP service: GET /health and POST /step")
    mode.add_argument("--run", action="store_true", help="loop against the twin server (default)")
    ap.add_argument("--backend", choices=("cdl", "fmu"), default=os.environ.get("CONTROLLER_BACKEND", "cdl"))
    ap.add_argument("--fmu", default=os.environ.get("FMU_PATH"), help="compiled controller FMU for --backend fmu")
    ap.add_argument("--url", default=os.environ.get("TWIN_URL", "http://127.0.0.1:5010"))
    ap.add_argument("--minutes", type=int, default=int(os.environ.get("CONTROLLER_MINUTES", "1440")))
    ap.add_argument("--start", default="now", help="now, MM-DD or MM-DDTHH:MM")
    ap.add_argument("--heat", type=float, default=20.0)
    ap.add_argument("--cool", type=float, default=22.0)
    ap.add_argument("--fan", choices=("auto", "on"), default="auto")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=int(os.environ.get("CONTROLLER_PORT", "5020")))
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # docker stop: the finally block still stops the run
    try:
        backend = make_backend(args.backend, args.fmu)
    except ControllerError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    try:
        if args.serve:
            serve(backend, args.host, args.port)
            return 0
        return run(backend, args.url, args.minutes, args.start, args.heat, args.cool, args.fan)
    except ControllerError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    finally:
        backend.close()


if __name__ == "__main__":
    raise SystemExit(main())
