"""One model together with its weather file, read in one transaction.

Everything that checks, exports, simulates or judges a model starts from a snapshot. Reading the text first and the weather later would allow
a publication in between, and the result would describe a pair that was never active.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

RULES = {
    "publication": "the weather file of this publication",
    "original": "the scored house always has the weather file of its score, whatever was published later",
    "last_publication": "this text was published more than once or by its id; the weather file of the last publication is used. Ask for revision:<number> to name one",
    "never_published": "this version was never active, so it has no weather file of its own",
    "candidate": "the weather file that was staged with the candidate",
    "run": "the weather file that the run was started with",
    "unrecorded": "the run is from an older version that did not record its weather file",
}


@dataclass(frozen=True)
class Snapshot:
    selector: str
    kind: str  # active, original, version, revision, candidate or run
    text: str = field(repr=False)
    sha256: str = ""
    weather: bytes | None = field(default=None, repr=False)  # None: the file of the bundled house in the EnergyPlus installation
    weather_sha256: str | None = None
    weather_rule: str = "publication"
    token: str | None = None  # the active revision at the moment of reading
    revision: int | None = None
    other_weather: tuple[str | None, ...] = ()  # weather files of other publications of the same text

    @property
    def version_id(self) -> str:
        return self.sha256[:12]

    @property
    def weather_known(self) -> bool:
        return self.weather_rule != "unrecorded"

    def weather_bytes(self, adapter: Any) -> bytes:
        if not self.weather_known:
            raise ValueError("the weather file of this run was not recorded, so it can not be simulated again")
        return self.weather if self.weather is not None else adapter.weather()

    def identity(self) -> dict[str, Any]:
        return {"selector": self.selector, "kind": self.kind, "sha256": self.sha256, "version_id": self.version_id, "revision": self.revision, "weather_sha256": self.weather_sha256,
                "weather_rule": self.weather_rule, "weather_note": RULES[self.weather_rule], "ambiguous": bool(self.other_weather), "other_weather": list(self.other_weather)}


def edited(text: str, base: Snapshot | None) -> Snapshot:
    """A new text with the weather file of the model it was made from. base None: with the weather file of the house."""
    return of("edit", "edit", text, weather=base.weather if base else None, weather_sha256=base.weather_sha256 if base else None, token=base.token if base else None)


def of(selector: str, kind: str, text: str, **more: Any) -> Snapshot:
    return Snapshot(selector, kind, text, hashlib.sha256(text.encode("utf-8")).hexdigest(), **more)
