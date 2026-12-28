"""A local stand-in for the history API of an example framework, and the read-only adapter for it.

The double answers GET only, on 127.0.0.1 and a free port. It gives its history page by page in the order of arrival: millisecond
epoch times, values in the units of the device, quality words, and a page token that it forgets when it restarts.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping

from twin_server import inbox, telemetry

UTC = dt.timezone.utc
EPOCH = dt.datetime(1970, 1, 1, tzinfo=UTC)
UNIT_NAMES = {"°F": "degF", "°C": "degC", "%RH": "%", "W/m²": "W/m2"}
QUALITY = {"ok": "good", "fault": "bad", "stale": "stale", "offline": "offline"}


def millis(when: dt.datetime) -> int:
    return round((when - EPOCH) / dt.timedelta(milliseconds=1))


class ExampleFramework:
    """items: {point_id, time_ms, value, status, rev} and received_ms where the framework records it; `arrived_ms` is when it can be read."""

    def __init__(self, now: Callable[[], dt.datetime], items: list[Mapping[str, Any]] = ()):
        self.now, self.items, self.run = now, sorted(items, key=lambda i: i["arrived_ms"]), 1
        double = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                url = urllib.parse.urlsplit(self.path)
                status, body = double.answer(url.path, dict(urllib.parse.parse_qsl(url.query)))
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def restart(self) -> None:
        self.run += 1

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def answer(self, path: str, query: Mapping[str, str]) -> tuple[int, dict[str, Any]]:
        if path != "/api/history":
            return 404, {"error": "no such path"}
        run, _, at = query.get("page_token", f"{self.run}.0").partition(".")
        if run != str(self.run) or not at.isdigit():
            return 410, {"error": "this page token is not known any more"}
        now, at, size = millis(self.now()), int(at), int(query.get("page_size", 100))
        visible = sum(i["arrived_ms"] <= now for i in self.items)
        page = self.items[at:min(at + size, visible)]
        return 200, {"items": [{k: v for k, v in i.items() if k != "arrived_ms"} for i in page], "page_token": f"{self.run}.{at + len(page)}",
                     "has_more": at + len(page) < visible, "server_time_ms": now}


class ExampleFrameworkSource:
    """Reads the history of the framework. points: the points of a trace header, each with `id`, its name in the framework."""

    def __init__(self, url: str, header: Mapping[str, Any], points: list[Mapping[str, Any]], timeout_s: float = 5.0, max_bytes: int = inbox.MAX_POLL_BYTES):
        self._url, self._timeout, self._max_bytes = url.rstrip("/"), timeout_s, max_bytes
        self._names = {p["id"]: p["point"] for p in points}
        self.header = {**header, "format": telemetry.FORMAT, "points": [{**{k: v for k, v in p.items() if k != "id"}, "unit": UNIT_NAMES.get(p.get("unit"), p.get("unit"))} for p in points]}
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def poll(self, after_cursor: Any, limit: int) -> dict[str, Any]:
        query = {"page_size": limit, **({"page_token": after_cursor} if after_cursor is not None else {})}
        try:
            with self._open(urllib.request.Request(f"{self._url}/api/history?{urllib.parse.urlencode(query)}", method="GET"), timeout=self._timeout) as answer:
                data = answer.read(self._max_bytes + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 410:
                raise inbox.CursorLost("the page token is not known any more") from exc
            raise
        if len(data) > self._max_bytes:
            raise inbox.SourceFailed(f"the answer has more than {self._max_bytes} bytes")
        doc = json.loads(data)
        iso = lambda ms: (EPOCH + dt.timedelta(milliseconds=ms)).isoformat()
        readings = [{"point": self._names.get(i["point_id"], i["point_id"]), "event": iso(i["time_ms"]), "value": i.get("value"),
                     **({"receipt": iso(i["received_ms"])} if i.get("received_ms") is not None else {}),
                     **({"quality": QUALITY.get(i["status"], str(i["status"]))} if i.get("status", "ok") != "ok" else {}),
                     **({"revision": i["rev"]} if i.get("rev") else {})} for i in doc["items"]]
        return {"readings": readings, "cursor": doc["page_token"], "more": doc["has_more"], "source_time": iso(doc["server_time_ms"])}
