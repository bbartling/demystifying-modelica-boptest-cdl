"""Forecast whole made days minute by minute and write what came out, good or bad.

  python energyplus-twin/examples/forecast/benchmark.py --write energyplus-twin/examples/forecast/RESULTS.md

Each day is made by a changed copy of the model (see synthetic.py), so the error is that of a model that is wrong in known ways, plus
sensor noise. It says nothing about a real building. The days run faster than the clock, so this is no endurance test.
"""
from __future__ import annotations

import argparse
import multiprocessing
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2])]

import synthetic  # noqa: E402
from twin_server import forecast, telemetry  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

DAYS = {"Summer": ("07-15", 7, 21, 33), "Summer, other weather": ("07-22", 11, 21, 33), "Mild": ("04-15", 7, 8, 22), "Winter": ("01-20", 7, -12, 0)}
LEAD_IN, MINUTES = 720, 1440


def peak_mb(pid: int) -> float | None:
    """Largest memory of a running process so far."""
    try:
        if sys.platform != "win32":
            return round(next(int(x.split()[1]) for x in Path(f"/proc/{pid}/status").read_text().splitlines() if x.startswith("VmHWM")) / 1e3, 1)
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), *((n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "e", "f"))]
        kernel, counters = ctypes.WinDLL("kernel32"), Counters()
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1010, False, pid)
        counters.cb = ctypes.sizeof(counters)
        kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        kernel.CloseHandle(handle)
        return round(counters.peak / 1e6, 1)
    except (OSError, StopIteration, AttributeError):
        return None


def averaged(kept: list[dict], known: telemetry.Known, point: str, occupied: dict) -> dict:
    """RMSE of the mean of the last five readings. It filters noise without any physics, so it is the fairer rival in quiet hours."""
    recent, rows = {}, {}
    for r, y in zip(kept, forecast.measured(kept, known, point)):
        p = r["predictions"][point]
        if p["last_event"] is not None:
            recent[p["last_event"]] = p["last"]
        if r["status"] == "issued" and y is not None and p["value"] is not None and p["last"] is not None:
            values = list(recent.values())[-5:]
            for part in ("all", forecast.period_of(forecast.dt.datetime.fromisoformat(r["target"]), occupied)):
                rows.setdefault(part, []).append(sum(values) / len(values) - y)
    return {k: round((sum(e * e for e in v) / len(v)) ** 0.5, 4) for k, v in rows.items()}


def one(name: str) -> dict:
    day, seed, low, high = DAYS[name]
    adapter = EnergyPlusAdapter()
    head, rows, _ = synthetic.make(adapter, seed, day, LEAD_IN, MINUTES, low=low, high=high)
    text = synthetic.MODEL.read_text(encoding="utf-8")
    body = {"first_issue_at": synthetic.window(day, LEAD_IN)[1].isoformat(), "lead_in_minutes": LEAD_IN, "intervals": MINUTES}
    kept, peaks = [], []

    def keep(k, record, chain, _ms):
        kept.append({**record, "chain": chain})
        if k % 200 == 0:
            peaks.extend(p for c in multiprocessing.active_children() if (p := peak_mb(c.pid)))
    whole = forecast.Forecaster(adapter, text, adapter.weather(), telemetry.MemorySource(head, rows), body)
    began = time.perf_counter()
    result = whole.run(keep)
    result["with_evidence_s"] = round(time.perf_counter() - began, 2)
    # The same day again, as if the server had stopped after an odd number of minutes.
    at, again = LEAD_IN + 617, []
    second = forecast.Forecaster(adapter, text, adapter.weather(), telemetry.MemorySource(head, rows), body)
    resumed = second.run(lambda k, record, chain, _ms: again.append(chain), stored=kept[:at])
    known = telemetry.Known(whole.source.header, whole.known.units)
    known.accept(telemetry.MemorySource(head, rows).poll(forecast.dt.datetime(2099, 1, 1, tzinfo=forecast.UTC)))
    return {"name": name, "day": day, "result": result, "peak_mb": max(peaks, default=None), "score": forecast.score(kept, known, whole.plan["targets"], whole.known.units, head["occupied"]),
            "averaged": {p: averaged(kept, known, p, head["occupied"]) for p in whole.plan["targets"]},
            "resume": {"at": at, "same_chain": resumed["chain"] == result["chain"], "largest": resumed["largest_repeat_difference"], "new": len(again)}, "withheld": sum(r["status"] == "withheld" for r in kept), "readings": len(rows), "build": adapter.build()}


def report(days: list[dict]) -> str:
    out = ["# One-minute forecasts of made days", "", "Written by `benchmark.py`. **Everything here is synthetic.** The readings come from a changed copy of the two-zone model with sensor noise, delays, gaps and corrections. These numbers do not describe a real building.", "",
           f"EnergyPlus {days[0]['build']['version']} ({days[0]['build']['build']}). {LEAD_IN} minutes of lead-in, then {MINUTES} decisions a day. “Nothing changes” repeats the last reading that had arrived. “Mean of five” averages the last five and so removes noise without any physics. **Worse** marks a forecast that loses against either.", ""]
    for d in days:
        out += [f"## {d['name']}", "", "| Point | Period | Forecast MAE | RMSE | Bias | Worst | Nothing changes MAE | RMSE | Mean of five RMSE | EnergyPlus alone RMSE | Scored |", "| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |"]
        for point, s in d["score"].items():
            for part, p in s["periods"].items():
                if part != "all" and not point.endswith("-T"):
                    continue
                a, b, c = p["prediction"], p["nothing_changes"], p["simulation_alone"]
                five = d["averaged"][point][part]
                mark = " **worse**" if a["rmse"] > min(b["rmse"], five) else ""
                out.append(f"| {point}, {s['unit']} | {part} | {a['mae']} | {a['rmse']}{mark} | {a['bias']} | {a['worst'][0]['error']} at {a['worst'][0]['target'][5:16].replace('T', ' ')} UTC | {b['mae']} | {b['rmse']} | {five} | {c['rmse']} | {a['n']} of {s['intervals'] if part == 'all' else a['n']} |")
        out.append("")
    out += ["## Time, memory and restart", "", "| Day | Steps | Whole run | Step p50 | p95 | p99 | Largest | Engine memory | Withheld | Resumed after | Largest difference | Same hash |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for d in days:
        r, ms, again = d["result"], d["result"]["step_ms"], d["resume"]
        out.append(f"| {d['name']} | {r['steps']} | {r['with_evidence_s']} s | {ms['p50']} ms | {ms['p95']} ms | {ms['p99']} ms | {ms['max']} ms | {d['peak_mb']} MB | {d['withheld']} | {again['at']} steps | {again['largest']} | {'yes' if again['same_chain'] else '**no**'} |")
    return "\n".join(out) + "\n\nTwo days ran at the same time on one desktop computer. The days ran faster than the clock, so nothing here shows how the server behaves over weeks.\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", type=Path)
    a = p.parse_args()
    with ProcessPoolExecutor(2) as pool:
        text = report(list(pool.map(one, DAYS)))
    if a.write:
        a.write.write_text(text, encoding="utf-8", newline="\n")
    print(text)
