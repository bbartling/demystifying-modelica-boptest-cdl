"""The record of everything a run depended on, and a comparison of two runs.

A manifest is written before the engine starts and never changed. Its artifacts are stored by SHA-256 and pinned to the run, so an old
run can be repeated after the model, the weather file or the point names have changed.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

from . import clock, model
from .model_store import MANIFEST, digest, utc

FORMAT = "twin-run-manifest/v2"
READABLE = (FORMAT, "twin-run-manifest/v1")  # v1 has no score, and its matches_calibrated compared only the text
CONTROL_KEYS = ("clock_mode", "step_seconds", "duration_s", "speed", "steps_per_second")


def canonical(doc: Any) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build(run: Mapping[str, Any], shas: Mapping[str, str], start_at: str, utc_offset_h: float, engine: Mapping[str, Any], server: str, profile: str, score: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "format": FORMAT, "run_id": run["run_id"], "created_at": utc(), "server_version": server, "engine": dict(engine),
        "model": {"version_id": run["model_version_id"], "sha256": run["model_sha256"], "matches_calibrated": score["applies"] is True,
                  "text_matches_reference": score["text_matches_reference"]},
        "score": dict(score),
        "artifacts": dict(shas), "point_profile": profile,
        "time": {"start_at": start_at, "model_year": model.MODEL_YEAR, "utc_offset_h": utc_offset_h, "engine_step_s": 3600 // model.STEPS_PER_HOUR, **{k: run.get(k) for k in CONTROL_KEYS},
                 "convention": clock.CONVENTION},
        "controller": {"id": run["controller_id"], "fan_mode": run["fan_mode"], "config_sha256": digest(canonical(run["config"]))},
        "inputs": dict(run["inputs"]), "config": dict(run["config"]), "changes_to_model": model.RUN_CONTROL_CHANGES, "replay_of": run.get("replay_of")}


def check(doc: Mapping[str, Any], run: Mapping[str, Any]) -> None:
    if doc.get("format") not in READABLE or doc.get("run_id") != run["run_id"]:
        raise ValueError("the manifest is not the one of this run")


def compare(a: Iterable[Mapping[str, Any]], b: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Largest difference of every point over the steps that both runs have. Rows are samples: step_index and values."""
    left, right = ({r["step_index"]: r["values"] for r in rows} for rows in (a, b))
    common = sorted(left.keys() & right.keys())
    points: dict[str, dict[str, Any]] = {}
    other = 0
    for step in common:
        for name in left[step].keys() | right[step].keys():
            x, y = left[step].get(name), right[step].get(name)
            row = points.setdefault(name, {"max_difference": 0.0, "at_step": None, "mean_difference": 0.0, "steps": 0})
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                gap = abs(x - y)
                row["steps"] += 1
                row["mean_difference"] += y - x
                if gap > row["max_difference"]:
                    row["max_difference"], row["at_step"] = gap, step
            elif x != y:
                other += 1
    for row in points.values():
        row["mean_difference"] = row["mean_difference"] / row["steps"] if row["steps"] else None
    worst = max(points.items(), key=lambda kv: kv[1]["max_difference"], default=(None, {"max_difference": None}))
    return {"steps_compared": len(common), "only_in_first": len(left) - len(common), "only_in_second": len(right) - len(common), "identical": bool(common) and not other
            and all(p["max_difference"] == 0 for p in points.values()) and len(left) == len(right) == len(common), "points_without_partner_value": other,
            "largest": {"point": worst[0], **worst[1]}, "points": points}


__all__ = ["FORMAT", "MANIFEST", "build", "canonical", "check", "compare"]
