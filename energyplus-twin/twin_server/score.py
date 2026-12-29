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
            reference = answer("reference", True, inputs, "text, weather file and EnergyPlus are those of the score", evidence)
        elif "changed" not in inputs.values():
            reference = answer("unknown", None, inputs, f"it could not be read which {' and '.join(k for k, v in inputs.items() if v == 'unknown')} is used", evidence)
        else:
            reference = answer("changed", False, inputs, f"the text is the scored one, but {' and '.join(k for k, v in inputs.items() if v == 'changed')} is not", evidence)
    else:
        reference = None
    # Imports with the same text. A check counts by its inputs and not by the import it came with, so none of them hides another.
    held, claimed, damaged = [], [], 0
    for doc in claims:
        try:
            checks, broken = _checks(doc, weather, weather_known, read)
            own = doc.get("weather_file")
            then = weather_identity(read(doc, own)) if own and not checks else None
        except KeyError:
            continue  # it was deleted in this moment
        held += checks
        damaged += broken
        if not checks and not broken:
            claimed.append((doc, {"text": "same", "weather": compare(then), "engine": "unknown"}))  # without a file the supplier's weather is not known
    held.sort(key=lambda c: (c["checked_at"], c["number"] or 0, c["place"]))  # only for what is shown; _newest decides
    judged = [(c, {"text": "same", "weather": c["same_weather"] if "same_weather" in c else compare(c["identity"]), "engine": _engine(engine, c["engine"])}) for c in held]
    receipts_seen = [c["receipt"] for c, _ in judged if c["receipt"]]
    show = lambda c, **more: {"kind": "import", "import_id": c["import_id"], "declared": c["declared"], "verified": c["summary"], "receipts": receipts_seen, **more}
    same = [(c, i) for c, i in judged if all(v == "same" for v in i.values())]
    newest = {f: _newest([(c, i) for c, i in same if c["fuel"] == f]) for f in dict.fromkeys(c["fuel"] for c, _ in same)}  # the newest check of each fuel counts
    fits = {f: found[-1] for f, found in newest.items() if len({c["pass"] for c, _ in found}) == 1}
    undecided = sorted(set(newest) - set(fits))
    failed = sorted(f for f, (c, _) in fits.items() if not c["pass"])
    if reference and reference["status"] == "reference":
        more = {**({"other_checks_failed": failed} if failed else {}), **({"other_checks_undecided": undecided} if undecided else {})}
        return {**reference, "evidence": {**reference["evidence"], **more}} if more else reference
    if undecided and not failed:
        shown, inputs = newest[undecided[0]][-1]
        return answer("unknown", None, inputs, f"checks of {' and '.join(undecided)} from the same second disagree, and an earlier version did not record which came last. Verify again to decide.",
                      show(shown, fuels={f: None if f in undecided else fits[f][0]["pass"] for f in newest}))
    if fits:
        shown, inputs = fits[failed[0]] if failed else list(fits.values())[-1]
        evidence = show(shown, fuels={f: c["pass"] for f, (c, _) in fits.items()})
        if failed:
            return answer("not_reproduced", False, inputs, f"this server repeated the year, and {' and '.join(failed)} did not meet the limits", evidence)
        if damaged:
            return answer("unknown", None, inputs, f"{damaged} other receipts for this text are damaged, so it can not be said that no check failed", evidence)
        return answer("verified", True, inputs, "this server repeated the year and compared it with the bills it was given", evidence)
    if reference and reference["status"] == "unknown":
        return reference
    # No check used exactly these inputs. One that may have is unknown; only when all are certainly different the answer is changed.
    open_ = [(c, i) for c, i in judged if "changed" not in i.values()]
    if open_:
        shown, inputs = open_[-1]
        missing = " and ".join(k for k, v in inputs.items() if v == "unknown")
        return answer("unknown", None, inputs, f"a check is recorded, but it can not be proved that it used this {missing}. Verify again to decide.", show(shown))
    if damaged:
        return answer("unknown", None, {"text": "same"}, "a check is recorded, but its receipt is damaged. Verify again to decide.", {"kind": "import", "receipts": receipts_seen})
    may = [(d, i) for d, i in claimed if "changed" not in i.values()]
    if may:
        doc, inputs = may[-1]
        return answer("claimed", None, inputs, "the supplier states a score; this server has not repeated it", {"kind": "import", "import_id": doc["id"], "declared": doc["calibration"].get("declared"), "verified": None, "receipts": []})
    if judged:
        shown, inputs = judged[-1]
        return answer("changed", False, inputs, f"the import was scored with another {' and '.join(k for k, v in inputs.items() if v == 'changed')}", show(shown))
    if claimed:
        doc, inputs = claimed[-1]
        return answer("changed", False, inputs, "the import was scored with another weather", {"kind": "import", "import_id": doc["id"], "declared": doc["calibration"].get("declared"), "verified": None, "receipts": []})
    return reference or answer("none", False, {"text": text}, "no score is known for this text")


def _later(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Whether a certainly came after b. The store numbers its receipts. Those of earlier versions have a time in whole seconds, and their place in their import."""
    if a["number"] and b["number"]:
        return a["number"] > b["number"]
    if a["checked_at"] != b["checked_at"]:
        return a["checked_at"] > b["checked_at"]
    return a["import_id"] == b["import_id"] and a["place"] > b["place"]


def _newest(found: list[tuple[dict[str, Any], dict[str, str]]]) -> list[tuple[dict[str, Any], dict[str, str]]]:
    """The checks of which none is certainly older than another one. More than one only where the order was not recorded."""
    return [x for x in found if not any(_later(y[0], x[0]) for y in found)] or found  # none: the clock went back, and times and numbers contradict each other


def _checks(doc: Mapping[str, Any], weather: bytes | None, weather_known: bool, read: Any) -> tuple[list[dict[str, Any]], int]:
    """The checks of an import with what is proved about their inputs, and the number of receipts that are damaged."""
    cal, own = doc["calibration"], doc.get("weather_file")
    about = {"import_id": doc["id"], "declared": cal.get("declared")}
    latest, out, broken, numbers = cal.get("verified") or {}, [], 0, cal.get("receipt_order", {})
    for r in cal.get("receipts", ()):
        if not receipts.intact(r) or r["model_sha256"] != doc["sha256"] or r["import_id"] != doc["id"]:
            broken += 1
            continue
        out.append({**about, "fuel": r["bills"]["fuel"], "pass": r["result"]["pass"], "engine": r["engine"], "identity": r["weather"]["identity"], "receipt": r["id"], "checked_at": r["checked_at"], "number": numbers.get(r["id"]), "place": (1, len(out)),
                    "summary": {**r["result"], "fuel": r["bills"]["fuel"], "checked_at": r["checked_at"], "weather": r["weather"], "caveats": latest.get("caveats", []) if latest.get("checked_at") == r["checked_at"] else []}})
    # A result without a receipt comes from a version that wrote none: before the receipts, or after going back to that version for a while.
    known = {(r.get("checked_at"), r.get("case_sha256")) for r in cal.get("receipts", ())}
    for old in (*cal.get("without_receipt", ()), *([latest] if latest and (latest.get("checked_at"), latest.get("case_sha256")) not in known else [])):
        row = {**about, "fuel": old["fuel"], "pass": old["pass"], "engine": old["engine"], "identity": None, "receipt": None, "checked_at": old.get("checked_at") or "", "number": None, "place": (2 if old is latest else 0, len(out)),
               "summary": {k: old.get(k) for k in ("nmbe_pct", "cvrmse_pct", "pass", "fuel", "checked_at", "caveats")}}
        if own:  # the files of an import never change, so this one was simulated
            row["identity"] = weather_identity(read(doc, own))
        elif weather is not None and weather_known and old.get("case_sha256"):
            # The digest of the case contains the bytes of the weather: a match is proof, anything else is not.
            lf = weather.replace(b"\r\n", b"\n")
            text = study.period_text(read(doc, doc.get("converted_file") or doc["model_file"]).decode("utf-8"))
            row["same_weather"] = "same" if any(study.case_key(text, w, old["engine"]) == old["case_sha256"] for w in (weather, lf, lf.replace(b"\n", b"\r\n"))) else "unknown"
        out.append(row)
    return out, broken


def of(snap: Any, adapter: Any, store: Any = None, engine: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The decision for a snapshot. engine None: the one of this server."""
    data = snap.weather
    if data is None and snap.weather_known and hasattr(adapter, "weather"):
        try:
            data = adapter.weather()
        except OSError:
            data = None
    return for_inputs(snap.sha256, data, engine_of(adapter) if engine is None else engine, store)


def for_inputs(sha: str, weather: bytes | None, engine: Mapping[str, Any], store: Any = None) -> dict[str, Any]:
    """The decision for the exact inputs of a run. weather None: not known."""
    return judge(sha, weather, weather is not None, engine, _claims(store, sha), lambda doc, name: store.import_file(doc["id"], name))
