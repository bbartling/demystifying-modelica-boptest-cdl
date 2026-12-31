"""Decide whether a model can be published: static checks, then a short real simulation. The active model and its runs are not touched.

The report belongs to one model, one weather file and one EnergyPlus build. Readiness says how far a model got:
  inspect_only  it can be read, compared and stored, but not run here
  static_ok     no error was found without a simulation
  simulated     EnergyPlus ran it in winter and in summer and every value was plausible
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import math
import threading
from typing import Any

from . import idf, model
from .engine_log import engine_log, used_physics
from .model_store import utc
from .snapshot import Snapshot
from .validate import check, read_epw

FORMAT = "twin-validation/v1"
CASES = (("winter", "01-21T06:00"), ("summer", "07-21T14:00"))
MINUTES = 60
PLAUSIBLE_C = (-60.0, 90.0)  # air and surfaces; water has the limits that its own loop states
_one = threading.Semaphore(1)  # a check uses two engine processes; a second check waits
_line = threading.BoundedSemaphore(4)  # the one at work and three that wait. A waiting request holds a thread of the server
_year = threading.BoundedSemaphore(1)


class Crowded(RuntimeError):
    """Too much is being simulated already. Nothing was started."""


@contextlib.contextmanager
def place(places: threading.BoundedSemaphore, what: str) -> Any:
    if not places.acquire(blocking=False):
        raise Crowded(f"{what}; try again later")
    try:
        yield
    finally:
        places.release()


def verify(text: str, adapter: Any, weather: bytes | None = None, simulate: bool = True) -> dict[str, Any]:
    """The full report. adapter without prepare() is an engine that does not read IDF text; then only the structure is checked."""
    data = weather
    able = hasattr(adapter, "prepare")
    if able and data is None:
        try:
            data = adapter.weather()
        except OSError:
            data = None
    engine = adapter.build() if able else {"name": adapter.engine, "version": adapter.engine_version, "build": None}
    static = check(text, adapter.root if able else None, None)
    findings = static["findings"]
    if data is not None and static["schema"]:
        findings += weather_findings(text, adapter, data)
    ok = not any(f["severity"] == "error" for f in findings)
    out = {"format": FORMAT, "created_at": utc(), "model_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "fingerprint": static.get("fingerprint"),
           "weather_sha256": hashlib.sha256(data).hexdigest() if data is not None else None, "engine": engine, "schema": static["schema"], "summary": static["summary"],
           "simulation": None, "profile": None}
    if ok and simulate and able:
        cases, more = _simulate(text, adapter, data)
        findings += more
        out["simulation"] = cases
        out["physics"] = next((c.pop("physics") for c in cases if c.get("physics")), None)
        out["profile"] = next((c["profile"] for c in cases if c.get("profile")), None)
    order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (order[f["severity"]], f["line"] or 0))
    count = {s: sum(f["severity"] == s for f in findings) for s in order}
    ran = bool(out["simulation"]) and all(c["ok"] for c in out["simulation"])
    return {**out, "ok": not count["error"], "readiness": "simulated" if ran and not count["error"] else "static_ok" if ok else "inspect_only",
            "errors": count["error"], "warnings": count["warning"], "findings": findings}


def weather_findings(text: str, adapter: Any, data: bytes) -> list[dict[str, Any]]:
    import tempfile
    from pathlib import Path

    from .validate import Report, _weather
    with tempfile.TemporaryDirectory(prefix="twin-weather-") as folder:
        path = Path(folder) / "weather.epw"
        path.write_bytes(data)
        report = Report()
        _weather(idf.Model(text, idf.schema(adapter.root)), report, path)
    return report.findings


def finding(severity: str, code: str, message: str, advice: str) -> dict[str, Any]:
    return {"severity": severity, "code": code, "message": message, "recommendation": advice, "object": None, "name": None, "field": None, "line": None}


def _simulate(text: str, adapter: Any, weather: bytes | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    health = adapter.health()
    if not health.ok:
        return [], [finding("error", "no-engine", f"the simulation was not possible: {health.detail}", "Install EnergyPlus and set ENERGYPLUS_DIR.")]
    with place(_line, "too many models are being checked"), _one, concurrent.futures.ThreadPoolExecutor(len(CASES)) as pool:
        cases = list(pool.map(lambda c: _case(text, adapter, weather, *c), CASES))
    findings, seen = [], set()

    def add(*args: str) -> None:
        if args[1:3] not in seen:
            seen.add(args[1:3])
            findings.append(finding(*args))

    for case in cases:
        if case["error"]:
            add("error", "simulation-failed", case["error"], "Correct what EnergyPlus reports, then check again.")
        for message in (case["log"] or {}).get("messages", ()):
            severity = "warning" if message["severity"] != "warning" else "info"
            add(severity, f"engine-{message['severity']}", message["message"], "Look the message up in the EnergyPlus documentation and decide whether it matters here.")
        for name, value in case["implausible"].items():
            add("error", "implausible-value", f"{case['name']}: {name} reached {value}", "Check units, schedules and equipment sizes.")
        if case["missing_points"]:
            add("warning", "point-not-available", f"EnergyPlus does not offer {', '.join(case['missing_points'][:8])}" + (" and more" if len(case["missing_points"]) > 8 else ""),
                "These points stay out of every run of this model.")
    return cases, findings


def _case(text: str, adapter: Any, weather: bytes | None, name: str, start: str) -> dict[str, Any]:
    from adapter_contract import RunConfig

    out: dict[str, Any] = {"name": name, "start_at": start, "minutes": 0, "ok": False, "error": None, "profile": None, "missing_points": [], "implausible": {}, "values": {}, "log": None}
    ask = name == CASES[0][0]  # one of the cases also reports which physics EnergyPlus used
    state = None
    try:
        ready = adapter.prepare(text, weather, {"start_at": start})
        if ask:
            ready["artifacts"]["effective.idf"] += b"\nOutput:Surfaces:List,Details;\n"
        out["profile"] = ready["table"].profile
        state = adapter.start(RunConfig(f"check-{name}", "", adapter.engine, adapter.engine_version, 60, "external", {"start_at": start}, ready["artifacts"]))
        state.data["keep_eio"] = ask
        out["missing_points"] = list(state.data["missing"])
        temperatures = {n: p.get("limits_c") or PLAUSIBLE_C for n, p in ready["table"].points.items() if p["direction"] == "output" and p["unit"] == "degC"}
        for _ in range(MINUTES):
            values = adapter.advance(state, 60, {}).points
            out["minutes"] += 1
            for n, v in values.items():
                if isinstance(v, float) and not math.isfinite(v):
                    out["implausible"][n] = str(v)
            out["implausible"].update({n: values[n] for n, (low, high) in temperatures.items() if n in values and not low <= values[n] <= high})
        out["values"] = {n: v for n, v in values.items() if v is not None and not n.startswith("surface")}
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        out["error"] = str(exc).strip("'\"")[:600]
    finally:
        if state is not None:
            adapter.stop(state)
            out["log"] = engine_log(state.data.get("log") or "")
            if ask:
                out["physics"] = used_physics(state.data.get("eio") or "")
    out["ok"] = not out["error"] and not out["implausible"]
    return out


def engine_key(engine: dict[str, Any]) -> str:
    return f"{engine['name']} {engine['version']}-{engine.get('build')}"


def same_as_scored(text: str) -> bool:
    """Only comments, spaces or the capitals of object types differ from the scored house, so its yearly simulation covers this text too."""
    try:
        return idf.fingerprint(idf.parse(text)) == idf.fingerprint(idf.parse(model.calibrated_idf()))
    except (ValueError, RuntimeError):
        return False


class NotVerified(ValueError):
    """The model did not pass. The report says why."""

    def __init__(self, report: dict[str, Any]):
        first = next((f for f in report["findings"] if f["severity"] == "error"), None)
        super().__init__(f"{report['errors']} errors; first: {first['message']}" if first else "the model was not simulated")
        self.report = report


def ensure(snap: Snapshot, adapter: Any, store: Any) -> dict[str, Any] | None:
    """Raise NotVerified unless this model may become active. A stored passing report of the same three inputs is enough."""
    if snap.weather is None and same_as_scored(snap.text):
        return None
    report = lookup(snap, adapter, store)
    if report is None or report["readiness"] != "simulated":
        report = run_and_store(snap, adapter, store)
    if not report["ok"] or (hasattr(adapter, "prepare") and report["readiness"] != "simulated"):
        raise NotVerified(report)
    return report


def lookup(snap: Snapshot, adapter: Any, store: Any) -> dict[str, Any] | None:
    if not hasattr(adapter, "prepare"):
        return None
    try:
        weather = snap.weather_sha256 or hashlib.sha256(snap.weather_bytes(adapter)).hexdigest()
    except (OSError, ValueError):
        return None
    return store.report(snap.sha256, weather, engine_key(adapter.build()))


def run_and_store(snap: Snapshot, adapter: Any, store: Any) -> dict[str, Any]:
    report = verify(snap.text, adapter, snap.weather)
    if report["engine"].get("build") and report["weather_sha256"]:
        store.add_report(report["model_sha256"], report["weather_sha256"], engine_key(report["engine"]), report["ok"], report)
    return report


__all__ = ["CASES", "NotVerified", "ensure", "read_epw", "run_and_store", "verify"]
