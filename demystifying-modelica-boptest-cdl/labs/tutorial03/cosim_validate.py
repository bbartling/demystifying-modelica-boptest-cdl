"""Co-simulation row checks after EnergyPlus completes."""
from __future__ import annotations

import cosim_config
from cosim_config import (
    ALLOWED_STEPS_PER_HOUR,
    BAND_FRACTION_MIN,
    BAND_TOLERANCE_K,
    COMFORT_REPORT_HIGH_C,
    COMFORT_REPORT_LOW_C,
    DEMAND_OUTDOOR_ABOVE_C,
    DEMAND_OUTDOOR_BELOW_C,
    EQUIPMENT_REPORTS,
    JOULES_PER_KWH,
    MIN_ACTUATOR_EFFECT_W,
    MIN_SUPPLY_FLOW_KG_S,
    OFF_COOL_TOLERANCE_W,
    OFF_HEAT_TOLERANCE_W,
)
from cosim_parse import CosimCheckError, _flag, _fnum


def verify_feedback(rows):
    for prior, current in zip(rows, rows[1:]):
        if prior["month"] == current["month"]:
            if abs(_fnum(prior, "zone_C") - _fnum(current, "T_in_C")) > 0.0001:
                raise CosimCheckError(f"{current['time']}: controller input differs from prior room result")


def verify_heat_pump_response(row, design_flow):
    heat_on = _flag(row, "heating")
    cool_on = _flag(row, "cooling")
    flow = _fnum(row, "supply_flow_kg_s")
    heat_w = _fnum(row, "heat_mean_W")
    cool_w = _fnum(row, "cool_mean_W")
    flow_tol = max(1e-4, design_flow * 0.05)
    if heat_on or cool_on:
        if flow < MIN_SUPPLY_FLOW_KG_S and heat_w < MIN_ACTUATOR_EFFECT_W and cool_w < MIN_ACTUATOR_EFFECT_W:
            raise CosimCheckError(
                f"{row['time']}: heat pump ON but flow {flow:.4g} kg/s and "
                f"heat/cool rates {heat_w:.1f}/{cool_w:.1f} W are negligible"
            )
    else:
        if flow > flow_tol:
            raise CosimCheckError(f"{row['time']}: heat pump OFF but supply flow {flow:.4g} kg/s")
        if heat_w > OFF_HEAT_TOLERANCE_W:
            raise CosimCheckError(f"{row['time']}: heating OFF but delivered {heat_w:.1f} W")
        if cool_w > OFF_COOL_TOLERANCE_W:
            raise CosimCheckError(f"{row['time']}: cooling OFF but delivered {cool_w:.1f} W")


def equipment_summary(rows):
    """Heat delivered, electricity used and compressor runtime: three quantities that must not stand in for each other.

    A call that is ON for an hour is not an hour of compressor runtime, and kWh of heat is not kWh of electricity.
    """
    seconds = [_fnum(r, "t_end_s") - _fnum(r, "t_start_s") for r in rows]
    for row in rows:
        got = {key: _fnum(row, key) for key in EQUIPMENT_REPORTS}
        for mode, call in (("heat", "heating"), ("cool", "cooling")):
            runtime, watts = got[f"{mode}_compressor_runtime"], got[f"{mode}_compressor_W"]
            if not -1e-6 <= runtime <= 1 + 1e-6 or watts < 0:
                raise CosimCheckError(f"{row['time']}: impossible {mode} compressor runtime {runtime} or power {watts} W")
            if not _flag(row, call) and runtime > 1e-6:
                raise CosimCheckError(f"{row['time']}: {call} OFF but the compressor ran {runtime:.1%} of the interval")
        parts = sum(got[k] for k in ("heat_compressor_W", "cool_compressor_W", "backup_heat_W", "fan_W"))
        if got["unit_electric_W"] < parts - max(1.0, 0.01 * parts):
            raise CosimCheckError(f"{row['time']}: unit power {got['unit_electric_W']:.1f} W is below its parts, {parts:.1f} W")
    kwh = lambda key: sum(_fnum(r, key) * s for r, s in zip(rows, seconds)) / JOULES_PER_KWH
    hours = lambda key: sum(_fnum(r, key) * s for r, s in zip(rows, seconds)) / 3600
    return {
        "heat_delivered_kWh": kwh("heat_mean_W"),
        "cool_delivered_kWh": kwh("cool_mean_W"),
        "unit_electric_kWh": kwh("unit_electric_W"),
        "heat_compressor_electric_kWh": kwh("heat_compressor_W"),
        "cool_compressor_electric_kWh": kwh("cool_compressor_W"),
        "backup_heat_electric_kWh": kwh("backup_heat_W"),
        "fan_electric_kWh": kwh("fan_W"),
        "heat_compressor_runtime_h": hours("heat_compressor_runtime"),
        "cool_compressor_runtime_h": hours("cool_compressor_runtime"),
        "heating_call_h": sum(s for r, s in zip(rows, seconds) if _flag(r, "heating")) / 3600,
        "cooling_call_h": sum(s for r, s in zip(rows, seconds) if _flag(r, "cooling")) / 3600,
    }


def period_day_count(periods: list[tuple[int, int, int, int]]) -> int:
    total = 0
    for sm, sd, em, ed in periods:
        if sm != em:
            raise CosimCheckError("Each run period must stay inside one calendar month")
        total += ed - sd + 1
    return total


def validate_cosim_rows(
    rows,
    *,
    n_days,
    steps_per_hour,
    off_tolerance_W=OFF_HEAT_TOLERANCE_W,
    off_cool_tolerance_W=OFF_COOL_TOLERANCE_W,
    require_heating_actuator: bool = True,
    require_cooling_actuator: bool = True,
    heat_setpoint_c: float | None = None,
    cool_setpoint_c: float | None = None,
):
    heat_sp = cosim_config.TSET_HEAT_C if heat_setpoint_c is None else float(heat_setpoint_c)
    cool_sp = cosim_config.TSET_COOL_C if cool_setpoint_c is None else float(cool_setpoint_c)
    if steps_per_hour not in ALLOWED_STEPS_PER_HOUR:
        raise CosimCheckError(f"steps_per_hour must be one of {ALLOWED_STEPS_PER_HOUR}")
    if n_days < 1:
        raise CosimCheckError("n_days must be at least 1")
    expected = n_days * 24 * steps_per_hour
    if len(rows) != expected:
        raise CosimCheckError(f"Expected {expected} rows, found {len(rows)} (truncated or extra)")
    dt = 3600.0 / steps_per_hour
    for i, row in enumerate(rows):
        t0 = _fnum(row, "t_start_s")
        t1 = _fnum(row, "t_end_s")
        if abs(t0 - i * dt) > 1e-6 or abs(t1 - t0 - dt) > 1e-6:
            raise CosimCheckError(f"Row {i} is not the uniform grid point {i * dt:g} plus {dt:g} s")
        _fnum(row, "T_in_C")
        _fnum(row, "zone_C")
        _fnum(row, "outdoor_C")
        _fnum(row, "heat_sample_W")
        heat_on = _flag(row, "heating")
        cool_on = _flag(row, "cooling")
        if heat_on and cool_on:
            raise CosimCheckError(f"Row {i}: heating and cooling both ON")
        for mode, on, tolerance in (("heat", heat_on, off_tolerance_W), ("cool", cool_on, off_cool_tolerance_W)):
            delivered = _fnum(row, f"{mode}_mean_W")
            if delivered < 0 or (on and delivered < MIN_ACTUATOR_EFFECT_W):
                raise CosimCheckError(f"Ignored {mode}ing actuator or invalid delivery at row {i}: {delivered} W")
            if not on and delivered > tolerance:
                raise CosimCheckError(f"Row {i}: {mode}ing OFF delivered {delivered:.1f} W, above {tolerance:g} W")

    heat_on_rows = [row for row in rows if _flag(row, "heating")]
    cool_on_rows = [row for row in rows if _flag(row, "cooling")]
    heated = len(heat_on_rows) < len(rows) and any(
        _fnum(r, "outdoor_C") < DEMAND_OUTDOOR_BELOW_C and _fnum(r, "T_in_C") < heat_sp
        for r in heat_on_rows
    )
    cooled = len(cool_on_rows) < len(rows) and any(
        _fnum(r, "outdoor_C") > DEMAND_OUTDOOR_ABOVE_C and _fnum(r, "T_in_C") > cool_sp
        for r in cool_on_rows
    )
    if require_heating_actuator and not heated:
        raise CosimCheckError("Heating actuator was not exercised (need ON in cold weather and OFF)")
    if require_cooling_actuator and not cooled:
        raise CosimCheckError("Cooling actuator was not exercised (need ON in warm weather and OFF)")

    low = heat_sp - BAND_TOLERANCE_K
    high = cool_sp + BAND_TOLERANCE_K
    in_band = sum(1 for row in rows if low <= _fnum(row, "zone_C") <= high)
    band_fraction = in_band / len(rows)
    if band_fraction < BAND_FRACTION_MIN:
        raise CosimCheckError(
            f"Room stayed in [{low:.1f}, {high:.1f}] C for only {band_fraction:.1%} of "
            f"timesteps (need >= {BAND_FRACTION_MIN:.0%})"
        )
    comfort_in = sum(
        1 for row in rows if COMFORT_REPORT_LOW_C <= _fnum(row, "zone_C") <= COMFORT_REPORT_HIGH_C
    )
    comfort_fraction = comfort_in / len(rows)

    switches = 0
    previous = (_flag(rows[0], "heating"), _flag(rows[0], "cooling"))
    for prior, row in zip(rows, rows[1:]):
        state = (_flag(row, "heating"), _flag(row, "cooling"))
        if state != previous and prior.get("month") == row.get("month"):
            switches += 1
        previous = state
    zone = [_fnum(row, "zone_C") for row in rows]
    heat_on_seconds = sum((_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in heat_on_rows)
    cool_on_seconds = sum((_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in cool_on_rows)
    total_seconds = _fnum(rows[-1], "t_end_s") - _fnum(rows[0], "t_start_s")
    heat_j = sum(_fnum(row, "heat_mean_W") * (_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in rows)
    cool_j = sum(_fnum(row, "cool_mean_W") * (_fnum(row, "t_end_s") - _fnum(row, "t_start_s")) for row in rows)
    return {
        "rows": len(rows),
        "switches": switches,
        "room_min_C": min(zone),
        "room_max_C": max(zone),
        "band_low_C": low,
        "band_high_C": high,
        "band_fraction": band_fraction,
        "comfort_low_C": COMFORT_REPORT_LOW_C,
        "comfort_high_C": COMFORT_REPORT_HIGH_C,
        "comfort_fraction": comfort_fraction,
        "heat_kWh": heat_j / JOULES_PER_KWH,
        "cool_kWh": cool_j / JOULES_PER_KWH,
        # Keep the original heating-only field for older consumers. Calls are mutually exclusive.
        "heating_on_fraction": heat_on_seconds / total_seconds if total_seconds else 0.0,
        "any_call_fraction": (heat_on_seconds + cool_on_seconds) / total_seconds if total_seconds else 0.0,
        "command_on_fraction": heat_on_seconds / total_seconds if total_seconds else 0.0,
        "cooling_on_fraction": cool_on_seconds / total_seconds if total_seconds else 0.0,
        "actuator": "changed" if heated else "not exercised",
        "cool_actuator": "changed" if cooled else "not exercised",
        "simultaneous_heat_cool": sum(_flag(r, "cooling") for r in heat_on_rows),
        "heat_off_rows": len(rows) - len(heat_on_rows),
        "cool_off_rows": len(rows) - len(cool_on_rows),
    }
