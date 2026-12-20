"""Serve the Lesson 5 WebGL viewer and a small live-data API, with Flask.

Usage:
  python flask_app.py                        # http://127.0.0.1:5005/  (webgl/ from build_webgl.py)
  python flask_app.py --live energyplus      # also start an EnergyPlus run at launch
  python flask_app.py --port 8080 --host 0.0.0.0

Routes:
  GET  /                      webgl/index.html (Unity WebGL build)
  GET  /<path>                Build/, TemplateData/, StreamingAssets/ files, with the headers Unity needs:
                              Content-Encoding: gzip|br for .gz/.br/.unityweb, Content-Type application/wasm,
                              application/javascript or application/octet-stream
  GET  /api/health            {"ok", "webgl", "results"}
  GET  /api/live              {"status", "source", "seq", "msg"}: the newest timestep, polled by the viewer
  POST /api/live/start?mode=energyplus|replay[&delay=s]
                              energyplus: run live_stream.py (EnergyPlus Python API, Jan 1-7) and relay its UDP
                              messages; replay: step through the stored hourly results (Jan 1-7)
  POST /api/live/stop

A browser cannot open UDP sockets, so the Unity WebGL player polls /api/live instead of listening for
live_stream.py's datagrams; this server listens for them on --udp-port and keeps the newest one.
Every value in /api/live comes from EnergyPlus (live run or stored results); nothing is interpolated.
Ported from the SwordTest / Farm Horror pythonanywhere_flask host.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nf_bridge import NFBridge

HERE = Path(__file__).resolve().parent
WEBGL_ROOT = HERE / "webgl"
STREAMING = HERE / "UnityViewer" / "Assets" / "StreamingAssets"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def find_build_root() -> Path | None:
    """Folder that holds index.html: webgl/, or one folder down (webgl/<Name>/index.html)."""
    if (WEBGL_ROOT / "index.html").is_file():
        return WEBGL_ROOT
    if WEBGL_ROOT.is_dir():
        for sub in sorted(p for p in WEBGL_ROOT.iterdir() if p.is_dir()):
            if (sub / "index.html").is_file():
                return sub
    return None


def sniff_encoding(path: Path) -> str | None:
    """gzip / brotli for Unity compressed build files (by extension, or magic bytes for .unityweb)."""
    lower = path.name.lower()
    if lower.endswith(".gz"):
        return "gzip"
    if lower.endswith(".br"):
        return "br"
    if lower.endswith(".unityweb"):
        with open(path, "rb") as fh:
            return "gzip" if fh.read(2) == b"\x1f\x8b" else "br"
    return None


class LiveHub:
    """Newest live message plus the state of the stream that produces it."""

    def __init__(self, udp_port: int):
        self.udp_port = udp_port
        self.lock = threading.Lock()
        self.seq = 0
        self.msg = None
        self.status = "idle"      # idle | running | finished | failed
        self.source = "none"      # none | energyplus | replay
        self.proc = None
        self.stop_event = threading.Event()
        threading.Thread(target=self._listen, daemon=True).start()

    def snapshot(self):
        with self.lock:
            return {"status": self.status, "source": self.source, "seq": self.seq, "msg": self.msg}

    def _publish(self, msg, source):
        with self.lock:
            msg["source"] = source
            self.seq += 1
            self.msg = msg

    def _listen(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", self.udp_port))
        while True:
            data, _ = sock.recvfrom(65535)
            try:
                msg = json.loads(data)
            except ValueError:
                continue
            if self.source == "energyplus":
                self._publish(msg, "energyplus")

    def _reset(self, source):
        self.stop()
        with self.lock:
            self.seq, self.msg, self.status, self.source = 0, None, "running", source
        self.stop_event = threading.Event()

    def start_energyplus(self, delay: float):
        if self.status == "running" and self.source == "energyplus":
            return
        self._reset("energyplus")
        log = HERE / "results" / "flask_live_stream.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(HERE / "live_stream.py"), "--port", str(self.udp_port), "--delay", str(delay)]
        with open(log, "w", encoding="utf-8") as fh:
            self.proc = subprocess.Popen(cmd, cwd=HERE, stdout=fh, stderr=subprocess.STDOUT)
        proc = self.proc

        def wait():
            code = proc.wait()
            time.sleep(0.3)  # let the last datagrams arrive
            with self.lock:
                if self.proc is proc:
                    self.status = "finished" if code == 0 else "failed"
        threading.Thread(target=wait, daemon=True).start()

    def start_replay(self, delay: float, start: int = 0, hours: int = 168):
        """Step through the hourly results exported by export_results.py, one hour per delay seconds."""
        meta_path = STREAMING / "results_meta.json"
        if not meta_path.exists():
            raise FileNotFoundError("results_meta.json missing; run run_all.py")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        n = meta["hours"]

        def load(name):
            raw = (STREAMING / name).read_bytes()
            if len(raw) % 4:
                raise ValueError(f"{name} is not a complete float32 array")
            return struct.unpack(f"<{len(raw) // 4}f", raw)
        zone_t, surf_t = load("results_zone_temps.bin"), load("results_surf_temps.bin")
        heat, cool = load("results_heat.bin"), load("results_cool.bin")
        zones, surfaces = meta["zones"], meta["surfaces"]
        if (len(meta["month"]) != n or len(meta["day"]) != n or len(meta["hour"]) != n
                or len(meta["outdoor"]) != n or len(zone_t) != len(zones) * n
                or len(surf_t) != len(surfaces) * n or len(heat) != len(zones) * n
                or len(cool) != len(zones) * n):
            raise ValueError("Replay arrays do not match result metadata dimensions")
        if not all(math.isfinite(v) for v in (*zone_t, *surf_t, *meta["outdoor"])):
            raise ValueError("Replay needs finite outdoor, zone-air and inside-surface temperatures for every hour")
        self._reset("replay")
        stop = self.stop_event

        def run():
            for h in range(start, min(n, start + hours)):
                if stop.is_set():
                    return
                hour = meta["hour"][h]  # 1-24, end of the hour
                hvac_indices = [z for z in range(len(zones))
                                if math.isfinite(heat[z * n + h]) and math.isfinite(cool[z * n + h])]
                msg = {
                    "time": f"{MONTHS[meta['month'][h] - 1]} {meta['day'][h]:02d} {hour:02d}:00",
                    "outdoor": meta["outdoor"][h],
                    "names": zones, "temps": [round(zone_t[z * n + h], 3) for z in range(len(zones))],
                    "surfNames": surfaces,
                    "surfTemps": [round(surf_t[s * n + h], 3) for s in range(len(surfaces))],
                    "month": meta["month"][h], "day": meta["day"][h], "hour": hour, "minute": 0, "stepsPerHour": 1,
                    # JSON has no NaN. Omit zones without both reported rates so
                    # the viewer displays HVAC as unavailable instead of IDLE.
                    "hvacNames": [zones[z] for z in hvac_indices],
                    "heatW": [round(heat[z * n + h] * 1000, 1) for z in hvac_indices],
                    "coolW": [round(cool[z * n + h] * 1000, 1) for z in hvac_indices],
                }
                self._publish(msg, "replay")
                stop.wait(delay)
            with self.lock:
                if self.stop_event is stop:
                    self.status = "finished"
        threading.Thread(target=run, daemon=True).start()

    def start_nf(self, bridge: NFBridge, delay: float = 2.0):
        """Poll live Normal Framework virtual FPT points and relay them into /api/live."""
        if not bridge.configured:
            raise ValueError("NF_URL is not configured")
        self._reset("nf")
        stop = self.stop_event

        def run():
            while not stop.is_set():
                st = bridge.status()
                if st.get("connected"):
                    self._publish(NFBridge.to_live_msg(st.get("points") or {}), "nf")
                stop.wait(max(delay, 0.5))

        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        self.stop_event.set()
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        with self.lock:
            if self.status == "running":
                self.status = "idle"


app = Flask(__name__)
hub: LiveHub | None = None


def get_hub() -> LiveHub:
    global hub
    if hub is None:
        hub = LiveHub(int(os.environ.get("LESSON05_UDP_PORT", "8766")))
    return hub


@app.get("/api/health")
def health():
    return jsonify(ok=True, webgl=find_build_root() is not None, results=(STREAMING / "results_meta.json").exists())


@app.get("/api/live")
def live():
    response = jsonify(get_hub().snapshot())
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/live/start")
def live_start():
    mode = request.args.get("mode", "energyplus")
    delay = float(request.args.get("delay", "0.05" if mode == "energyplus" else "0.25"))
    delay = min(max(delay, 0.0), 5.0)
    try:
        if mode == "energyplus":
            get_hub().start_energyplus(delay)
        elif mode == "replay":
            get_hub().start_replay(delay)
        elif mode == "nf":
            get_hub().start_nf(get_nf_bridge(), max(delay, 0.5))
        else:
            abort(400, description="mode must be energyplus, replay, or nf")
    except (FileNotFoundError, ValueError, struct.error) as exc:
        abort(409, description=str(exc))
    return jsonify(get_hub().snapshot())


@app.post("/api/live/stop")
def live_stop():
    get_hub().stop()
    return jsonify(get_hub().snapshot())


def get_nf_bridge() -> NFBridge:
    return NFBridge()


@app.get("/api/nf/status")
def nf_status():
    resp = jsonify(get_nf_bridge().status())
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/nf/write")
def nf_write():
    bridge = get_nf_bridge()
    if not bridge.configured:
        abort(409, description="NF_URL is not configured")
    payload = request.get_json(silent=True) or {}
    try:
        result = bridge.write_command(payload)
    except ValueError as exc:
        abort(400, description=str(exc))
    except Exception as exc:
        abort(502, description=str(exc))
    st = result.get("status") or {}
    if st.get("connected"):
        get_hub()._publish(NFBridge.to_live_msg(st.get("points") or {}), "nf")
    return jsonify(result)


@app.get("/nf-bar.js")
def nf_bar_script():
    return send_from_directory(HERE, "nf_bar.js", mimetype="application/javascript")


@app.get("/")
def index():
    root = find_build_root()
    if root is None:
        abort(404, description="WebGL build missing. Run build_webgl.py (writes labs/tutorial05/webgl/).")
    html = (root / "index.html").read_text(encoding="utf-8")
    tag = '<script src="/nf-bar.js" defer></script>'
    if tag not in html and "</body>" in html:
        html = html.replace("</body>", tag + "</body>", 1)
    return Response(html, mimetype="text/html")


@app.get("/<path:asset_path>")
def webgl_assets(asset_path: str):
    """Serve Build/, TemplateData/, StreamingAssets/ and any other WebGL files."""
    root = find_build_root()
    if root is None:
        abort(404)
    target = (root / asset_path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        abort(404)
    response = send_from_directory(root, asset_path)
    enc = sniff_encoding(target)
    if enc:
        response.headers["Content-Encoding"] = enc
    # type of the file inside the compression: webgl.wasm.gz -> .wasm (and geometry.json stays JSON)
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


application = app  # WSGI entry (e.g. PythonAnywhere): from flask_app import application


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "5005")))
    ap.add_argument("--udp-port", type=int, default=8766, help="where live_stream.py sends to this server")
    ap.add_argument("--live", choices=["none", "energyplus", "replay", "nf"], default="none", help="start a stream at launch")
    ap.add_argument("--delay", type=float, default=0.05, help="seconds per timestep for --live")
    args = ap.parse_args()
    os.environ["LESSON05_UDP_PORT"] = str(args.udp_port)
    if find_build_root() is None:
        print("WARNING: no webgl/index.html yet; run build_webgl.py. /api/* still works.", flush=True)
    if args.live == "energyplus":
        get_hub().start_energyplus(args.delay)
    elif args.live == "replay":
        get_hub().start_replay(args.delay)
    elif args.live == "nf":
        get_hub().start_nf(get_nf_bridge(), max(args.delay, 0.5))
    print(f"Lesson 5 viewer: http://{args.host}:{args.port}/  (live API /api/live, UDP in on 127.0.0.1:{args.udp_port})", flush=True)
    app.run(host=args.host, port=args.port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
