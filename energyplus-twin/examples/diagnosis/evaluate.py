"""Test detection on made days that were not used to write the rules, but were judged before the rules were last corrected, and write what came out.

  python energyplus-twin/examples/diagnosis/evaluate.py --write energyplus-twin/examples/diagnosis/RESULTS.md

1. Healthy reference days give the limits. 2. Other days, with other seeds, are recorded under meaningless names. 3. Detection reads
the recordings and writes its answers. 4. Only then are the labels opened and compared.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import secrets
import statistics
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "forecast"), str(HERE.parents[2])]

import scenarios  # noqa: E402
import synthetic  # noqa: E402
from twin_server import detect, forecast, telemetry  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402


LEAST_DAYS = 12  # independent base days before an interval means anything
TARGETS = [n for n, (kind, twin, *_) in synthetic.POINTS.items() if kind != "command" and not twin.startswith("weather.")]


def write_case(job: tuple) -> dict:
    """Make a day. The recording goes to one folder, its label to another."""
    folder, kind, seed, day, low, high = job
    head, rows, label = scenarios.make(EnergyPlusAdapter(), kind, seed, day, low, high)
    name = secrets.token_hex(5)  # drawn, so that nobody can work out the case from the name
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


def judge(label: dict, answer: dict, targets: list[str]) -> dict:
    """Compare one answer with its label, as the table in README.md says. label["faults"] lists several faults of one day."""
    faults = label.get("faults") or ([label] if label["where"] else [])
    events = sorted(answer["events"], key=lambda e: dt.datetime.fromisoformat(e["alarm_at"]))
    time_of = dt.datetime.fromisoformat
    fits = [[e for e in events if f["observable"] and set(e["point"].split(", ")) <= set(f["affects"]) and time_of(targets[e["alarm"]]) >= time_of(f["onset"])
             and (e["kind"] != "deviation" or time_of(targets[e["since"]]) >= time_of(f["onset"]))] for f in faults]  # by the minutes it shows, not by the arrival. One that was outside before is no sign of this fault
    taken: dict[str, int] = {}  # event id: the fault it is matched to

    def match(i: int, tried: set) -> bool:
        for e in fits[i]:
            if e["id"] not in tried:
                tried.add(e["id"])
                if e["id"] not in taken or match(taken[e["id"]], tried):
                    taken[e["id"]] = i
                    return True
        return False
    for i in sorted(range(len(faults)), key=lambda i: faults[i]["onset"]):
        match(i, set())
    matched = {i: next(e for e in events if e["id"] == key) for key, i in taken.items()}
    linked = {i: [c for c in answer["causes"] if e["id"] in c["event_ids"] and set(e["point"].split(", ")) & set(c["points"])] for i, e in matched.items()}
    named = [c for c in answer["causes"] if c["cause"]]
    false_diagnoses = sum(not any(c is x for own in linked.values() for x in own) for c in named)
    eligible = {e["id"] for own in fits for e in own}
    results = []
    for i, f in enumerate(faults):
        e, own = matched.get(i), linked.get(i, [])
        says = {c["cause"] for c in own if c["cause"]}
        if not f["observable"]:
            verdict = "unobservable"
        elif e is None:
            verdict = "missed"
        elif f["cause"] is None:
            verdict = "wrong cause" if says else "abstained" if any(f["possible"] in c["possible"] for c in own) else "no answer"
        elif not says:
            verdict = "abstained" if own else "no answer"
        else:
            verdict = ("right cause and others" if false_diagnoses or says != {f["cause"]} else "right cause") if f["cause"] in says else "wrong cause"
        since = time_of(f["visible"] or f["onset"]) if e else None
        decided = [time_of(c["decided_at"]) for c in own]
        results.append({"verdict": verdict, "detected": e is not None, "event_id": e["id"] if e else None, "cause_known": f["cause"] is not None, "observable": bool(f["observable"]),
                        "delay_min": round((time_of(e["alarm_at"]) - since).total_seconds() / 60) if e else None,
                        "from_start_min": round((time_of(e["alarm_at"]) - time_of(f["onset"])).total_seconds() / 60) if e else None, "diagnosis_min": round((min(decided) - since).total_seconds() / 60) if decided else None})
    top = results[0] if results else {"verdict": "false alarm" if events or named else "quiet", "detected": False, "delay_min": None, "diagnosis_min": None}
    shares = answer["judged"].values()
    return {**top, "faults": results, "false_alarms": sum(e["id"] not in eligible for e in events), "further_events": len(eligible - set(taken)), "false_diagnoses": false_diagnoses,
            "named": sorted({c["cause"] for c in named}), "coverage": min(shares), "judged_minutes": sum(round(v * len(targets)) for v in shares), "eligible_minutes": len(shares) * len(targets)}


def bootstrap(per_day: list[tuple[int, int]], draws: int = 2000) -> str:
    """95 % interval of a share. Whole base days are drawn, because the variants of one day are not independent."""
    rng, shares = random.Random(0), []
    for _ in range(draws):
        picked = rng.choices(per_day, k=len(per_day))
        if of := sum(n for _, n in picked):
            shares.append(sum(h for h, _ in picked) / of)
    shares.sort()
    return f"{100 * shares[int(0.025 * (len(shares) - 1))]:.0f} to {100 * shares[math.ceil(0.975 * (len(shares) - 1))]:.0f} %" if shares else "—"


def spread(values: list[int]) -> str:
    """Median, 90th percentile (nearest rank) and largest."""
    v = sorted(values)
    return f"{statistics.median(v):g}, {v[math.ceil(0.9 * len(v)) - 1]}, {v[-1]}" if v else "—"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", type=Path)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--development", action="store_true", help="the days on which the rules were developed, one of each kind, instead of the later ones")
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
            answers[c["name"]] = {**found, "causes": detect.retrospective_diagnosis(days[c["name"]], found)}
        (folder / "answers.json").write_text(json.dumps(answers, indent=1), encoding="utf-8")
        rows = []
        for c in rest:  # the labels are opened here for the first time
            label = json.loads((folder / "labels" / f"{c['name']}.json").read_text(encoding="utf-8"))
            rows.append((label, judge(label, answers[c["name"]], days[c["name"]]["targets"]), answers[c["name"]]))
    build = EnergyPlusAdapter().build()
    text = report(rows, normal, f"EnergyPlus {build['version']} ({build['build']}), {len(jobs)} reference days, {len(rest)} {'hard' if a.hard else 'development' if a.development else 'earlier-judged'} days")
    if a.write:
        a.write.write_text(text, encoding="utf-8", newline="\n")
    print(text, f"\n{time.time() - began:.0f} s")


def report(rows: list[tuple], normal: dict, title: str) -> str:
    hard = " hard " in title
    base = sorted({(label["day"], label["seed"]) for label, _, _ in rows})
    by_day = [[j for label, j, _ in rows if (label["day"], label["seed"]) == d] for d in base]
    enough = len(base) >= LEAST_DAYS
    out = ["# Finding faults on made days", "", "Written by `evaluate.py`. **Everything here is synthetic.** Building, sensors and faults are made, and " + ("the rules were first finished before these days were made, but they have been corrected since these days were judged, so this is no longer an unseen test. The days have small faults, another load, for which no rule was written, and a fault in the sensor that the controller itself uses. A review had asked about that last one before, so its true cause was added to the possible ones in advance. It is no unseen case." if hard else "the made faults are larger and cleaner than most real ones, and of the kinds the rules were written for. The rules have been corrected since these days were first judged, so this is no longer an unseen test. [Smaller and unknown faults](RESULTS_HARD.md) show the limits.") + " These numbers are no promise for a real building. [README.md](README.md) says how an answer is judged.", "", title + ".", "",
           f"95 % intervals are a percentile bootstrap over the {len(base)} base days (2000 draws, fixed seed); the variants of one day stay together." if enough else f"No intervals are given: the variants of one date and seed share weather and noise, and there {'is' if len(base) == 1 else 'are'} only {len(base)} independent base day{'' if len(base) == 1 else 's'} ({LEAST_DAYS} are needed).", "",
           "| Question | Answer |" + (" 95 % interval |" if enough else ""), "| --- | --- |" + (" --- |" if enough else "")]

    def line(question: str, answer: object, interval: str = "") -> None:
        out.append(f"| {question} | {answer} |" + (f" {interval} |" if enough else ""))

    def share(question: str, pick: Callable[[dict], list[bool]]) -> None:
        per_day = [[hit for j in day for hit in pick(j)] for day in by_day]
        hits, of = sum(map(sum, per_day)), sum(map(len, per_day))
        line(question, f"{hits} of {of}" if of else "—", bootstrap([(sum(d), len(d)) for d in per_day]) if enough and of else "")
    quiet = [j for label, j, _ in rows if label["where"] is None]
    faults = [f for _, j, _ in rows for f in j["faults"]]
    eligible, judged = sum(j["eligible_minutes"] for _, j, _ in rows), sum(j["judged_minutes"] for _, j, _ in rows)
    line("Independent base days (date and seed)", len(base))
    line("Seeds", len({seed for _, seed in base}))
    line("Scenarios", len(rows))
    line("Days without a fault", len(quiet))
    line("Eligible minutes, of all points", eligible)
    line("Judged share of them", f"{100 * judged / eligible:.1f} %" if eligible else "—")
    share("Days without a fault that stayed quiet", lambda j: [] if j["faults"] else [j["verdict"] == "quiet"])
    share("Of the days without a fault with at least 90 % judged, those that stayed quiet", lambda j: [] if j["faults"] or j["coverage"] < 0.9 else [j["verdict"] == "quiet"])
    judgeable = [j for j in quiet if j["judged_minutes"]]
    count = sum(j["false_alarms"] for j in judgeable)
    line("False alarms per eligible day without a fault", f"{count / len(judgeable):.2f} ({count} events on {len(judgeable)} days)" if judgeable else "no such day, so no rate")
    line("False alarms on all days, also before a fault began", f"{sum(j['false_alarms'] for _, j, _ in rows)} events on {len(rows)} days")
    line("False diagnoses: a cause named that no matched event supports", f"{sum(j['false_diagnoses'] for _, j, _ in rows)} on {len(rows)} days")
    line("Faults that no recorded value shows, not counted below", sum(not f["observable"] for f in faults))
    seen = lambda j: [f for f in j["faults"] if f["observable"]]
    share("Faults noticed on the same day", lambda j: [f["detected"] for f in seen(j)])
    share("Faults noticed, when those that no recorded value shows count as missed", lambda j: [f["detected"] for f in j["faults"]])
    share("Faults missed", lambda j: [not f["detected"] for f in seen(j)])
    share("Right cause and no other", lambda j: [f["verdict"] == "right cause" for f in seen(j) if f["cause_known"]])
    share("Faults with no cause named", lambda j: [f["verdict"] in ("abstained", "no answer") for f in seen(j) if f["cause_known"]])
    share("Wrong cause named", lambda j: [f["verdict"] in ("wrong cause", "right cause and others") for f in seen(j)])
    share("No cause named where none could be known", lambda j: [f["verdict"] == "abstained" for f in seen(j) if not f["cause_known"]])
    line("Online detection delay after the start of the fault, minutes: median, 90th percentile, largest", spread([f["from_start_min"] for f in faults if f["detected"]]))
    line("Online detection delay after the true values had visibly moved, minutes: the same", spread([f["delay_min"] for f in faults if f["detected"]]))
    line("Diagnosis at the end of the day, minutes: median, 90th percentile, largest", spread([f["diagnosis_min"] for f in faults if f["diagnosis_min"] is not None]))
    out += ["", "| Day | Where | Size | Outdoor °C | Events | False alarms | Delay after visible, min | Diagnosis, min | Result | Named | Least coverage |", "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | --- | --- | ---: |"]
    for label, j, answer in rows:
        out.append(f"| {label['kind']} | {label['where'] or 'no fault'} | {label['size'] if label['size'] is not None else ''} | {label['outdoor'][0]} to {label['outdoor'][1]} | {len(answer['events'])} | {j['false_alarms']} | {j['delay_min'] if j['delay_min'] is not None else ''} | {j['diagnosis_min'] if j['diagnosis_min'] is not None else ''} | {j['verdict']} | {', '.join(j['named'])} | {j['coverage']} |")
    steady = [m for m in next(iter(normal["points"].values()))["parts"] if not m.startswith("change")]
    out += ["", "## Limits learned from the reference days", "", "Modes of operation after the first half hour, and the outdoor temperature they were seen at:", "", *(f"{i}. {v[0]:.0f} to {v[1]:.0f} °C, `{m}`" for i, m in enumerate(steady, 1) for v in [next(iter(normal["points"].values()))["parts"][m]["outdoor"]]), "",
            "| Point | " + " | ".join(f"Mode {i}" for i in range(1, len(steady) + 1)) + " | Longest time without change |", "| --- |" + " ---: |" * (len(steady) + 1)]
    for n, v in normal["points"].items():
        out.append(f"| {n} | " + " | ".join(f"{v['parts'][k]['usual']:.3f} ± {v['parts'][k]['limit']:.3f}" if k in v["parts"] else "—" for k in steady) + f" | {v['longest_still']} min |")
    return "\n".join(out) + "\n\nNo answer: something was noticed, but no diagnosis of the matched event gives the true cause, also not as a possible one. A negative delay: the alarm came before the true values had moved by the amount that counts as visible.\n\nThe size is degrees for a bias, degrees per hour for a drift, minutes for a clock, m³/s for a flow, a factor for a load and the capacity factor that is left for a coil. A sensor fault changes only the recording: the controller of the made building reads another, sound sensor. A fault in the sensor that the controller uses looks different and is named by no rule; one such day is among [the harder ones](RESULTS_HARD.md). The delay counts to the arrival of the last reading that was needed for the matched event. A diagnosis reads the whole day and is made when its last reading has arrived. Limits are in the units of the model.\n"


if __name__ == "__main__":
    main()
