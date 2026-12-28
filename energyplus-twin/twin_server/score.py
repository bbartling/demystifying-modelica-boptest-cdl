"""Does a calibration score apply to these inputs? The only place that decides it, for the API, the command line, manifests and the viewer.

A score is the result of one simulated year: one text, one weather file, one EnergyPlus and one set of bills. It says nothing about another
combination. The fitted parameters may still be useful with other weather; that is a different statement, and `scope` makes it.
"""
from __future__ import annotations

import hashlib
from typing import Any, Iterable, Mapping

from . import model

FORMAT = "twin-score/v1"
LABELS = {
    "reference": "Scored inputs", "verified": "Score verified here", "claimed": "Score claimed by the supplier", "not_reproduced": "Claimed score not reproduced",
    "changed": "Inputs changed since the score", "unknown": "Score can not be decided", "none": "No score for this model",
}
SCOPE = "The score describes the simulated year with exactly these inputs. Fitted parameters may still be used with other weather, for example in a forecast, but the score does not measure how good that is."


def weather_identity(data: bytes) -> str:
    """The same file on Windows and Linux has other line ends and the same weather."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def engine_of(adapter: Any) -> dict[str, Any]:
    if adapter is None:
        return {"name": None, "version": None, "build": None}
    return adapter.build() if hasattr(adapter, "build") else {"name": adapter.engine, "version": adapter.engine_version, "build": None}


def _engine(now: Mapping[str, Any], then: Mapping[str, Any]) -> str:
    if now.get("name") is None:
        return "unknown"
    if now.get("name") != then.get("name") or now.get("version") != then.get("version"):
        return "changed"
    if not now.get("build") or not then.get("build"):
        return "unknown"
    return "same" if now["build"] == then["build"] else "changed"


def _claims(store: Any, sha: str) -> list[dict[str, Any]]:
    return [d for d in (store.imports() if store is not None else ()) if d.get("sha256") == sha and d["calibration"]["status"] != "none"]


def judge(sha: str, weather: bytes | None, weather_known: bool, engine: Mapping[str, Any], claims: Iterable[Mapping[str, Any]] = (), read: Any = None) -> dict[str, Any]:
    """weather: the bytes that are used, None when they can not be read. read(import, name) gives the bytes of an imported file."""
    base = model.calibration()
    ref = base["model"]
    now = weather_identity(weather) if weather is not None and weather_known else None
    compare = lambda then: "unknown" if now is None or then is None else "same" if now == then else "changed"
    text = "same" if sha == ref["idf_sha256"] else "different"
    out: dict[str, Any] = {"format": FORMAT, "text_matches_reference": text == "same", "weather_identity": now, "engine": {k: engine.get(k) for k in ("name", "version", "build")},
                           "evidence": None, "scope": SCOPE}

    def answer(status: str, applies: bool | None, inputs: dict[str, str], reason: str, evidence: Any = None) -> dict[str, Any]:
        return {**out, "status": status, "label": LABELS[status], "applies": applies, "inputs": inputs, "changed_inputs": [k for k, v in inputs.items() if v in ("changed", "different")],
                "unknown_inputs": [k for k, v in inputs.items() if v == "unknown"], "reason": reason, "evidence": evidence}

    # The scored house of this server.
    if text == "same":
        inputs = {"text": text, "weather": compare(ref.get("weather_identity")), "engine": _engine(engine, {"name": ref["engine"], "version": ref.get("engine_full_version"), "build": ref.get("engine_build")})}
        evidence = {"kind": "server", "source": "data/guideline14.json", "period": f"{base['simulated_days']} days", "target": base["target"]["kind"], "monthly": base["monthly"]}
        if all(v == "same" for v in inputs.values()):
            return answer("reference", True, inputs, "text, weather file and EnergyPlus are those of the score", evidence)
        if "changed" not in inputs.values():
            return answer("unknown", None, inputs, f"it could not be read which {' and '.join(k for k, v in inputs.items() if v == 'unknown')} is used", evidence)
        reference = answer("changed", False, inputs, f"the text is the scored one, but {' and '.join(k for k, v in inputs.items() if v == 'changed')} is not", evidence)
    else:
        reference = None
    # Imports with the same text: the most certain evidence that fits all inputs wins.
    found = []
    for doc in claims:
        cal, own = doc["calibration"], doc.get("weather_file")
        then = weather_identity(read(doc, own)) if own else None  # without a file the supplier's weather is not known
        verified = cal.get("verified")
        if verified and not own:
            then = ref.get("weather_identity")  # it was repeated with the weather of the house
        inputs = {"text": "same", "weather": compare(then), "engine": _engine(engine, verified["engine"]) if verified else "unknown"}
        evidence = {"kind": "import", "import_id": doc["id"], "declared": cal.get("declared"), "verified": {k: verified[k] for k in ("nmbe_pct", "cvrmse_pct", "pass", "fuel", "checked_at", "caveats")} if verified else None}
        if "changed" in inputs.values():
            found.append((3, answer("changed", False, inputs, f"the import was scored with another {' and '.join(k for k, v in inputs.items() if v == 'changed')}", evidence)))
        elif cal["status"] == "verified" and "unknown" not in inputs.values():
            found.append((0, answer("verified", True, inputs, "this server repeated the year and compared it with the bills it was given", evidence)))
        elif cal["status"] == "not_reproduced":
            found.append((1, answer("not_reproduced", False, inputs, "this server repeated the year, and it did not meet the limits", evidence)))
        else:
            found.append((2, answer("claimed", None, inputs, "the supplier states a score; this server has not repeated it", evidence)))
    if found:
        return min(found, key=lambda x: x[0])[1]
    return reference or answer("none", False, {"text": text}, "no score is known for this text")


def of(snap: Any, adapter: Any, store: Any = None) -> dict[str, Any]:
    """The decision for a snapshot with the engine of this server."""
    data = snap.weather
    if data is None and snap.weather_known and hasattr(adapter, "weather"):
        try:
            data = adapter.weather()
        except OSError:
            data = None
    return for_inputs(snap.sha256, data, engine_of(adapter), store)


def for_inputs(sha: str, weather: bytes | None, engine: Mapping[str, Any], store: Any = None) -> dict[str, Any]:
    """The decision for the exact inputs of a run. weather None: not known."""
    return judge(sha, weather, weather is not None, engine, _claims(store, sha), lambda doc, name: store.import_file(doc["id"], name))
