"""Clock and communication interval regressions without an EnergyPlus installation."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
sys.path.insert(0, str(ROOT / "energyplus-twin"))
sys.path.insert(0, str(ROOT / "energyplus-twin" / "controller"))

from adapter_contract import AdapterState
from twin_server import catalog, runner
from twin_server.eplus_adapter import EnergyPlusAdapter
import controller_service


class ClockTests(unittest.TestCase):
    def simulate(self, mode, step=600, speed=600, rate=0, slow=0, cancel_at=None):
        clock = SimpleNamespace(now=0.0)
        arrivals = []

        class Event:
            def wait(self, delay):
                if cancel_at is not None and clock.now + delay >= cancel_at:
                    clock.now = cancel_at
                    return True
                clock.now += delay
                return False

            def is_set(self):
                return False

        state = SimpleNamespace(time_s=0, step_index=0)
        thread = SimpleNamespace(
            run_doc={"clock_mode": mode, "step_seconds": step, "speed": speed, "steps_per_second": rate},
            state=state, stop_now=Event(), repo=SimpleNamespace(update_run=lambda *a, **kw: None),
            run_id="test",
        )

        def advance(_):
            arrivals.append(clock.now)
            state.time_s += step
            # Deliberately mimic an engine with internal substeps.
            state.step_index += step // 60
            clock.now += slow

        thread.step = advance
        thread.progress = lambda: {}
        thread.at_end = lambda: state.time_s >= 2 * step
        with patch.object(runner.time, "monotonic", lambda: clock.now):
            runner.RunThread.self_clocked(thread)
        return arrivals

    def test_realtime_uses_model_seconds(self):
        self.assertEqual(self.simulate("realtime"), [1, 2])
        self.assertEqual(self.simulate("realtime", slow=1.5), [1, 2.5])

    def test_paced_batch_uses_number_of_advances(self):
        self.assertEqual(self.simulate("batch", rate=2), [0.5, 1])
        self.assertEqual(self.simulate("batch", rate=2, cancel_at=0.75), [0.5])

    def test_energyplus_coarse_advance_counts_once(self):
        sent = []
        state = AdapterState("test", data={
            "commands": {}, "overrides": {}, "sample": {},
            "conn": SimpleNamespace(send=sent.append),
        })
        adapter = EnergyPlusAdapter()
        with patch.object(adapter, "_receive", return_value={"zone_temp_c": 20}):
            result = adapter.advance(state, 600, {})
        self.assertEqual((result.time_s, result.step_index, len(sent)), (600, 1, 10))

    def test_minute_default_and_explicit_coarse_override(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(catalog.default_step_seconds(), 60)
        with patch.dict("os.environ", {"TWIN_STEP_SECONDS": "600"}):
            self.assertEqual(catalog.default_step_seconds(), 600)

    def test_controller_requests_and_checks_minute_interval(self):
        requests = []

        def request(url, body=None, method=None):
            requests.append((url, body))
            if url.endswith("/api/runs"):
                return {"run_id": "test"}
            if url.endswith("/values?point=zone_temp_c"):
                return [{"value": 20}]
            if url.endswith("/advance"):
                return {"result": {"points": {"zone_temp_c": 20, "heating_power_w": 0, "cooling_power_w": 0}}}
            if url.endswith("/stop"):
                return {}
            return {"status": "ready", "step_seconds": 60}

        with patch.object(controller_service, "request", request):
            controller_service.run(controller_service.CdlBackend(), "http://test", 1440, "01-15", 20, 22, "auto")
        self.assertEqual(requests[0][1]["step_seconds"], 60)
        self.assertEqual(sum(url.endswith("/advance") for url, _ in requests), 1440)

        def coarse(url, body=None, method=None):
            if url.endswith("/api/runs"):
                return {"run_id": "test"}
            return {"status": "ready", "step_seconds": 600}

        with patch.object(controller_service, "request", coarse):
            with self.assertRaisesRegex(controller_service.ControllerError, "60 s"):
                controller_service.run(controller_service.CdlBackend(), "http://test", 1, "01-15", 20, 22, "auto")


if __name__ == "__main__":
    unittest.main()
