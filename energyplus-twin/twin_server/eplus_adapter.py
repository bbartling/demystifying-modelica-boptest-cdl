"""EnergyPlus behind the Lesson 14 EngineAdapter contract."""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import math
import multiprocessing
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from . import eplus_worker, idf, model, model_workspace, profiles, timesteps, validate
from .workdir import WorkDir

sys.path.insert(0, str(model.LAB))
from adapter_contract import AdapterState, Health, PointSpec, PointValue, RunConfig, StepResult  # noqa: E402

START_LIMIT_S = 600.0  # 256 zones with their air and water need more than two minutes
STEP_TIMEOUT_S = 30.0


def start_limit() -> float:
    """A crash ends the wait at once, so this is only for an engine that works and gives no answer."""
    text = os.environ.get("TWIN_START_LIMIT_S") or str(START_LIMIT_S)
    try:
        limit = float(text)
    except ValueError:
        limit = 0
    if not 0 < limit < math.inf:
        raise ValueError(f"TWIN_START_LIMIT_S is {text!r}, and must be a number of seconds above 0")
    return limit


class EnergyPlusAdapter:
    engine = "energyplus"
    engine_version = "26.1"

    def __init__(self, energyplus: Path | None = None):
        self.root = Path(energyplus or model.energyplus_dir())
        self.house = profiles.Table({"profile": profiles.HOUSE, "points": profiles.house_points()})

    # --- frozen inputs -------------------------------------------------------------------------
    def build(self) -> dict[str, str | None]:
        """Version and build of the installed EnergyPlus, from the first lines of its dictionary."""
        out: dict[str, str | None] = {"name": self.engine, "version": self.engine_version, "build": None, "schema_sha256": None}
        with contextlib.suppress(OSError), (self.root / "Energy+.idd").open(encoding="utf-8", errors="replace") as handle:
            head = handle.read(200)
            for key, word in (("version", "IDD_Version"), ("build", "IDD_BUILD")):
                if found := re.search(rf"!{word}\s+(\S+)", head):
                    out[key] = found.group(1)
        if (sch := idf.schema(self.root)) is not None:
            out["schema_sha256"] = sch.sha256
        return out

    def weather(self) -> bytes:
        """The weather file of the house, for models that came without one."""
        return model.weather_file(self.root).read_bytes()

    def prepare(self, text: str, weather: bytes | None, config: Mapping[str, Any]) -> dict[str, Any]:
        """Everything a run needs, fixed before it starts. The same artifacts give the same run."""
        weather = weather if weather is not None else self.weather()
        offset = model.location(weather)[2]
        begin = model.parse_start(config.get("start_at"), offset)
        validate.require_safe(text)
        table = profiles.for_model(text, self.root, config.get("surface_points"))
        return {"start_at": begin.strftime("%m-%dT%H:%M"), "utc_offset_h": offset, "table": profiles.Table(table), "artifacts": {
            "model.idf": text.encode("utf-8"), "effective.idf": model.live_idf(text, begin.date()).encode("utf-8"), "weather.epw": weather,
            "points.json": (json.dumps(table, indent=1) + "\n").encode("utf-8")}}

    # --- contract ------------------------------------------------------------------------------
    start_can_stop = True

    def start(self, run_config: RunConfig, stop: Any = None) -> AdapterState:
        """stop is an event. A large model starts for a minute, and whoever cancels then does not have to wait for it."""
        if run_config.step_seconds <= 0 or run_config.step_seconds % 60:
            raise ValueError("step_seconds must be a positive multiple of 60")
        limit = start_limit()
        files = run_config.artifacts or self.prepare(model_workspace.run_idf(run_config.model_uri), None, run_config.config)["artifacts"]  # may refuse; nothing to clean up yet
        table = profiles.Table(json.loads(files["points.json"]))
        offset = model.location(files["weather.epw"])[2]
        begin = model.parse_start(run_config.config.get("start_at"), offset)
        folder = WorkDir("run")
        work = folder.path
        idf_path, epw = work / "model.idf", work / "weather.epw"
        idf_path.write_bytes(files["effective.idf"])
        epw.write_bytes(files["weather.epw"])
        context = multiprocessing.get_context("spawn")
        ours, theirs = context.Pipe()
        # The first sample is the end of the first step, so the run starts there.
        each = int(run_config.config.get("engine_minutes") or 1)  # as in the effective.idf of these artifacts
        if 60 % each or begin.minute % each:
            raise ValueError(f"a run with steps of {each} minutes begins at a full step")
        skip = (begin.hour * 60 + begin.minute) // each
        process = context.Process(target=eplus_worker.main, daemon=True,
                                  args=(theirs, str(self.root), str(idf_path), str(epw), str(work / "out"), max(skip, 1), table.spec()))
        process.start()
        theirs.close()
        state = AdapterState(run_id=run_config.run_id, data={
            "process": process, "conn": ours, "folder": folder, "table": table, "commands": {}, "overrides": {}, "sample": {}, "applied": {}, "missing": [], "log": "",
            "each_s": each * 60, "start": begin.replace(hour=0, minute=0) + dt.timedelta(minutes=max(skip, 1) * each), "utc_offset_h": offset})
        try:
            state.data["sample"] = self._receive(state, limit, stop, starting=True)
        except Exception:
            self.stop(state, wait=0 if stop is not None and stop.is_set() else 5)
            raise
        return state

    def advance(self, state: AdapterState, dt: float, inputs: Mapping[str, PointValue]) -> StepResult:
        if state.stopped:
            raise RuntimeError("run is stopped")
        d = state.data
        each = d.get("each_s", 60)
        if dt <= 0 or dt % each:
            raise ValueError(f"dt must be a multiple of {each} seconds")
        commands = dict(d["commands"])
        self._merge(commands, inputs)
        self._check(state, {**commands, **d["overrides"]}, inputs)
        self._merge(d["commands"], inputs)
        for _ in range(int(dt // each)):
            try:
                table = self.table(state)
                d["conn"].send(("step", {n: v for n, v in table.targets(self._effective(state)).items() if v is not None}))
                d["sample"] = self._receive(state, STEP_TIMEOUT_S)
            except (OSError, EOFError) as exc:
                raise RuntimeError(f"EnergyPlus ended: {exc or 'process closed'}") from exc
            state.time_s += each
        state.step_index += 1
        return StepResult(state.time_s, state.step_index, self.read_points(state))

    def read_points(self, state: AdapterState) -> Mapping[str, PointValue]:
        effective = self._effective(state)
        absent = state.data.get("missing", ())
        return {**state.data["sample"], **{n: effective.get(n) for n in self.table(state).inputs if n not in absent}}

    def table(self, state: AdapterState) -> profiles.Table:
        return state.data.get("table") or self.house

    def applied(self, state: AdapterState) -> Mapping[str, PointValue]:
        """What the actuators of EnergyPlus held in the last step. None: the model itself decided."""
        return state.data.get("applied") or {}

    def write_points(self, state: AdapterState, overrides: Mapping[str, PointValue]) -> None:
        candidate = dict(state.data["overrides"])
        self._merge(candidate, overrides)
        self._check(state, {**state.data["commands"], **candidate}, overrides)
        self._merge(state.data["overrides"], overrides)

    def stop(self, state: AdapterState, wait: float = 5) -> None:
        if state.stopped:
            return
        state.stopped = True
        process, conn = state.data["process"], state.data["conn"]
        try:
            conn.send(("stop",))
        except OSError:
            pass
        process.join(wait)
        if process.is_alive():
            process.kill()
            process.join(5)
        conn.close()
        with contextlib.suppress(OSError):
            state.data["log"] = (state.data["folder"].path / "out" / "eplusout.err").read_text(encoding="utf-8", errors="replace")[:500_000]
        coils = {n: p for n, p in self.table(state).points.items() if "coil" in p}
        if state.data.get("keep_eio") or coils:
            with contextlib.suppress(OSError):
                eio = (state.data["folder"].path / "out" / "eplusout.eio").read_text(encoding="utf-8", errors="replace")[:20_000_000]
                state.data["most"] = timesteps.most_water(eio, coils)
                if state.data.get("keep_eio"):
                    state.data["eio"] = eio
        state.data["folder"].close()

    def health(self) -> Health:
        for path in (self.root / "pyenergyplus" / "api.py", model.weather_file(self.root)):
            if not path.is_file():
                return Health(False, f"missing {path.name}; set ENERGYPLUS_DIR to an EnergyPlus {self.engine_version} folder")
        return Health(True, f"EnergyPlus {self.engine_version}")

    def points(self) -> list[PointSpec]:
        return [PointSpec(p["name"], p["direction"], p["unit"], p["value_type"], p["writable"]) for p in self.house.points.values()]

    # --- helpers -------------------------------------------------------------------------------
    @staticmethod
    def check_inputs(values: Mapping[str, PointValue]) -> None:
        """For the house. A run of another model is checked with its own table."""
        profiles.Table({"profile": profiles.HOUSE, "points": profiles.house_points()}).check(values)

    def _check(self, state: AdapterState, merged: Mapping[str, PointValue], changed: Mapping[str, PointValue]) -> None:
        table = self.table(state)
        table.check(changed)
        if absent := [n for n in changed if n in state.data.get("missing", ())]:
            raise KeyError(f"EnergyPlus has no actuator for {', '.join(absent)}")
        table.check_together(merged, state.data["sample"])

    @staticmethod
    def _merge(target: dict, values: Mapping[str, PointValue]) -> None:
        for name, value in values.items():
            if value is None:
                target.pop(name, None)
            else:
                target[name] = value

    def _effective(self, state: AdapterState) -> dict:
        return self.table(state).effective({**state.data["commands"], **state.data["overrides"]})

    @staticmethod
    def _receive(state: AdapterState, timeout: float, stop: Any = None, starting: bool = False) -> dict:
        conn, process = state.data["conn"], state.data["process"]
        try:
            end = time.monotonic() + timeout
            while stop is not None and not conn.poll(0.2):
                if stop.is_set():
                    raise RuntimeError("the start of EnergyPlus was stopped")
                if time.monotonic() > end:
                    break
            if not conn.poll(timeout if stop is None else 0):
                hint = ". A large building needs longer: set TWIN_START_LIMIT_S" if starting else ""
                raise RuntimeError(f"EnergyPlus did not answer within {timeout:g} s{hint}" + ("" if process.is_alive() else " (process ended)"))
            kind, value, *rest = conn.recv()
        except (EOFError, OSError) as exc:  # it died without a word, for example with an access violation
            process.join(5)
            raise RuntimeError(f"EnergyPlus crashed without a message (exit code {process.exitcode}). The model asks for something that this version can not do.") from exc
        if kind != "sample":
            raise RuntimeError(value or "EnergyPlus reached the end of its run period")
        state.data["applied"], state.data["missing"] = rest
        return value
