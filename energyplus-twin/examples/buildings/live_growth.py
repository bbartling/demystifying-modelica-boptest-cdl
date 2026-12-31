"""What a day of live predictions takes on the disk, with few and with many points.

  python energyplus-twin/examples/buildings/live_growth.py results.json --hours 25 --only house office-2

The clock is made up, so a day passes in minutes, and so are the readings: every zone temperature once a minute, the outdoor temperature and every
setpoint as a command. The predictions, the comparisons and the files are those of the real service. Everything is in a temporary folder.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[2]), str(HERE.parent)]

import make  # noqa: E402
from twin_server import forecast, live, model  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

MINUTE = dt.timedelta(minutes=1)


class Clock:
    """Time passes as fast as the service waits for it. Each full minute brings the readings of that minute."""

    def __init__(self, start: dt.datetime, end: dt.datetime, rows):
        self.t, self.end, self.next, self.rows, self.service = start, end, start.replace(second=5, microsecond=0) + MINUTE, rows, None

    def now(self) -> dt.datetime:
        return self.t

    def to(self, until: dt.datetime) -> None:
        while self.next <= until:
            self.t = max(self.t, self.next)
            self.service.push(self.rows(self.next))
            self.next += MINUTE
        self.t = max(self.t, until)

    def wait(self, seconds: float, stop) -> None:
        self.to(self.t + dt.timedelta(seconds=seconds))
        if self.t >= self.end:
            stop.set()


def header_of(table: list[dict]) -> dict:
    temps = [p for p in table if p["name"].endswith(".temp_c")]
    sets = [p for p in table if p["writable"] and p["name"].endswith((".heating_setpoint_c", ".cooling_setpoint_c"))]
    return {**{k: live.HEADER[k] for k in ("format", "origin", "tz")}, "title": "Made-up readings", "points": [
        {"point": "outdoor_temp", "kind": "observation", "unit": "degC", "twin": "weather.dry_bulb_c"}, *({"point": f"T{n}", "kind": "observation", "unit": "degC", "twin": p["name"]} for n, p in enumerate(temps, 1)),
        *({"point": f"S{n}", "kind": "command", "unit": "degC", "twin": p["name"], "expires_s": 300} for n, p in enumerate(sets, 1))]}


def measure(name: str, text: str, adapter: EnergyPlusAdapter, hours: float) -> dict:
    header = None if name == "house" else header_of(forecast.point_table(text, adapter.root)["points"])
    points = (header or live.HEADER)["points"]
    start = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=dt.timezone.utc)

    def rows(t: dt.datetime) -> list[dict]:
        minute = (t - start).total_seconds() / 60
        out = []
        for n, p in enumerate(points):
            v = -3 + 4 * math.sin(minute / 200) if p.get("twin") == "weather.dry_bulb_c" else 1 if p["twin"] == "unit_enable" else (24.0 if "cooling" in p["twin"] else 20.0) if p["kind"] == "command" else 21 + math.sin(minute / 37 + n) / 3
            out.append({"point": p["point"], "value": round(v, 3), "event": t.isoformat()})
        return out
    with tempfile.TemporaryDirectory(prefix="twin-growth-", ignore_cleanup_errors=True) as tmp:
        clock = Clock(start, start + dt.timedelta(hours=12 + hours), rows)
        s = clock.service = live.Live(adapter, Path(tmp) / "live", clock, start_s=5)
        s._run = lambda: None  # first the readings of twelve hours, as in a service that has been on
        s.start(text, adapter.weather(), {"version_id": name}, header, {}, "measuring")
        del s._run
        clock.to(start + dt.timedelta(hours=12))
        began = time.perf_counter()
        s._run()
        s.thread.join()
        took = time.perf_counter() - began
        use, grow = s.room.usage(), s.room.growth()
        n, lead = (s.book.rows(f"SELECT COUNT(*) FROM steps WHERE status {w} 'lead-in'")[0][0] for w in ("!=", "="))
        size = s.book.rows("SELECT AVG(LENGTH(doc)) FROM steps WHERE status != 'lead-in'")[0][0]
        states = [r[0] for r in s.book.rows("SELECT DISTINCT status FROM steps")]
        out = {"building": name, "points": len(points), "minutes_predicted": n, "minutes_warm_up": lead, "states": states, "bytes_a_prediction": round(size or 0), "files_mb": round(use["files_bytes"] / 1e6, 1), "predictions_mb": round(use["predictions_bytes"] / 1e6, 1),
               "readings_mb": round(use["readings_bytes"] / 1e6, 1), "growth": grow, "ran_s": round(took), "state": s.text}
        first = s.book.rows("SELECT segment FROM segments ORDER BY began_at LIMIT 1")[0][0]
        clock.t += dt.timedelta(days=2)
        stamp = time.perf_counter()
        made = s.room.export([first])
        out["archive_mb"], out["export_s"] = round(made["bytes"] / 1e6, 1), round(time.perf_counter() - stamp, 1)
        s.close()
        return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--hours", type=float, default=25)
    ap.add_argument("--only", nargs="*", default=["house", "office-2"])
    args = ap.parse_args()
    adapter = EnergyPlusAdapter(Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0"))
    texts = {"house": lambda: model.calibrated_idf(), "office-2": lambda: make.office(adapter.root, floors=2), "office-4": lambda: make.office(adapter.root, floors=4)}
    got = []
    for name in args.only:
        got.append(measure(name, texts[name](), adapter, args.hours))
        print(json.dumps(got[-1]), flush=True)
    args.out.write_text(json.dumps({"hours": args.hours, "buildings": got}, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
