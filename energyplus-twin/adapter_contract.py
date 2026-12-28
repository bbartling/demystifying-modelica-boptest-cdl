"""Lesson 14 engine adapter contract (runnable reference, standard library only).

The control/data plane API stores state in Postgres and queues jobs. A worker
claims a job and calls an adapter that implements EngineAdapter.
The API and schema never depend on which engine sits behind the adapter.

Run the built-in example adapter::

    python energyplus-twin/adapter_contract.py
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, runtime_checkable

PointValue = float | int | bool | str | None


@dataclass(frozen=True)
class PointSpec:
    """One point of a model or run."""

    name: str
    direction: str  # "input", "output" or "parameter"
    unit: str | None = None
    value_type: str = "number"
    writable: bool = False


@dataclass(frozen=True)
class RunConfig:
    """What the worker passes to start(). config is adapter-specific."""

    run_id: str
    model_uri: str
    engine: str
    engine_version: str
    step_seconds: int
    clock_mode: str = "external"  # "external", "realtime" or "batch"
    config: Mapping[str, Any] = field(default_factory=dict)
    artifacts: Mapping[str, bytes] = field(default_factory=dict)  # frozen inputs by name; empty: the adapter prepares its own


@dataclass
class AdapterState:
    """Opaque handle owned by the adapter. The worker keeps one per run."""

    run_id: str
    time_s: float = 0.0
    step_index: int = 0
    stopped: bool = False
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StepResult:
    """Returned by advance(): the time reached and the points read there."""

    time_s: float
    step_index: int
    points: Mapping[str, PointValue]


@dataclass(frozen=True)
class Health:
    ok: bool
    detail: str = ""


@runtime_checkable
class EngineAdapter(Protocol):
    """Minimal contract every engine adapter implements.

    Calls for one run happen in one worker process, in job order. Adapters
    should be deterministic for the same inputs so a lost run can be replayed.
    """

    engine: str
    engine_version: str

    def start(self, run_config: RunConfig) -> AdapterState:
        """Load the model and return the initial state (time 0)."""
        ...

    def advance(
        self,
        state: AdapterState,
        dt: float,
        inputs: Mapping[str, PointValue],
    ) -> StepResult:
        """Move the run forward by dt seconds with inputs applied."""
        ...

    def read_points(self, state: AdapterState) -> Mapping[str, PointValue]:
        """Return current values of all points."""
        ...

    def write_points(
        self,
        state: AdapterState,
        overrides: Mapping[str, PointValue],
    ) -> None:
        """Set writable points. None releases an override."""
        ...

    def stop(self, state: AdapterState) -> None:
        """Release engine resources. Calling it twice must be safe."""
        ...

    def health(self) -> Health:
        """Report whether the engine runtime is usable on this worker."""
        ...

    def points(self) -> list[PointSpec]:
        """Describe the points this adapter exposes after start()."""
        ...


class FirstOrderLagAdapter:
    """Example adapter: a first-order lag with no external dependency.

    dy/dt = (u - y) / tau, stepped exactly. It stands in for any engine so the
    contract can be exercised without installing a simulator.
    """

    engine = "example-first-order"
    engine_version = "1"

    def start(self, run_config: RunConfig) -> AdapterState:
        tau = float(run_config.config.get("tau_s", 600.0))
        if tau <= 0 or run_config.step_seconds <= 0:
            raise ValueError("tau_s and step_seconds must be positive")
        y0 = float(run_config.config.get("y0", 0.0))
        return AdapterState(run_id=run_config.run_id, data={"tau": tau, "u": y0, "y": y0, "override": None})

    def advance(self, state: AdapterState, dt: float, inputs: Mapping[str, PointValue]) -> StepResult:
        if state.stopped:
            raise RuntimeError("run is stopped")
        if dt <= 0:
            raise ValueError("dt must be positive")
        d = state.data
        if inputs.get("u") is not None:
            d["u"] = float(inputs["u"])  # type: ignore[arg-type]
        u = d["override"] if d["override"] is not None else d["u"]
        d["y"] = u + (d["y"] - u) * math.exp(-dt / d["tau"])
        state.time_s += dt
        state.step_index += 1
        return StepResult(state.time_s, state.step_index, self.read_points(state))

    def read_points(self, state: AdapterState) -> Mapping[str, PointValue]:
        return {"u": state.data["u"], "y": state.data["y"], "time_s": state.time_s}

    def write_points(self, state: AdapterState, overrides: Mapping[str, PointValue]) -> None:
        for name, value in overrides.items():
            if name != "u":
                raise KeyError("point is not writable: " + name)
            state.data["override"] = None if value is None else float(value)  # type: ignore[arg-type]

    def stop(self, state: AdapterState) -> None:
        state.stopped = True

    def health(self) -> Health:
        return Health(True, "example adapter, no external runtime")

    def points(self) -> list[PointSpec]:
        return [
            PointSpec("u", "input", writable=True),
            PointSpec("y", "output"),
            PointSpec("time_s", "output", unit="s"),
        ]


def demo() -> None:
    adapter: EngineAdapter = FirstOrderLagAdapter()
    print("health:", adapter.health())
    state = adapter.start(RunConfig("demo-run", "memory://lag", adapter.engine, adapter.engine_version, 60))
    for _ in range(3):
        print(adapter.advance(state, 60.0, {"u": 1.0}))
    adapter.write_points(state, {"u": 0.0})
    print("override:", adapter.advance(state, 60.0, {}))
    adapter.write_points(state, {"u": None})
    print("released:", adapter.advance(state, 60.0, {"u": 1.0}))
    adapter.stop(state)


if __name__ == "__main__":
    demo()
