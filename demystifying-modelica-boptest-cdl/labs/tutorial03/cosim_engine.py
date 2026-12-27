"""Lesson 3: CDL thermostat FMU co-simulated with the little-house heat pump in EnergyPlus.

Each zone timestep after warmup:
  read zone air temperature → advance FMU → write thermostat setpoints + heat-pump availability.
"""
from __future__ import annotations

import argparse
import json
import math
import socket
import sys
from pathlib import Path

import cosim_config
import cosim_lib
from cosim_lib import (  # noqa: E402
    ACTUATOR_COOL_SP,
    ACTUATOR_HEAT_SP,
    ACTUATOR_SCHEDULE_VALUE,
    AVAILABILITY_SCHEDULE,
    CosimCheckError,
    FMU_PATH,
    LESSON05,
    SCHEDULE_COMPONENT,
    SUPPLY_FLOW_KG_S,
    THERMOSTAT_COMPONENT,
    ZONE_NAME,
    default_periods,
    energyplus_dir,
    energyplus_error_summary,
    ensure_house_idf,
    finalize_cosim,
    cooling_command,
    heating_command,
    heat_pump_actuator_targets,
    heat_pump_modulating_targets,
    live_packet,
    load_setpoints,
    make_controller,
    period_day_count,
    prepare_idf,
)

ROOT = Path(__file__).resolve().parent
ALLOWED_STEPS_PER_HOUR = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)


def run_cosim(
    fmu_path: Path,
    *,
    periods=None,
    end_day: int | None = None,
    steps_per_hour: int = 6,
    udp: str | None = None,
    controller_mode: str = "fmu",
    update_images: bool = False,
) -> Path:
    if controller_mode == "python" and (udp or update_images):
        raise SystemExit("The test shim cannot publish CDL live data or update lesson images")
    work = ROOT / "energyplus" / "cosim"
    csv_path = work / {
        "fmu": "cosim.csv",
        "python": "cosim_python_shim.csv",
        "cdl_edge": "cosim_cdl_edge.csv",
    }.get(controller_mode, "cosim.csv")
    csv_path.unlink(missing_ok=True)

    sp = load_setpoints()
    cosim_config.TSET_HEAT_C = float(sp["heating_setpoint_c"])
    cosim_config.TSET_COOL_C = float(sp["cooling_setpoint_c"])
    cosim_config.TSET_C = cosim_config.TSET_HEAT_C
    cosim_lib.TSET_HEAT_C = cosim_config.TSET_HEAT_C
    cosim_lib.TSET_COOL_C = cosim_config.TSET_COOL_C
    cosim_lib.TSET_C = cosim_config.TSET_C
    heat_sp, cool_sp = cosim_config.TSET_HEAT_C, cosim_config.TSET_COOL_C
    print(f"Setpoints {heat_sp:g}/{cool_sp:g} C ({sp['source']}); heat pump via {AVAILABILITY_SCHEDULE!r}")

    if steps_per_hour not in ALLOWED_STEPS_PER_HOUR:
        raise SystemExit(f"--steps-per-hour must be one of {ALLOWED_STEPS_PER_HOUR}")
    periods = [(1, 1, 1, end_day)] if end_day is not None else (periods or default_periods())
    n_days = period_day_count(periods)

    sys.path.insert(0, str(LESSON05))
    from viewer_paths import epw_path  # noqa: E402
    from live_stream import COOL_VAR, HEAT_VAR, names_from_idf, timestep_end  # noqa: E402

    schedules = prepare_idf(
        ensure_house_idf(),
        work / "house_cdl.idf",
        periods=periods,
        steps_per_hour=steps_per_hour,
        heat_setpoint_c=heat_sp,
        cool_setpoint_c=cool_sp,
    )
    idf = work / "house_cdl.idf"
    zones, surfaces = names_from_idf(idf)
    dt = 3600.0 / steps_per_hour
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

    sock = None
    target = None
    if udp:
        host, _, port = udp.rpartition(":")
        target = (host or "127.0.0.1", int(port or "8765"))
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    controller, controller_label = make_controller(fmu_path, dt, mode=controller_mode)
    rows, errors = [], []
    handles, acts = {}, {"heat": -1, "cool": -1, "avail": -1}
    pending, clock = {}, {"i": 0, "key": None}
    prev_calls = (False, False)
    last_env = None

    def stop(msg):
        errors.append(msg)
        print("ERROR:", msg, flush=True)
        api.runtime.stop_simulation(state)

    def weather_run(st):
        return api.exchange.api_data_fully_ready(st) and api.exchange.kind_of_sim(st) == 3 and not api.exchange.warmup_flag(st)

    def bind(st):
        if acts["heat"] >= 0:
            return True
        acts["heat"] = api.exchange.get_actuator_handle(st, THERMOSTAT_COMPONENT, ACTUATOR_HEAT_SP, ZONE_NAME)
        acts["cool"] = api.exchange.get_actuator_handle(st, THERMOSTAT_COMPONENT, ACTUATOR_COOL_SP, ZONE_NAME)
        acts["avail"] = api.exchange.get_actuator_handle(
            st, SCHEDULE_COMPONENT, ACTUATOR_SCHEDULE_VALUE, AVAILABILITY_SCHEDULE,
        )
        if min(acts.values()) < 0:
            stop("Missing heat-pump actuators (Zone Temperature Control setpoints or CDLHeatPumpAvail)")
            return False
        if not handles:
            for zone in zones:
                handles[f"z:{zone}"] = api.exchange.get_variable_handle(st, "Zone Mean Air Temperature", zone)
                handles[f"h:{zone}"] = api.exchange.get_variable_handle(st, HEAT_VAR, zone)
                handles[f"c:{zone}"] = api.exchange.get_variable_handle(st, COOL_VAR, zone)
            for surface in surfaces:
                handles[f"s:{surface}"] = api.exchange.get_variable_handle(st, "Surface Inside Face Temperature", surface)
            handles["oat"] = api.exchange.get_variable_handle(st, "Site Outdoor Air Drybulb Temperature", "Environment")
        return True

    def write_plant(st, heat_c, cool_c, avail):
        api.exchange.set_actuator_value(st, acts["heat"], heat_c)
        api.exchange.set_actuator_value(st, acts["cool"], cool_c)
        api.exchange.set_actuator_value(st, acts["avail"], avail)

    def on_begin(st):
        nonlocal controller, last_env, prev_calls
        if not api.exchange.api_data_fully_ready(st) or not bind(st):
            return
        if not weather_run(st):
            for key in acts:
                api.exchange.reset_actuator(st, acts[key])
            return
        stamp = (api.exchange.month(st), api.exchange.day_of_month(st), api.exchange.hour(st),
                 api.exchange.zone_time_step_number(st), api.exchange.current_environment_num(st))
        if stamp == clock["key"] and pending:
            write_plant(st, pending["heat_sp_C"], pending["cool_sp_C"], pending["avail"])
            return
        clock["key"] = stamp
        if api.exchange.num_time_steps_in_hour(st) != steps_per_hour:
            stop(f"Expected {steps_per_hour} steps/hour")
            return
        room_key = next(z for z in zones if z.upper() == ZONE_NAME)
        room = api.exchange.get_variable_value(st, handles[f"z:{room_key}"])
        if not math.isfinite(room):
            stop("Non-finite zone temperature")
            return
        try:
            env = stamp[-1]
            if last_env is not None and env != last_env:
                controller.close()
                controller = make_controller(fmu_path, dt, mode=controller_mode)[0]
                prev_calls = (False, False)
            last_env = env
            if controller_mode == "cdl_edge":
                from cdl_edge import fractions_to_calls  # noqa: WPS433

                heat_frac, cool_frac = controller.advance(heat_sp, cool_sp, room)
                heat_on, cool_on = fractions_to_calls(heat_frac, cool_frac)
                hsp, csp, avail = heat_pump_modulating_targets(heat_frac, cool_frac)
            else:
                heat_on, cool_on = controller.advance(heat_sp, cool_sp, room)
                expect = (
                    heating_command(heat_sp, room, prev_calls[0]),
                    cooling_command(cool_sp, room, prev_calls[1]),
                )
                if (heat_on, cool_on) != expect:
                    raise CosimCheckError(f"FMU calls {(heat_on, cool_on)} != expected {expect}")
                prev_calls = heat_on, cool_on
                hsp, csp, avail = heat_pump_actuator_targets(heat_on, cool_on)
        except Exception as exc:
            stop(f"Controller failed: {exc}")
            return
        write_plant(st, hsp, csp, avail)
        pending.update(
            heating=heat_on, cooling=cool_on, heat_sp_C=hsp, cool_sp_C=csp, avail=avail,
            t_start_s=clock["i"] * dt, T_in_C=room,
        )
        clock["i"] += 1

    def on_end(st):
        if errors or not pending or not weather_run(st):
            return
        n = max(1, api.exchange.num_time_steps_in_hour(st))
        hh, mm = timestep_end(api.exchange.hour(st), api.exchange.zone_time_step_number(st), n)
        outdoor = api.exchange.get_variable_value(st, handles["oat"])
        zone_t = [api.exchange.get_variable_value(st, handles[f"z:{z}"]) for z in zones]
        heat_w = [api.exchange.get_variable_value(st, handles[f"h:{z}"]) for z in zones]
        cool_w = [api.exchange.get_variable_value(st, handles[f"c:{z}"]) for z in zones]
        zi = next(i for i, z in enumerate(zones) if z.upper() == ZONE_NAME)
        packet = live_packet(
            month=api.exchange.month(st), day=api.exchange.day_of_month(st),
            hour=hh, minute=mm, steps_per_hour=n, outdoor=round(outdoor, 2),
            zones=zones, zone_temps=[round(v, 3) for v in zone_t],
            surfaces=surfaces,
            surface_temps=[api.exchange.get_variable_value(st, handles[f"s:{s}"]) for s in surfaces],
            hvac_names=zones, heat_w=[round(v, 1) for v in heat_w], cool_w=[round(v, 1) for v in cool_w],
            cdl_heating="ON" if pending["heating"] else "OFF",
            cdl_cooling="ON" if pending["cooling"] else "OFF",
        )
        if sock:
            sock.sendto(json.dumps(packet).encode(), target)
        t0, t1 = pending["t_start_s"], pending["t_start_s"] + dt
        rows.append({
            "t_start_s": f"{t0:.1f}", "t_end_s": f"{t1:.1f}", "time_s": f"{t1:.1f}",
            "time": packet["time"], "controller": controller_label,
            "month": str(packet["month"]), "day": str(packet["day"]),
            "hour": str(packet["hour"]), "minute": str(packet["minute"]),
            "T_in_C": f"{pending['T_in_C']:.4f}", "outdoor_C": f"{outdoor:.4f}",
            "zone_C": f"{zone_t[zi]:.4f}",
            "heating": "1" if pending["heating"] else "0", "cooling": "1" if pending["cooling"] else "0",
            "heat_sample_W": f"{heat_w[zi]:.4f}", "cool_sample_W": f"{cool_w[zi]:.4f}",
            "heat_mean_W": "", "cool_mean_W": "", "heat_energy_J": "", "cool_energy_J": "",
            "heat_W": f"{heat_w[zi]:.4f}",
        })
        pending.clear()

    api.runtime.callback_begin_zone_timestep_after_init_heat_balance(state, on_begin)
    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, on_end)
    out = work / "output"
    err_path, sql_path = out / "eplusout.err", out / "eplusout.sql"
    sql_path.unlink(missing_ok=True)
    err_path.unlink(missing_ok=True)
    code = api.runtime.run_energyplus(state, ["-d", str(out), "-w", str(epw_path()), str(idf)])
    if sock:
        sock.close()
    api.state_manager.delete_state(state)
    if errors or code != 0:
        print(energyplus_error_summary(err_path), flush=True)
    try:
        controller.close()
    except Exception as exc:
        if not errors and code == 0:
            raise SystemExit(f"Controller teardown failed: {exc}") from exc
    if errors:
        raise SystemExit(errors[0])
    if code != 0:
        raise SystemExit(f"EnergyPlus exit {code}; see {err_path}")
    return finalize_cosim(
        rows=rows, periods=periods, n_days=n_days, steps_per_hour=steps_per_hour, dt=dt,
        sql_path=sql_path, supply_node=schedules["supply_node"], design_flow=SUPPLY_FLOW_KG_S,
        csv_path=csv_path, controller_mode=controller_mode, update_images=update_images,
        heat_pump_unit=schedules["heat_pump_unit"], controller_label=controller_label, err_path=err_path,
    )


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fmu", type=Path, default=FMU_PATH)
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--winter-days", type=int, default=4)
    p.add_argument("--summer-days", type=int, default=3)
    p.add_argument("--steps-per-hour", "--cadence", type=int, default=6)
    p.add_argument("--udp", default="")
    p.add_argument("--controller", choices=("fmu", "python", "cdl_edge"), default="fmu")
    p.add_argument("--update-images", action="store_true")
    args = p.parse_args(argv)
    kw = dict(steps_per_hour=args.steps_per_hour, udp=args.udp or None,
              controller_mode=args.controller, update_images=args.update_images)
    if args.days is not None:
        run_cosim(args.fmu, end_day=args.days, **kw)
    else:
        run_cosim(
            args.fmu,
            periods=default_periods(winter_days=args.winter_days, summer_days=args.summer_days),
            **kw,
        )


if __name__ == "__main__":
    main()