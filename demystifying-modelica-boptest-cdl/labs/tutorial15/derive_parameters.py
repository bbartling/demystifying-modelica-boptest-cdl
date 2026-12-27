"""Compute geometry and shared constants from labs/house.json into LittleHouse/Data.mo."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from openmodelica_paths import chicago_weather_mos, resolve_epw_snippet

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_PATH = LABS / "house.json"
OUT = ROOT / "LittleHouse" / "Data.mo"

COMPARE_DAYS = 3
COMPARE_STOP_S = COMPARE_DAYS * 86400.0 - 3600.0
ANNUAL_STOP_S = 31536000.0 - 3600.0


def resolve_epw() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    try:
        from run_energyplus import find_install, find_weather  # noqa: WPS433

        eplus, _ = find_install()
        return find_weather(eplus)
    except FileNotFoundError:
        from openmodelica_paths import find_buildings_library

        fallback = (
            find_buildings_library()
            / "Resources/weatherdata/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"
        )
        if fallback.is_file():
            return fallback
        raise


def format_table(rows: list[list[float]]) -> str:
    lines = [f"  constant Integer toutHours = {len(rows)};"]
    lines.append(f"  constant Real toutTable[{len(rows)}, 2] = {{")
    body = ", ".join(f"{{{row[0]:.1f}, {row[1]:.6f}}}" for row in rows)
    lines.append(f"    {body}")
    lines.append("  };")
    return "\n".join(lines)


def main(*, freefloat_initial_k: float | None = None) -> None:
    house = json.loads(HOUSE_PATH.read_text(encoding="utf-8"))
    epw = resolve_epw()
    weather_mos = chicago_weather_mos()
    tout_rows, solar_avg = resolve_epw_snippet(epw, COMPARE_DAYS * 24)

    length = float(house["length_m"])
    width = float(house["width_m"])
    height = float(house["height_m"])
    floor_area = length * width
    volume = floor_area * height

    win = house["window"]
    door = house["door"]
    window_area = float(win["width_m"]) * float(win["height_m"])
    door_area = float(door["width_m"]) * float(door["height_m"])

    wall_south = length * height
    wall_north = length * height
    wall_east = width * height
    wall_west = width * height
    gross_walls = wall_south + wall_north + wall_east + wall_west

    fc = house["floor_concrete"]
    thick = float(fc["thickness_m"])
    cond = float(fc["conductivity_w_mk"])
    u_floor = cond / thick

    u_wall = 1.0 / float(house["wall_rsi"])
    u_roof = 1.0 / (float(house["ceiling_rsi"]) + float(house["roof_deck_rsi"]))
    u_win = float(win["u_w_m2k"])
    u_door = 1.0 / float(house["door_rsi"])
    wall_rsi = float(house["wall_rsi"])
    roof_rsi = float(house["ceiling_rsi"]) + float(house["roof_deck_rsi"])
    wall_rsi_equiv_m = wall_rsi * 0.04
    roof_rsi_equiv_m = roof_rsi * 0.04

    wall_net = max(gross_walls - window_area - door_area, 0.1)
    ua_envelope = (
        (wall_south - window_area) * u_wall
        + (wall_north - door_area) * u_wall
        + wall_east * u_wall
        + wall_west * u_wall
        + floor_area * u_floor
        + floor_area * u_roof
        + window_area * u_win
        + door_area * u_door
    )

    ach = float(house["infiltration_ach"])
    ua_inf = ach / 3600.0 * volume * 1.2 * 1005.0
    internal_w = floor_area * (float(house["lights_w_m2"]) + float(house["equipment_w_m2"]))
    lights_w = floor_area * float(house["lights_w_m2"])
    equip_w = floor_area * float(house["equipment_w_m2"])

    shgc = float(win["shgc"])
    door_rsi = float(house["door_rsi"])
    door_rsi_equiv_m = door_rsi * 0.04
    ground_months = house.get("ground_building_surface_c", [18] * 12)
    ground_building_c = sum(float(t) for t in ground_months) / len(ground_months)
    ground_building_k = ground_building_c + 273.15
    if freefloat_initial_k is None:
        freefloat_initial_k = float(house.get("freefloat_initial_zone_c", 20.0)) + 273.15
    r_film = 1.0 / 23.0 + 1.0 / 8.0
    window_glass_thickness_m = 0.006
    window_glass_cond_wmk = window_glass_thickness_m / max(1.0 / u_win - r_film, 0.005)
    heat_sp = float(house["heating_setpoint_c"]) + 273.15
    cool_sp = float(house["cooling_setpoint_c"]) + 273.15

    sys.path.insert(0, str(LABS))
    from heat_pump_idf import (  # noqa: WPS433
        COOLING_CAPACITY_W,
        HEATING_DX_CAPACITY_W,
        SUPPLEMENTAL_HEAT_W,
        SUPPLY_AIR_FLOW_M3_S,
    )

    fan_power_w = 200.0
    # Ideal MixedAir heat: cap at DX nameplate (supplemental in EP is staged backup, not instant air power).
    q_heat_cap = HEATING_DX_CAPACITY_W
    q_cool_cap = COOLING_CAPACITY_W
    q_hvac_max_w = max(q_heat_cap, q_cool_cap)

    table_block = format_table(tout_rows)

    north_ua = u_wall * (wall_north - door_area) + u_door * door_area
    north_u_eff = north_ua / max(wall_north, 0.1)

    n_ext = 2
    wall_thickness = 0.12
    rho = 1800.0
    cp_wall = 900.0
    c_air_jk = volume * 1.2 * 1005.0
    c_wall_jk = gross_walls * wall_thickness * rho * cp_wall
    solar_gain_w = float(solar_avg) * window_area * shgc

    def wall_layers(
        area_m2: float, rsi: float, *, n: int = n_ext
    ) -> tuple[list[float], list[float], float]:
        r_total = rsi / max(area_m2, 0.1)
        r_each = r_total / n
        c_total = area_m2 * wall_thickness * rho * cp_wall
        c_each = c_total / n
        r_rem = r_total * 0.08
        return [r_each] * n, [c_each] * n, r_rem

    wall_net_each = [
        wall_south - window_area,
        wall_north - door_area,
        wall_east,
        wall_west,
    ]
    wall_net_total = sum(wall_net_each)
    r_ext, c_ext, r_ext_rem = wall_layers(wall_net_total, float(house["wall_rsi"]))
    r_floor, c_floor, r_floor_rem = wall_layers(floor_area, float(house["ceiling_rsi"]), n=1)
    r_roof, c_roof, r_roof_rem = wall_layers(
        floor_area, float(house["ceiling_rsi"]) + float(house["roof_deck_rsi"]), n=1
    )
    r_int, c_int, _ = wall_layers(floor_area * 0.5, 0.5, n=1)
    r_win = 1.0 / max(u_win * window_area, 1e-3)
    a_ext = [wall_south, wall_north, wall_east, wall_west]
    a_win = [window_area, 0.0, 0.0, 0.0]
    a_trans = a_win[:]

    def fmt_vec(values: list[float]) -> str:
        return "{" + ", ".join(f"{v:.12g}" for v in values) + "}"

    def fmt4(values: tuple[float, float, float, float]) -> str:
        return "{" + ", ".join(f"{v:.12g}" for v in values) + "}"

    text = f"""within LittleHouse;
package Data "Shared geometry and HVAC constants from labs/house.json (Lesson 1 house)"
  constant String source = "{HOUSE_PATH.as_posix()}";
  constant String weatherEpw = "{epw.name}";
  constant String weatherMos = "{weather_mos.as_posix()}";
  {table_block}
  constant Real length_m = {length};
  constant Real width_m = {width};
  constant Real height_m = {height};
  constant Real floorArea_m2 = {floor_area};
  constant Real volume_m3 = {volume};
  constant Real grossWallArea_m2 = {gross_walls};
  constant Real windowArea_m2 = {window_area};
  constant Real doorArea_m2 = {door_area};
  constant Real wallNetArea_m2 = {wall_net};
  constant Real AWallGross[4] = {fmt4((wall_south, wall_north, wall_east, wall_west))};
  constant Real cAir_JK = {c_air_jk:.6g};
  constant Real cWall_JK = {c_wall_jk:.6g};
  constant Real solarGain_W = {solar_gain_w:.6g};
  constant Real qHvacMax_W = {q_hvac_max_w:.6g};
  constant Real uaEnvelope_WK = {ua_envelope:.6g};
  constant Real uaInfiltration_WK = {ua_inf:.6g};
  constant Real ach = {ach};
  constant Real uFloor_Wm2K = {u_floor:.6g};
  constant Real uWall_Wm2K = {u_wall:.6g};
  constant Real uRoof_Wm2K = {u_roof:.6g};
  constant Real wall_rsi_equiv_m = {wall_rsi_equiv_m:.6g};
  constant Real door_rsi_equiv_m = {door_rsi_equiv_m:.6g};
  constant Real roof_rsi_equiv_m = {roof_rsi_equiv_m:.6g};
  constant Real groundBuilding_K = {ground_building_k:.6g};
  constant Real freefloatInitial_K = {freefloat_initial_k:.6g};
  constant Real windowGlassThickness_m = {window_glass_thickness_m:.6g};
  constant Real windowGlassCond_WmK = {window_glass_cond_wmk:.6g};
  constant Real uWin_Wm2K = {u_win:.6g};
  constant Real uDoor_Wm2K = {u_door:.6g};
  constant Real internalGain_W = {internal_w:.6g};
  constant Real lights_W = {lights_w:.6g};
  constant Real equipment_W = {equip_w:.6g};
  constant Real windowWidth_m = {float(win["width_m"])};
  constant Real windowHeight_m = {float(win["height_m"])};
  constant Real doorWidth_m = {float(door["width_m"])};
  constant Real doorHeight_m = {float(door["height_m"])};
  constant Real floorConcreteThickness_m = {thick};
  constant Real floorConcreteCond_WmK = {cond};
  constant Real northWallU_Wm2K = {north_u_eff:.6g};
  constant Real windowSHGC = {shgc};
  constant Real qHeatCap_W = {q_heat_cap:.6g};
  constant Real qHeatDx_W = {HEATING_DX_CAPACITY_W:.6g};
  constant Real qSuppHeat_W = {SUPPLEMENTAL_HEAT_W:.6g};
  constant Real qCoolCap_W = {q_cool_cap:.6g};
  constant Real fanPower_W = {fan_power_w:.6g};
  constant Real supplyAirFlow_m3s = {SUPPLY_AIR_FLOW_M3_S:.6g};
  constant Modelica.Units.SI.Temperature THeatSet = {heat_sp};
  constant Modelica.Units.SI.Temperature TCoolSet = {cool_sp};
  constant Real compareStop_s = {COMPARE_STOP_S:.1f};
  constant Real annualStop_s = {ANNUAL_STOP_S};
  constant Real uaScaleDefault = 1.0;
  constant Real internalGainScaleDefault = 1.0;
  constant Real copNominal = 3.2;
  constant Real latentGain_W = {internal_w * 0.12:.6g};
  constant Integer nExt = {n_ext};
  constant Real RExt[{n_ext}] = {fmt_vec(r_ext)};
  constant Real CExt[{n_ext}] = {fmt_vec(c_ext)};
  constant Real RExtRem = {r_ext_rem:.12g};
  constant Real RWin = {r_win:.12g};
  constant Integer nOrientations = 4;
  constant Real AExt[4] = {fmt4(tuple(a_ext))};
  constant Real AWin[4] = {fmt4(tuple(a_win))};
  constant Real ATransparent[4] = {fmt4(tuple(a_trans))};
  constant Real AFloor = {floor_area};
  constant Integer nFloor = 1;
  constant Real RFloor[1] = {fmt_vec(r_floor)};
  constant Real CFloor[1] = {fmt_vec(c_floor)};
  constant Real RFloorRem = {r_floor_rem:.12g};
  constant Real ARoof = {floor_area};
  constant Integer nRoof = 1;
  constant Real RRoof[1] = {fmt_vec(r_roof)};
  constant Real CRoof[1] = {fmt_vec(c_roof)};
  constant Real RRoofRem = {r_roof_rem:.12g};
  constant Real AInt = {floor_area * 0.5};
  constant Integer nInt = 1;
  constant Real RInt[1] = {fmt_vec(r_int)};
  constant Real CInt[1] = {fmt_vec(c_int)};
end Data;
"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(
        f"Wrote {OUT.relative_to(ROOT)} "
        f"(gross walls={gross_walls:.1f} m2, window south={window_area:.1f} m2, "
        f"weather={weather_mos.name})"
    )


if __name__ == "__main__":
    main()