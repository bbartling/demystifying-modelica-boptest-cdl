"""What a soak of the live predictions may claim. Counting only, so that a test can hand it false evidence.

Every minute of the window that was meant to be predicted is one of: issued, withheld (with its reason), or missing (no decision at all). A row
that was only withheld is no prediction. A reading counts as kept when its point, time, revision and value are there, not when the number fits.
"""
from __future__ import annotations

import datetime as dt
import json
import zlib
from collections import Counter
from typing import Any, Iterable, Mapping

MINUTE = dt.timedelta(minutes=1)


class Wrong(Exception):
    pass


def decisions(book: Any, start: dt.datetime, window: range, warm_after: int) -> dict[str, Any]:
    """book.rows runs SQL. start: minute 0. window: the minutes, by their target, that were meant to have a prediction."""
    of = lambda t: round((dt.datetime.fromisoformat(t) - start) / MINUTE)
    rows, seen = [], {}
    for segment, text in book.rows("SELECT segment, doc FROM segments ORDER BY rowid"):
        doc = json.loads(text)
        lead, first = doc["lead_in_minutes"], dt.datetime.fromisoformat(doc["first_issue_at"])
        before = -1
        for k, target, status, warm, body in book.rows("SELECT k, target, status, warm, doc FROM steps WHERE segment = ? ORDER BY k", segment):
            if k != before + 1:
                raise Wrong(f"segment {segment}: minute {before + 1} was never simulated, so later ones are not warm by their number")
            before = k
            if dt.datetime.fromisoformat(target) != first + (k - lead + 1) * MINUTE:
                raise Wrong(f"segment {segment}: minute {k} has the target {target}, which is not {k} minutes after its begin")
            if bool(warm) != (k >= warm_after):
                raise Wrong(f"segment {segment}: minute {k} says warm={bool(warm)}, and {k} minutes were simulated before it")
            if (status == "lead-in") != (k < lead) or status not in ("lead-in", "issued", "withheld"):
                raise Wrong(f"segment {segment}: minute {k} is {status} with a lead-in of {lead} minutes")
            if status == "lead-in":
                continue
            if (segment, target) in seen:
                raise Wrong(f"{target} was decided twice in one segment")
            seen[segment, target] = True
            rows.append({"segment": segment, "k": k, "minute": of(target), "status": status, "warm": bool(warm), "why": [] if status == "issued" else json.loads(zlib.decompress(body)).get("why") or ["no reason is stored"]})
    issued = {r["minute"]: r for r in rows if r["status"] == "issued"}
    withheld = {r["minute"]: r for r in rows if r["status"] == "withheld" and r["minute"] not in issued}
    twice = Counter(r["minute"] for r in rows)
    missing = [n for n in window if n not in issued and n not in withheld]
    inside = [n for n in window if n in issued]
    warm = sorted(n for n, r in issued.items() if r["warm"])
    return {"window": [window.start, window.stop], "minutes": len(window), "issued": len(inside), "withheld": sum(n in window for n in withheld), "missing": len(missing), "coverage": round(len(inside) / len(window), 4),
            "warm": sum(n in window for n in warm), "first_warm_minute": warm[0] if warm else None, "decided_in_two_segments": sum(c > 1 for c in twice.values()),
            "withheld_because": dict(Counter(w for n, r in withheld.items() if n in window for w in r["why"])), "of": {"issued": set(inside), "withheld": {n for n in withheld if n in window}, "missing": set(missing)}}


def reading(row: Mapping[str, Any]) -> tuple:
    return row["point"], dt.datetime.fromisoformat(row["event"]).astimezone(dt.timezone.utc).isoformat(), int(row.get("revision") or 0), row.get("value")


def readings_kept(sent: Iterable[Mapping[str, Any]], held: Iterable[Mapping[str, Any]], what: str) -> int:
    """Every reading that was sent is held, and nothing else is. Gives how many different ones."""
    want, have = {reading(r) for r in sent}, {reading(r) for r in held}
    if lost := want - have:
        raise Wrong(f"{what}: {len(lost)} readings are gone, for example {sorted(lost, key=str)[0]}")
    if more := have - want:
        raise Wrong(f"{what}: {len(more)} readings were never sent, for example {sorted(more, key=str)[0]}")
    return len(want)
