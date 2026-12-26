"""EnergyPlus discovery, house IDF rebuild, and post-run finalize."""
from __future__ import annotations

import csv
import re
import subprocess
import sys
from pathlib import Path

import cosim_config
from cosim_config import AVAILABILITY_SCHEDULE, CSV_FIELDS, LESSON01, LESSON05, ROOT, ZONE_NAME
from cosim_parse import CosimCheckError
from cosim_plots import write_plots
from cosim_sql import merge_sql_hvac, read_zone_timestep_hvac, reconcile_sensible_energy
from cosim_validate import equipment_summary, validate_cosim_rows, verify_feedback, verify_heat_pump_response


def energyplus_error_summary(err_path: Path, *, max_lines: int = 40) -> str:
    if not err_path.is_file():
        return f"(no error file at {err_path})"
    lines = err_path.read_text(encoding="utf-8", errors="replace").splitlines()
    interesting = [
        line for line in lines
        if "** Severe **" in line or "** Fatal **" in line or line.strip().startswith("Fatal")
    ]
    if not interesting:
        interesting = lines[-max_lines:]
    return "\n".join(interesting[-max_lines:])


def ensure_house_idf() -> Path:
    sys.path.insert(0, str(LESSON01))
    from paths import epw_path, find_openstudio  # noqa: E402

    out = ROOT / "energyplus" / "house"
    out.mkdir(parents=True, exist_ok=True)
    (out / "house.idf").unlink(missing_ok=True)
    subprocess.run(
        [str(find_openstudio()), "execute_python_script", "build_model.py", "house", str(epw_path()), str(out)],
        cwd=LESSON01,
        check=True,
    )
    built = out / "house.idf"
    if not built.is_file():
        raise SystemExit(f"OpenStudio did not write {built}")
    from patch_heat_pump import patch_idf_path  # noqa: E402

    patch_idf_path(built)
    return built


def energyplus_dir() -> Path:
    sys.path.insert(0, str(LESSON05))
    from viewer_paths import bundled_energyplus_dir  # noqa: E402

    return bundled_energyplus_dir()


def default_periods(*, winter_days: int = 4, summer_days: int = 3) -> list[tuple[int, int, int, int]]:
    if winter_days < 1 or summer_days < 1:
        raise ValueError("winter_days and summer_days must be at least 1")
    return [(1, 1, 1, winter_days), (7, 1, 7, summer_days)]


def finalize_cosim(
    *,
    rows,
    periods,
    n_days,
    steps_per_hour,
    dt,
    sql_path,
    supply_node,
    design_flow,
    csv_path,
    controller_mode,
    update_images,
    heat_pump_unit,
    controller_label,
    err_path,
):
    if not err_path.exists():
        raise SystemExit("Missing EnergyPlus end-of-run diagnostics")
    diagnostics = err_path.read_text(errors="replace")
    if "Completed Successfully" not in diagnostics or re.search(r"\*\*\s*(Severe|Fatal)\s*\*\*", diagnostics):
        raise SystemExit(f"EnergyPlus run incomplete or severe errors reported. Inspect {err_path}")
    print(diagnostics.strip().splitlines()[-1])
    if not rows:
        raise SystemExit("Co-simulation produced no timesteps")
    if not sql_path.is_file():
        raise SystemExit(f"EnergyPlus did not write {sql_path}")
    intervals = read_zone_timestep_hvac(sql_path, supply_node=supply_node)
    merge_sql_hvac(rows, intervals)
    verify_feedback(rows)
    for row in rows:
        verify_heat_pump_response(row, design_flow)
    heat_kwh, heat_sql_kwh, _ = reconcile_sensible_energy(
        intervals, rate_key="heat_mean_W", energy_key="heat_energy_J",
    )
    cool_kwh, cool_sql_kwh, _ = reconcile_sensible_energy(
        intervals, rate_key="cool_mean_W", energy_key="cool_energy_J",
    )
    months = {period[0] for period in periods}
    if {int(row["month"]) for row in rows} != months:
        raise CosimCheckError("Weather windows do not match requested months")
    summary = validate_cosim_rows(
        rows,
        n_days=n_days,
        steps_per_hour=steps_per_hour,
        require_heating_actuator=True,
        require_cooling_actuator=bool(months & {6, 7, 8}),
        heat_setpoint_c=cosim_config.TSET_HEAT_C,
        cool_setpoint_c=cosim_config.TSET_COOL_C,
    )
    if abs(summary["heat_kWh"] - heat_kwh) > 1e-6 or abs(summary["cool_kWh"] - cool_kwh) > 1e-6:
        raise SystemExit("Row HVAC totals do not match the SQL integrals")
    used = equipment_summary(rows)
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CSV_FIELDS))
        writer.writeheader()
        writer.writerows(rows)
    figures = write_plots(rows, update_tracked=update_images) if controller_mode == "fmu" else None
    print(f"PASS: {summary['rows']} timesteps on a uniform {dt:.0f} s grid ({n_days} days)")
    print(
        f"PASS: CDL → heat pump actuators on {ZONE_NAME!r} "
        f"({AVAILABILITY_SCHEDULE!r}, unit={heat_pump_unit!r}, {controller_label})"
    )
    print(f"PASS: wrote {csv_path}")
    for mode, call in (("heat", "heating"), ("cool", "cooling")):
        print(f"{call}: {used[f'{mode}_delivered_kWh']:.1f} kWh delivered to the room | "
              f"{used[f'{mode}_compressor_electric_kWh']:.1f} kWh compressor electricity | "
              f"{used[f'{mode}_compressor_runtime_h']:.1f} h compressor runtime | {used[f'{call}_call_h']:.1f} h of calls")
    print(f"whole unit: {used['unit_electric_kWh']:.1f} kWh electricity, including {used['backup_heat_electric_kWh']:.1f} kWh "
          f"backup heat and {used['fan_electric_kWh']:.1f} kWh fan")
    if figures:
        print(f"PASS: plots {figures[0].name}, {figures[1].name}")
    return csv_path