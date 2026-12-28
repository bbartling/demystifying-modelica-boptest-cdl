"""One EnergyPlus run in its own process. A crash or a kill here never touches the API process.

EnergyPlus drives itself and calls back; the callbacks below hold it still between steps. The parent sends
("step", commands) and gets ("sample", values) back, or sends ("stop",).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ZONE = "ZONE ONE"
UNIT = "LittleHousePTHP"
SUPPLY_NODE = "LittleHousePTHPSupplyOutletNode"
# point name -> (EnergyPlus output variable, key)
VARIABLES = {
    "zone_temp_c": ("Zone Mean Air Temperature", ZONE),
    "outdoor_temp_c": ("Site Outdoor Air Drybulb Temperature", "Environment"),
    "supply_air_temp_c": ("System Node Temperature", SUPPLY_NODE),
    "supply_air_flow_kg_s": ("System Node Mass Flow Rate", SUPPLY_NODE),
    "compressor_heating_w": ("Heating Coil Electricity Rate", UNIT + "DXHeatCoil"),
    "backup_heating_w": ("Heating Coil Electricity Rate", UNIT + "SuppHeatCoil"),
    "cooling_power_w": ("Cooling Coil Electricity Rate", UNIT + "CoolCoil"),
    "fan_power_w": ("Fan Electricity Rate", UNIT + "SupplyFan"),
    "building_power_w": ("Facility Total Electricity Demand Rate", "Whole Building"),
    "south_wall_in_c": ("Surface Inside Face Temperature", "SouthWall"),
    "south_wall_out_c": ("Surface Outside Face Temperature", "SouthWall"),
    "north_wall_in_c": ("Surface Inside Face Temperature", "NorthWall"),
    "north_wall_out_c": ("Surface Outside Face Temperature", "NorthWall"),
    "east_wall_in_c": ("Surface Inside Face Temperature", "EastWall"),
    "east_wall_out_c": ("Surface Outside Face Temperature", "EastWall"),
    "west_wall_in_c": ("Surface Inside Face Temperature", "WestWall"),
    "west_wall_out_c": ("Surface Outside Face Temperature", "WestWall"),
    "roof_in_c": ("Surface Inside Face Temperature", "Roof"),
    "roof_out_c": ("Surface Outside Face Temperature", "Roof"),
    "floor_in_c": ("Surface Inside Face Temperature", "Floor"),
}
ACTUATORS = {
    "heat_sp": ("Zone Temperature Control", "Heating Setpoint", ZONE),
    "cool_sp": ("Zone Temperature Control", "Cooling Setpoint", ZONE),
    "avail": ("Schedule:Constant", "Schedule Value", "CDLHeatPumpAvail"),
}
CIRCULATE_SP = (5.0, 45.0)  # fan forced on without a heating or cooling request: no coil may start


def targets(commands: dict) -> dict[str, float | None]:
    """Writable points -> actuator values. None gives the actuator back to the model."""
    enable, fan = commands.get("unit_enable"), commands.get("fan_override")
    out = {"heat_sp": commands.get("heating_setpoint_c"), "cool_sp": commands.get("cooling_setpoint_c"),
           "avail": None if enable is None else float(enable)}
    if fan is not None:
        if fan and enable is not None and not enable:
            out["heat_sp"], out["cool_sp"] = CIRCULATE_SP
        out["avail"] = 1.0 if fan else 0.0
    return out


class Session:
    def __init__(self, api, conn, skip_steps: int, commands: dict):
        self.api, self.conn, self.skip, self.commands = api, conn, skip_steps, commands
        self.sensors: dict[str, int] = {}
        self.actuators: dict[str, int] = {}
        self.warm = self.stopping = False
        self.error = ""

    def handles(self, state) -> None:
        ex = self.api.exchange
        self.sensors = {n: ex.get_variable_handle(state, *spec) for n, spec in VARIABLES.items()}
        self.actuators = {n: ex.get_actuator_handle(state, *spec) for n, spec in ACTUATORS.items()}
        missing = [n for n, h in {**self.sensors, **self.actuators}.items() if h < 0]
        if missing:
            raise RuntimeError("EnergyPlus has no " + ", ".join(missing))

    def sample(self, state) -> dict[str, float]:
        v = {n: self.api.exchange.get_variable_value(state, h) for n, h in self.sensors.items()}
        v["heating_power_w"] = v["compressor_heating_w"] + v["backup_heating_w"]
        return {n: round(x, 4) for n, x in v.items()}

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
        for name, value in targets(self.commands).items():
            if value is None:
                ex.reset_actuator(state, self.actuators[name])
            else:
                ex.set_actuator_value(state, self.actuators[name], value)

    def on_end(self, state) -> None:
        if self.api.exchange.warmup_flag(state) or not self.sensors:
            return
        if self.skip > 1:
            self.skip -= 1
            return
        self.conn.send(("sample", self.sample(state)))
        self.wait(state)


def main(conn, energyplus: str, idf: str, epw: str, out: str, skip_steps: int, commands: dict) -> None:
    for name in [n for n in os.environ if n.startswith("TWIN_")]:  # keys and paths of the server are not for the engine
        del os.environ[name]
    sys.path.insert(0, energyplus)
    from pyenergyplus.api import EnergyPlusAPI

    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    api.runtime.set_console_output_status(state, False)
    session = Session(api, conn, skip_steps, commands)
    for variable, key in VARIABLES.values():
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
