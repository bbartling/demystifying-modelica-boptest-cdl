"""Does a calibration score apply to these inputs? The only place that decides it, for the API, the command line, manifests and the viewer.

A score is the result of one simulated year: one text, one weather file, one EnergyPlus and one set of bills. It says nothing about another
combination. The fitted parameters may still be useful with other weather; that is a different statement, and `scope` makes it.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from . import model, receipts, study
from .receipts import weather_identity  # noqa: F401 - part of this module for its users

FORMAT = "twin-score/v1"
LABELS = {
    "reference": "Scored inputs", "verified": "Score verified here", "claimed": "Score claimed by the supplier", "not_reproduced": "Claimed score not reproduced",
    "changed": "Inputs changed since the score", "unknown": "Score can not be decided", "none": "No score for this model",
}
SCOPE = "The score describes the simulated year with exactly these inputs. Fitted parameters may still be used with other weather, for example in a forecast, but the score does not measure how good that is."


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
        about = {"kind": "import", "import_id": doc["id"], "declared": cal.get("declared"), "verified": None, "receipts": []}
        checks = _checks(doc, weather, weather_known, read)
        if not checks:
            inputs = {"text": "same", "weather": compare(weather_identity(read(doc, own)) if own else None), "engine": "unknown"}  # without a file the supplier's weather is not known
            if "changed" in inputs.values():
                found.append((4, answer("changed", False, inputs, "the import was scored with another weather", about)))
            elif cal["status"] in ("verified", "not_reproduced"):
                found.append((2, answer("unknown", None, inputs, "a check is recorded, but its receipt is missing or damaged", about)))
            else:
                found.append((3, answer("claimed", None, inputs, "the supplier states a score; this server has not repeated it", about)))
            continue
        judged = [(c, {"text": "same", "weather": c["same_weather"] if "same_weather" in c else compare(c["identity"]), "engine": _engine(engine, c["engine"])}) for c in checks]
        fits = {c["fuel"]: (c, i) for c, i in judged if all(v == "same" for v in i.values())}  # the newest check of each fuel counts
        if fits:
            shown = next((c for c, _ in fits.values() if not c["pass"]), next(iter(reversed(fits.values())))[0])
            evidence = {**about, "verified": shown["summary"], "receipts": [c["receipt"] for c, _ in judged if c["receipt"]], "fuels": {f: c["pass"] for f, (c, _) in fits.items()}}
            if all(c["pass"] for c, _ in fits.values()):
                found.append((0, answer("verified", True, fits[shown["fuel"]][1], "this server repeated the year and compared it with the bills it was given", evidence)))
            else:
                bad = " and ".join(sorted(f for f, (c, _) in fits.items() if not c["pass"]))
                found.append((1, answer("not_reproduced", False, fits[shown["fuel"]][1], f"this server repeated the year, and {bad} did not meet the limits", evidence)))
            continue
        # No check used exactly these inputs. One that may have is unknown; only when all are certainly different the answer is changed.
        shown, inputs = next(((c, i) for c, i in reversed(judged) if "changed" not in i.values()), judged[-1])
        evidence = {**about, "verified": shown["summary"], "receipts": [c["receipt"] for c, _ in judged if c["receipt"]]}
        if "changed" in inputs.values():
            found.append((4, answer("changed", False, inputs, f"the import was scored with another {' and '.join(k for k, v in inputs.items() if v == 'changed')}", evidence)))
        else:
            missing = " and ".join(k for k, v in inputs.items() if v == "unknown")
            found.append((2, answer("unknown", None, inputs, f"a check is recorded, but it can not be proved that it used this {missing}. Verify again to decide.", evidence)))
    if found:
        return min(found, key=lambda x: x[0])[1]
    return reference or answer("none", False, {"text": text}, "no score is known for this text")


def _checks(doc: Mapping[str, Any], weather: bytes | None, weather_known: bool, read: Any) -> list[dict[str, Any]]:
    """The checks of an import, oldest first, each with what is proved about its inputs."""
    cal, own = doc["calibration"], doc.get("weather_file")
    summary = lambda v: {k: v.get(k) for k in ("nmbe_pct", "cvrmse_pct", "pass", "fuel", "checked_at", "caveats")}
    if "receipts" in cal:
        latest = cal.get("verified") or {}
        return [{"fuel": r["bills"]["fuel"], "pass": r["result"]["pass"], "engine": r["engine"], "identity": r["weather"]["identity"], "receipt": r["id"],
                 "summary": {**r["result"], "fuel": r["bills"]["fuel"], "checked_at": r["checked_at"], "weather": r["weather"], "caveats": latest.get("caveats", []) if latest.get("checked_at") == r["checked_at"] else []}}
                for r in cal["receipts"] if receipts.intact(r) and r["model_sha256"] == doc["sha256"] and r["import_id"] == doc["id"]]
    old = cal.get("verified")
    if not old:
        return []
    row = {"fuel": old["fuel"], "pass": old["pass"], "engine": old["engine"], "identity": None, "receipt": None, "summary": summary(old)}
    if own:  # the files of an import never change, so this one was simulated
        return [{**row, "identity": weather_identity(read(doc, own))}]
    # Written before receipts existed. The digest of the case contains the bytes of the weather: a match is proof, anything else is not.
    if weather is None or not weather_known or not old.get("case_sha256"):
        return [row]
    lf = weather.replace(b"\r\n", b"\n")
    text = study.period_text(read(doc, doc.get("converted_file") or doc["model_file"]).decode("utf-8"))
    proved = any(study.case_key(text, w, old["engine"]) == old["case_sha256"] for w in (weather, lf, lf.replace(b"\n", b"\r\n")))
    return [{**row, "same_weather": "same" if proved else "unknown"}]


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
