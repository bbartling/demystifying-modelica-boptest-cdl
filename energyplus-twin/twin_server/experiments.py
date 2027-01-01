"""Sensitivity experiments: a few variants of one model over the same period, simulated in the background and compared with the first.

The reference is another simulation. A small difference means that a choice hardly matters; it does not mean that either one is right.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from . import idf, model, physics, study
from .model_store import utc

MAX_CASES, MAX_WAITING, KEEP = 24, 4, 20
KEEP_YEARS = 5
NOTE = ("All differences are between simulations of the same model. The reference is the first case, not a measurement. A solver that agrees with another one is not more accurate for that reason.")


class Full(Exception):
    """Too many experiments wait."""


def plan(text: str, body: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The variants of an experiment, or ValueError. Combinations that do not fit together are named before anything runs."""
    cases = body["cases"] or [{"name": "reference", "changes": []}, *({"name": f"{n} per hour", "changes": [{"id": "timestep", "value": n}]} for n in (60, 30, 20, 12, 6, 4))]
    if not 2 <= len(cases) <= MAX_CASES:
        raise ValueError(f"an experiment has 2 to {MAX_CASES} cases")
    if len({c["name"] for c in cases}) != len(cases):
        raise ValueError("every case needs its own name")
    out = []
    for c in cases:
        seen = physics.preview(text, c.get("changes") or (), c.get("profile"))
        blocked = [f["message"] for f in seen["findings"] if f["severity"] == "error"]
        out.append({"name": c["name"], "changes": seen["changes"], "findings": seen["findings"], "blocked": blocked, "text": study.period_text(seen["idf"], tuple(body["start"]), body["days"])})
    if out[0]["blocked"]:
        raise ValueError(f"the reference case can not run: {out[0]['blocked'][0]}")
    return out


class Lab:
    """One experiment at a time, so that live runs keep their processor time."""

    def __init__(self, adapter: Any, years: Path | None = None):
        """years: a folder that keeps the newest simulated years, because one of a large building takes hours."""
        self.adapter, self.docs, self.stops, self.years = adapter, {}, {}, years
        for path in self._kept():
            with contextlib.suppress(ValueError, KeyError, OSError):  # a file that can not be read is no result
                doc = json.loads(path.read_text(encoding="utf-8"))
                self.docs[doc["id"]], self.stops[doc["id"]] = doc, threading.Event()
        self.waiting: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.closed = False
        self.workers = max(1, int(os.environ.get("TWIN_STUDY_WORKERS", 2)))

    def _kept(self) -> list[Path]:
        return sorted(self.years.glob("year-*.json"), key=lambda p: p.stat().st_mtime) if self.years and self.years.is_dir() else []

    def _keep(self, doc: dict[str, Any]) -> None:
        self.years.mkdir(parents=True, exist_ok=True)
        part = self.years / f"{doc['id']}.part"
        part.write_text(json.dumps(doc), encoding="utf-8")
        part.replace(self.years / f"year-{doc['id']}.json")
        for old in self._kept()[:-KEEP_YEARS]:
            old.unlink(missing_ok=True)

    def submit(self, doc: dict[str, Any], work: Callable[[dict[str, Any], threading.Event, Callable[..., None]], dict[str, Any]], dropped: Callable[[], None] = lambda: None) -> dict[str, Any]:
        """`dropped` is called once, instead of the work, when the job is cancelled or the server closes before it begins."""
        with self.lock:
            if self.closed:
                raise Full("the server is closing")
            if self.waiting.qsize() >= MAX_WAITING:
                raise Full(f"{MAX_WAITING} experiments wait already")
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, daemon=True, name="experiments")
                self.thread.start()
            row = {"id": str(uuid.uuid4()), "created_at": utc(), "state": "queued", "done": 0, "error": None, "result": None, **doc}
            self.docs[row["id"]], self.stops[row["id"]] = row, threading.Event()
            for old in [k for k, d in self.docs.items() if d["state"] in ("done", "failed", "cancelled")][:max(0, len(self.docs) - KEEP)]:
                del self.docs[old], self.stops[old]
            self.waiting.put((row["id"], work, dropped))
            return dict(row)

    def start(self, text: str, weather: bytes, body: Mapping[str, Any], source: Mapping[str, Any] | None = None) -> dict[str, Any]:
        cases = plan(text, body)
        doc = {"kind": "sensitivity", "title": body.get("title") or "", "model_sha256": model.sha256(text), "weather_sha256": hashlib.sha256(weather).hexdigest(), "source": source, "period": {"start": list(body["start"]), "days": body["days"]}, "total": len(cases)}
        return self.submit(doc, lambda _doc, stop, progress: self._compare(cases, weather, stop, progress))

    def _compare(self, cases: list[dict[str, Any]], weather: bytes, stop: threading.Event, progress: Callable[..., None]) -> dict[str, Any]:
        results = study.run_cases([(c["name"], c["text"]) for c in cases if not c["blocked"]], weather, self.adapter, self.workers, stop, progress)
        base = results[cases[0]["name"]]
        if "error" in base:
            raise RuntimeError(f"the reference case failed: {base['error']}")
        # Sizes that EnergyPlus chooses follow the physics setting, so such a case has other equipment as well.
        sized = "This model has autosized equipment. A case with other loads gets other sizes, so part of the difference is equipment." if "autosize" in {v.casefold() for i in idf.parse(cases[0]["text"]) for v in i.fields} else None
        rows = []
        for c in cases:
            row = {k: c[k] for k in ("name", "changes", "findings", "blocked")}
            r = results.get(c["name"])
            if r is None:
                rows.append({**row, "state": "blocked"})
                continue
            if "error" in r:
                rows.append({**row, "state": "failed", "error": r["error"]})
                continue
            rows.append({**row, "state": "done", "steps_per_hour": r["steps_per_hour"], "energy_kwh": {k: round(sum(v), 2) for k, v in r["monthly_kwh"].items()}, "peak_w": {k: p["w"] for k, p in r["peak_w"].items()},
                         "difference": study.differences(base, r), "hvac_starts": r["hvac_starts"], "runtime_s": r["runtime_s"], "ms_per_simulated_minute": r["ms_per_simulated_minute"], "memory_mb": r["memory_mb"],
                         "log": {k: v for k, v in (r["log"] or {}).items() if k != "messages"}, "messages": (r["log"] or {}).get("messages", [])[:10], "from_cache": r["from_cache"], "case_sha256": r["case_sha256"]})
        return {"reference": cases[0]["name"], "cases": rows, "note": NOTE, "autosized": sized, "engine": self.adapter.build(),
                "real_time": "A live run has 60 s for each simulated minute. ms_per_simulated_minute shows how much of it a case would use; whether a deadline is missed is measured in the live run."}

    def _loop(self) -> None:
        while True:
            job = self.waiting.get()
            if job is None:
                return
            key, work, dropped = job
            doc, stop = self.docs[key], self.stops[key]
            if stop.is_set():
                self._drop(doc, dropped)
                continue
            doc["state"], began = "running", time.monotonic()
            try:
                result = work(doc, stop, lambda done, total: doc.update(done=done))
                doc["result"] = result
                doc["state"] = "cancelled" if stop.is_set() else "done"
            except Exception as exc:  # noqa: BLE001 - the client has to see every failure
                doc["error"], doc["state"] = str(exc)[:600], "cancelled" if stop.is_set() else "failed"
            if doc["state"] == "cancelled":
                doc["error"] = None
            doc["runtime_s"] = round(time.monotonic() - began, 1)
            if self.years and doc.get("kind") == "annual" and doc["state"] == "done":
                try:
                    self._keep(doc)
                except OSError as exc:  # a full disk takes no result away that is there already
                    doc["not_kept"] = str(exc)[:200]

    @staticmethod
    def _drop(doc: dict[str, Any], dropped: Callable[[], None]) -> None:
        doc["state"] = "cancelled"
        try:
            dropped()
        except Exception as exc:  # noqa: BLE001 - the jobs behind it still get their turn
            doc["error"] = str(exc)[:600]

    def get(self, key: str) -> dict[str, Any]:
        return dict(self.docs[key])

    def list(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in d.items() if k != "result"} for d in list(self.docs.values())]

    def cancel(self, key: str) -> dict[str, Any]:
        """A job that still waits leaves the queue at once and gives its place back."""
        self.stops[key].set()
        with self.waiting.mutex:
            job = next((j for j in self.waiting.queue if j is not None and j[0] == key), None)
            if job is not None:
                self.waiting.queue.remove(job)
        if job is not None:
            self._drop(self.docs[key], job[2])
        return self.get(key)

    def close(self) -> None:
        with self.lock:
            self.closed = True
        for stop in list(self.stops.values()):
            stop.set()
        self.waiting.put(None)
        if self.thread:
            self.thread.join(15)
