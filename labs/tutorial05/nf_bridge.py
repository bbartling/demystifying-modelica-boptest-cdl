"""Optional Normal Framework (NF) read/write bridge for the Lesson 5 Unity viewer.

Configured strictly via environment variables (no hardcoded credentials):
  NF_URL            e.g. http://127.0.0.1:18090 (SSH tunnel) or http://192.168.204.12:8090
  NF_TOKEN          optional Bearer token
  NF_USER / NF_PASS optional HTTP Basic credentials
  NF_APP_ID         default: cdl-fpt-demo
  NF_HOOK_ID        default: fpt-blast
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

VALID_MODES = {"schedule", "heat", "cool", "off", "release"}


def _extract_number(latest: dict | None) -> float | None:
    if not isinstance(latest, dict):
        return None
    for key in ("double", "real", "int", "value"):
        if key in latest and latest[key] is not None:
            try:
                return float(latest[key])
            except (TypeError, ValueError):
                return None
    return None


class NFBridge:
    """Thin stdlib HTTP client for Normal Framework 3.10.x virtual FPT points and hooks."""

    def __init__(
        self,
        url: str | None = None,
        token: str | None = None,
        user: str | None = None,
        password: str | None = None,
        app_id: str | None = None,
        hook_id: str | None = None,
        timeout: float = 10.0,
    ):
        self.url = (url if url is not None else os.environ.get("NF_URL", "")).strip().rstrip("/")
        self.token = (token if token is not None else os.environ.get("NF_TOKEN", "")).strip()
        self.user = (user if user is not None else os.environ.get("NF_USER", "")).strip()
        self.password = (password if password is not None else os.environ.get("NF_PASS", "")).strip()
        self.app_id = (app_id or os.environ.get("NF_APP_ID", "cdl-fpt-demo")).strip()
        self.hook_id = (hook_id or os.environ.get("NF_HOOK_ID", "fpt-blast")).strip()
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.url)

    def _call(self, method: str, path: str, body=None) -> dict:
        if not self.configured:
            raise RuntimeError("NF_URL is not configured")
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.user and self.password:
            raw = f"{self.user}:{self.password}".encode("utf-8")
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
        req = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            text = resp.read().decode("utf-8")
            return json.loads(text) if text.strip() else {}

    def read_points(self) -> dict[str, dict]:
        """Read latest values of all cdl-fpt-demo virtual points in NF's automation layer."""
        found: dict[str, dict] = {}
        offset = 0
        page_size = 200
        for _ in range(10):
            page = self._call("GET", f"/api/v1/point/points?layer=automation&page_size={page_size}&page_offset={offset}")
            pts = page.get("points") or []
            for p in pts:
                attrs = p.get("attrs") or {}
                name = str(p.get("name") or "")
                if attrs.get("source") == self.app_id or name.startswith("fpt_"):
                    latest = p.get("latestValue") or {}
                    found[name] = {
                        "uuid": p.get("uuid", ""),
                        "value": _extract_number(latest),
                        "ts": latest.get("ts"),
                        "units": attrs.get("units", ""),
                    }
            if len(pts) < page_size:
                break
            offset += page_size
        return found

    def status(self) -> dict:
        base = {
            "configured": self.configured,
            "connected": False,
            "url": self.url,
            "app_id": self.app_id,
            "hook_id": self.hook_id,
            "points": {},
            "last_run": None,
            "error": None,
        }
        if not self.configured:
            return base
        try:
            pts = self.read_points()
            runs = self._call("GET", f"/api/v1/apps/{self.app_id}/hooks/{self.hook_id}/runs?page_size=1")
            latest = (runs.get("runs") or [None])[0]
            base["connected"] = True
            base["points"] = pts
            if latest:
                base["last_run"] = {
                    "pid": latest.get("pid"),
                    "state": latest.get("state"),
                    "args": latest.get("args"),
                    "startTime": latest.get("startTime") or latest.get("enqueuedTime"),
                }
        except Exception as exc:
            base["error"] = str(exc)
        return base

    def write_command(self, payload: dict) -> dict:
        """Trigger the NF FPT hook with flat string args and return refreshed status."""
        if not self.configured:
            raise RuntimeError("NF_URL is not configured")
        mode = str(payload.get("mode", "schedule")).lower().strip()
        if mode not in VALID_MODES:
            raise ValueError(f"mode must be one of {sorted(VALID_MODES)}")
        args: dict[str, str] = {"mode": mode}
        for key in ("elapsed", "heat_setpoint_c", "cool_setpoint_c", "zone_temp_c", "outdoor_temp_c"):
            val = payload.get(key)
            if val is not None and str(val).strip() != "":
                args[key] = str(float(val))
        trig = self._call("POST", f"/api/v1/apps/{self.app_id}/hooks/{self.hook_id}", args)
        pid = str(trig.get("pid", ""))
        # Briefly wait for the fast on-demand hook to finish writing virtual points.
        for _ in range(12):
            time.sleep(0.5)
            runs = self._call("GET", f"/api/v1/apps/{self.app_id}/hooks/{self.hook_id}/runs?page_size=1")
            latest = (runs.get("runs") or [None])[0]
            if latest and (not pid or str(latest.get("pid", "")) == pid):
                if latest.get("state") in ("STATE_SUCCESS", "STATE_FAILED", "STATE_ABORTED"):
                    break
        return {"ok": True, "trigger": trig, "args": args, "status": self.status()}

    @staticmethod
    def to_live_msg(points: dict[str, dict]) -> dict:
        """Map live NF virtual FPT points into the /api/live JSON schema Unity expects."""
        def val(name: str, default: float) -> float:
            entry = points.get(name) or {}
            return float(entry["value"]) if entry.get("value") is not None else default

        zone_c = round(val("fpt_zone_temp_c", 20.0), 3)
        supply_c = round(val("fpt_supply_temp_c", zone_c), 3)
        heating = bool(round(val("fpt_heating", 0.0)))
        cooling = bool(round(val("fpt_cooling", 0.0)))
        active = bool(round(val("fpt_active", 0.0)))
        now = datetime.now(timezone.utc)
        heat_w = 3400.0 if heating else (1800.0 if (not active and supply_c > zone_c + 1.0) else 0.0)
        cool_w = 2600.0 if cooling else 0.0
        return {
            "time": now.strftime("NF %H:%M:%S UTC"),
            "outdoor": 0.0,
            "names": ["ZONE ONE"],
            "temps": [zone_c],
            "surfNames": [],
            "surfTemps": [],
            "month": now.month,
            "day": now.day,
            "hour": now.hour,
            "minute": now.minute,
            "stepsPerHour": 6,
            "hvacNames": ["ZONE ONE"],
            "heatW": [heat_w],
            "coolW": [cool_w],
            "cdlHeating": heating,
            "cdlCooling": cooling,
            "nfActive": active,
            "nfSupplyC": supply_c,
            "nfHeatSpC": round(val("fpt_heat_setpoint_c", 21.0), 2),
            "nfCoolSpC": round(val("fpt_cool_setpoint_c", 24.0), 2),
            "source": "nf",
        }
