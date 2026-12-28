"""One EnergyPlus run in its own process. A crash or a kill here never touches the API process.

EnergyPlus drives itself and calls back; the callbacks below hold it still between steps. The parent sends
("step", actuator values) and gets ("sample", values, applied) back, or sends ("stop",). Which variables and actuators those are comes
from the point table of the model (profiles.py); applied is what the actuators hold, None where the model itself decides.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any


class Session:
    def __init__(self, api, conn, skip_steps: int, spec: dict[str, Any]):
        self.api, self.conn, self.skip, self.spec = api, conn, skip_steps, spec
        self.commands: dict[str, float | None] = {}
        self.sensors: dict[str, int] = {}
        self.actuators: dict[str, int] = {}
        self.warm = self.stopping = False
        self.error = ""
        self.missing: list[str] = []

    def handles(self, state) -> None:
        ex = self.api.exchange
        sensors = {n: ex.get_variable_handle(state, *key) for n, key in self.spec["outputs"].items()}
        actuators = {n: ex.get_actuator_handle(state, *key) for n, key in self.spec["actuators"].items()}
        missing = [n for n, h in {**sensors, **actuators}.items() if h < 0]
        if needed := [n for n in missing if n in self.spec["required"]]:
            raise RuntimeError("EnergyPlus has no " + ", ".join(needed))
        self.sensors, self.actuators = ({n: h for n, h in d.items() if h >= 0} for d in (sensors, actuators))
        self.missing = missing

    def sample(self, state) -> tuple[dict[str, float], dict[str, float | None]]:
        ex = self.api.exchange
        v = {n: ex.get_variable_value(state, h) for n, h in self.sensors.items()}
        for name, parts in self.spec["sums"].items():
            v[name] = sum(v[p] for p in parts)
        applied = {n: None if self.commands.get(n) is None else ex.get_actuator_value(state, h) for n, h in self.actuators.items()}
        return {n: round(x, 6 if n.endswith("_ratio") else 4) for n, x in v.items()}, applied

    def guard(self, state, job) -> None:
        if self.stopping:
            return
        try:
            job(state)
        except EOFError:
            self.stop(state)  # the parent is gone
        except Exception as exc:  # noqa: BLE001 - an exception must not cross into EnergyPlus
            self.error = f"{type(exc).__name__}: {exc}"
            self.stop(state)

    def stop(self, state) -> None:
        self.stopping = True
        self.api.runtime.stop_simulation(state)

    def wait(self, state) -> None:
        """EnergyPlus stands still here until the parent asks for the next step."""
        message = self.conn.recv()
        if message[0] == "stop":
            self.stop(state)
        else:
            self.commands = message[1]

    def on_warm(self, state) -> None:
        if self.api.exchange.warmup_flag(state) or self.warm:
            return
        self.warm = True

    def on_begin(self, state) -> None:
        ex = self.api.exchange
        if not ex.api_data_fully_ready(state):
            return
        if not self.sensors:
            self.handles(state)
        for name, handle in self.actuators.items():
            value = self.commands.get(name)
            if value is None:
                ex.reset_actuator(state, handle)
            else:
                ex.set_actuator_value(state, handle, value)

    def on_end(self, state) -> None:
        if self.api.exchange.warmup_flag(state) or not self.sensors:
            return
        if self.skip > 1:
            self.skip -= 1
            return
        self.conn.send(("sample", *self.sample(state), self.missing))
        self.wait(state)


def main(conn, energyplus: str, idf: str, epw: str, out: str, skip_steps: int, spec: dict[str, Any]) -> None:
    for name in [n for n in os.environ if n.startswith("TWIN_")]:  # keys and paths of the server are not for the engine
        del os.environ[name]
    sys.path.insert(0, energyplus)
    from pyenergyplus.api import EnergyPlusAPI

    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    api.runtime.set_console_output_status(state, False)
    session = Session(api, conn, skip_steps, spec)
    for variable, key in spec["outputs"].values():
        api.exchange.request_variable(state, variable, key)
    api.runtime.callback_begin_zone_timestep_before_set_current_weather(state, lambda s: session.guard(s, session.on_begin))
    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, lambda s: session.guard(s, session.on_end))
    code = api.runtime.run_energyplus(state, ["-w", epw, "-d", out, idf])
    if not session.stopping and code:
        err = Path(out) / "eplusout.err"
        lines = err.read_text(errors="replace").splitlines() if err.is_file() else []
        session.error = "EnergyPlus failed: " + " ".join(x.strip(" *") for x in lines if "Severe" in x or "Fatal" in x)[:400]
    try:
        conn.send(("failed", session.error) if session.error else ("ended", ""))
    except OSError:
        pass
    conn.close()
