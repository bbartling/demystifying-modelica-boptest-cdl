"""Lesson 9: serve the Lesson 5 Unity WebGL viewer and bridge it to a live BOPTEST session, with Flask.

  python flask_app.py                                  # BOPTEST at http://127.0.0.1:5000, viewer at http://127.0.0.1:5009/
  python flask_app.py --boptest https://api.boptest.net

Routes (same contract the Unity viewer already uses in Lesson 5):
  GET  /                      Lesson 5 prebuilt Unity WebGL viewer + the shared twin overlay (twin_ui.js) and BOPTEST control bar (boptest_bar.js)
  GET  /<asset>               Lesson 5 WebGL files with the Content-Encoding/Content-Type headers Unity needs
  GET  /api/live              {"status", "source", "seq", "msg"} newest BOPTEST sample mapped for Unity
  POST /api/live/start?mode=boptest
  POST /api/live/stop
  GET  /api/boptest/status    session state, latest sample, CDL calls, KPI
  POST /api/boptest/command   {"action": "start|pause|resume|step|stop", "mode": "cdl|baseline|setback",
                               "heat_sp_c": 21, "period": "peak_heat_day", "step_s": 900}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory

HERE = Path(__file__).resolve().parent
LESSON05 = HERE.parent / "tutorial05"
TWIN_DIST = HERE.parent / "twin_viewer" / "dist"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(LESSON05))
from boptest_client import BoptestClient
from flask_app import find_build_root, sniff_encoding  # Lesson 5 WebGL helpers, reused unchanged
from heat_pump_case import TESTCASE, Supervisor, house_setpoints, to_live_msg
from simulate import DEFAULT_URL, record


class BoptestLoop:
    """Owns one BOPTEST session and advances it on a wall-clock timer while running."""

    def __init__(self, url: str, pace_s: float = 1.0, step_s: float = 900.0):
        self.url, self.pace_s, self.step_s = url, pace_s, step_s
        self.lock = threading.Lock()
        self.client: BoptestClient | None = None
        self.supervisor: Supervisor | None = None
        self.sample: dict | None = None
        self.rows: list[dict] = []
        self.status = "idle"       # idle | starting | running | paused | finished | failed
        self.error: str | None = None
        self.kpi: dict | None = None
        self.seq = 0
        self.msg = None
        self.mode = "cdl"
        self.period = "peak_heat_day"
        self.signals: dict = {}
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None

    def snapshot(self) -> dict:
        with self.lock:
            state = {"starting": "running", "paused": "running"}.get(self.status, self.status)
            return {"status": state, "source": "boptest", "seq": self.seq, "msg": self.msg}

    def info(self) -> dict:
        with self.lock:
            sup = self.supervisor
            return {
                "status": self.status, "error": self.error, "url": self.url, "testcase": TESTCASE,
                "testid": self.client.testid if self.client else None, "mode": self.mode, "period": self.period,
                "steps": len(self.rows), "step_s": self.step_s, "latest": self.rows[-1] if self.rows else None,
                "cdl_heating": sup.heating if sup else None, "cdl_cooling": sup.cooling if sup else None,
                "heat_sp_c": sup.heat_sp_c if sup else None, "setback_c": sup.setback_c if sup else None,
                "kpi": self.kpi,
            }

    def start(self, mode: str = "cdl", period: str = "peak_heat_day", heat_sp_c: float | None = None,
              step_s: float | None = None) -> None:
        self.stop()
        heat_default, cool_sp = house_setpoints()
        with self.lock:
            self.mode, self.period = mode, period
            self.step_s = step_s or self.step_s
            self.supervisor = Supervisor(heat_sp_c or heat_default, cool_sp, mode=mode)
            self.rows, self.kpi, self.error, self.sample = [], None, None, None
            self.seq, self.msg = 0, None
            self.status = "starting"
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(self.wake,), daemon=True)
        self.thread.start()

    def _publish(self, sample: dict) -> None:
        row = record(sample, self.supervisor, self.mode)
        self.rows.append(row)
        self.seq += 1
        self.msg = to_live_msg(sample, self.supervisor)

    def _run(self, wake: threading.Event) -> None:
        client = BoptestClient(self.url)
        try:
            sample = client.start(TESTCASE, scenario={"time_period": self.period, "electricity_price": "constant"},
                                  step_s=self.step_s)
            with self.lock:
                self.client, self.sample = client, sample
                self.signals = {} if self.mode == "baseline" else self.supervisor.command(sample)
                self.status = "running"
            while not wake.is_set():
                with self.lock:
                    paused = self.status == "paused"
                    signals = dict(self.signals)
                if not paused:
                    previous = float(sample["time"])
                    sample = client.advance(signals)
                    with self.lock:
                        self.sample = sample
                        self._publish(sample)
                        if self.mode != "baseline":
                            self.signals = self.supervisor.command(sample)
                        if len(self.rows) >= int(14 * 86400 / self.step_s):
                            self.status = "finished"
                            self.kpi = client.kpi()
                            break
                wake.wait(self.pace_s)
            with self.lock:
                if self.kpi is None and self.rows:
                    self.kpi = client.kpi()
        except Exception as exc:  # whatever ends the thread has to show in the bar
            with self.lock:
                self.status, self.error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            client.stop(quiet=True)

    def command(self, payload: dict) -> None:
        action = str(payload.get("action", "")).lower()
        if action == "start":
            mode = str(payload.get("mode", "cdl"))
            if mode not in ("cdl", "baseline", "setback"):
                raise ValueError("mode must be cdl, baseline or setback")
            heat, step = payload.get("heat_sp_c"), payload.get("step_s")
            step_s = float(step) if step not in (None, "") else None
            if step_s is not None and not 60 <= step_s <= 3600:
                raise ValueError("step_s must be from 60 to 3600")
            self.start(mode, str(payload.get("period", "peak_heat_day")), float(heat) if heat not in (None, "") else None, step_s)
            return
        with self.lock:
            if action == "pause" and self.status == "running":
                self.status = "paused"
            elif action == "resume" and self.status == "paused":
                self.status = "running"
            elif action == "setpoint":
                if self.supervisor is None:
                    raise ValueError("no session")
                self.supervisor.heat_sp_c = float(payload["heat_sp_c"])
                if self.sample is not None and self.mode != "baseline":
                    self.signals = self.supervisor.command(self.sample)
            elif action == "stop":
                pass
            elif action == "step":
                if self.client is None or self.status not in ("running", "paused"):
                    raise ValueError("no active session")
                client, signals = self.client, dict(self.signals)
                sample = self.sample
            elif action not in ("pause", "resume", "setpoint", "step"):
                raise ValueError("action must be start, pause, resume, setpoint, step or stop")
        if action == "step":
            new_sample = client.advance(signals)
            with self.lock:
                self.sample = new_sample
                self._publish(new_sample)
                if self.mode != "baseline" and self.supervisor is not None:
                    self.signals = self.supervisor.command(new_sample)
        if action == "stop":
            self.stop()

    def stop(self) -> None:
        self.wake.set()
        thread, self.thread = self.thread, None
        if thread and thread.is_alive():
            thread.join(timeout=30)
        with self.lock:
            if self.status in ("running", "paused", "starting"):
                self.status = "idle"


app = Flask(__name__)
loop: BoptestLoop | None = None


def find_twin_dist() -> Path | None:
    return TWIN_DIST if (TWIN_DIST / "index.html").is_file() else None


def get_loop() -> BoptestLoop:
    global loop
    if loop is None:
        loop = BoptestLoop(os.environ.get("BOPTEST_URL", DEFAULT_URL),
                           pace_s=float(os.environ.get("BOPTEST_PACE_S", "1.0")))
    return loop


@app.get("/api/health")
def health():
    return jsonify(ok=True, twin=find_twin_dist() is not None, webgl=find_build_root() is not None, boptest=get_loop().url)


@app.get("/api/live")
def live():
    resp = jsonify(get_loop().snapshot())
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/live/start")
def live_start():
    mode = request.args.get("mode", "boptest")
    if mode not in ("boptest", "nf"):
        abort(400, description="Lesson 9 streams BOPTEST only (mode=boptest)")
    # Unity posts this when its Live box is ticked. A session started from the bar keeps its mode and setpoint.
    if get_loop().info()["status"] not in ("starting", "running", "paused"):
        get_loop().start(request.args.get("controller", "cdl"))
    return jsonify(get_loop().snapshot())


@app.post("/api/live/stop")
def live_stop():
    get_loop().stop()
    return jsonify(get_loop().snapshot())


@app.get("/api/boptest/status")
def bop_status():
    resp = jsonify(get_loop().info())
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/boptest/command")
def bop_command():
    payload = request.get_json(silent=True) or {}
    try:
        get_loop().command(payload)
    except (ValueError, KeyError) as exc:
        abort(400, description=str(exc))
    return jsonify(get_loop().info())


@app.get("/boptest_bar.js")
def bar():
    return send_from_directory(HERE, "boptest_bar.js", mimetype="application/javascript")


@app.get("/twin_ui.js")
def ui():
    """Shared overlay (header, controls, bench / twin / delta cards), also packaged into the Lesson 10 app."""
    return send_from_directory(HERE, "twin_ui.js", mimetype="application/javascript")


def _unity_index_html() -> str:
    root = find_build_root()
    if root is None:
        abort(404, description="Lesson 5 webgl/index.html missing")
    html = (root / "index.html").read_text(encoding="utf-8")
    tag = '<script src="/twin_ui.js" defer></script><script src="/boptest_bar.js" defer></script>'
    if tag not in html and "</body>" in html:
        html = html.replace("</body>", tag + "</body>", 1)
    return html


@app.get("/")
def index():
    twin = find_twin_dist()
    if twin is not None:
        return Response((twin / "index.html").read_text(encoding="utf-8"), mimetype="text/html")
    return Response(_unity_index_html(), mimetype="text/html")


@app.get("/unity/")
@app.get("/unity")
def unity_viewer():
    return Response(_unity_index_html(), mimetype="text/html")


def _send_build_file(root: Path, asset_path: str):
    target = (root / asset_path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        abort(404)
    response = send_from_directory(root, asset_path)
    enc = sniff_encoding(target)
    if enc:
        response.headers["Content-Encoding"] = enc
    inner = target.name.lower()
    for ext in (".gz", ".br", ".unityweb"):
        if inner.endswith(ext):
            inner = inner[: -len(ext)]
    if inner.endswith(".wasm"):
        response.headers["Content-Type"] = "application/wasm"
    elif inner.endswith(".js"):
        response.headers["Content-Type"] = "application/javascript"
    elif inner.endswith(".data"):
        response.headers["Content-Type"] = "application/octet-stream"
    return response


@app.get("/unity/<path:asset_path>")
def unity_assets(asset_path: str):
    root = find_build_root()
    if root is None:
        abort(404)
    return _send_build_file(root, asset_path)


@app.get("/<path:asset_path>")
def assets(asset_path: str):
    twin = find_twin_dist()
    if twin is not None and (twin / asset_path).is_file():
        return _send_build_file(twin, asset_path)
    root = find_build_root()
    if root is None:
        abort(404)
    return _send_build_file(root, asset_path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5009)
    ap.add_argument("--boptest", default=DEFAULT_URL, help="BOPTEST REST base URL (env BOPTEST_URL)")
    ap.add_argument("--pace", type=float, default=1.0, help="wall seconds per BOPTEST step")
    args = ap.parse_args()
    os.environ["BOPTEST_URL"] = args.boptest
    get_loop().pace_s = args.pace
    print(f"Lesson 9 BOPTEST viewer: http://{args.host}:{args.port}/  (BOPTEST at {args.boptest})", flush=True)
    app.run(host=args.host, port=args.port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
