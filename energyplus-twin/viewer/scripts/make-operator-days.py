"""Recordings for check-operator.mjs: healthy days, and a day on which the air sensor of zone B begins to read too much.

  python viewer/scripts/make-operator-days.py <empty folder>

Everything is made. The last day also has an hour and a half without a weather station, so some of its minutes are withheld, and in all of
them one command expires.
"""
import datetime as dt
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[2]), str(HERE.parents[2] / "examples" / "diagnosis")]

import scenarios  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    adapter = EnergyPlusAdapter()
    for name, kind, seed, day, low, high in [("healthy-1", "healthy", 101, "07-06", 20, 31), ("healthy-2", "healthy", 102, "07-07", 19, 29), ("healthy-3", "healthy", 104, "07-09", 21, 32), ("fault", "sensor bias", 11, "07-14", 20, 29)]:
        head, rows, label = scenarios.make(adapter, kind, seed, day, low, high)
        head = {**head, "title": f"Two zones, July {int(day[3:])}", "points": [{**p, "expires_s": 8 * 3600} if p["point"] == "ZB-MINFLOW" else p for p in head["points"]]}
        if name == "fault":
            first = scenarios.synthetic.window(day, 0)[1]
            silent = [first + dt.timedelta(minutes=m) for m in (1080, 1170)]
            rows = [r for r in rows if not (r["point"] == "OA-T" and silent[0] <= dt.datetime.fromisoformat(r["event"]) < silent[1])]
        scenarios.synthetic.write(out / f"{name}.jsonl", head, rows)
        print(name, day, label["onset"], label["size"])


if __name__ == "__main__":  # EnergyPlus runs in a process of its own, which loads this file again
    main()
