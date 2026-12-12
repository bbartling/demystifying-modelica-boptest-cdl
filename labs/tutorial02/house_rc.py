"""Reduce the Lesson 01 house to one conductance UA and one capacitance C.

Every input comes from labs/house.json. The film resistances are standard
ASHRAE Handbook design values. Run it to print the arithmetic:

    python labs/tutorial02/house_rc.py

It also finds the tutorial sizing temperature from the hourly weather file
(the temperature that is colder than all but 0.4% of the year's hours) and
sizes a heater for the house from it.
"""
import json
import sys
from pathlib import Path

LABS = Path(__file__).resolve().parent.parent
HOUSE = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
RHO_AIR, CP_AIR = 1.2, 1005.0          # kg/m3, J/(kg K)
R_IN_WALL, R_IN_UP, R_OUT = 0.12, 0.11, 0.03   # m2K/W: inside vertical, inside heat-flow-up, outside


def load_house_parameters():
    """Load the same infiltration winner/default used by the EnergyPlus house."""
    sys.path.insert(0, str(LABS / "tutorial01"))
    from house_parameters import load_house_parameters as load
    house, _metadata = load()
    return house


def interval_rc(tau, times, outdoor, solar, initial_mean, *, capacitance_value):
    """Exact means and end states for interval-mean forcing held constant.

    Each forcing sample represents [times[i], times[i+1]]. The first interval
    conditions the unknown start state to the observed first mean.
    """
    import numpy as np

    times = np.asarray(times, dtype=float)
    outdoor = np.asarray(outdoor, dtype=float)
    solar = np.asarray(solar, dtype=float)
    if tau <= 0 or capacitance_value <= 0 or len(times) != len(outdoor) or len(times) != len(solar):
        raise ValueError("Invalid RC parameters or interval arrays")
    if len(times) < 1:
        raise ValueError("At least one interval is required")
    deltas = np.diff(times)
    if len(deltas) and (np.any(deltas <= 0) or not np.allclose(deltas, deltas[0])):
        raise ValueError("Interval times must strictly increase at a fixed spacing")
    dt = float(deltas[0]) if len(deltas) else 3600.0
    effective = outdoor + solar * tau / capacitance_value
    decay = np.exp(-dt / tau)
    mean_factor = tau / dt * (1.0 - decay)
    state = effective[0] + (initial_mean - effective[0]) / mean_factor
    means = np.empty(len(times), dtype=float)
    states = np.empty(len(times) + 1, dtype=float)
    states[0] = state
    for i, forcing in enumerate(effective):
        means[i] = forcing + (state - forcing) * mean_factor
        state = forcing + (state - forcing) * decay
        states[i + 1] = state
    return means, states


def sampled_interval_means(model_times, model_values, interval_starts, interval_seconds):
    """Average sampled model output over aligned intervals with trapezoidal quadrature."""
    import numpy as np
    from scipy.integrate import trapezoid

    model_times = np.asarray(model_times, dtype=float)
    model_values = np.asarray(model_values, dtype=float)
    starts = np.asarray(interval_starts, dtype=float)
    if (len(model_times) < 2 or len(model_times) != len(model_values)
            or not np.all(np.isfinite(model_times)) or not np.all(np.isfinite(model_values))
            or not np.all(np.diff(model_times) > 0) or not np.all(np.isfinite(starts))):
        raise ValueError("Model output must contain finite values at increasing timestamps")
    if interval_seconds <= 0 or not len(starts):
        raise ValueError("Positive interval duration and at least one interval are required")
    if starts[0] < model_times[0] - 1e-7 or starts[-1] + interval_seconds > model_times[-1] + 1e-7:
        raise ValueError("Model output does not cover all requested averaging intervals")
    means = []
    for start in starts:
        inside = (model_times > start) & (model_times < start + interval_seconds)
        sample_times = np.r_[start, model_times[inside], start + interval_seconds]
        sample_values = np.interp(sample_times, model_times, model_values)
        means.append(float(trapezoid(sample_values, sample_times) / interval_seconds))
    return np.asarray(means)


def envelope():
    """Return a list of (name, area m2, U W/m2K, UA W/K) plus the attic note."""
    L, W, H = HOUSE["length_m"], HOUSE["width_m"], HOUSE["height_m"]
    win, door = HOUSE["window"], HOUSE["door"]
    a_win = win["width_m"] * win["height_m"]
    a_door = door["width_m"] * door["height_m"]
    a_walls = 2 * L * H + 2 * W * H - a_win - a_door
    u_wall = 1 / (R_IN_WALL + HOUSE["wall_rsi"] + R_OUT)
    u_door = 1 / (R_IN_WALL + HOUSE["door_rsi"] + R_OUT)
    # Ceiling in series with the attic: room -> ceiling -> attic air -> roof, gables, vent air -> outdoors.
    a_ceiling = L * W
    ua_ceiling_only = a_ceiling / (R_IN_UP + HOUSE["ceiling_rsi"] + R_IN_UP)
    slope = (HOUSE["ridge_height_m"] ** 2 + (W / 2) ** 2) ** 0.5
    a_roof = 2 * L * slope
    a_gables = 2 * 0.5 * W * HOUSE["ridge_height_m"]
    ua_roof = a_roof / (R_IN_UP + HOUSE["roof_deck_rsi"] + R_OUT)
    ua_gables = a_gables / (R_IN_WALL + HOUSE["gable_rsi"] + R_OUT)
    attic_volume = 0.5 * W * HOUSE["ridge_height_m"] * L
    ua_vent = RHO_AIR * CP_AIR * attic_volume * HOUSE["attic_vent_ach"] / 3600
    ua_attic_out = ua_roof + ua_gables + ua_vent
    ua_ceiling = 1 / (1 / ua_ceiling_only + 1 / ua_attic_out)
    infiltration_ach = load_house_parameters()["infiltration_ach"]
    ua_infil = RHO_AIR * CP_AIR * L * W * H * infiltration_ach / 3600
    rows = [
        ("Walls (net of window and door)", a_walls, u_wall, a_walls * u_wall),
        ("South window", a_win, win["u_w_m2k"], a_win * win["u_w_m2k"]),
        ("North door", a_door, u_door, a_door * u_door),
        ("Ceiling to attic to outdoors", a_ceiling, ua_ceiling / a_ceiling, ua_ceiling),
        ("Infiltration", None, None, ua_infil),
    ]
    attic = {"roof_area_m2": a_roof, "gable_area_m2": a_gables, "attic_volume_m3": attic_volume,
             "ua_ceiling_only": ua_ceiling_only, "ua_roof": ua_roof, "ua_gables": ua_gables,
             "ua_vent": ua_vent, "ua_attic_out": ua_attic_out}
    return rows, attic


def capacitance():
    L, W, H = HOUSE["length_m"], HOUSE["width_m"], HOUSE["height_m"]
    fc = HOUSE["floor_concrete"]
    c_air = RHO_AIR * CP_AIR * L * W * H
    c_floor = L * W * fc["thickness_m"] * fc["density_kg_m3"] * fc["specific_heat_j_kgk"]
    return [("Room air", c_air), ("Concrete floor slab", c_floor)]


def design_temperature():
    """Cold 0.4th percentile of hourly dry-bulb temperatures in the tutorial EPW."""
    sys.path.insert(0, str(LABS / "tutorial00"))
    from energyplus_paths import find_energyplus_dir
    from run_energyplus import find_weather
    epw = find_weather(find_energyplus_dir())
    temps = sorted(float(line.split(",")[6]) for line in epw.read_text(encoding="utf-8", errors="replace").splitlines()[8:] if line)
    return temps[int(0.004 * len(temps))], epw


def house_rc():
    rows, attic = envelope()
    ua = sum(r[3] for r in rows)
    c = sum(v for _, v in capacitance())
    t_design, epw = design_temperature()
    design_load = ua * (HOUSE["heating_setpoint_c"] - t_design)
    heater = 500 * -(-design_load // 500)      # next 500 W step up
    shared_house = load_house_parameters()
    return {"UA_W_per_K": ua, "C_J_per_K": c, "tau_s": c / ua, "tau_h": c / ua / 3600,
            "infiltration_ach": shared_house["infiltration_ach"],
            "parameter_source": "Tutorial 00 best_model.json when present; otherwise house.json defaults",
            "design_temperature_C": t_design, "design_load_W": design_load, "heater_W": heater,
            "heating_setpoint_C": HOUSE["heating_setpoint_c"], "weather_file": str(epw), "attic": attic}


def write_outputs(folder):
    """Save house_rc.json and the HouseData.mo constants that the Modelica models use."""
    rc = house_rc()
    folder = Path(folder)
    (folder / "house_rc.json").write_text(json.dumps(rc, indent=2) + "\n", encoding="utf-8")
    lines = [
        "package HouseData",
        '  "The Lesson 01 house as one UA and one C. Generated by house_rc.py from labs/house.json; do not edit"',
        f'  constant Real UA(unit="W/K") = {rc["UA_W_per_K"]:.6f} "Envelope conductance";',
        f'  constant Real C(unit="J/K") = {rc["C_J_per_K"]:.3f} "Thermal capacitance";',
        f'  constant Real QHeater(unit="W") = {rc["heater_W"]:.1f} "Heater sized from the design load";',
        f'  constant Real TSetC = {rc["heating_setpoint_C"]:.2f} "Heating setpoint, C";',
        f'  constant Real TDesignC = {rc["design_temperature_C"]:.2f} "Tutorial EPW cold 0.4th percentile, C";',
        "end HouseData;",
    ]
    (folder / "HouseData.mo").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return rc


if __name__ == "__main__":
    rows, attic = envelope()
    print("Envelope conductance (film resistances: inside wall 0.12, inside ceiling 0.11, outside 0.03 m2K/W)")
    for name, area, u, ua in rows:
        area_text = f"{area:7.2f} m2 x U {u:5.3f}" if area else " " * 23
        print(f"  {name:<31} {area_text} = {ua:7.2f} W/K")
    print(f"  attic: ceiling alone {attic['ua_ceiling_only']:.2f} W/K, attic to outdoors "
          f"{attic['ua_roof']:.2f} (roof) + {attic['ua_gables']:.2f} (gables) + {attic['ua_vent']:.2f} (vent) "
          f"= {attic['ua_attic_out']:.2f} W/K, in series")
    for name, value in capacitance():
        print(f"  {name:<31} C = {value:,.0f} J/K")
    rc = house_rc()
    print(f"UA = {rc['UA_W_per_K']:.2f} W/K, C = {rc['C_J_per_K']:,.0f} J/K, "
          f"tau = C/UA = {rc['tau_s']:,.0f} s ({rc['tau_h']:.2f} h)")
    print(f"Tutorial weather-file sizing temperature (cold 0.4th percentile) = {rc['design_temperature_C']:.1f} C, design load = "
          f"{rc['design_load_W']:,.0f} W, heater = {rc['heater_W']:,.0f} W")
    write_outputs(Path(__file__).resolve().parent)
    print("Wrote house_rc.json and HouseData.mo")
