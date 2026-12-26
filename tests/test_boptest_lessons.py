"""Lessons 9 and 10: BOPTEST client, CDL supervisor, Flask bridge, NF app package, and moved Lesson 11.

BOPTEST is replaced by tests/boptest_mock.py and Normal Framework by tests/nf_mock.js, so CI needs no Docker.
"""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

L9 = LABS / "tutorial09"
L10 = LABS / "tutorial10"
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(L9))

from boptest_mock import MockBoptest  # noqa: E402
from boptest_client import BoptestClient, BoptestError  # noqa: E402
from cdl_thermostat import HeatingThermostat  # noqa: E402
from heat_pump_case import Supervisor, sim_clock, to_live_msg  # noqa: E402
import simulate  # noqa: E402


class CdlThermostatTests(unittest.TestCase):
    def test_heating_hysteresis_band(self):
        t = HeatingThermostat()
        self.assertEqual(t.step(21.0, 24.0, 20.4)[0], True)    # error +0.6 > 0.5
        self.assertEqual(t.step(21.0, 24.0, 20.8)[0], True)    # inside band: hold
        self.assertEqual(t.step(21.0, 24.0, 21.6)[0], False)   # error -0.6 < -0.5
        self.assertEqual(t.step(21.0, 24.0, 21.2)[0], False)   # hold

    def test_cooling_call(self):
        t = HeatingThermostat()
        self.assertTrue(t.step(21.0, 24.0, 24.6)[1])
        self.assertFalse(t.step(21.0, 24.0, 23.4)[1])

    def test_supervisor_maps_calls_to_overwrite(self):
        sup = Supervisor(21.0, 24.0)
        cold = sup.command({"reaTZon_y": 273.15 + 19.0})
        self.assertAlmostEqual(cold["oveTSet_u"], 294.15)
        self.assertEqual(cold["oveTSet_activate"], 1)
        warm = sup.command({"reaTZon_y": 273.15 + 22.0})
        self.assertAlmostEqual(warm["oveTSet_u"], 289.15)
        sup.mode = "baseline"
        self.assertEqual(sup.command({"reaTZon_y": 293.15}), {"oveTSet_activate": 0})

    def test_clock_and_live_message_schema(self):
        self.assertEqual(sim_clock(1386900), {"month": 1, "day": 17, "hour": 1, "minute": 15})
        sup = Supervisor(21.0, 24.0)
        msg = to_live_msg({"time": 1386900, "reaTZon_y": 294.0, "weaSta_reaWeaTDryBul_y": 273.15, "reaQFloHea_y": 5000},
                          sup)
        for key in ("time", "outdoor", "names", "temps", "month", "day", "hour", "minute", "hvacNames", "heatW",
                    "coolW", "cdlHeating", "cdlCooling"):
            self.assertIn(key, msg)
        self.assertEqual(msg["names"], ["ZONE ONE"])
        self.assertIn(msg["cdlHeating"], ("ON", "OFF"))
        json.dumps(msg)
        base = {"time": 1386900, "reaTZon_y": 294.0, "weaSta_reaWeaTDryBul_y": 273.15}
        self.assertEqual(to_live_msg({**base, "reaQFloHea_y": -250.0}, sup)["heatW"], [-250.0])   # signed
        unknown = to_live_msg(base, None)
        self.assertEqual((unknown["hvacNames"], unknown["heatW"], unknown["cdlHeating"]), ([], [], ""))
        with self.assertRaises(ValueError):
            Supervisor(21.0, 24.0, mode="turbo")


class BoptestClientTests(unittest.TestCase):
    def test_session_lifecycle_and_stop(self):
        with MockBoptest() as mock:
            c = BoptestClient(mock.url)
            self.assertEqual(c.version(), "0.9.0")
            first = c.start("bestest_hydronic_heat_pump", scenario={"time_period": "peak_heat_day"}, step_s=900)
            self.assertIn("reaTZon_y", first)
            self.assertIn("oveTSet_u", c.inputs())
            nxt = c.advance({"oveTSet_u": 294.15, "oveTSet_activate": 1})
            self.assertAlmostEqual(nxt["time"] - first["time"], 900)
            self.assertIn("tdis_tot", c.kpi())
            c.stop()
            self.assertEqual(mock.stopped_count(), 1)

    def test_unreachable_server_raises(self):
        with self.assertRaises(BoptestError):
            BoptestClient("http://127.0.0.1:9", timeout=2).version()

    def test_simulate_baseline_and_cdl(self):
        with MockBoptest() as mock:
            base = simulate.run_case(mock.url, "baseline")
            cdl = simulate.run_case(mock.url, "cdl")
            setback = simulate.run_case(mock.url, "setback")
        self.assertEqual(len(base["rows"]), 96)
        self.assertEqual(mock.stopped_count(), 3)
        self.assertGreater(cdl["rows"][-1]["zone_C"], setback["rows"][-1]["zone_C"] + 1.0)
        self.assertTrue(any(r["cdl_heating"] == 1 for r in cdl["rows"]))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get_json(url, data=None):
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json"}, method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


class FlaskBridgeTests(unittest.TestCase):
    def test_flask_streams_boptest_to_unity_contract(self):
        try:
            import flask  # noqa: F401
        except ImportError:
            self.skipTest("flask not installed")
        with MockBoptest() as mock:
            port = free_port()
            bar = (L9 / "boptest_bar.js").read_text(encoding="utf-8")
            self.assertEqual(bar.count("'start'"), 1)
            self.assertNotIn("api/live/start", bar)  # a second start would replace the chosen mode
            env = {**__import__("os").environ, "BOPTEST_URL": mock.url, "BOPTEST_PACE_S": "0.05"}
            proc = subprocess.Popen([sys.executable, str(L9 / "flask_app.py"), "--port", str(port)], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                base = f"http://127.0.0.1:{port}"
                health_ok = False
                for _ in range(50):
                    try:
                        self.assertTrue(get_json(base + "/api/health")["ok"])
                        health_ok = True
                        break
                    except OSError:
                        time.sleep(0.2)
                self.assertTrue(health_ok, "Flask bridge never became healthy")
                html = urllib.request.urlopen(base + "/unity/", timeout=10).read().decode()
                self.assertIn("boptest_bar.js", html)
                get_json(base + "/api/boptest/command", {"action": "start", "mode": "cdl"})
                snap = {"seq": 0}
                for _ in range(100):
                    snap = get_json(base + "/api/live")
                    if snap["seq"] >= 3:
                        break
                    time.sleep(0.1)
                self.assertGreaterEqual(snap["seq"], 3)
                self.assertEqual(snap["msg"]["names"], ["ZONE ONE"])
                info = get_json(base + "/api/boptest/command", {"action": "stop"})
                self.assertEqual(info["status"], "idle")
                # Start with another mode and setpoint, then tick Live in Unity, which posts api/live/start.
                get_json(base + "/api/boptest/command", {"action": "start", "mode": "baseline", "heat_sp_c": 19})
                get_json(base + "/api/live/start?mode=boptest", {})
                info = get_json(base + "/api/boptest/status")
                self.assertEqual((info["mode"], info["heat_sp_c"]), ("baseline", 19.0))
                self.assertEqual(get_json(base + "/api/boptest/command", {"action": "stop"})["status"], "idle")
                self.assertEqual(len(mock.sessions), 2)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
            time.sleep(0.5)
            self.assertEqual(mock.stopped_count(), 2)

    def test_an_unexpected_error_in_the_loop_is_reported(self):
        try:
            import flask  # noqa: F401
        except ImportError:
            self.skipTest("flask not installed")
        code = ("import sys, importlib.util as u; sys.path.insert(0, sys.argv[1]); "
                "s = u.spec_from_file_location('l9', sys.argv[1] + '/flask_app.py'); f = u.module_from_spec(s); s.loader.exec_module(f); "
                "f.BoptestClient.start = lambda *a, **k: {'reaTZon_y': None, 'time': 0}; "
                "f.BoptestClient.stop = lambda *a, **k: None; "
                "loop = f.BoptestLoop('http://127.0.0.1:9'); loop.start(); loop.thread.join(10); print(loop.info()['status'], loop.info()['error'])")
        done = subprocess.run([sys.executable, "-c", code, str(L9)], capture_output=True, text=True, timeout=60)
        self.assertIn("failed TypeError", done.stdout, done.stderr)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Lesson10Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = MockBoptest().__enter__()
        cls.port = free_port()
        cls.nf = subprocess.Popen(["node", str(ROOT / "tests" / "nf_mock.js"), str(cls.port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/api/v1/apps", timeout=2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            cls.nf.terminate()
            try:
                cls.nf.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.nf.kill()
            raise unittest.SkipTest(f"nf_mock.js did not listen on port {cls.port}")

    @classmethod
    def tearDownClass(cls):
        cls.nf.terminate()
        cls.nf.wait(timeout=10)
        cls.mock.__exit__(None, None, None)

    def test_fpt_passes_through_nf_api(self):
        done = subprocess.run([sys.executable, str(L10 / "fpt.py"), "--nf", f"http://127.0.0.1:{self.port}",
                               "--boptest", self.mock.url, "--poll", "0.05"], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("10/10 checks passed", done.stdout)
        self.assertIn("evidence tier mocked", done.stdout)
        self.assertTrue(self.mock.sessions and all(s.stopped for s in self.mock.sessions.values()))

    def test_hook_rejects_bad_url_and_unknown_action(self):
        script = ("const h=require(process.argv[1]);(async()=>{for (const a of [{action:'start',boptest_url:'nope'},"
                  "{action:'dance'}]){try{await h({args:a});console.log('NOERROR')}catch(e){console.log('ERR')}}})()")
        done = subprocess.run(["node", "-e", script, str(L10 / "nf_app" / "hooks" / "boptest_twin.js")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.split(), ["ERR", "ERR"], done.stderr)

    def test_hook_step_size_fan_and_busy_worker(self):
        script = r"""
const h = require(process.argv[1]); const url = process.argv[2];
const run = (args) => h({ args: { owner: 't', ...args } });
const fails = async (args) => { try { await run(args); return 'no error'; } catch (e) { return e.message; } };
(async () => {
  const out = {};
  out.badStep = await fails({ action: 'start', boptest_url: url, step_s: '30' });
  const first = await run({ action: 'start', boptest_url: url, step_s: '60', heat_sp_c: '19', cool_sp_c: '21' });
  out.start = [first.step_s, first.start_time_s === first.sim_time_s, first.fan];
  const auto = await run({ action: 'step', steps: '5' });
  out.untouched = Object.keys(auto.intervals[0].actual_override_payload).some((k) => k.startsWith('oveFan'));
  out.moved = [auto.sim_time_s - auto.start_time_s, auto.steps];
  await run({ action: 'fan', fan: 'on' });
  const on = await run({ action: 'step' });
  out.on = [on.intervals[0].actual_override_payload.oveFan_u, on.fan];
  await run({ action: 'fan', fan: 'auto' });
  const back = await run({ action: 'step' });
  out.back = [back.intervals[0].actual_override_payload.oveFan_activate, back.fan];
  out.badFan = await fails({ action: 'fan', fan: 'fast' });
  await run({ action: 'stop' });
  out.noSession = await fails({ action: 'fan', fan: 'on' });
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        hook = str(L10 / "nf_app" / "hooks" / "boptest_twin.js")
        done = subprocess.run(["node", "-e", script, hook, self.mock.url], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertIn("step_s must be a whole number", out["badStep"])
        self.assertEqual(out["start"][:2], [60, True])
        self.assertEqual((out["start"][2]["command"], out["start"][2]["power_w"]), ("auto", 0))
        self.assertFalse(out["untouched"], "the fan input was sent although nobody touched the fan")
        self.assertEqual(out["moved"], [300, 5])
        self.assertEqual(out["on"][0], 1)
        self.assertEqual({k: out["on"][1][k] for k in ("command", "on", "override_active", "power_w")},
                         {"command": "on", "on": True, "override_active": True, "power_w": 510.2})
        self.assertEqual((out["back"][0], out["back"][1]["override_active"], out["back"][1]["on"]), (0, False, False))
        self.assertIn("fan must be auto or on", out["badFan"])
        self.assertIn("no BOPTEST session", out["noSession"])

        busy = ("const h=require(process.argv[1]);h({args:{action:'start',boptest_url:process.argv[2],queue_wait_s:'0.1'}})"
                ".then(()=>console.log('started'),(e)=>console.log(e.message))")
        self.mock.busy = True
        try:
            done = subprocess.run(["node", "-e", busy, hook, self.mock.url], capture_output=True, text=True, timeout=60)
        finally:
            self.mock.busy = False
        self.assertIn("worker is busy with another test", done.stdout)
        self.assertTrue(all(s.stopped for s in self.mock.sessions.values()), "a queued test was left behind")

    def test_package_contains_unity_hook_and_bridge(self):
        sys.path.insert(0, str(L10))
        import deploy_nf
        files = {p.relative_to(deploy_nf.OUT).as_posix() for p in deploy_nf.package(engine="legacy-boptest")}
        u = deploy_nf.UNITY_DIR
        for rel in (
            "hooks/boptest_twin.js",
            "static/index.html",
            f"static/{u}/index.html",
            f"static/{u}/twin_bar.js",
            f"static/{u}/twin_points.js",
            f"static/{u}/unity_bridge.js",
            f"static/{u}/Build/webgl.wasm.gz",
            "app.json",
        ):
            self.assertIn(rel, files)
        main = (deploy_nf.OUT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('name="twin-backend" content="nf"', main)
        html = (deploy_nf.OUT / "static" / u / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("serviceWorker", html)
        self.assertNotIn("unity_bridge_sw.js", html)
        self.assertLess(html.index("twin_points.js"), html.index("unity_bridge.js"))
        self.assertLess(html.index("unity_bridge.js"), html.index("</head>"))
        self.assertLess(html.index("unity_bridge.js"), html.index('webgl.loader.js"'))
        self.assertLess(html.index("twin_points.js"), html.index("twin_bar.js"))
        v = deploy_nf.script_version(deploy_nf.OUT / "static" / u)
        for name in deploy_nf.PAGE_SCRIPTS:
            self.assertIn(f'src="{name}?v={v}"', html)
        build = deploy_nf.OUT / "static" / u / "Build"
        self.assertIn(f"static/{u}/Build/webgl.framework.js", files)
        self.assertNotIn(f"static/{u}/Build/webgl.framework.js.gz", files)
        self.assertNotEqual((build / "webgl.framework.js").read_bytes()[:2], b"\x1f\x8b")
        self.assertIn('frameworkUrl: buildUrl + "/webgl.framework.js"', html)
        self.assertNotIn("webgl.framework.js.gz", html)
        for name in ("webgl.wasm.gz", "webgl.data.gz"):
            self.assertEqual((build / name).read_bytes()[:2], b"\x1f\x8b")
        legacy = L10 / "nf_app" / "app.legacy-boptest.json"
        manifest_files = json.loads(legacy.read_text(encoding="utf-8"))["files"]
        self.assertIn("/static/unity_bridge.js", manifest_files)
        self.assertNotIn("/static/unity_bridge_sw.js", manifest_files)
        tracked = (L10 / "nf_app" / "hooks" / "boptest_twin.js").read_text(encoding="utf-8")
        packaged = (deploy_nf.OUT / "hooks" / "boptest_twin.js").read_text(encoding="utf-8")
        self.assertIn(f"HOOK_REVISION = 'sha256:{deploy_nf.hook_revision(tracked)}'", packaged)
        manifest = json.loads((deploy_nf.OUT / "app.json").read_text(encoding="utf-8"))
        labels = {g["label"] for g in manifest["hooks"][0]["points"]["globalVariables"]}
        self.assertIn("bop_zone_temp_c", labels)
        hook = (L10 / "nf_app" / "hooks" / "boptest_twin.js").read_text(encoding="utf-8")
        for label in labels:
            self.assertIn(label, hook)

    def test_bench_diagram_files(self):
        svg = (L10 / "images" / "bench_architecture.svg").read_text(encoding="utf-8")
        for word in ("BOSSPI", "BACnet", "JCI FEC", "Windows Firewall", "BOPTEST", "browser"):
            self.assertIn(word, svg)
        self.assertTrue((L10 / "images" / "bench_architecture.png").is_file())


class LessonStructureTests(unittest.TestCase):
    def test_points_list_moved_to_lesson_11(self):
        self.assertFalse((LABS / "tutorial10" / "inventory.py").exists())
        for name in ("inventory.py", "POINTS_LIST.md", "README.md"):
            self.assertTrue((LABS / "tutorial11" / name).is_file(), name)
        self.assertIn("Lesson 11", (LABS / "tutorial11" / "README.md").read_text(encoding="utf-8"))
        self.assertNotIn("tutorial10", (LABS / "tutorial11" / "inventory.py").read_text(encoding="utf-8"))

    def test_runners_skip_without_services(self):
        env = {k: v for k, v in __import__("os").environ.items() if k not in ("NF_URL",)}
        env["BOPTEST_URL"] = "http://127.0.0.1:9"
        for lesson in ("tutorial09", "tutorial10"):
            done = subprocess.run([sys.executable, str(LABS / lesson / "run_all.py")], env=env,
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("SKIP", done.stdout)


if __name__ == "__main__":
    unittest.main()
