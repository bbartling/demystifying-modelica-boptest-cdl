"""Lesson 12: compare a logged heating run with the twin, offline.

  python replay.py            # writes results/REPORT.md, results/summary.json and results/field_replay.png
  python replay.py --publish  # also refreshes the committed REPORT.md and images/field_replay.png

The script only reads files. It has no connection to a building, a BAS, BOPTEST or Normal Framework.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
LABS = HERE.parent
for folder in ("tutorial02", "tutorial03", "tutorial09"):
    sys.path.insert(0, str(LABS / folder))
from cdl_thermostat import HeatingThermostat  # noqa: E402
from thermostat_trace import sha256  # noqa: E402

DATA, RESULTS = HERE / "data", HERE / "results"
FIELD, TWIN, FMU_CALLS, MANIFEST = (DATA / n for n in ("field_log.csv", "twin_replay.csv", "fmu_calls.csv", "manifest.json"))
HOOK = LABS / "tutorial04" / "normal_hook.js"
REQUIRED = ("setpoint_c", "zone_c", "outdoor_c", "supply_c", "return_c", "flow_kg_s", "heat_w", "power_w", "pump_w")

MAX_LAG = 8              # intervals searched for a clock error
LAG_GAIN = 0.8           # a shifted log must cut the power residual below 80% before the clock is blamed
WEATHER_RMSE_K = 0.5
WATER_BALANCE = 0.10     # flow x cp x dT against the heat meter
MIN_STEADY = 4           # intervals of steady flow needed to check a window
BOUNDS = {"zone_offset_k": (-0.5, 0.5), "heat_gain": (0.9, 1.1)}
PRIOR = {"zone_offset_k": 0.0, "heat_gain": 1.0}


def load(path: Path) -> dict[str, np.ndarray]:
    """Read a trend file. An empty cell becomes NaN, never zero."""
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return {k: np.array([float(r[k]) if r[k] != "" else np.nan for r in rows]) for k in rows[0]}


def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


# ---------- Control replay: would the design sequence have made the same calls? ----------

def inputs(log: dict, manifest: dict | None = None) -> list[list[float]]:
    control = (manifest or load_manifest())["control"]
    return [[control["heat_setpoint_c"], control["cool_setpoint_c"], float(z)] for z in log["zone_c"]]


def python_calls(log: dict) -> list[tuple[bool, bool]]:
    stat = HeatingThermostat()
    return [stat.step(*row) for row in inputs(log)]


def js_calls(log: dict) -> list[tuple[bool, bool]] | None:
    node = shutil.which("node")
    if node is None:
        return None
    code = ("const t=require(process.argv[1]).createThermostat();"
            "console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0)).map((r)=>{"
            "const y=t.step(...r);return [y.heating,y.cooling]})))")
    done = subprocess.run([node, "-e", code, str(HOOK)], input=json.dumps(inputs(log)), capture_output=True,
                          text=True, check=True, timeout=60)
    return [tuple(x) for x in json.loads(done.stdout)]


def fmu_calls(log: dict) -> tuple[list[tuple[bool, bool]], str]:
    """Run the compiled CDL FMU. Needs FMPy and the FMU exported in Lesson 2."""
    from run_cosim import FMU_PATH, make_controller
    controller = make_controller(FMU_PATH, dt=900, mode="fmu")[0]
    with closing(controller):
        calls = [tuple(bool(x) for x in controller.advance(*row)) for row in inputs(log)]
        return calls, controller.description.guid


def switches(calls: np.ndarray, t: np.ndarray) -> list[tuple[float, bool]]:
    return [(float(t[i]), bool(calls[i])) for i in range(1, len(calls)) if calls[i] != calls[i - 1]]


def control_replay(log: dict) -> dict:
    if not np.all(np.isfinite(log["zone_c"])):
        raise ValueError("control replay needs a zone temperature in every interval")
    control = load_manifest()["control"]
    if control["fmu_source_sha256"] != sha256(LABS.parent / control["sequence"]) or control["fmu_log_sha256"] != sha256(FIELD):
        raise ValueError("fmu_calls.csv is out of date: run record_benchmark.py --fmu-only")
    fmu = load(FMU_CALLS)
    design = [(bool(h), bool(c)) for h, c in zip(fmu["heating"], fmu["cooling"])]
    js = js_calls(log)
    heat, bas, held = np.array([h for h, _ in design]), log["bas_heat_call"] > 0, log["override"] > 0
    differ = heat != bas
    return {
        "design": heat,
        "routes_agree": {"generated JavaScript": None if js is None else js == design,
                         "Python port": python_calls(log) == design},
        "intervals": len(bas), "override": int(held.sum()),
        "differ": int((differ & ~held).sum()), "differ_during_override": int((differ & held).sum()),
        "bas_switches": switches(bas, log["t_h"]), "design_switches": switches(heat, log["t_h"]),
    }


# ---------- Plant replay: same command, same weather, same intervals ----------

def rmse(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.sqrt(np.nanmean((a - b) ** 2)))


def replay_kind(log: dict, manifest: dict) -> str:
    """The twin must have received every logged command. If it could not, only the calls can be compared."""
    low, high = manifest["twin"]["setpoint_limits_c"]
    sp = log["setpoint_c"]
    return "plant" if bool(np.all(np.isfinite(sp) & (sp >= low) & (sp <= high))) else "supervisory only"


def clock_error(log: dict, twin: dict, use: np.ndarray) -> int:
    """Intervals by which the measurements trail the command log. 0 unless a shift explains the power clearly better."""
    n, base = len(use), rmse(log["power_w"][use], twin["power_w"][use])
    scores = {}
    for k in range(-MAX_LAG, MAX_LAG + 1):
        i = np.arange(n)[use]
        i = i[(i + k >= 0) & (i + k < n)]
        scores[k] = rmse(log["power_w"][i + k], twin["power_w"][i])
    best = min(scores, key=scores.get)
    return best if scores[best] < LAG_GAIN * base else 0


def steady_flow(log: dict) -> np.ndarray:
    on = log["pump_w"] > 0.95 * np.nanmax(log["pump_w"])
    steady = on.copy()
    steady[1:] &= on[:-1]
    steady[:-1] &= on[1:]
    steady[[0, -1]] = False
    return steady


def windows(log: dict, twin: dict, manifest: dict) -> tuple[list[dict], int]:
    """Judge the data before the equipment. Status: valid, no load or invalid."""
    t, step = log["t_h"], manifest["interval_s"] / 3600
    if len(t) != len(twin["t_h"]) or not np.allclose(t, twin["t_h"]) or not np.allclose(np.diff(t), step):
        raise ValueError("log and twin must cover the same regular intervals")
    start = manifest["periods_h"]["storage_unknown"][1]
    lag, steady = clock_error(log, twin, t >= start), steady_flow(log)
    water_w = log["flow_kg_s"] * manifest["fluid"]["cp_j_kgk"] * (log["supply_c"] - log["return_c"])
    out = []
    for a in np.arange(t[0], t[-1], manifest["window_h"]):
        w = (t >= a) & (t < a + manifest["window_h"])
        reasons = []
        if a < start:
            reasons.append("stored heat at the start is unknown")
        missing = [c for c in REQUIRED if not np.all(np.isfinite(log[c][w]))]
        if missing:
            reasons.append("missing " + ", ".join(missing))
        if lag:
            reasons.append(f"measurements and commands are {abs(lag) * step * 60:.0f} min apart")
        if rmse(log["outdoor_c"][w], twin["outdoor_c"][w]) > WEATHER_RMSE_K:
            reasons.append("weather does not match")
        s = w & steady & np.isfinite(water_w)
        ratio = float(water_w[s].sum() / log["heat_w"][s].sum()) if s.sum() >= MIN_STEADY else None
        if ratio is not None and abs(ratio - 1) > WATER_BALANCE:
            reasons.append("heat meter and flow x dT disagree")
        kwh = lambda x: float(np.sum(x[w]) * step / 1000)  # noqa: E731
        out.append({"start_h": float(a), "status": "invalid" if reasons else "valid" if ratio else "no load",
                    "reasons": reasons, "water_balance": ratio,
                    "heat_kwh": [kwh(log["heat_w"]), kwh(twin["heat_w"])],
                    "power_kwh": [kwh(log["power_w"]), kwh(twin["power_w"])],
                    "zone_mean_error_k": float(np.mean(log["zone_c"][w] - twin["zone_c"][w]))})
    return out, lag


def in_windows(t: np.ndarray, rows: list[dict], period: list[float], width: float) -> np.ndarray:
    use = np.zeros(len(t), bool)
    for r in rows:
        if r["status"] != "invalid" and period[0] <= r["start_h"] < period[1]:
            use |= (t >= r["start_h"]) & (t < r["start_h"] + width)
    return use


def corrected(twin: dict, p: dict) -> dict:
    return {"zone_c": twin["zone_c"] + p["zone_offset_k"], "heat_w": twin["heat_w"] * p["heat_gain"]}


def calibrate(log: dict, twin: dict, rows: list[dict], manifest: dict) -> dict:
    """Fit two small output corrections on one period and test them on another. The twin itself is not changed."""
    t, width, periods = log["t_h"], manifest["window_h"], manifest["periods_h"]
    fit, test = (in_windows(t, rows, periods[p], width) for p in ("fit", "evaluate"))
    if fit.sum() * manifest["interval_s"] < 12 * 3600 or test.sum() * manifest["interval_s"] < 12 * 3600:
        return {"decision": "not fitted: fewer than 12 usable hours in one of the periods", "prior": PRIOR}
    raw = {"zone_offset_k": float(np.mean(log["zone_c"][fit] - twin["zone_c"][fit])),
           "heat_gain": float(log["heat_w"][fit] @ twin["heat_w"][fit] / (twin["heat_w"][fit] @ twin["heat_w"][fit]))}
    fitted = {k: float(np.clip(v, *BOUNDS[k])) for k, v in raw.items()}
    score = {name: {c: rmse(log[c][test], corrected(twin, p)[c][test]) for c in ("zone_c", "heat_w")}
             for name, p in (("prior", PRIOR), ("fitted", fitted))}
    better = all(score["fitted"][c] < score["prior"][c] for c in score["prior"])
    good = better and fitted == raw
    return {"decision": "proposed for review" if good else "rejected: keep the prior", "prior": PRIOR, "fitted": fitted,
            "bounds": BOUNDS, "held_out_rmse": score}


def capacity(log: dict, rows: list[dict], manifest: dict) -> dict:
    """This lesson never passes or fails a heat pump. It lists what is still missing."""
    missing = [k.replace("_", " ") for k, have in manifest["capacity_evidence"].items() if have is not True]
    t = log["t_h"]
    full = (log["compressor_pct"] >= 95) & in_windows(t, rows, [0, np.inf], manifest["window_h"])
    longest = run = 0
    for x in full:
        run = run + 1 if x else 0
        longest = max(longest, run)
    hours = longest * manifest["interval_s"] / 3600
    if hours < 1:
        missing.append("one hour at full compressor speed in usable data")
    return {"verdict": "inconclusive" if missing else "enough evidence for an engineer to review",
            "full_speed_h": hours, "missing": missing}


def compare(log: dict, twin: dict, manifest: dict) -> dict:
    kind = replay_kind(log, manifest)
    if kind != "plant":
        return {"kind": kind, "usable": False, "windows": [], "lag": 0,
                "calibration": {"decision": "not fitted: the twin could not repeat the command", "prior": PRIOR},
                "capacity": {"verdict": "inconclusive", "full_speed_h": 0.0, "missing": ["a plant replay"]}}
    rows, lag = windows(log, twin, manifest)
    test = [r for r in rows if r["start_h"] >= manifest["periods_h"]["evaluate"][0]]
    good = [r for r in test if r["status"] != "invalid"]
    total = {k: [sum(r[k][i] for r in good) for i in (0, 1)] for k in ("heat_kwh", "power_kwh")}
    return {"kind": kind, "lag": lag, "windows": rows, "usable": len(good) >= 0.75 * len(test),
            "evaluation": {"windows": [len(good), len(test)], **total}, "calibration": calibrate(log, twin, rows, manifest),
            "capacity": capacity(log, rows, manifest)}


# ---------- Known faults: the comparison has to notice them ----------

def with_fault(log: dict, name: str) -> dict:
    out = {k: v.copy() for k, v in log.items()}
    t = out["t_h"]
    if name == "clock 30 min late":
        for c in REQUIRED[1:] + ("compressor_pct",):
            out[c] = np.concatenate([out[c][:1], out[c][:1], out[c][:-2]])
    elif name == "flow missing for 6 h":
        out["flow_kg_s"][(t >= 56) & (t < 62)] = np.nan
    elif name == "supply sensor +1 K after hour 48":
        out["supply_c"][t >= 48] += 1.0
    else:
        raise ValueError(name)
    return out


FAULTS = ("clock 30 min late", "flow missing for 6 h", "supply sensor +1 K after hour 48")


# ---------- Report ----------

def report(control: dict, cases: dict[str, dict], manifest: dict) -> str:
    clean = cases["as logged"]
    cal, cap, ev = clean["calibration"], clean["capacity"], clean["evaluation"]
    pct = lambda pair: f"{(pair[0] / pair[1] - 1) * 100:+.1f}%"  # noqa: E731
    times = lambda rows: ", ".join(f"{t:g} h {'on' if on else 'off'}" for t, on in rows)  # noqa: E731
    agree = lambda v: "not run (no Node.js)" if v is None else "same calls" if v else "**different calls**"  # noqa: E731
    count = lambda c, s: sum(r["status"] == s for r in c["windows"])  # noqa: E731
    lines = [
        "# Offline replay report", "",
        f"Record: `{manifest['record_id']}`. Origin: {manifest['origin']}.", "",
        "Written by `replay.py` from saved files. Nothing was read from or written to a building.", "",
        "## Control replay", "",
        f"Design calls: compiled CDL FMU on the logged zone temperature ({control['intervals']} intervals of 15 min). "
        + " ".join(f"{k}: {agree(v)}." for k, v in control["routes_agree"].items()).replace("generated", "Generated"), "",
        "| Item | Result |", "| --- | --- |",
        f"| Intervals where the BAS and the design call differ | {control['differ']} |",
        f"| Intervals under operator override (counted apart) | {control['override']}, of which {control['differ_during_override']} differ |",
        f"| BAS switches | {times(control['bas_switches'])} |",
        f"| Design switches | {times(control['design_switches'])} |", "",
        "## Plant replay", "",
        "The twin received the logged setpoint. Windows are 4 h. A window is judged only if its data pass.", "",
        "| Case | Valid | No load | Invalid | Comparison | Reasons after hour 12 |", "| --- | ---: | ---: | ---: | --- | --- |"]
    start = manifest["periods_h"]["storage_unknown"][1]
    for name, c in cases.items():
        why = sorted({r for w in c["windows"] if w["start_h"] >= start for r in w["reasons"]})
        lines.append(f"| {name} | {count(c, 'valid')} | {count(c, 'no load')} | {count(c, 'invalid')} | "
                     f"{'usable' if c['usable'] else '**not usable**'} | {'; '.join(why) or 'none'} |")
    lines += ["", f"The first {start} h are invalid in every case: the log does not say how warm the floor was. "
              "The last three cases add one known fault to the same log.", "",
              f"Held-out period, as logged ({ev['windows'][0]} of {ev['windows'][1]} windows):", "",
              "| | Log | Twin | Difference |", "| --- | ---: | ---: | ---: |",
              f"| Heat into the water | {ev['heat_kwh'][0]:.1f} kWh | {ev['heat_kwh'][1]:.1f} kWh | {pct(ev['heat_kwh'])} |",
              f"| Compressor electricity | {ev['power_kwh'][0]:.1f} kWh | {ev['power_kwh'][1]:.1f} kWh | {pct(ev['power_kwh'])} |", "",
              "## Correction", "",
              f"Fitted on hours 12-48, tested on hours 48-96. Decision: **{cal['decision']}**.", "",
              "| | Prior | Fitted | Allowed | Error before | Error after |", "| --- | ---: | ---: | --- | ---: | ---: |"]
    s = cal["held_out_rmse"]
    lines += [f"| Zone offset | 0 K | {cal['fitted']['zone_offset_k']:+.2f} K | ±0.5 K | {s['prior']['zone_c']:.3f} K | {s['fitted']['zone_c']:.3f} K |",
              f"| Heat gain | 1 | {cal['fitted']['heat_gain']:.3f} | 0.9 to 1.1 | {s['prior']['heat_w']:.0f} W | {s['fitted']['heat_w']:.0f} W |", "",
              "The correction is applied to twin output only. To roll back, use the prior. "
              "It does not say whether a sensor, the meter or the equipment is the cause.", "",
              "## Capacity", "",
              f"Verdict: **{cap['verdict']}**. The log has {cap['full_speed_h']:g} h in a row at full compressor speed, but these are missing: "
              + ", ".join(cap["missing"]) + ".", ""]
    return "\n".join(lines)


def plot(log: dict, twin: dict, control: dict, cases: dict[str, dict], manifest: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t, start, split = log["t_h"], manifest["periods_h"]["storage_unknown"][1], manifest["periods_h"]["evaluate"][0]
    fig, ax = plt.subplots(5, 1, figsize=(11, 11), sharex=True, height_ratios=[1, 2, 2, 2, 1.5], constrained_layout=True)
    blue, orange = "#1d4ed8", "#ea580c"
    ax[0].step(t, log["bas_heat_call"] * 0.8 + 1.1, where="post", color=blue)
    ax[0].step(t, control["design"] * 0.8, where="post", color=orange)
    ax[0].set(yticks=[0.4, 1.5], yticklabels=["CDL design", "BAS log"], ylim=(-0.2, 2.1), title="Heating call (high = on)")
    for a, key, scale, title in ((ax[1], "zone_c", 1, "Zone temperature, °C"), (ax[2], "heat_w", 1e-3, "Heat into the water, kW"),
                                 (ax[3], "power_w", 1e-3, "Compressor electricity, kW")):
        a.plot(t, log[key] * scale, color=blue, lw=1.6, label="synthetic field log")
        a.plot(t, twin[key] * scale, color=orange, lw=1.2, ls="--", label="BOPTEST twin, same setpoints")
        a.set_title(title)
    ax[1].legend(loc="lower right", ncols=2)
    for a in ax[:4]:
        a.axvspan(0, start, color="#cbd5e1", alpha=0.6, lw=0)
        a.axvline(split, color="#475569", lw=1, ls=":")
        held = np.flatnonzero(np.diff(np.concatenate([[0], log["override"], [0]])))
        for i, j in zip(held[::2], held[1::2]):
            a.axvspan(t[i], t[j - 1] + 0.25, color="#fde68a", alpha=0.7, lw=0)
        a.grid(alpha=0.25)
    ax[1].text(start / 2, ax[1].get_ylim()[1], "stored heat\nunknown", ha="center", va="top", fontsize=8)
    ax[3].text(split - 0.5, ax[3].get_ylim()[1] * 0.97, "fit", ha="right", va="top", fontsize=9)
    ax[3].text(split + 0.5, ax[3].get_ylim()[1] * 0.97, "evaluate", ha="left", va="top", fontsize=9)
    colors = {"valid": "#15803d", "no load": "#94a3b8", "invalid": "#b91c1c"}
    for y, c in enumerate(cases.values()):
        for r in c["windows"]:
            ax[4].barh(y, manifest["window_h"] - 0.2, left=r["start_h"], color=colors[r["status"]], height=0.7)
    ax[4].set(yticks=range(len(cases)), yticklabels=list(cases), xlabel="Hours since the start of the log", xlim=(0, 96),
              title="Can the 4 h window be judged?   green: valid   grey: no load   red: invalid")
    ax[4].invert_yaxis()
    ax[4].set_xticks(range(0, 97, 12))
    fig.suptitle("Offline replay of a synthetic heating log (yellow: operator override)", fontsize=13)
    path.parent.mkdir(exist_ok=True)
    fig.savefig(path, dpi=130, metadata={"Software": None})
    plt.close(fig)


def run() -> tuple[dict, dict, dict, dict, dict]:
    manifest, log, twin = load_manifest(), load(FIELD), load(TWIN)
    control = control_replay(log)
    cases = {"as logged": compare(log, twin, manifest)}
    cases.update({name: compare(with_fault(log, name), twin, manifest) for name in FAULTS})
    return manifest, log, twin, control, cases


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--publish", action="store_true", help="refresh the committed report and figure")
    args = ap.parse_args()
    manifest, log, twin, control, cases = run()
    text = report(control, cases, manifest)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "summary.json").write_text(json.dumps({"cases": cases, "control": {
        k: v for k, v in control.items() if k != "design"}, "files": {
        p.name: sha256(p) for p in (FIELD, TWIN, FMU_CALLS, MANIFEST)}}, indent=2) + "\n", encoding="utf-8")
    for folder, image in [(RESULTS, RESULTS)] + ([(HERE, HERE / "images")] if args.publish else []):
        (folder / "REPORT.md").write_text(text, encoding="utf-8")
        plot(log, twin, control, cases, manifest, image / "field_replay.png")
    print(text)
    ok = (all(v is not False for v in control["routes_agree"].values()) and cases["as logged"]["usable"]
          and not cases[FAULTS[0]]["usable"] and all(cases[f]["windows"] != cases["as logged"]["windows"] for f in FAULTS))
    print("PASS: replay finished" if ok else "FAIL: a route disagrees or a known fault was missed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
