"""Compare the answers of run_detector.py with the labels, after checking that neither was changed.

  python energyplus-twin/examples/benchmark/grade.py FOLDER [--out DIR] [--write REPORT.md]

The hashes in index.json fix the labels and frozen.json fixes the code, the model and the limits. Only when both fit are the labels opened.
README.md says how an answer is judged.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import statistics
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "diagnosis")]

import evaluate  # noqa: E402
import run_detector  # noqa: E402

LEAST_DAYS = evaluate.LEAST_DAYS  # independent base days before an interval means anything
DRAWS = 2000
at = dt.datetime.fromisoformat


class Refused(SystemExit):
    pass


def check(folder: Path, out: Path, split: str, build: Callable[[], Mapping[str, Any]] = run_detector.energyplus) -> tuple[dict, dict, dict, list[str]]:
    """Index, frozen and answers, after every hash that can be checked without opening the labels, and then the labels themselves."""
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    sealed = index.get("sealed_sha256") or index.get("sealed") or {}
    for name in ("labels.json", "manifest.json"):
        if name not in sealed:
            raise Refused(f"index.json has no hash of sealed/{name}")
        if run_detector.sha256(folder / "sealed" / name) != sealed[name]:
            raise Refused(f"sealed/{name} is not the file that index.json was written for")
    frozen = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    answers = json.loads((out / "answers.json").read_text(encoding="utf-8"))
    if answers["frozen_sha256"] != run_detector.sha256(out / "frozen.json"):
        raise Refused("answers.json was written under another frozen.json")
    if answers["split"] != split:
        raise Refused(f"answers.json holds the {answers['split']} split, not the {split} one")
    notes = []
    changed = [p.name for p in run_detector.CODE if frozen["files"].get(p.name) != run_detector.sha256(p)]
    try:
        if dict(build()) != frozen["energyplus"]:
            changed.append("EnergyPlus")
    except (OSError, SystemExit, RuntimeError, ValueError):
        notes.append("The EnergyPlus build was not checked: no EnergyPlus here.")
    if changed:
        raise Refused(f"these are not the ones in frozen.json: {', '.join(changed)}")
    recordings = {**frozen["reference"], **{n: a["recording_sha256"] for n, a in answers["days"].items()}}
    moved = sorted(n for n, sha in recordings.items() if run_detector.sha256(folder / "recordings" / f"{n}.jsonl") != sha)
    if moved:
        raise Refused(f"recordings changed since they were judged: {', '.join(moved[:5])}")
    want = sorted(d["name"] for d in index["days"] if d["split"] == split)
    if want != sorted(answers["days"]):
        raise Refused(f"answers.json has {len(answers['days'])} days and index.json {len(want)} of the {split} split")
    labels = json.loads((folder / "sealed" / "labels.json").read_text(encoding="utf-8"))
    if missing := [n for n in want if n not in labels]:
        raise Refused(f"no label for {', '.join(missing[:5])}")
    return index, frozen, {**answers, "labels": {n: labels[n] for n in want}}, notes


def faults_of(name: str, label: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The faults of one day in the form that evaluate.judge reads. A missing required field is an error.

    alike: the causes that give the same recording as this fault. The other true causes of the day are not among them.
    """
    try:
        for key in ("season", "kind", "faults"):
            label[key]
        base_of(label)
        true = {f["cause"] for f in label["faults"]}
        together = label.get("causes_not_told_apart") or []
        out = []
        for f in label["faults"]:
            first = f.get("visible") or f.get("first_observable") or {}
            seen = [t for t in first.values() if t] if isinstance(first, Mapping) else []
            alike = list(f["alike"]) if f.get("alike") is not None else [c for c in ([f["cause"]] if together else []) + [c for c in together if c not in true and c != "no fault"]]
            out.append({"cause": f["cause"], "affects": f["affects"] if "affects" in f else f["affected"], "onset": f["onset"], "observable": f["observable"], "visible": f.get("first_visible") or (min(seen, key=at) if seen else None),
                        "possible": f["cause"] or next(iter(alike), None), "alike": alike, "where": f.get("where") or label.get("where"), "size": f.get("size", label.get("size")), "kind": f.get("kind") or label["kind"]})
    except (KeyError, TypeError) as exc:
        raise Refused(f"the label of {name} has no usable {exc}") from exc
    if not out and label.get("where"):
        raise Refused(f"the label of {name} says {label['where']} and lists no fault")
    return out


def base_of(label: Mapping[str, Any]) -> str:
    return str(label["base_day"] if "base_day" in label else label["base"])


def same_event(e: Mapping[str, Any], other: Mapping[str, Any], targets: list[str], others: list[str]) -> bool:
    """The same point, kind and direction, over overlapping periods of the two days."""
    if (e["point"], e["kind"], e["sign"]) != (other["point"], other["kind"], other["sign"]):
        return False
    return at(targets[e["from"]]) <= at(others[other["end"]]) and at(others[other["from"]]) <= at(targets[e["end"]])


def score(labels: Mapping[str, Mapping], answers: Mapping[str, Mapping]) -> list[dict[str, Any]]:
    """One row for each day."""
    rows = []
    for name in sorted(answers):
        label, answer = labels[name], answers[name]
        faults, targets = faults_of(name, label), answer["targets"]
        causes = answer["diagnosis"]["causes"]

        def judged(events: list) -> dict[str, Any]:
            return evaluate.judge({"faults": faults, "where": label.get("where")}, {"events": events, "causes": causes, "judged": {p: answer["judged"].get(p, 0.0) for p in answer["points"]}}, targets)
        events = answer["events"]
        base = judged(events)
        matched = {r["event_id"] for r in base["faults"] if r["event_id"]}
        false = [e for e in events if judged([e])["false_alarms"]]
        twin_name = label.get("matched_healthy") or label.get("twin")
        twin = answers.get(twin_name) if twin_name and twin_name != name else None
        shared = {e["id"] for e in events if twin and any(same_event(e, o, targets, twin["targets"]) for o in twin["events"])}
        alone = judged([e for e in events if e["id"] not in shared]) if twin else None
        named = [c for c in causes if c["cause"]]
        supported: list[int] = []  # places in named that a matched event carries
        results = []
        for f, r in zip(faults, base["faults"]):
            e = next((x for x in events if x["id"] == r["event_id"]), None)
            own = [c for c in causes if e and e["id"] in c["event_ids"] and set(e["point"].split(", ")) & set(c["points"])]
            says = sorted({c["cause"] for c in own if c["cause"]})
            unknowable = f["cause"] is None or len(f["alike"]) > 1
            supported += [i for i, c in enumerate(named) if any(c is x for x in own) and c["cause"] == f["cause"]]
            if not f["observable"]:
                verdict = "unobservable"
            elif e is None:
                verdict = "missed"
            elif says and f["cause"] in says:
                verdict = "right cause" if says == [f["cause"]] else "right cause and others"
            elif says:
                verdict = "wrong cause"
            elif not own:
                verdict = "no answer"
            else:
                verdict = "right abstention" if unknowable else "abstained"
            since = max(f["visible"] or f["onset"], targets[0], key=at)  # nothing is judged in the lead-in
            results.append({**f, "verdict": verdict, "says": says, "unknowable": unknowable, "detected": e is not None, "event": e,
                            "delay_min": round((at(e["alarm_at"]) - at(since)).total_seconds() / 60) if e else None,
                            "alone": bool(alone["faults"][len(results)]["detected"]) if alone else None})
        unsupported = [c for i, c in enumerate(named) if i not in supported]
        eligible = len(answer["points"]) * len(targets)
        rows.append({"name": name, "base": base_of(label), "season": str(label["season"]), "kind": str(label["kind"]), "nuisance": bool(label.get("nuisance")), "healthy": not faults and not label.get("where"),
                     "faults": results, "events": events, "false": false, "matched": matched, "further": len(events) - len(false) - len(matched), "shared_matched": len(matched & shared), "shared_false": [e for e in false if e["id"] in shared],
                     "twin": bool(twin), "named": named, "unsupported": unsupported, "hours": len(targets) / 60, "eligible": eligible, "judged": sum(answer["judged"].get(p, 0.0) * len(targets) for p in answer["points"])})
    return rows


# --- numbers -------------------------------------------------------------------------------------
def interval(pairs: list[tuple[float, float]], percent: bool = True) -> str:
    """95 % percentile bootstrap of sum(hits) / sum(of), drawing whole base days. A dash below LEAST_DAYS base days."""
    if len(pairs) < LEAST_DAYS:
        return "—"
    rng, shares = random.Random(0), []
    for _ in range(DRAWS):
        picked = rng.choices(pairs, k=len(pairs))
        if of := sum(n for _, n in picked):
            shares.append(sum(h for h, _ in picked) / of)
    shares.sort()
    low, high = shares[int(0.025 * (len(shares) - 1))], shares[math.ceil(0.975 * (len(shares) - 1))]
    return f"{100 * low:.0f} to {100 * high:.0f} %" if percent else f"{low:.2f} to {high:.2f}"


def per_base(rows: list[Mapping], pick: Callable[[Mapping], tuple[float, float]]) -> list[tuple[float, float]]:
    """(hits, of) of each base day that has any, in a fixed order."""
    total: dict[str, list[float]] = {}
    for r in rows:
        hits, of = pick(r)
        t = total.setdefault(r["base"], [0.0, 0.0])
        t[0] += hits
        t[1] += of
    return [(h, n) for _, (h, n) in sorted(total.items()) if n]


def share(rows: list[Mapping], pick: Callable[[Mapping], tuple[float, float]]) -> tuple[str, str, int]:
    pairs = per_base(rows, pick)
    hits, of = (sum(p[i] for p in pairs) for i in (0, 1))
    return (f"{hits:g} of {of:g} ({100 * hits / of:.0f} %)" if of else "0 of 0"), interval(pairs), len(pairs)


def of_faults(keep: Callable[[Mapping], bool], hit: Callable[[Mapping], bool]) -> Callable[[Mapping], tuple[int, int]]:
    def pick(row: Mapping) -> tuple[int, int]:
        chosen = [f for f in row["faults"] if keep(f)]
        return sum(bool(hit(f)) for f in chosen), len(chosen)
    return pick


seen = lambda f: bool(f["observable"])
detected = lambda f: f["detected"]


def blamed(row: Mapping[str, Any], fault: Mapping[str, Any]) -> bool:
    """Whether a cause that no matched event supports was named for this fault: it is its own cause, or is drawn from a point that it moves. A name for another fault of the day does not count."""
    return any(c["cause"] == fault["cause"] or set(c["points"]) & set(fault["affects"]) for c in row["unsupported"])


def table(head: list[str], lines: list[list[Any]]) -> list[str]:
    cell = lambda v: str(v).replace("|", "/")
    return ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |", *("| " + " | ".join(map(cell, x)) + " |" for x in lines)]


def delays(rows: list[Mapping]) -> str:
    values = [f["delay_min"] for r in rows for f in r["faults"] if f["detected"]]
    bases = {r["base"] for r in rows if any(f["detected"] for f in r["faults"])}
    return f"{evaluate.spread(values)} ({len(values)} detected faults, {len(bases)} base days)"


def falsely(rows: list[Mapping]) -> tuple[str, str, int]:
    """False alarms on healthy days of which at least one minute was judged."""
    pairs = per_base([r for r in rows if r["judged"]], lambda r: (len(r["false"]), 1))
    events, days = (sum(p[i] for p in pairs) for i in (0, 1))
    return (f"{events / days:.2f} ({events:g} events on {days:g} days)" if days else "no eligible day"), interval(pairs, percent=False), len(pairs)


def group_table(rows: list[Mapping], title: str, key: Callable[[Mapping, Mapping], Any]) -> list[str]:
    """Results of the faults that share a value of key(row, fault)."""
    groups = sorted({str(key(r, f)) for r in rows for f in r["faults"]})
    out = []
    for g in groups:
        sub = [{**r, "faults": [f for f in r["faults"] if str(key(r, f)) == g]} for r in rows]
        sub = [r for r in sub if r["faults"]]
        found, span, bases = share(sub, of_faults(seen, detected))
        out.append([g, sum(len(r["faults"]) for r in sub), found, span, share(sub, of_faults(seen, lambda f: f["verdict"] == "right cause"))[0], share(sub, of_faults(seen, lambda f: f["verdict"] in ("wrong cause", "right cause and others")))[0],
                    sum(not seen(f) for r in sub for f in r["faults"]), delays(sub), bases])
    return [f"## By {title}", "", *table([title.capitalize(), "Faults", "Noticed", "95 %", "Right cause only", "Wrong cause", "Unobservable", "Delay, min: median, p90, max", "Base days"], out), ""]


def report(rows: list[Mapping], frozen: Mapping[str, Any], online: Mapping[str, Any] | None, split: str, notes: list[str] = []) -> str:
    bases = {r["base"] for r in rows}
    out = ["# Benchmark of the fault detector", "", "Written by `grade.py`. **Everything here is synthetic.** These numbers are no promise for a real building. [README.md](README.md) says how an answer is judged.", "",
           f"{len(rows)} {split} days on {len(bases)} base days. Code of git revision {frozen.get('git_revision') or 'unknown'}, EnergyPlus {frozen['energyplus'].get('version')} ({frozen['energyplus'].get('build')}), limits of {len(frozen['reference'])} reference days, frozen {frozen.get('frozen_at', '')}.",
           f"95 % intervals are a percentile bootstrap over base days ({DRAWS} draws, fixed seed), given only where at least {LEAST_DAYS} base days contribute." + "".join(f" {n}" for n in notes), ""]
    lines: list[list[Any]] = []

    def line(question: str, value: tuple[str, str, int]) -> None:
        lines.append([question, *value])

    def count(question: str, value: Any, subset: list[Mapping]) -> None:
        lines.append([question, value, "—", len({r["base"] for r in subset})])
    faults = [f for r in rows for f in r["faults"]]
    healthy = [r for r in rows if r["healthy"] and not r["nuisance"]]
    nuisance = [r for r in rows if r["healthy"] and r["nuisance"]]
    count("Eligible hours of all days (days x 24 h)", f"{sum(r['hours'] for r in rows):g} h on {len(rows)} days", rows)
    share_judged, span, n = share(rows, lambda r: (r["judged"] / 60, r["eligible"] / 60))
    line("Judged share of the eligible point-hours", (share_judged, span, n))
    line("False alarms per eligible healthy day", falsely(healthy))
    line("False alarms per eligible nuisance day", falsely(nuisance))
    line("Healthy days without any event", share(healthy, lambda r: (not r["events"], 1) if r["judged"] else (0, 0)))
    line("Nuisance days without any event", share(nuisance, lambda r: (not r["events"], 1) if r["judged"] else (0, 0)))
    count("False alarms on all days, also before an onset", f"{sum(len(r['false']) for r in rows)} events on {len(rows)} days", rows)
    count("Observable faults", sum(map(seen, faults)), [r for r in rows if any(map(seen, r["faults"]))])
    line("Recall: observable faults noticed", share(rows, of_faults(seen, detected)))
    line("Missed observable faults", share(rows, of_faults(seen, lambda f: not f["detected"])))
    count("Unobservable faults (no recorded value shows them)", sum(not seen(f) for f in faults), [r for r in rows if not all(map(seen, r["faults"]))])
    for what, some in (("on days without an observable fault", False), ("on days that have an observable fault as well", True)):
        line(f"Unobservable faults for which no cause was named, {what}", share([r for r in rows if any(map(seen, r["faults"])) == some], lambda r: (sum(not seen(f) and not f["says"] and not blamed(r, f) for f in r["faults"]), sum(not seen(f) for f in r["faults"]))))
    line("Recall when unobservable faults count as missed", share(rows, of_faults(lambda f: True, detected)))
    line("Precision of events: matched / (matched + false alarms)", share(rows, lambda r: (len(r["matched"]), len(r["matched"]) + len(r["false"]))))
    count("Further events of a fault already matched (neither right nor false)", sum(r["further"] for r in rows), [r for r in rows if r["further"]])
    line("First events of a fault among all events (further events counted as well)", share(rows, lambda r: (len(r["matched"]), len(r["events"]))))
    line("Precision of named causes: named causes that are the true cause of the matched fault. Says nothing about faults without a named cause", share(rows, lambda r: (len(r["named"]) - len(r["unsupported"]), len(r["named"]))))
    line("Right cause and no other", share(rows, of_faults(seen, lambda f: f["verdict"] == "right cause")))
    line("Right cause together with others", share(rows, of_faults(seen, lambda f: f["verdict"] == "right cause and others")))
    line("Wrong cause named", share(rows, of_faults(seen, lambda f: f["verdict"] == "wrong cause")))
    line("Right abstention: observable faults whose cause could not be known, noticed and no cause named", share(rows, of_faults(lambda f: seen(f) and f["unknowable"], lambda f: f["verdict"] == "right abstention")))
    line("Abstained although one cause could be known (of the observable faults with one)", share(rows, of_faults(lambda f: seen(f) and not f["unknowable"], lambda f: f["verdict"] == "abstained")))
    line("Noticed, and no diagnosis of the matched event", share(rows, of_faults(seen, lambda f: f["verdict"] == "no answer")))
    line("Named although other causes look the same (of the unknowable ones noticed)", share(rows, of_faults(lambda f: f["detected"] and f["unknowable"], lambda f: bool(f["says"]))))
    count("Delay from the first observable minute to the arrival of the alarm, min: median, p90, max", delays(rows), [r for r in rows if any(map(detected, r["faults"]))])
    out += ["## Results", "", *table(["Question", "Answer", "95 % interval", "Base days"], lines), ""]

    right, named = sum(f["verdict"] == "right cause" for f in faults if seen(f)), sum(len(r["named"]) for r in rows)
    matched, false, further = (sum(n(r) for r in rows) for n in (lambda r: len(r["matched"]), lambda r: len(r["false"]), lambda r: r["further"]))
    out += [f"**How to read this.** An operator would have seen {matched + false + further} events: {matched} first events of a fault, {further} further events of faults that had one already, and {false} false alarms. "
            f"The precision of events leaves the {further} out. {named} causes were named, and of all {sum(map(seen, faults))} observable faults {right} got the right cause and no other.", ""]

    paired = [r for r in rows if r["twin"]]
    out += ["## Matched pairs", "", "An event that the healthy twin of the same day raises as well (same point, kind and direction, overlapping periods) is no evidence for the fault.", "",
            *table(["Question", "Answer", "95 % interval", "Base days"], [
                ["Recall, faults of days with a twin", *share(paired, of_faults(seen, detected))],
                ["Recall without the events the twin raises too", *share(paired, of_faults(seen, lambda f: f["alone"]))],
                ["Matched events that the twin raises too", *share(paired, lambda r: (r["shared_matched"], len(r["matched"])))],
                ["False alarms of these days that the twin raises too", *share(paired, lambda r: (len(r["shared_false"]), len(r["false"])))]]),
            "", f"{sum(bool(r['faults']) and not r['twin'] for r in rows)} days with faults have no twin among the judged days.", ""]

    out += group_table(rows, "season", lambda r, f: r["season"])
    out += group_table(rows, "kind of day", lambda r, f: r["kind"])
    out += group_table(rows, "fault", lambda r, f: f["kind"])
    out += group_table(rows, "size", lambda r, f: f"{f['kind']}: {abs(f['size']):g}" if isinstance(f["size"], (int, float)) else "not stated" if f["size"] is None else f"{f['kind']}: {f['size']}")
    out += group_table(rows, "place", lambda r, f: f["where"])
    out += ["## Healthy and nuisance days by season", "", *table(["Season", "Healthy: false alarms per day", "95 %", "Base days", "Nuisance: false alarms per day", "95 %", "Base days"],
            [[s, *falsely([r for r in healthy if r["season"] == s]), *falsely([r for r in nuisance if r["season"] == s])] for s in sorted({r["season"] for r in rows})]), ""]

    out += ["## Healthy and nuisance days by kind", "", *table(["Kind", "Days", "False alarms per eligible day", "95 %", "Base days"],
            [[k, sum(r["kind"] == k for r in healthy + nuisance), *falsely([r for r in healthy + nuisance if r["kind"] == k])] for k in sorted({r["kind"] for r in healthy + nuisance})]), ""]

    def listing(title: str, head: list[str], items: list[list[Any]]) -> None:
        out.extend([f"## {title} ({len(items)})", "", *(table(head, items) if items else ["None."]), ""])
    where = lambda r: [r["name"], r["base"], r["season"], r["kind"]]
    head = ["Day", "Base day", "Season", "Kind"]
    listing("Missed faults", [*head, "Cause", "Size", "Onset", "First observable", "Affected"], [[*where(r), f["cause"], f["size"], f["onset"], f["visible"], ", ".join(f["affects"])] for r in rows for f in r["faults"] if f["verdict"] == "missed"])
    listing("Unobservable faults", [*head, "Cause", "Size", "Onset"], [[*where(r), f["cause"], f["size"], f["onset"]] for r in rows for f in r["faults"] if not seen(f)])
    listing("Wrong causes", [*head, "True cause", "Named", "Alike", "Event"], [[*where(r), f["cause"], ", ".join(f["says"]), ", ".join(f["alike"]), f["event"]["id"]] for r in rows for f in r["faults"] if f["verdict"] in ("wrong cause", "right cause and others")])
    listing("Causes named that no matched event supports", [*head, "Named", "Points"], [[*where(r), c["cause"], ", ".join(c["points"])] for r in rows for c in r["unsupported"]])
    listing("False alarms", [*head, "Point", "Event", "Onset estimate", "Arrived", "Also on the twin"],
            [[*where(r), e["point"], e["kind"], e["onset_estimate"], e["arrived_at"], "yes" if e in r["shared_false"] else "no" if r["twin"] else "no twin"] for r in rows for e in r["false"]])
    out += ["## Online check", ""]
    if online:
        out += [f"{online['cuts']} times cut on {len(online['days'])} days: {online['events_compared']} events said by the cut, compared between the whole recording, the recording cut there, and the recording with every later value replaced by nonsense. **{len(online['violations'])} differences.**", ""]
        if online["violations"]:
            out += [*table(["Day", "Time", "Between", "Only in the first", "Only in the second"], [[v["name"], v["t"], v["between"], *(", ".join(e["id"] for e in x) for k, x in v.items() if k.startswith("only_"))] for v in online["violations"]]), ""]
    else:
        out += ["Not run.", ""]
    steady = sorted({m for v in frozen["limits"]["points"].values() for m in v["parts"] if not m.startswith("change")})
    out += ["## Limits learned from the reference days", "", f"One set for all seasons; the detector separates them by mode of operation and outdoor temperature. {len(steady)} steady modes:", "",
            *(f"{i}. `{m}`" for i, m in enumerate(steady, 1))]
    return "\n".join(out) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, help="where run_detector.py wrote; the folder itself when left out")
    p.add_argument("--write", type=Path)
    p.add_argument("--split", default="graded", choices=("graded", "development"))
    a = p.parse_args()
    _, frozen, answers, notes = check(a.folder, a.out or a.folder, a.split)
    text = report(score(answers["labels"], answers["days"]), frozen, answers["online_check"], a.split, notes)
    if a.write:
        a.write.write_text(text, encoding="utf-8", newline="\n")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
