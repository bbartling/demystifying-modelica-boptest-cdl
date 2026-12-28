"""EnergyPlus behind the Lesson 14 EngineAdapter contract."""
from __future__ import annotations

import datetime as dt
import multiprocessing
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Mapping

from . import control_run, eplus_worker, model, model_workspace

sys.path.insert(0, str(model.LAB))
from adapter_contract import AdapterState, Health, PointSpec, PointValue, RunConfig, StepResult  # noqa: E402

START_TIMEOUT_S = 120.0
STEP_TIMEOUT_S = 30.0
UNITS = {"c": "degC", "w": "W", "s": "kg/s"}
# name -> (value type, unit, lowest, highest)
INPUTS = {
    "heating_setpoint_c": ("number", "degC", 5.0, 35.0),
    "cooling_setpoint_c": ("number", "degC", 10.0, 45.0),
    "unit_enable": ("integer", None, 0, 1),
    "fan_override": ("integer", None, 0, 1),
    "heat_call": ("integer", None, 0, 1),
    "cool_call": ("integer", None, 0, 1),
}
MIN_GAP_K = 0.5


class EnergyPlusAdapter:
    engine = "energyplus"
    engine_version = "26.1"

    def __init__(self, energyplus: Path | None = None):
        self.root = Path(energyplus or model.energyplus_dir())

    # --- contract ------------------------------------------------------------------------------
    def start(self, run_config: RunConfig) -> AdapterState:
        if run_config.step_seconds <= 0 or run_config.step_seconds % 60:
            raise ValueError("step_seconds must be a positive multiple of 60")
        epw = model.weather_file(self.root)
        begin = model.parse_start(run_config.config.get("start_at"), model.location(epw)[2])
        text = model.live_idf(model_workspace.run_idf(run_config.model_uri), begin.date())  # may refuse; nothing to clean up yet
        work = Path(tempfile.mkdtemp(prefix="twin-"))
        idf = work / "house.idf"
        idf.write_text(text, encoding="utf-8", newline="\n")
        context = multiprocessing.get_context("spawn")
        ours, theirs = context.Pipe()
        # The first sample is the end of the first minute, so the run starts there.
        skip = begin.hour * 60 + begin.minute
        process = context.Process(target=eplus_worker.main, daemon=True,
                                  args=(theirs, str(self.root), str(idf), str(epw), str(work / "out"), max(skip, 1), {}))
        process.start()
        theirs.close()
        state = AdapterState(run_id=run_config.run_id, data={
            "process": process, "conn": ours, "work": work, "commands": {}, "overrides": {}, "sample": {},
            "start": begin.replace(hour=0, minute=0) + dt.timedelta(minutes=max(skip, 1)), "utc_offset_h": model.location(epw)[2]})
        try:
            state.data["sample"] = self._receive(state, START_TIMEOUT_S)
        except Exception:
            self.stop(state)
            raise
        return state

    def advance(self, state: AdapterState, dt: float, inputs: Mapping[str, PointValue]) -> StepResult:
        if state.stopped:
            raise RuntimeError("run is stopped")
        if dt <= 0 or dt % 60:
            raise ValueError("dt must be a multiple of 60 seconds")
        d = state.data
        commands = dict(d["commands"])
        self._merge(commands, inputs)
        self._check({**commands, **d["overrides"]}, inputs)
        self._merge(d["commands"], inputs)
        for _ in range(int(dt // 60)):
            try:
                d["conn"].send(("step", self._effective(state)))
                d["sample"] = self._receive(state, STEP_TIMEOUT_S)
            except (OSError, EOFError) as exc:
                raise RuntimeError(f"EnergyPlus ended: {exc or 'process closed'}") from exc
            state.time_s += 60
        state.step_index += 1
        return StepResult(state.time_s, state.step_index, self.read_points(state))

    def read_points(self, state: AdapterState) -> Mapping[str, PointValue]:
        effective = self._effective(state)
        return {**state.data["sample"], **{n: effective.get(n) for n in INPUTS}}

    def write_points(self, state: AdapterState, overrides: Mapping[str, PointValue]) -> None:
        candidate = dict(state.data["overrides"])
        self._merge(candidate, overrides)
        self._check({**state.data["commands"], **candidate}, overrides)
        self._merge(state.data["overrides"], overrides)

    def stop(self, state: AdapterState) -> None:
        if state.stopped:
            return
        state.stopped = True
        process, conn = state.data["process"], state.data["conn"]
        try:
            conn.send(("stop",))
        except OSError:
            pass
        process.join(5)
        if process.is_alive():
            process.kill()
            process.join(5)
        conn.close()
        shutil.rmtree(state.data["work"], ignore_errors=True)

    def health(self) -> Health:
        for path in (self.root / "pyenergyplus" / "api.py", model.weather_file(self.root)):
            if not path.is_file():
                return Health(False, f"missing {path.name}; set ENERGYPLUS_DIR to an EnergyPlus {self.engine_version} folder")
        return Health(True, f"EnergyPlus {self.engine_version}")

    def points(self) -> list[PointSpec]:
        outputs = [PointSpec(n, "output", UNITS[n.rsplit("_", 1)[1]]) for n in [*eplus_worker.VARIABLES, "heating_power_w"]]
        return [PointSpec(n, "input", unit, kind, True) for n, (kind, unit, _, _) in INPUTS.items()] + outputs

    # --- helpers -------------------------------------------------------------------------------
    @staticmethod
    def check_inputs(values: Mapping[str, PointValue]) -> None:
        """Refuse an unknown point or a value outside its limits, before anything is applied."""
        if values.get("heat_call") == 1 and values.get("cool_call") == 1:
            raise ValueError("heat_call and cool_call cannot both be 1")
        for name, value in values.items():
            if name not in INPUTS:
                raise KeyError(f"point is not writable: {name}")
            if value is None:
                continue
            kind, _, low, high = INPUTS[name]
            if isinstance(value, str) or not low <= float(value) <= high or (kind == "integer" and float(value) != int(value)):
                raise ValueError(f"{name} must be {'0 or 1' if kind == 'integer' else f'from {low:g} to {high:g}'}")

    def _check(self, merged: Mapping[str, PointValue], changed: Mapping[str, PointValue]) -> None:
        self.check_inputs(changed)
        merged = self._expand(merged)
        heat = merged.get("heating_setpoint_c")
        cool = merged.get("cooling_setpoint_c")
        heat = float(heat if heat is not None else model.calibration()["model"]["heating_setpoint_c"])
        cool = float(cool if cool is not None else model.calibration()["model"]["cooling_setpoint_c"])
        if heat > cool - MIN_GAP_K:
            raise ValueError(f"heating setpoint {heat:g} must be at least {MIN_GAP_K:g} K below cooling setpoint {cool:g}")

    @staticmethod
    def _merge(target: dict, values: Mapping[str, PointValue]) -> None:
        for name, value in values.items():
            if value is None:
                target.pop(name, None)
            else:
                target[name] = value

    @staticmethod
    def _effective(state: AdapterState) -> dict:
        raw = {**state.data["commands"], **state.data["overrides"]}
        return {**EnergyPlusAdapter._expand(raw), **{k: v for k, v in raw.items() if k in control_run.EQUIPMENT_KEYS}}

    @staticmethod
    def _expand(raw: Mapping[str, PointValue]) -> dict:
        return control_run.expand_equipment_calls(raw, model.calibration()["model"])

    @staticmethod
    def _receive(state: AdapterState, timeout: float) -> dict:
        conn, process = state.data["conn"], state.data["process"]
        if not conn.poll(timeout):
            raise RuntimeError("EnergyPlus did not answer" + ("" if process.is_alive() else " (process ended)"))
        kind, value = conn.recv()
        if kind != "sample":
            raise RuntimeError(value or "EnergyPlus reached the end of its run period")
        return value
