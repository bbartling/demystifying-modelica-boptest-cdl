"""The live prediction only uses the model and the weather that its setup names. Real EnergyPlus, a clock of the test, made readings."""
import datetime as dt
import hashlib
import json
import unittest
from unittest import mock

import isolated_twin  # noqa: F401  before twin_server
import test_live as real

live, UTC, MINUTE = real.live, real.UTC, real.MINUTE
START = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)


def warmer(epw: bytes) -> bytes:
    """The same weather file with 16 °C in every hour of January."""
    lines = epw.decode("latin-1").splitlines(keepends=True)
    for n, line in enumerate(lines[8:], 8):
        cells = line.split(",")
        if cells[1] == "1":
            cells[6] = "16.0"
            lines[n] = ",".join(cells)
    return "".join(lines).encode("latin-1")


class InputTests(real.LiveCase):
    def ready(self, minutes=45):
        clock = real.Building(START, 30 + minutes)
        s = self.begin(clock)
        self.history(clock, 30)
        self.weather = next(self.folder.glob("weather-*.epw"))
        return s, clock

    def steps(self, s):
        return s.book.rows("SELECT COUNT(*) FROM steps")[0][0]

    def test_changed_weather_gives_no_prediction_under_the_old_setup(self):
        s, _ = self.ready()
        before, whole = s.setup, self.weather.read_bytes()
        self.weather.write_bytes(warmer(whole))
        changed = self.weather.read_bytes()
        self.assertNotEqual(hashlib.sha256(changed).hexdigest(), s.settings["model"]["weather_sha256"])
        self.finish(s)
        self.assertEqual((self.steps(s), s.state, s.setup), (0, "failed", before))
        self.assertEqual(s.status()["reason"], "weather_changed")
        self.assertRegex(s.text, "weather file .* was changed.*Put the original back.*start again")
        self.assertEqual(self.weather.read_bytes(), changed)  # what is there stays as evidence

    def test_missing_weather_and_a_changed_model_are_named(self):
        for code, spoil in (("weather_missing", lambda s: self.weather.unlink()), ("model_changed", lambda s: next(self.folder.glob("model-*.idf")).write_bytes(b"other")), ("model_missing", lambda s: next(self.folder.glob("model-*.idf")).unlink())):
            with self.subTest(code):
                self.setUp()
                s, _ = self.ready(3)
                spoil(s)
                self.finish(s)
                self.assertEqual((self.steps(s), s.status()["reason"]), (0, code))

    def test_it_goes_on_when_the_right_file_is_back(self):
        s, clock = self.ready()
        whole = self.weather.read_bytes()
        self.weather.write_bytes(warmer(whole))
        put, plain = START + 45 * MINUTE, clock.wait

        def wait(seconds, stop):
            if clock.t >= put:
                self.weather.write_bytes(whole)
            plain(seconds, stop)
        with mock.patch.object(clock, "wait", wait):
            self.finish(s)
        got = [t for (t,) in s.book.rows("SELECT issue FROM steps WHERE status != 'lead-in' ORDER BY issue")]
        self.assertGreater(len(got), 20)
        self.assertGreaterEqual(got[0], put.isoformat())
        self.assertIsNone(s.status()["reason"])

    def test_a_restart_of_the_server_checks_again_and_keeps_the_history(self):
        s, clock = self.ready()
        self.finish(s)
        had = self.steps(s)
        self.assertGreater(had, 20)
        s.close()
        self.weather.write_bytes(warmer(self.weather.read_bytes()))
        clock.end += 20 * MINUTE
        again = self.service(clock)
        again.open()
        again.thread.join(60)
        self.assertEqual((self.steps(again), again.status()["reason"]), (had, "weather_changed"))

    def test_other_weather_on_purpose_is_a_new_setup_and_the_changed_file_is_kept(self):
        s, _ = self.ready(3)
        old, whole = s.setup, self.weather.read_bytes()
        self.weather.write_bytes(b"changed by somebody")
        with mock.patch.object(s, "_run"):
            s.start(real.TEXT, whole, {"version_id": "test"}, None, {}, "a tester")
        self.assertEqual((s.setup, self.weather.read_bytes()), (old, whole))
        self.assertEqual([p.read_bytes() for p in self.folder.glob("replaced-*")], [b"changed by somebody"])
        with mock.patch.object(s, "_run"):
            s.start(real.TEXT, warmer(whole), {"version_id": "test"}, None, {}, "a tester")
        self.assertNotEqual(s.setup, old)
        self.assertEqual(json.loads((self.folder / "live.json").read_text())["model"]["weather_sha256"], hashlib.sha256(warmer(whole)).hexdigest())

    def test_a_changed_model_is_not_used_to_explain_old_predictions(self):
        s, _ = self.ready()
        self.finish(s)
        self.assertTrue(s.comparison(60)["records"])
        path = next(self.folder.glob("model-*.idf"))
        path.write_text(path.read_text(encoding="utf-8").replace("Version", "version", 1), encoding="utf-8")
        with self.assertRaisesRegex(live.InputLost, "model file .* was changed"):
            s.comparison(60)


if __name__ == "__main__":
    unittest.main()
