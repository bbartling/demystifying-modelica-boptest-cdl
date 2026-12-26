"""Small standard-library client for the upstream IBPSA BOPTEST 0.9 REST service.

BOPTEST owns the session: select a test case, initialize it, set the step, advance with
supervisory inputs, read KPIs, stop. Every response except select/status/stop is wrapped as
{"status": 200, "message": ..., "payload": ...}; errors can arrive as HTTP 400 with that envelope.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request

EXPECTED_VERSION = "0.9.0"


class BoptestError(RuntimeError):
    pass


class BoptestClient:
    def __init__(self, base_url: str = "http://127.0.0.1:5000", timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.testid: str | None = None

    # --- HTTP -------------------------------------------------------------------------------
    def request(self, method: str, path: str, body=None, timeout: float | None = None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base_url + "/" + path.lstrip("/"), data=data,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raise BoptestError(f"{method} {path}: HTTP {exc.code} {exc.read().decode('utf-8', 'replace')[:300]}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise BoptestError(f"{method} {path}: {exc}") from exc
        if path.startswith("stop/"):
            return raw  # BOPTEST answers stop with plain text
        try:
            result = json.loads(raw)
        except ValueError:
            if path.startswith("status/") and raw.strip():
                return raw.strip().strip('"')  # some deployments answer status as plain text
            raise BoptestError(f"{method} {path}: response is not JSON: {raw[:200]}")
        if isinstance(result, dict) and "status" in result and result["status"] != 200:
            raise BoptestError(f"{method} {path}: {result.get('message', result['status'])}")
        return result

    def payload(self, method: str, path: str, body=None, timeout: float | None = None):
        result = self.request(method, path, body, timeout)
        if not isinstance(result, dict) or "payload" not in result:
            raise BoptestError(f"{method} {path}: response has no payload")
        return result["payload"]

    def _id(self) -> str:
        if not self.testid:
            raise BoptestError("no BOPTEST session; call start() first")
        return self.testid

    # --- Session lifecycle --------------------------------------------------------------------
    def version(self) -> str:
        payload = self.payload("GET", "version")
        return str(payload.get("version", "")) if isinstance(payload, dict) else str(payload)

    def start(self, testcase: str, scenario: dict | None = None, step_s: float = 900.0,
              start_time: float = 0.0, warmup_s: float = 0.0, wait_s: float = 900.0) -> dict:
        """Select (async), wait for Running, apply a scenario or initialize, set and check the step."""
        selected = self.request("POST", f"testcases/{testcase}/select-async", timeout=120)
        if not isinstance(selected, dict) or not selected.get("testid"):
            raise BoptestError(f"select did not return a testid: {selected!r}")
        self.testid = str(selected["testid"])
        try:
            self.wait_running(wait_s)
            if scenario:
                self.payload("PUT", f"scenario/{self.testid}", scenario, timeout=900)
                initial = self.advance({})  # first sample after the scenario initialization
            else:
                initial = self.payload("PUT", f"initialize/{self.testid}",
                                       {"start_time": start_time, "warmup_period": warmup_s}, timeout=900)
            self.payload("PUT", f"step/{self.testid}", {"step": step_s})
            actual = float(self.payload("GET", f"step/{self.testid}"))
            if abs(actual - step_s) > 1e-6:
                raise BoptestError(f"step is {actual}, expected {step_s}")
            return initial
        except Exception:
            self.stop(quiet=True)
            raise

    def wait_running(self, wait_s: float) -> None:
        deadline = time.monotonic() + wait_s
        while True:
            status = self.request("GET", f"status/{self._id()}")
            if isinstance(status, str) and status.lower() == "running":
                return
            if isinstance(status, str) and status.lower() in ("failed", "stopped", "error"):
                raise BoptestError(f"session {self.testid} is {status}")
            if time.monotonic() > deadline:
                raise BoptestError(f"session {self.testid} still {status!r} after {wait_s:.0f} s")
            time.sleep(2.0)

    def inputs(self) -> dict:
        return self.payload("GET", f"inputs/{self._id()}")

    def measurements(self) -> dict:
        return self.payload("GET", f"measurements/{self._id()}")

    def advance(self, signals: dict) -> dict:
        sample = self.payload("POST", f"advance/{self._id()}", signals, timeout=300)
        if not isinstance(sample, dict) or not _finite(sample.get("time")):
            raise BoptestError(f"advance returned no finite model time: {sample!r}")
        return sample

    def kpi(self) -> dict:
        return self.payload("GET", f"kpi/{self._id()}")

    def results(self, point_names: list[str], start_time: float, final_time: float) -> dict:
        return self.payload("PUT", f"results/{self._id()}",
                            {"point_names": point_names, "start_time": start_time, "final_time": final_time})

    def stop(self, quiet: bool = False) -> None:
        if self.testid is None:
            return
        testid, self.testid = self.testid, None
        try:
            self.request("PUT", f"stop/{testid}")
        except BoptestError:
            if not quiet:
                raise


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
