"""Local test double of the BOPTEST 0.9 REST service for bestest_hydronic_heat_pump.

It speaks the real endpoint shapes (envelopes, async select, plain-text stop, JSON-string status) and moves a
first-order room model so controller logic can be tested without Docker. It is not physics evidence.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INPUTS = {
    "oveTSet_u": {"Unit": "K", "Minimum": 278.15, "Maximum": 308.15, "Description": "Zone operative temperature setpoint"},
    "oveTSet_activate": {"Unit": "1", "Minimum": 0, "Maximum": 1, "Description": "Activation"},
    "oveHeaPumY_u": {"Unit": "1", "Minimum": 0.0, "Maximum": 1.0, "Description": "Compressor"},
    "oveHeaPumY_activate": {"Unit": "1", "Minimum": 0, "Maximum": 1, "Description": "Activation"},
    "oveFan_u": {"Unit": "1", "Minimum": 0, "Maximum": 1, "Description": "Evaporator fan"},
    "oveFan_activate": {"Unit": "1", "Minimum": 0, "Maximum": 1, "Description": "Activation"},
}
MEASUREMENTS = {k: {"Unit": u} for k, u in {
    "reaTZon_y": "K", "weaSta_reaWeaTDryBul_y": "K", "reaTSup_y": "K", "reaPHeaPum_y": "W",
    "reaQFloHea_y": "W", "reaTSetHea_y": "K", "oveTSet_y": "K", "reaPFan_y": "W"}.items()}
RENAMED = {  # second test case for the case-profile tests: same toy room, other point names
    "reaTZon_y": "zonLiv_TAir_y", "weaSta_reaWeaTDryBul_y": "wea_TOut_y", "reaTSup_y": "loo_TSup_y",
    "reaPHeaPum_y": "hp_PEle_y", "reaQFloHea_y": "flo_QHea_y", "reaTSetHea_y": "con_TSetSch_y",
    "oveTSet_u": "con_TSetOve_u", "oveTSet_activate": "con_TSetOve_activate"}
PERIOD_START = {"cold_week": 30 * 86400.0, "peak_heat_day": 23 * 86400.0, "typical_heat_day": 115 * 86400.0}


NATIVE_K = 273.15 + 21.2  # native overwrite-block signal; not the same number as the schedule reaTSetHea_y


class Session:
    def __init__(self, testcase="bestest_hydronic_heat_pump"):
        self.names = RENAMED if testcase == "mock_two_name_house" else {}
        self.time = 0.0
        self.step = 3600.0
        self.zone = 273.15 + 21.9  # warm start like the real case: the thermostat switches off, then on
        self.override = None
        self.energy_j = 0.0
        self.discomfort = 0.0
        self.stopped = False
        self.pending = None
        self.heat = 0.0
        self.fan = None  # None: released, the fan follows the heat pump

    def out(self, points):
        return {self.names.get(k, k): v for k, v in points.items()}

    def sample(self):
        # Like BOPTEST, oveTSet_u returns the overwrite block output: the native signal while released.
        setpoint = self.override if self.override is not None else NATIVE_K
        fan = self.fan if self.fan is not None else (1.0 if self.heat else 0.0)
        return self.out({
            "oveFan_u": fan, "oveFan_activate": 1 if self.fan is not None else 0, "reaPFan_y": 510.2 if fan else 0.0,
            "time": self.time, "reaTZon_y": self.zone, "weaSta_reaWeaTDryBul_y": 273.15 - 2.0,
            "reaTSup_y": 273.15 + 35.0, "reaPHeaPum_y": self.heat / 3.0,
            "reaQFloHea_y": self.heat, "reaTSetHea_y": 273.15 + 21.0,
            "oveTSet_u": setpoint, "oveTSet_activate": 1 if self.override is not None else 0,
        })

    def advance(self, signals):
        back = {new: old for old, new in self.names.items()}
        signals = {back.get(k, k): v for k, v in signals.items()}
        if "oveTSet_activate" in signals:
            self.override = float(signals.get("oveTSet_u", 294.15)) if float(signals["oveTSet_activate"]) >= 0.5 else None
        if "oveFan_activate" in signals:
            self.fan = float(signals.get("oveFan_u", 1)) if float(signals["oveFan_activate"]) >= 0.5 else None
        setpoint = self.override if self.override is not None else NATIVE_K
        heat = self.heat = 7000.0 if self.zone < setpoint - 0.2 else 0.0
        hours = self.step / 3600
        outdoor = 273.15 - 2.0
        self.zone += ((outdoor - self.zone) / 60.0 + heat / 2500.0) * hours
        self.energy_j += heat / 3.0 * self.step
        self.discomfort += max(0.0, (273.15 + 21.0 - 0.5) - self.zone) * hours
        self.time += self.step
        return self.sample()


class MockBoptest:
    def __init__(self):
        self.sessions: dict[str, Session] = {}
        self.calls: list[tuple[str, str]] = []
        self.counter = 0
        self.busy = False  # True: every new test stays Queued, as when another client holds the only worker
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype="application/json"):
                raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}") if n else {}

            def _route(self, method):
                path = self.path.split("?")[0].strip("/")
                mock.calls.append((method, path))
                parts = path.split("/")
                ok = lambda payload: self._send(200, {"status": 200, "message": "ok", "payload": payload})
                if path == "version":
                    return ok({"version": "0.9.0", "test_double": True})
                if parts[0] == "testcases" and parts[-1] in ("select", "select-async") and method == "POST":
                    mock.counter += 1
                    tid = f"mock-{mock.counter}"
                    mock.sessions[tid] = Session(parts[1])
                    return self._send(200, {"testid": tid})
                if len(parts) != 2:
                    return self._send(404, {"status": 404, "message": "not found", "payload": None})
                route, tid = parts
                s = mock.sessions.get(tid)
                if s is None or s.stopped:
                    return self._send(400, {"status": 400, "message": f"Invalid testid: {tid}", "payload": None})
                body = self._body() if method in ("POST", "PUT") else {}
                if route == "status":
                    return self._send(200, json.dumps("Queued" if mock.busy else "Running"))
                if route == "scenario" and method == "PUT":
                    s.time = PERIOD_START.get(body.get("time_period"), 0.0)
                    return ok({"time_period": body.get("time_period")})
                if route == "initialize":
                    s.time = float(body.get("start_time", 0))
                    return ok(s.sample())
                if route == "step":
                    if method == "PUT":
                        s.step = float(body["step"])
                    return ok(s.step)
                if route == "inputs":
                    return ok(s.out(INPUTS))
                if route == "measurements":
                    return ok(s.out(MEASUREMENTS))
                if route == "advance":
                    return ok(s.advance(body or {}))
                if route == "kpi":
                    return ok({"ener_tot": s.energy_j / 3.6e6 / 192.0, "tdis_tot": s.discomfort,
                               "cost_tot": 0.1, "pele_tot": 0.0})
                if route == "results":
                    return ok({name: [0.0] for name in body.get("point_names", [])})
                if route == "stop":
                    s.stopped = True
                    return self._send(200, f"Test {tid} stopped.", "text/html")
                return self._send(404, {"status": 404, "message": "not found", "payload": None})

            def do_GET(self):
                self._route("GET")

            def do_POST(self):
                self._route("POST")

            def do_PUT(self):
                self._route("PUT")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def stopped_count(self):
        return sum(1 for s in self.sessions.values() if s.stopped)
