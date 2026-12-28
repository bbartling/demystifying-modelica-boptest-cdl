"""What was simulated and compared when a calibration was verified. Written once and never changed.

A receipt names the weather by the bytes that were simulated. The weather file of an installation can be replaced later, so its name proves nothing.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

FORMAT = "twin-calibration-receipt/v1"


def weather_identity(data: bytes) -> str:
    """The same file on Windows and Linux has other line ends and the same weather."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _digest(doc: Any) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def make(verified: Mapping[str, Any], import_id: str, text_sha256: str, weather: bytes, source: str, parameters: int) -> dict[str, Any]:
    doc = {"format": FORMAT, "import_id": import_id, "checked_at": verified["checked_at"], "model_sha256": text_sha256, "case_sha256": verified["case_sha256"], "engine": dict(verified["engine"]),
           "weather": {"identity": weather_identity(weather), "sha256": hashlib.sha256(weather).hexdigest(), "bytes": len(weather), "name": verified["weather_file"], "source": source},
           "bills": {"fuel": verified["fuel"], "unit": "kWh", "months": len(verified["measured_kwh"]), "sha256": _digest(verified["measured_kwh"]), "fitted_parameters": parameters},
           "result": {k: verified[k] for k in ("nmbe_pct", "cvrmse_pct", "limits", "pass")}}
    return {"id": _digest(doc), **doc}


def intact(receipt: Mapping[str, Any]) -> bool:
    return receipt.get("format") == FORMAT and receipt.get("id") == _digest({k: v for k, v in receipt.items() if k != "id"})
