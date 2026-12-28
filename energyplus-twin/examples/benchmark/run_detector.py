"""Run the detector on the recordings of a benchmark folder, without ever seeing what was done to them.

  python energyplus-twin/examples/benchmark/run_detector.py FOLDER [--out DIR]

1. The reference days give the limits, and `frozen.json` records them with the hashes of the code, the model and EnergyPlus.
2. Each graded recording is forecast and judged with those limits, and `answers.json` holds the events and the diagnosis of each day.
3. A sample of days is run again with everything after a time t removed, and replaced by nonsense: what was said by t must not change.
This program reads `index.json` and `recordings/`, and nothing else of the folder. It can be started again after an interruption.
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import hashlib
import json
import os
import random
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Mapping

HERE = Path(__file__).resolve()
TWIN = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "forecast"), str(TWIN)]

import generate  # noqa: E402
import synthetic  # noqa: E402
from twin_server import detect, forecast, telemetry  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

SAMPLE, CUTS = 12, 3  # days and times of the online check
CODE = [*(TWIN / "twin_server" / n for n in ("detect.py", "forecast.py", "telemetry.py", "airside.py")), HERE, HERE.parents[1] / "forecast" / "synthetic.py", synthetic.MODEL]
TARGETS = [n for n, (kind, twin, *_) in synthetic.POINTS.items() if kind != "command" and not twin.startswith("weather.")]
FIXED = ("id", "point", "kind", "sign", "limit", "from", "alarm", "alarm_at")  # what an event says when it is raised

Job = tuple[str, str]  # path of a recording, its date


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path: Path, doc: Any) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(part, path)


def energyplus() -> dict[str, Any]:
    return EnergyPlusAdapter().build()


def hashes(build: Callable[[], Mapping[str, Any]] = energyplus) -> dict[str, Any]:
    """What an answer depends on, apart from the recordings."""
    return {"files": {p.name: sha256(p) for p in CODE}, "energyplus": dict(build())}


def revision() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=TWIN, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def times_of(split: str) -> dict[str, int]:
    """Lead-in, first minute after midnight and length of the days that generate.py makes for a split, its reference days too."""
    return generate.SHORT if split == "development" else generate.FULL


def look(job: Job, times: Mapping[str, int] = generate.FULL) -> dict[str, Any]:
    """Forecast one recording with the model that nobody changed. This function gets the recording and its date and nothing else."""
    path, day = job
    adapter = EnergyPlusAdapter()
    source = telemetry.FileSource(Path(path))
    kept: list[dict] = []
    f = forecast.Forecaster(adapter, synthetic.MODEL.read_text(encoding="utf-8"), adapter.weather(), source,
                            {"first_issue_at": (synthetic.window(day, 0)[1] + dt.timedelta(minutes=times["start"])).isoformat(), "lead_in_minutes": times["lead_in"], "intervals": times["minutes"], "targets": [n for n in TARGETS if n in source.header.points]})
    f.run(lambda k, record, _chain, _ms: kept.append(record))
    known = telemetry.Known(source.header, f.known.units)
    known.accept(telemetry.FileSource(Path(path)).poll(dt.datetime(2099, 1, 1, tzinfo=dt.timezone.utc)))
    return detect.day(kept, known, f.plan["bindings"])


def read_index(folder: Path) -> dict[str, list[dict[str, str]]]:
    days = json.loads((folder / "index.json").read_text(encoding="utf-8"))["days"]
    out: dict[str, list[dict[str, str]]] = {"reference": [], "graded": [], "development": []}
    for d in days:
        out[d["split"]].append({"name": d["name"], "day": d["day"][-5:]})  # MM-DD, also from a full date
    return out


def forecasts(jobs: Mapping[str, Job], out: Path, frozen: Mapping[str, Any], workers: int, see: Callable[[Job], dict]) -> dict[str, dict]:
    """The minutes of every job. Each is stored when it is done, and used again only for the same recording, code, model and EnergyPlus."""
    cache = out / "days"
    cache.mkdir(parents=True, exist_ok=True)
    done, todo = {}, {}
    for key, (path, day) in jobs.items():
        mark = hashlib.sha256(json.dumps([frozen, sha256(path), day], sort_keys=True).encode()).hexdigest()
        stored = cache / f"{key}.json"
        if stored.is_file() and (doc := json.loads(stored.read_text(encoding="utf-8")))["mark"] == mark:
            done[key] = doc["day"]
        else:
            todo[key] = mark

    def keep(key: str, result: dict) -> None:
        write_json(cache / f"{key}.json", {"mark": todo[key], "day": result})
        done[key] = result
        print(f"  {len(done)} of {len(jobs)}", flush=True)
    if workers < 1:
        for key in todo:
            keep(key, see(jobs[key]))
    elif todo:
        with ProcessPoolExecutor(workers) as pool:
            waiting = {pool.submit(see, jobs[key]): key for key in todo}
            for f in as_completed(waiting):
                keep(waiting[f], f.result())
    return done


def ledger(d: Mapping[str, Any], found: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each event as it was said: when it began, what had arrived, and which other points had an alarm by then."""
    at = dt.datetime.fromisoformat
    out = []
    for e in found["events"]:
        seen = sorted({p for o in found["events"] if at(o["alarm_at"]) <= at(e["alarm_at"]) for p in o["point"].split(", ")} - set(e["point"].split(", ")))
        out.append({**e, "onset_estimate": d["targets"][e["from"]], "issue_cutoff": forecast.iso(at(d["targets"][e["alarm"]]) - forecast.STEP), "alarm_minute": d["targets"][e["alarm"]], "arrived_at": e["alarm_at"], "witnesses": seen})
    return out


def answer(d: Mapping[str, Any], normal: Mapping[str, Any]) -> dict[str, Any]:
    found = detect.detect(d, normal)
    last = max(dt.datetime.fromisoformat(t) for t in [d["targets"][-1], *(a for p in d["points"].values() for a in p.get("arrived", ()) if a)]).isoformat()
    return {"targets": d["targets"], "points": sorted(d["points"]), "judged": found["judged"], "events": ledger(d, found), "diagnosis": {"decided_at": last, "causes": detect.retrospective_diagnosis(d, found)}}


def freeze(folder: Path, out: Path, index: Mapping[str, list], now: Mapping[str, Any], workers: int, see: Callable[[Job], dict]) -> dict[str, Any]:
    """The limits of the reference days, written before any graded day is looked at. A frozen run is never changed."""
    reference = {d["name"]: sha256(folder / "recordings" / f"{d['name']}.jsonl") for d in index["reference"]}
    path = out / "frozen.json"
    if path.is_file():
        old = json.loads(path.read_text(encoding="utf-8"))
        differs = sorted(n for n in {*old["files"], *now["files"]} if old["files"].get(n) != now["files"].get(n))
        differs += [what for what, key, value in (("energyplus", "energyplus", now["energyplus"]), ("the times of the days", "times", now["times"]), ("reference recordings", "reference", reference)) if old[key] != value]
        if differs:
            raise SystemExit(f"{path} was frozen with other hashes of: {', '.join(differs)}. Nothing was run. Use another --out folder for another version.")
        return old
    if (out / "answers.json").is_file():
        raise SystemExit(f"{out} has answers and no frozen.json. Nothing was run.")
    days = forecasts({d["name"]: (str(folder / "recordings" / f"{d['name']}.jsonl"), d["day"]) for d in index["reference"]}, out, now, workers, see)
    doc = {**now, "git_revision": revision(), "frozen_at": forecast.iso(dt.datetime.now(dt.timezone.utc)), "reference": reference,
           "limits": detect.learn([days[d["name"]] for d in index["reference"]])}
    write_json(path, doc)
    return doc


# --- the online property ------------------------------------------------------------------------
def later_changed(text: str, t: dt.datetime, nonsense: int | None) -> str:
    """The recording with every reading that arrives after t left out, or with its value drawn from nothing when a seed is given."""
    header_doc, rows, _ = telemetry.parse_lines(text)
    header, rng, out = telemetry.Header(header_doc), random.Random(nonsense), [header_doc]
    for row in rows:
        try:
            late = telemetry.read_row(row, header)["receipt"] > t
        except (ValueError, TypeError):  # refused by every reader, so it is left as it is
            late = False
        if not late:
            out.append(row)
        elif nonsense is not None:
            out.append({**row, "value": round(rng.uniform(-1000, 1000), 3)})
    return "\n".join(json.dumps(x) for x in out) + "\n"


def said_by(found: list[Mapping[str, Any]], t: dt.datetime) -> list[dict[str, Any]]:
    return sorted(({k: e[k] for k in FIXED} for e in found if dt.datetime.fromisoformat(e["alarm_at"]) <= t), key=lambda e: e["id"])


def cut_times(name: str, d: Mapping[str, Any], events: list[Mapping[str, Any]], count: int) -> list[dt.datetime]:
    """The arrival of some alarms, where a change would show first, and times drawn from the day."""
    rng = random.Random(name)
    out = [dt.datetime.fromisoformat(e["alarm_at"]) for e in rng.sample(events, min(len(events), count - 1))]
    while len(out) < count:
        t = dt.datetime.fromisoformat(d["targets"][rng.randrange(len(d["targets"]) // 6, len(d["targets"]))])
        if t not in out:
            out.append(t)
    return sorted(set(out))


def online_check(folder: Path, out: Path, graded: list[Mapping[str, str]], days: Mapping[str, dict], answers: Mapping[str, dict], frozen: Mapping[str, Any], now: Mapping[str, Any],
                 workers: int, see: Callable[[Job], dict], sample: int = SAMPLE, cuts: int = CUTS) -> dict[str, Any]:
    work = out / "online"
    work.mkdir(parents=True, exist_ok=True)
    picked = sorted(random.Random(0).sample(sorted(d["name"] for d in graded), min(sample, len(graded))))
    dates = {d["name"]: d["day"] for d in graded}
    jobs, plan = {}, []
    for name in picked:
        text = (folder / "recordings" / f"{name}.jsonl").read_text(encoding="utf-8")
        for i, t in enumerate(cut_times(name, days[name], answers[name]["events"], cuts)):
            plan.append((name, i, t))
            for variant, seed in (("cut", None), ("nonsense", i + 1)):
                path = work / f"{name}-{i}-{variant}.jsonl"
                path.write_text(later_changed(text, t, seed), encoding="utf-8", newline="\n")
                jobs[f"{name}-{i}-{variant}"] = (str(path), dates[name])
    again = forecasts(jobs, out, now, workers, see)
    violations, compared = [], 0
    for name, i, t in plan:
        runs = {"whole": said_by(answers[name]["events"], t), **{v: said_by(detect.detect(again[f"{name}-{i}-{v}"], frozen["limits"])["events"], t) for v in ("cut", "nonsense")}}
        compared += len(runs["cut"])
        for a, b in (("whole", "cut"), ("cut", "nonsense")):
            if runs[a] != runs[b]:
                violations.append({"name": name, "t": forecast.iso(t), "between": f"{a} and {b}", f"only_{a}": [e for e in runs[a] if e not in runs[b]], f"only_{b}": [e for e in runs[b] if e not in runs[a]]})
    for path, _ in jobs.values():
        Path(path).unlink()
    work.rmdir()
    return {"days": picked, "cuts": len(plan), "events_compared": compared, "violations": violations}


def run(folder: Path, out: Path | None = None, workers: int = 4, split: str = "graded", sample: int = SAMPLE, cuts: int = CUTS,
        see: Callable[[Job], dict] | None = None, build: Callable[[], Mapping[str, Any]] = energyplus) -> dict[str, Any]:
    out = out or folder
    out.mkdir(parents=True, exist_ok=True)
    index, now = read_index(folder), {**hashes(build), "times": times_of(split)}
    see = see or functools.partial(look, times=now["times"])
    if len(index["reference"]) < 2 or not index[split]:
        raise SystemExit(f"index.json needs at least two reference days and one {split} day")
    frozen = freeze(folder, out, index, now, workers, see)
    graded = index[split]
    days = forecasts({d["name"]: (str(folder / "recordings" / f"{d['name']}.jsonl"), d["day"]) for d in graded}, out, now, workers, see)
    answers = {d["name"]: {"recording_sha256": sha256(folder / "recordings" / f"{d['name']}.jsonl"), **answer(days[d["name"]], frozen["limits"])} for d in graded}
    doc = {"split": split, "frozen_sha256": sha256(out / "frozen.json"), "days": answers, "online_check": online_check(folder, out, graded, days, answers, frozen, now, workers, see, sample, cuts) if sample else None}
    write_json(out / "answers.json", doc)
    return doc


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, help="where frozen.json, answers.json and the stored forecasts go; the folder itself when left out")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--split", default="graded", choices=("graded", "development"))
    p.add_argument("--sample", type=int, default=SAMPLE, help="days of the online check; 0 leaves it out")
    p.add_argument("--cuts", type=int, default=CUTS)
    a = p.parse_args()
    began = time.time()
    doc = run(a.folder, a.out, a.workers, a.split, a.sample, a.cuts)
    check = doc["online_check"]
    print(f"{len(doc['days'])} days, {sum(len(d['events']) for d in doc['days'].values())} events" + (f"; online check: {check['cuts']} cuts of {len(check['days'])} days, {len(check['violations'])} differences" if check else "") + f"; {time.time() - began:.0f} s")


if __name__ == "__main__":
    main()
