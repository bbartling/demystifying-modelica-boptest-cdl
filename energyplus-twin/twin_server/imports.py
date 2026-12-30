"""Bring a model from outside into the service without trusting it.

The original bytes are stored first and stay as they came. What the supplier claims, for example a calibration, is kept apart from what
this server has computed itself. A model that can not run here stays available for reading and comparing. The score of the bundled house
never passes to another model.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any, Mapping

from . import checks, convert, idf, model, receipts, study, validate
from .model_store import WEATHER, ModelStore, utc

KINDS = ("calibrated", "fresh")
MAX_FILES = 20
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,119}")
LIMITS = {"nmbe_pct": 5.0, "cvrmse_pct": 15.0}  # monthly screening limits of ASHRAE Guideline 14


def file_bytes(entry: Mapping[str, Any]) -> bytes:
    if (entry.get("text") is None) == (entry.get("base64") is None):
        raise ValueError(f"{entry.get('name')}: give the content either as text or as base64")
    if entry.get("text") is not None:
        return entry["text"].encode("utf-8")
    try:
        return base64.b64decode(entry["base64"], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{entry['name']}: not valid base64") from exc


def to_idf(name: str, data: bytes, root: Path | None) -> tuple[str, str, list[str]]:
    """Text for this service, the format it came in, and what was changed on the way."""
    notes = []
    try:
        text = data.decode("utf-8-sig")
        if data.startswith(b"\xef\xbb\xbf"):
            notes.append("removed the byte order mark")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
        notes.append("the file is not UTF-8; it was read as Windows-1252")
    if "\x00" in text:
        raise ValueError(f"{name} is a binary file")
    if text.lstrip().startswith("{"):
        sch = idf.schema(root) if root else None
        if sch is None:
            raise ValueError("an epJSON model needs Energy+.schema.epJSON of the installed EnergyPlus")
        try:
            doc = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"{name} is not valid JSON: {exc}") from exc
        if not isinstance(doc, dict) or not all(isinstance(group, dict) and all(isinstance(item, dict) for item in group.values()) for group in doc.values()):
            raise ValueError(f"{name} is not an epJSON model: every object type needs named objects with fields")
        found = next(iter((doc.get("Version") or {}).values()), {}).get("version_identifier")
        if found is not None and ".".join(str(found).split(".")[:2]) != sch.version:
            raise ValueError(f"the epJSON model is for EnergyPlus {found}; this service runs {sch.version}. Convert it first")
        try:
            return idf.from_epjson(doc, sch), "epJSON", [*notes, "converted to IDF"]
        except (TypeError, AttributeError, KeyError) as exc:
            raise ValueError(f"{name} could not be converted: {exc}") from exc
    if "\r\n" in text:
        text = text.replace("\r\n", "\n")
        notes.append("line ends changed to \\n")
    return text, "IDF", notes


def add(store: ModelStore, adapter: Any, body: Mapping[str, Any]) -> dict[str, Any]:
    """Store the files and say what they are. Refuses only what can not be kept at all."""
    files: dict[str, bytes] = {}
    entries = [body["model"], *([body["weather"]] if body.get("weather") else []), *body.get("evidence", ())]
    if len(entries) > MAX_FILES:
        raise ValueError(f"at most {MAX_FILES} files")
    for entry in entries:
        if not NAME.fullmatch(entry["name"]) or ".." in entry["name"]:
            raise ValueError(f"{entry['name']!r} is not a plain file name")
        if entry["name"] in files:
            raise ValueError(f"two files are named {entry['name']}")
        files[entry["name"]] = file_bytes(entry)
        if not files[entry["name"]]:
            raise ValueError(f"{entry['name']} is empty")
    root = getattr(adapter, "root", None)
    findings: list[dict[str, Any]] = []
    text, form, notes, static, weather_facts = None, None, [], None, None
    try:
        text, form, notes = to_idf(body["model"]["name"], files[body["model"]["name"]], root)
        static = validate.check(text, root)
        findings += static["findings"]
    except ValueError as exc:
        findings.append(checks.finding("error", "unreadable", str(exc), "The original file is kept. Correct or convert it and import it again."))
    if body.get("weather"):
        weather_facts, more = weather(body["weather"]["name"], files[body["weather"]["name"]])
        findings += more
        if text is not None and static and static["schema"] and hasattr(adapter, "prepare"):
            findings += [f for f in checks.weather_findings(text, adapter, files[body["weather"]["name"]]) if f["code"] not in {m["code"] for m in more}]
    elif body["kind"] == "calibrated":
        findings.append(checks.finding("warning", "no-weather", "a calibrated model without its weather file can not repeat its score", "Import the weather file of the calibration period."))
    claim = dict(body.get("calibration") or {})
    if body["kind"] == "calibrated":
        if not claim:
            findings.append(checks.finding("warning", "no-claim", "no calibration result was given", "Say which meter, period and method were used, and the score."))
        if not body.get("evidence"):
            findings.append(checks.finding("warning", "no-evidence", "no file shows the measured data behind the calibration", "Add the bills or meter readings; then this server can check the score."))
    errors = sum(f["severity"] == "error" for f in findings)
    doc = {"kind": body["kind"], "title": body.get("title") or body["model"]["name"], "source": body.get("source") or "", "note": body.get("note") or "",
           "model_file": body["model"]["name"], "weather_file": body["weather"]["name"] if body.get("weather") else None, "format": form, "changes": notes,
           "sha256": model.sha256(text) if text is not None else None, "readiness": "inspect_only" if errors else "static_ok", "errors": errors,
           "warnings": sum(f["severity"] == "warning" for f in findings), "findings": findings[:300], "summary": static["summary"] if static else None, "weather": weather_facts,
           "calibration": {"status": "declared" if claim and body["kind"] == "calibrated" else "none", "declared": claim or None, "verified": None,
                           "note": "Declared values come from the supplier. This server has not repeated them."},
           "candidate_id": None}
    if text is not None and form != "IDF" or notes:
        name = next(n for n in ("converted.idf", *(f"converted-{i}.idf" for i in range(2, MAX_FILES + 3))) if n.casefold() not in {k.casefold() for k in files})
        files[name] = (text or "").encode("utf-8")  # never the name of an original
        doc["converted_file"] = name
    return store.add_import(doc, files)


def weather(name: str, data: bytes) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="twin-weather-") as folder:
        path = Path(folder) / "weather.epw"
        path.write_bytes(data)
        try:
            facts = validate.read_epw(path)
        except (ValueError, IndexError) as exc:
            return None, [checks.finding("error", "weather-file", str(exc).replace("weather.epw", name), "Give an EPW file.")]
    return facts, [checks.finding("error", "weather-file", f"{name}: {p}", "Repair or replace the weather file.") for p in facts["problems"]]


def text_of(store: ModelStore, doc: Mapping[str, Any]) -> str:
    if doc["sha256"] is None:
        raise ValueError("this import has no readable model")
    data = store.import_file(doc["id"], (doc.get("conversion") or {}).get("file") or doc.get("converted_file") or doc["model_file"])
    return data.decode("utf-8")


def received_text(store: ModelStore, doc: Mapping[str, Any]) -> str:
    """The IDF text as it was brought in, before any change of version."""
    return text_of(store, {**doc, "conversion": None})


def conversion_plan(store: ModelStore, adapter: Any, doc: Mapping[str, Any]) -> dict[str, Any]:
    """The steps to the version of this service, before anything is started."""
    root = getattr(adapter, "root", None)
    sch = idf.schema(root) if root else None
    wanted = sch.version if sch else validate.SUPPORTED
    if doc["sha256"] is None:
        return {**convert.plan(None, wanted, None), "why": "this import has no readable IDF text. The converters of EnergyPlus read IDF only"}
    return convert.plan(convert.version_of(received_text(store, doc)), wanted, root)


def convert_import(store: ModelStore, adapter: Any, import_id: str, stop: Any = None, tell: Any = None) -> dict[str, Any]:
    """Convert the text of an import, check the result afresh and keep it beside the original. A failure keeps only its reason."""
    doc = store.imported(import_id)
    way = conversion_plan(store, adapter, doc)
    try:
        text, record = convert.chain(received_text(store, doc), way["to"], adapter.root, stop, tell)
        static = validate.check(text, adapter.root)
    except (convert.Failed, convert.Stopped, ValueError) as exc:
        if not (doc.get("conversion") or {}).get("file"):  # an earlier good result stays
            store.update_import(import_id, conversion={"state": "stopped" if isinstance(exc, convert.Stopped) else "failed", "at": utc(), "from": way["from"], "to": way["to"], "why": str(exc)})
        raise
    findings = static["findings"]
    if doc.get("weather_file") and static["schema"]:
        findings = findings + checks.weather_findings(text, adapter, store.import_file(import_id, doc["weather_file"]))
    errors = sum(f["severity"] == "error" for f in findings)
    name = next(n for n in (f"version-{way['to']}.idf", *(f"version-{way['to']}-{i}.idf" for i in range(2, MAX_FILES + 3))) if n.casefold() not in {k.casefold() for k in doc["files"]})
    result = {**record, "state": "done", "at": utc(), "file": name, "sha256": model.sha256(text), "errors": errors, "warnings": sum(f["severity"] == "warning" for f in findings), "findings": findings[:300],
              "summary": static["summary"], "note": "A calibration that came with the original belongs to the original, its version of EnergyPlus and its weather. Check it again for this text."}
    return store.add_conversion(import_id, result, name, text.encode("utf-8"))


def stage(store: ModelStore, import_id: str, expected: str | None = None) -> dict[str, Any]:
    """Make a candidate of an import. The usual check and publication follow; the import itself changes nothing."""
    from . import model_workspace

    doc = store.imported(import_id)
    changed = (doc.get("conversion") or {}).get("file")
    errors = doc["conversion"]["errors"] if changed else doc["errors"]
    if errors or not changed and doc["readiness"] == "inspect_only":
        raise ValueError(f"the {'converted text' if changed else 'import'} can only be read: it has {errors} errors")
    candidate = model_workspace.stage(text_of(store, doc), f"import {import_id}: {doc['title']}"[:200], expected,
                                      store.import_file(import_id, doc["weather_file"]) if doc["weather_file"] else None)
    store.update_import(import_id, candidate_id=candidate["id"])
    return candidate


def verify_calibration(store: ModelStore, adapter: Any, import_id: str, monthly_kwh: list[float], fuel: str = "electricity", parameters: int = 1, stop: Any = None) -> dict[str, Any]:
    """Run the year of this import and compare it with measured monthly energy. Only this result counts as verified."""
    doc = store.imported(import_id)
    if doc["readiness"] == "inspect_only":
        raise ValueError("a model that can not run can not be verified")
    if len(monthly_kwh) != 12 or min(monthly_kwh) < 0:
        raise ValueError("give 12 monthly values in kWh, none below zero")
    with checks.place(checks._year, "another calibration is being verified"):
        # Read once: these bytes are simulated, and their identity goes into the receipt.
        try:
            data = store.import_file(import_id, doc["weather_file"]) if doc["weather_file"] else adapter.weather()
        except OSError as exc:
            raise ValueError(f"the weather file of the installation can not be read: {exc.strerror or 'error'}") from exc
        engine, text = adapter.build(), text_of(store, doc)
        result = study.run_cases([("year", study.period_text(text))], data, adapter, 1, stop)["year"]
        if adapter.build() != engine:
            raise ValueError("EnergyPlus was changed during the simulation. Verify again.")
    if "error" in result:
        raise ValueError(result["error"])
    if fuel not in result["monthly_kwh"]:
        raise ValueError(f"the model has no {fuel} meter")
    score = study.score(monthly_kwh, result["monthly_kwh"][fuel], parameters)
    passed = abs(score["nmbe_pct"]) <= LIMITS["nmbe_pct"] and score["cvrmse_pct"] <= LIMITS["cvrmse_pct"]
    verified = {**score, "limits": LIMITS, "pass": passed, "fuel": fuel, "checked_at": utc(), "engine": engine, "case_sha256": result["case_sha256"], "weather_file": doc["weather_file"] or WEATHER,
                "own_weather": bool(doc["weather_file"]), "measured_kwh": monthly_kwh, "modeled_kwh": [round(v, 2) for v in result["monthly_kwh"][fuel]],
                "caveats": [*(() if doc["weather_file"] else ("The weather of the bundled house was used, not that of the building.",)),
                            *(("The weather file joins months of different years, so it is not the weather of the bills.",) if (doc["weather"] or {}).get("typical_year", True) else ()),
                            "The bills came with the request. This server can not know whether they were used for fitting."]}
    receipt = receipts.make(verified, import_id, model.sha256(text), data, "import" if doc["weather_file"] else "installation", parameters)
    kept = {} if doc["weather_file"] else {f"_checked-weather-{receipt['weather']['sha256'][:12]}.epw": data}
    try:
        return store.add_receipt(import_id, receipt, verified, "Verified means that this server ran the year and compared it with the bills given here.", kept)
    except KeyError as exc:
        raise ValueError("the import was deleted during the simulation; nothing was stored") from exc
