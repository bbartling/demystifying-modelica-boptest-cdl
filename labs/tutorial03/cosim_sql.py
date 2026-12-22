"""Read EnergyPlus SQLite zone HVAC and merge with co-simulation rows."""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing

from cosim_config import (
    COOL_ENERGY,
    COOL_RATE,
    EQUIPMENT_REPORTS,
    HEAT_ENERGY,
    HEAT_RATE,
    JOULES_PER_KWH,
    SUPPLY_REPORTS,
    WEATHER_ENVIRONMENT,
    ZONE_NAME,
)
from cosim_parse import CosimCheckError, _fnum


def _dictionary_id(con, name, zone, units, type_name):
    rows = list(con.execute(
        """
        SELECT ReportDataDictionaryIndex, KeyValue, ReportingFrequency, Units, Type, TimestepType
        FROM ReportDataDictionary
        WHERE Name = ?
        """,
        (name,),
    ))
    hits = [
        row for row in rows
        if str(row[1]).strip().upper() == zone.strip().upper()
        and row[2] == "Zone Timestep"
        and row[3] == units
        and row[4] == type_name
    ]
    if len(hits) != 1:
        described = [(row[1], row[2], row[3], row[4], row[5]) for row in rows]
        raise CosimCheckError(
            f"Expected one Zone Timestep {type_name} {name!r} in {units} for {zone!r}, "
            f"found {len(hits)} (dictionary rows: {described})"
        )
    return hits[0][0]


def _series(con, dictionary_id):
    query = """
        SELECT t.TimeIndex, t.Month, t.Day, t.Hour, t.Minute, t.Interval, r.Value
        FROM ReportData r
        JOIN Time t ON r.TimeIndex = t.TimeIndex
        JOIN EnvironmentPeriods e ON t.EnvironmentPeriodIndex = e.EnvironmentPeriodIndex
        WHERE r.ReportDataDictionaryIndex = ?
          AND e.EnvironmentType = ?
          AND t.WarmupFlag = 0
        ORDER BY t.TimeIndex
    """
    out = {}
    for time_index, month, day, hour, minute, interval, value in con.execute(
        query, (dictionary_id, WEATHER_ENVIRONMENT)
    ):
        if interval is None or int(interval) <= 0:
            raise CosimCheckError(f"TimeIndex {time_index} has no positive Interval (minutes)")
        if not math.isfinite(float(value)):
            raise CosimCheckError(f"{time_index} value is not finite")
        if time_index in out:
            raise CosimCheckError(f"Duplicate SQL data at TimeIndex {time_index}")
        out[time_index] = {
            "month": int(month), "day": int(day), "hour": int(hour), "minute": int(minute),
            "interval_s": int(interval) * 60.0,
            "value": float(value),
        }
    return out


def read_zone_timestep_hvac(sql_path, zone=ZONE_NAME, *, supply_node=None):
    with closing(sqlite3.connect(sql_path)) as con:
        heat_id = _dictionary_id(con, HEAT_RATE, zone, "W", "Avg")
        heat_e = _dictionary_id(con, HEAT_ENERGY, zone, "J", "Sum")
        cool_id = _dictionary_id(con, COOL_RATE, zone, "W", "Avg")
        cool_e = _dictionary_id(con, COOL_ENERGY, zone, "J", "Sum")
        heat = _series(con, heat_id)
        heat_j = _series(con, heat_e)
        cool = _series(con, cool_id)
        cool_j = _series(con, cool_e)
        supply = {}
        if supply_node:
            for key, (variable, units) in SUPPLY_REPORTS.items():
                index = _dictionary_id(con, variable, supply_node, units, "Avg")
                supply[key] = _series(con, index)
                if set(supply[key]) != set(heat):
                    raise CosimCheckError(f"Incomplete supply node series for {variable}")
            for key, (variable, name, units) in EQUIPMENT_REPORTS.items():
                supply[key] = _series(con, _dictionary_id(con, variable, name, units, "Avg"))
                if set(supply[key]) != set(heat):
                    raise CosimCheckError(f"Incomplete equipment series for {variable} ({name})")
    if set(heat) != set(heat_j):
        raise CosimCheckError("Heating rate and heating energy do not share TimeIndex values")
    if set(cool) != set(heat):
        raise CosimCheckError("Cooling rate TimeIndex values do not match heating")
    if set(cool_j) != set(heat):
        raise CosimCheckError("Cooling energy TimeIndex values do not match heating")
    rows = []
    for time_index in sorted(heat):
        rate = heat[time_index]
        rows.append({
            "month": rate["month"], "day": rate["day"], "hour": rate["hour"], "minute": rate["minute"],
            "interval_s": rate["interval_s"],
            **{key: data[time_index]["value"] for key, data in supply.items()},
            "heat_mean_W": rate["value"],
            "heat_energy_J": heat_j[time_index]["value"],
            "cool_mean_W": cool[time_index]["value"],
            "cool_energy_J": cool_j[time_index]["value"],
        })
    if not rows:
        raise CosimCheckError(f"No weather-run zone-timestep heating rows for {zone}")
    return rows


def reconcile_sensible_energy(intervals, *, rate_key, energy_key, tolerance=1e-4):
    rate_j = 0.0
    energy_j = 0.0
    for i, row in enumerate(intervals):
        seconds = _fnum(row, "interval_s")
        calculated = _fnum(row, rate_key) * seconds
        reported = _fnum(row, energy_key)
        if seconds <= 0 or min(calculated, reported) < 0 or not math.isclose(
            calculated, reported, rel_tol=tolerance, abs_tol=1.0
        ):
            raise CosimCheckError(f"Interval {i}: {rate_key} gives {calculated} J vs {reported} J")
        rate_j += calculated
        energy_j += reported
    kwh_rate = rate_j / JOULES_PER_KWH
    kwh_energy = energy_j / JOULES_PER_KWH
    scale = max(abs(energy_j), 1.0)
    relative = abs(rate_j - energy_j) / scale
    if abs(rate_j - energy_j) > 1.0 and relative > tolerance:
        raise CosimCheckError(
            f"{rate_key} integrates to {kwh_rate:.6f} kWh but {energy_key} reports "
            f"{kwh_energy:.6f} kWh (relative {relative:.3e})"
        )
    return kwh_rate, kwh_energy, relative


def merge_sql_hvac(rows, intervals):
    by_stamp = {(row["month"], row["day"], row["hour"], row["minute"]): row for row in intervals}
    if len(by_stamp) != len(intervals):
        raise CosimCheckError("SQL heating rows repeat a month/day/hour/minute stamp")
    for row in rows:
        stamp = (int(row["month"]), int(row["day"]), int(row["hour"]), int(row["minute"]))
        sql = by_stamp.pop(stamp, None)
        if sql is None:
            raise CosimCheckError(f"No SQL zone-timestep row at {stamp}")
        if abs(sql["interval_s"] - (_fnum(row, "t_end_s") - _fnum(row, "t_start_s"))) > 1.0:
            raise CosimCheckError(
                f"SQL interval {sql['interval_s']} s does not match the co-sim step at {stamp}"
            )
        for key in (*SUPPLY_REPORTS, *EQUIPMENT_REPORTS):
            row[key] = sql[key]
        row["heat_mean_W"] = f"{sql['heat_mean_W']:.4f}"
        row["heat_energy_J"] = f"{sql['heat_energy_J']:.4f}"
        row["cool_mean_W"] = "" if sql["cool_mean_W"] is None else f"{sql['cool_mean_W']:.4f}"
        row["cool_energy_J"] = "" if sql["cool_energy_J"] is None else f"{sql['cool_energy_J']:.4f}"
    if by_stamp:
        raise CosimCheckError("SQL contains unmatched zone timesteps")
    return rows