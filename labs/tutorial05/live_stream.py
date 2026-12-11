"""Run EnergyPlus through its Python API and stream temperatures to Unity over UDP.

Usage:
  python live_stream.py                 # Jan 1-7, 0.05 s pause per timestep, to udp://127.0.0.1:8765
  python live_stream.py --delay 0       # as fast as EnergyPlus runs
  python live_stream.py --selftest      # no Unity needed: listens on the port itself and counts messages

Each zone timestep (after warmup and sizing) sends one JSON datagram:
  {"time": "Jan 03 14:15", "outdoor": -4.2, "names": [zones...], "temps": [...],
   "surfNames": [surfaces...], "surfTemps": [...]}
The Unity LiveClient script receives it and recolours the house. EnergyPlus does
the physics; this script only reads values with the runtime API and forwards them.
"""
import argparse
import json
import re
import socket
import sys
import threading
import time
from pathlib import Path

from lesson05_paths import ROOT, bundled_energyplus_dir, epw_path

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def names_from_idf(idf):
    text = re.sub(r"!.*", "", Path(idf).read_text(encoding="utf-8", errors="replace"))
    zones, surfaces = [], []
    for raw in text.split(";"):
        f = [x.strip() for x in raw.strip().split(",")]
        kind = f[0].upper()
        if kind == "ZONE":
            zones.append(f[1])
        elif kind in ("BUILDINGSURFACE:DETAILED", "FENESTRATIONSURFACE:DETAILED"):
            surfaces.append(f[1])
    return zones, surfaces


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--idf", default=str(ROOT / "energyplus" / "house_live.idf"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--delay", type=float, default=0.05, help="seconds to pause after each timestep")
    ap.add_argument("--selftest", action="store_true", help="listen on the port in this process and count messages")
    args = ap.parse_args()
    if not Path(args.idf).exists():
        raise SystemExit(f"{args.idf} not found. Run make_viewer_idf.py first.")

    eplus_dir = bundled_energyplus_dir()
    sys.path.insert(0, str(eplus_dir))
    from pyenergyplus.api import EnergyPlusAPI  # noqa: E402  (ships with EnergyPlus)

    zones, surfaces = names_from_idf(args.idf)
    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    api.runtime.set_console_output_status(state, False)
    for z in zones:
        api.exchange.request_variable(state, "Zone Mean Air Temperature", z)
    for s in surfaces:
        api.exchange.request_variable(state, "Surface Inside Face Temperature", s)
    api.exchange.request_variable(state, "Site Outdoor Air Drybulb Temperature", "Environment")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    target = (args.host, args.port)
    received = []
    listener = None
    if args.selftest:
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        listener.bind(target)
        listener.settimeout(0.5)

        def listen():
            while True:
                try:
                    data, _ = listener.recvfrom(65535)
                except socket.timeout:
                    if done.is_set():
                        return
                    continue
                received.append(json.loads(data))
        done = threading.Event()
        thread = threading.Thread(target=listen, daemon=True)
        thread.start()

    handles = {}
    sent = [0]
    lows = {}

    def on_timestep(st):
        if not api.exchange.api_data_fully_ready(st) or api.exchange.warmup_flag(st):
            return
        if api.exchange.kind_of_sim(st) != 3:  # 3 = run period with weather file
            return
        if not handles:
            for z in zones:
                handles[("z", z)] = api.exchange.get_variable_handle(st, "Zone Mean Air Temperature", z)
            for s in surfaces:
                handles[("s", s)] = api.exchange.get_variable_handle(st, "Surface Inside Face Temperature", s)
            handles["oat"] = api.exchange.get_variable_handle(st, "Site Outdoor Air Drybulb Temperature", "Environment")
            missing = [k for k, h in handles.items() if h < 0]
            if missing:
                print("WARNING: no handle for", missing, flush=True)
        # zone timestep k of n ends at hour + k/n (hour() is 0-23)
        n = max(1, api.exchange.num_time_steps_in_hour(st))
        hh, mm = divmod(api.exchange.hour(st) * 60 + api.exchange.zone_time_step_number(st) * 60 // n, 60)
        stamp = f"{MONTHS[api.exchange.month(st) - 1]} {api.exchange.day_of_month(st):02d} {hh:02d}:{mm:02d}"
        zt = [round(api.exchange.get_variable_value(st, handles[("z", z)]), 3) for z in zones]
        stv = [round(api.exchange.get_variable_value(st, handles[("s", s)]), 3) for s in surfaces]
        oat = round(api.exchange.get_variable_value(st, handles["oat"]), 2)
        msg = {"time": stamp, "outdoor": oat, "names": zones, "temps": zt, "surfNames": surfaces, "surfTemps": stv}
        sock.sendto(json.dumps(msg).encode(), target)
        for z, t in zip(zones, zt):
            lows[z] = min(lows.get(z, 1e9), t)
        sent[0] += 1
        if sent[0] == 1 or sent[0] % 96 == 0:
            print(f"  {stamp}  outdoor {oat:6.1f} C  " + "  ".join(f"{z} {t:.1f} C" for z, t in zip(zones, zt)), flush=True)
        if args.delay > 0:
            time.sleep(args.delay)

    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, on_timestep)
    out = ROOT / "energyplus" / "live_output"
    print(f"EnergyPlus {eplus_dir} streaming {len(zones)} zones and {len(surfaces)} surfaces to udp://{args.host}:{args.port}", flush=True)
    t0 = time.time()
    code = api.runtime.run_energyplus(state, ["-d", str(out), "-w", str(epw_path()), str(args.idf)])
    elapsed = time.time() - t0
    if args.selftest:
        time.sleep(0.5)
        done.set()
        thread.join()
        listener.close()
    print(f"EnergyPlus exit code {code}; sent {sent[0]} messages in {elapsed:.1f} s; "
          f"lowest streamed zone temps: " + ", ".join(f"{z} {t:.2f} C" for z, t in lows.items()))
    if code != 0:
        raise SystemExit(f"EnergyPlus failed, see {out / 'eplusout.err'}")
    if args.selftest:
        ok = sent[0] > 0 and len(received) == sent[0] and received[-1]["names"] == zones
        print(f"Self-test listener received {len(received)} of {sent[0]} messages; last {received[-1]['time'] if received else 'none'}")
        if not ok:
            raise SystemExit("FAIL: live stream self-test")
        print("PASS: live stream self-test")


if __name__ == "__main__":
    main()
