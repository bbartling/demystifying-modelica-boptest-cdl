"""Test detection on held-out made days and write what came out.

  python energyplus-twin/examples/diagnosis/evaluate.py --write energyplus-twin/examples/diagnosis/RESULTS.md

1. Healthy reference days give the limits. 2. Other days, with other seeds, are recorded under meaningless names. 3. Detection reads
the recordings and writes its answers. 4. Only then are the labels opened and compared.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "forecast"), str(HERE.parents[2])]

import scenarios  # noqa: E402
import synthetic  # noqa: E402
from twin_server import detect, forecast, telemetry  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402


TARGETS = [n for n, (kind, twin, *_) in synthetic.POINTS.items() if kind != "command" and not twin.startswith("weather.")]


def write_case(job: tuple) -> dict:
    """Make a day. The recording goes to one folder, its label to another."""
    folder, kind, seed, day, low, high = job
    head, rows, label = scenarios.make(EnergyPlusAdapter(), kind, seed, day, low, high)
    name = hashlib.sha256(f"{kind}/{seed}/{day}".encode()).hexdigest()[:10]
    synthetic.write(Path(folder) / "recordings" / f"{name}.jsonl", {**head, "title": name}, rows)
    (Path(folder) / "labels" / f"{name}.json").write_text(json.dumps(label), encoding="utf-8")
    return {"name": name, "day": day}


def look(job: tuple) -> tuple[str, dict]:
    """Forecast one recording with the model that nobody changed. This function gets the recording and nothing else."""
    path, day = job
    adapter = EnergyPlusAdapter()
    source = telemetry.FileSource(Path(path))
    kept: list[dict] = []
    f = forecast.Forecaster(adapter, synthetic.MODEL.read_text(encoding="utf-8"), adapter.weather(), source,
                            {"first_issue_at": synthetic.window(day, scenarios.LEAD_IN)[1].isoformat(), "lead_in_minutes": scenarios.LEAD_IN, "intervals": scenarios.MINUTES, "targets": list(TARGETS)})
    f.run(lambda k, record, _chain, _ms: kept.append(record))
    known = telemetry.Known(source.header, f.known.units)
    known.accept(telemetry.FileSource(Path(path)).poll(dt.datetime(2099, 1, 1, tzinfo=dt.timezone.utc)))
    return Path(path).stem, detect.day(kept, known, f.plan["bindings"])


def wilson(hits: int, of: int) -> str:
    """95 % interval of a share. With few cases it is wide, and that is the point of showing it."""
    if not of:
        return "—"
    z, p = 1.96, hits / of
    middle, half = (p + z * z / (2 * of)) / (1 + z * z / of), z * math.sqrt(p * (1 - p) / of + z * z / (4 * of * of)) / (1 + z * z / of)
    return f"{hits} of {of} ({100 * max(0, middle - half):.0f} to {100 * min(1, middle + half):.0f} %)"


def judge(label: dict, answer: dict, targets: list[str]) -> dict:
    """Compare one answer with its label. An event before the fault, of a point that the fault can not move, or on a day without one, is a false alarm."""
    ours = lambda e: not label.get("affects") or set(e["point"].split(", ")) <= set(label["affects"])
    onset, visible = (dt.datetime.fromisoformat(label[k]) if label[k] else None for k in ("onset", "visible"))
    times = [dt.datetime.fromisoformat(e["alarm_at"]) for e in answer["events"]]
    early = [onset is None or dt.datetime.fromisoformat(targets[e["alarm"]]) < onset or not ours(e) for e in answer["events"]]  # by the minute it shows, not by the arrival
    false, after = sum(early), [t for t, bad in zip(times, early) if not bad]
    causes = [c["cause"] for c in answer["causes"]]
    named = {c for c in causes if c}
    if label["where"] is None:
        verdict = "quiet" if not times else "false alarm"
    elif not after:
        verdict = "missed" if visible else "missed, and nothing measured had changed"
    elif label["cause"] is None:
        verdict = "abstained" if not named and any(label["possible"] in c["possible"] for c in answer["causes"]) else "wrong cause" if named else "no answer"
    else:
        verdict = "right cause" if named == {label["cause"]} else "abstained" if not named else "right cause and others" if label["cause"] in named else "wrong cause"
    return {"false_alarms": false, "detected": bool(after), "delay_min": round((min(after) - (visible or onset)).total_seconds() / 60) if after else None, "verdict": verdict, "named": sorted(named),
            "coverage": min(answer["judged"].values())}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", type=Path)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--development", action="store_true", help="the days on which the rules were developed, one of each kind, instead of the held-out ones")
    p.add_argument("--hard", action="store_true", help="small faults, and one kind that no rule was written for")
    p.add_argument("--keep", type=Path, help="keep recordings, answers and labels in this folder")
    a = p.parse_args()
    began = time.time()
    with tempfile.TemporaryDirectory() as temporary, ProcessPoolExecutor(a.workers) as pool:
        folder = a.keep or Path(temporary)
        for sub in ("recordings", "labels"):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        jobs = [(str(folder), "healthy", seed, day, low, high) for day, seed, low, high in scenarios.REFERENCE]
        held = [(str(folder), kind, seed, day, None, None) for kind in (scenarios.HARD if a.hard else scenarios.KINDS) for seed, day in (scenarios.HARD_DAYS if a.hard else scenarios.DEVELOPMENT if a.development else scenarios.HELD_OUT)]
        cases = list(pool.map(write_case, jobs + held))
        days = dict(pool.map(look, [(str(folder / "recordings" / f"{c['name']}.jsonl"), c["day"]) for c in cases]))
        reference, rest = cases[:len(jobs)], cases[len(jobs):]
        normal = detect.learn([days[c["name"]] for c in reference])
        answers = {}
        for c in rest:
            found = detect.detect(days[c["name"]], normal)
            answers[c["name"]] = {**found, "causes": detect.diagnose(days[c["name"]], found)}
        (folder / "answers.json").write_text(json.dumps(answers, indent=1), encoding="utf-8")
        rows = []
        for c in rest:  # the labels are opened here for the first time
            label = json.loads((folder / "labels" / f"{c['name']}.json").read_text(encoding="utf-8"))
            rows.append((label, judge(label, answers[c["name"]], days[c["name"]]["targets"]), answers[c["name"]]))
    build = EnergyPlusAdapter().build()
    text = report(rows, normal, f"EnergyPlus {build['version']} ({build['build']}), {len(jobs)} reference days, {len(rest)} {'hard' if a.hard else 'development' if a.development else 'held-out'} days")
    if a.write:
        a.write.write_text(text, encoding="utf-8", newline="\n")
    print(text, f"\n{time.time() - began:.0f} s")


def report(rows: list[tuple], normal: dict, title: str) -> str:
    hard = " hard " in title
    out = ["# Finding faults on made days", "", "Written by `evaluate.py`. **Everything here is synthetic.** Building, sensors and faults are made, and " + ("the rules were finished before these days were made. They have small faults, another load, for which no rule was written, and a fault in the sensor that the controller itself uses. A review had asked about that last one before, so its true cause was added to the possible ones in advance. It is no unseen case." if hard else "the made faults are larger and cleaner than most real ones, and of the kinds the rules were written for. [Smaller and unknown faults](RESULTS_HARD.md) show the limits.") + " These numbers are no promise for a real building.", "", title + ".", ""]
    quiet = [r for r in rows if r[0]["where"] is None]
    full = [r for r in quiet if r[1]["coverage"] >= 0.9]
    faults = [r for r in rows if r[0]["where"]]
    clear = [r for r in faults if r[0]["cause"]]
    vague = [r for r in faults if not r[0]["cause"]]
    delays = sorted(r[1]["delay_min"] for r in faults if r[1]["detected"])
    out += ["| Question | Answer, with 95 % interval |", "| --- | --- |", f"| Days without a fault that stayed quiet | {wilson(sum(r[1]['verdict'] == 'quiet' for r in quiet), len(quiet))} |",
            f"| Of those, days of which at least 90 % of the minutes could be judged | {wilson(sum(r[1]['verdict'] == 'quiet' for r in full), len(full))}. On the other {len(quiet) - len(full)} the weather was outside what the reference days had, and {100 * min((r[1]['coverage'] for r in quiet), default=0):.0f} % at least was judged |",
            f"| False alarms, also before a fault began | {sum(r[1]['false_alarms'] for r in rows)} events in {len(rows)} days |", f"| Faults noticed on the same day | {wilson(sum(r[1]['detected'] for r in faults), len(faults))} |",
            f"| Delay after the fault was visible | {delays[len(delays) // 2] if delays else '—'} minutes in the middle, {delays[-1] if delays else '—'} at most |",
            f"| Right cause and no other | {wilson(sum(r[1]['verdict'] == 'right cause' for r in clear), len(clear))} |", f"| Wrong cause named | {wilson(sum('wrong' in r[1]['verdict'] or 'others' in r[1]['verdict'] for r in faults), len(faults))} |",
            f"| No cause named where none could be known | {wilson(sum(r[1]['verdict'] == 'abstained' for r in vague), len(vague))} |", "",
            "| Day | Where | Size | Outdoor °C | Events | False alarms | Delay, min | Result | Named | Least coverage |", "| --- | --- | ---: | --- | ---: | ---: | ---: | --- | --- | ---: |"]
    if not quiet:
        out = [x for x in out if not x.startswith(("| Days without a fault", "| Of those"))]
    for label, j, answer in rows:
        out.append(f"| {label['kind']} | {label['where'] or 'no fault'} | {label['size'] if label['size'] is not None else ''} | {label['outdoor'][0]} to {label['outdoor'][1]} | {len(answer['events'])} | {j['false_alarms']} | {j['delay_min'] if j['delay_min'] is not None else ''} | {j['verdict']} | {', '.join(j['named'])} | {j['coverage']} |")
    steady = [m for m in next(iter(normal["points"].values()))["parts"] if not m.startswith("change")]
    out += ["", "## Limits learned from the reference days", "", "Modes of operation after the first half hour, and the outdoor temperature they were seen at:", "", *(f"{i}. {v[0]:.0f} to {v[1]:.0f} °C, `{m}`" for i, m in enumerate(steady, 1) for v in [next(iter(normal["points"].values()))["parts"][m]["outdoor"]]), "",
            "| Point | " + " | ".join(f"Mode {i}" for i in range(1, len(steady) + 1)) + " | Longest time without change |", "| --- |" + " ---: |" * (len(steady) + 1)]
    for n, v in normal["points"].items():
        out.append(f"| {n} | " + " | ".join(f"{v['parts'][k]['usual']:.3f} ± {v['parts'][k]['limit']:.3f}" if k in v["parts"] else "—" for k in steady) + f" | {v['longest_still']} min |")
    return "\n".join(out) + "\n\nNo answer: something was noticed, but the true cause was neither named nor among the possible ones. A negative delay: the alarm came before the true values had moved by the amount that counts as visible.\n\nThe size is degrees for a bias, degrees per hour for a drift, minutes for a clock, m³/s for a flow, a factor for a load and the capacity factor that is left for a coil. A sensor fault changes only the recording: the controller of the made building reads another, sound sensor. A fault in the sensor that the controller uses looks different and is named by no rule; one such day is among [the harder ones](RESULTS_HARD.md). The delay counts to the arrival of the last reading that was needed. Limits are in the units of the model.\n"


if __name__ == "__main__":
    main()
