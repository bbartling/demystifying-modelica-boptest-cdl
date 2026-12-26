"""Compute lumped RC parameters from labs/house.json and write LittleHouse/Data.mo."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_PATH = LABS / "house.json"
OUT = ROOT / "LittleHouse" / "Data.mo"

OUTDOOR_HOURS = 72
ANNUAL_STOP_S = 31536000.0 - 3600.0
N_EXT = 2


def resolve_epw() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    try:
        from run_energyplus import find_install, find_weather  # noqa: WPS433

        eplus, _ = find_install()
        return find_weather(eplus)
    except FileNotFoundError:
        buildings = Path.home() / ".openmodelica/libraries/Buildings 13.0.1"
        fallback = buildings / "Resources/weatherdata/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"
        if fallback.is_file():
            return fallback
        raise


def read_epw_snippet(epw: Path, hours: int) -> tuple[list[list[float]], float]:
    lines = epw.read_text(encoding="utf-8", errors="replace").splitlines()
    data_start = next(i for i, line in enumerate(lines) if line.startswith("DATA PERIODS"))
    solar_sum = 0.0
    table: list[list[float]] = []
    for hour in range(hours):
        fields = lines[data_start + 1 + hour].split(",")
        tout_k = float(fields[6]) + 273.15
        beam = float(fields[13])
        diffuse = float(fields[15])
        solar_sum += max(beam + diffuse, 0.0)
        table.append([hour * 3600.0, tout_k])
    return table, solar_sum / max(hours, 1)


def wall_layers(area_m2: float, rsi: float, *, n: int, rho: float, cp: float, thick: float) -> tuple[list[float], list[float], float]:
    r_total = rsi / max(area_m2, 0.1)
    r_each = r_total / n
    c_total = area_m2 * thick * rho * cp
    c_each = c_total / n
    r_rem = r_total * 0.08
    return [r_each] * n, [c_each] * n, r_rem


def format_table(rows: list[list[float]]) -> str:
    lines = [f"  constant Integer toutHours = {len(rows)};"]
    lines.append(f"  constant Real toutTable[{len(rows)}, 2] = {{")
    body = ", ".join(f"{{{row[0]:.1f}, {row[1]:.6f}}}" for row in rows)
    lines.append(f"    {body}")
    lines.append("  };")
    return "\n".join(lines)


def main() -> None:
    house = json.loads(HOUSE_PATH.read_text(encoding="utf-8"))
    epw = resolve_epw()
    buildings_root = Path.home() / ".openmodelica/libraries/Buildings 13.0.1"
    weather_mos = buildings_root / "Resources/weatherdata/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.mos"
    if not weather_mos.is_file():
        raise FileNotFoundError(f"Missing Buildings weather file: {weather_mos}")
    tout_rows, solar_avg = read_epw_snippet(epw, OUTDOOR_HOURS)
    length = float(house["length_m"])
    width = float(house["width_m"])
    height = float(house["height_m"])
    floor_area = length * width
    volume = floor_area * height
    perimeter = 2 * (length + width)
    wall_gross = perimeter * height
    win = house["window"]
    window_area = float(win["width_m"]) * float(win["height_m"])
    door = house["door"]
    door_area = float(door["width_m"]) * float(door["height_m"])
    wall_net = max(wall_gross - window_area - door_area, 0.1)
    roof_area = floor_area
    u_wall = 1.0 / float(house["wall_rsi"])
    u_roof = 1.0 / float(house["ceiling_rsi"])
    u_floor = 1.0 / float(house["floor_concrete"]["thickness_m"]) / float(
        house["floor_concrete"]["conductivity_w_mk"]
    )
    u_win = float(win["u_w_m2k"])
    u_door = 1.0 / float(house["door_rsi"])
    ua_envelope = (
        wall_net * u_wall
        + roof_area * u_roof
        + floor_area * u_floor
        + window_area * u_win
        + door_area * u_door
    )
    rho = 1800.0
    cp = 900.0
    wall_thickness = 0.12
    c_wall = wall_net * wall_thickness * rho * cp * 0.5
    c_air = 1.2 * 1005.0 * volume
    ach = float(house["infiltration_ach"])
    ua_inf = ach / 3600.0 * volume * 1.2 * 1005.0
    internal_w = floor_area * (float(house["lights_w_m2"]) + float(house["equipment_w_m2"]))
    shgc = float(win["shgc"])
    solar_gain_w = window_area * shgc * solar_avg
    heat_sp = float(house["heating_setpoint_c"]) + 273.15
    cool_sp = float(house["cooling_setpoint_c"]) + 273.15
    q_hvac_max = 8000.0
    table_block = format_table(tout_rows)
    wall_rsi = float(house["wall_rsi"])
    ceil_rsi = float(house["ceiling_rsi"])
    a_or1 = width * height
    a_or2 = length * height
    a_ext_sum = 2 * (a_or1 + a_or2)
    scale = wall_net / max(a_ext_sum, 0.1)
    a_ext = [a_or1 * scale, a_or2 * scale]
    a_win = [window_area * 0.5, window_area * 0.5]
    r_ext, c_ext, r_ext_rem = wall_layers(wall_net, wall_rsi, n=N_EXT, rho=rho, cp=cp, thick=wall_thickness)
    r_floor, c_floor, r_floor_rem = wall_layers(floor_area, ceil_rsi, n=1, rho=2400, cp=880, thick=0.15)
    a_int = floor_area * 0.5
    r_int, c_int, _ = wall_layers(a_int, 0.5, n=1, rho=rho, cp=cp, thick=0.1)
    r_win = 1.0 / max(u_win * window_area, 1e-3)
  # HVAC / calibration knobs (overridden by simulate() for calibration runs).
    ua_scale = 1.0
    gain_scale = 1.0
    latent_w = internal_w * 0.12
    cop_nominal = 3.2

    def fmt_vec(values: list[float]) -> str:
        return "{" + ", ".join(f"{v:.12g}" for v in values) + "}"

    text = f"""within LittleHouse;
package Data "Lumped parameters derived from labs/house.json (Lesson 1 geometry)"
  constant String source = "{HOUSE_PATH.as_posix()}";
  constant String weatherEpw = "{epw.name}";
  {table_block}
  constant Real length_m = {length};
  constant Real width_m = {width};
  constant Real height_m = {height};
  constant Real floorArea_m2 = {floor_area};
  constant Real volume_m3 = {volume};
  constant Real windowArea_m2 = {window_area};
  constant Real wallNetArea_m2 = {wall_net};
  constant Real uaEnvelope_WK = {ua_envelope:.6g};
  constant Real uaInfiltration_WK = {ua_inf:.6g};
  constant Real cAir_JK = {c_air:.6g};
  constant Real cWall_JK = {c_wall:.6g};
  constant Real internalGain_W = {internal_w:.6g};
  constant Real solarGain_W = {solar_gain_w:.6g};
  constant Real windowSHGC = {shgc};
  constant Real qHvacMax_W = {q_hvac_max};
  constant Modelica.Units.SI.Temperature THeatSet = {heat_sp};
  constant Modelica.Units.SI.Temperature TCoolSet = {cool_sp};
  constant Real compareStop_s = {OUTDOOR_HOURS * 3600 - 3600};
  constant Real annualStop_s = {ANNUAL_STOP_S};
  constant String weatherMos = "{weather_mos.as_posix()}";
  constant Integer nExt = {N_EXT};
  constant Real RExt[{N_EXT}] = {fmt_vec(r_ext)};
  constant Real CExt[{N_EXT}] = {fmt_vec(c_ext)};
  constant Real RExtRem = {r_ext_rem:.12g};
  constant Real RWin = {r_win:.12g};
  constant Integer nOrientations = 2;
  constant Real AExt[2] = {fmt_vec(a_ext)};
  constant Real AWin[2] = {fmt_vec(a_win)};
  constant Real ATransparent[2] = {fmt_vec(a_win)};
  constant Real AFloor = {floor_area};
  constant Integer nFloor = 1;
  constant Real RFloor[1] = {fmt_vec(r_floor)};
  constant Real CFloor[1] = {fmt_vec(c_floor)};
  constant Real RFloorRem = {r_floor_rem:.12g};
  constant Real AInt = {a_int};
  constant Integer nInt = 1;
  constant Real RInt[1] = {fmt_vec(r_int)};
  constant Real CInt[1] = {fmt_vec(c_int)};
  constant Real uaScaleDefault = {ua_scale};
  constant Real internalGainScaleDefault = {gain_scale};
  constant Real latentGain_W = {latent_w:.6g};
  constant Real copNominal = {cop_nominal};
end Data;
"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(
        f"Wrote {OUT.relative_to(ROOT)} (UA_env={ua_envelope:.1f} W/K, "
        f"{OUTDOOR_HOURS} h outdoor from {epw.name})"
    )


if __name__ == "__main__":
    main()