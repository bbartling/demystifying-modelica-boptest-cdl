"""Reading models, checking them and bringing them in. Runs without EnergyPlus; test_energyplus_service.py covers the simulated part."""
from __future__ import annotations

import base64
import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import checks, cli, idf, manifest, model, model_workspace, profiles, study, validate  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.engine_log import engine_log  # noqa: E402
from twin_server.model_store import MANIFEST, WEATHER, ModelStore, StoreError, digest  # noqa: E402

HOUSE = model.calibrated_idf()
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")


def client(test: unittest.TestCase) -> TestClient:
    c = TestClient(create_app(FirstOrderLagAdapter()))
    c.__enter__()
    test.addCleanup(c.__exit__, None, None, None)
    return c


class TextTests(unittest.TestCase):
    def test_objects_with_comments_blank_fields_and_several_on_a_line(self):
        items = idf.parse("! head; with, signs\nVersion,26.1; Zone, A , , 3 ; ! note, x;\nTimestep,\n  4;  !- per hour\n")
        self.assertEqual([(i.kind, list(i.fields), i.line) for i in items], [("Version", ["26.1"], 2), ("Zone", ["A", "", "3"], 2), ("Timestep", ["4"], 3)])

    def test_an_unfinished_object_is_an_error_with_its_line(self):
        with self.assertRaisesRegex(ValueError, "line 2"):
            idf.parse("Version,26.1;\nZone, A,\n 1")

    def test_fingerprint_ignores_only_what_has_no_meaning(self):
        mark = lambda text: idf.fingerprint(idf.parse(text))
        self.assertEqual(mark("Zone,A,1;"), mark("! c\nZONE,\n  A, 1 ;"))
        self.assertNotEqual(mark("Zone,A,1;"), mark("Zone,A,2;"))

    def test_an_edit_changes_one_field_and_keeps_every_other_byte(self):
        m = idf.Model(HOUSE)
        changed = m.set(m.one("Timestep"), 0, 6).text
        before, after = HOUSE.splitlines(), changed.splitlines()
        self.assertEqual(len(before), len(after))
        self.assertEqual(sum(a != b for a, b in zip(before, after)), 1)

    def test_engine_log_counts_each_severity(self):
        doc = engine_log("Program Version\n   ** Warning ** first\n   **   ~~~   ** more\n   ** Severe  ** second\n   **  Fatal  ** third\n")
        self.assertEqual((doc["warning"], doc["severe"], doc["fatal"]), (1, 1, 1))
        self.assertTrue(any("more" in m["message"] for m in doc["messages"]))


class StaticCheckTests(unittest.TestCase):
    def codes(self, text: str, severity: str = "error") -> set[str]:
        return {f["code"] for f in validate.check(text, None)["findings"] if f["severity"] == severity}

    def test_both_bundled_models_are_clean(self):
        for text in (HOUSE, TWO_ZONE):
            self.assertEqual(self.codes(text), set())

    def test_a_finding_says_where_and_what_to_do(self):
        found = [f for f in validate.check(HOUSE.replace("Version,", "Version,9.9; !", 1), None)["findings"] if f["severity"] == "error"]
        self.assertTrue(found)
        for f in found:
            self.assertTrue(f["recommendation"] and f["message"])

    def test_code_and_file_objects_are_refused(self):
        for bad in ("PythonPlugin:Instance,a,No,mod,cls;", "ExternalInterface,PtolemyServer;", "Schedule:File,a,,C:\\secret.txt,1,0;"):
            with self.subTest(bad), self.assertRaises(ValueError):
                validate.require_safe(HOUSE + "\n" + bad)
        validate.require_safe(HOUSE)

    def test_a_comment_is_not_an_object(self):
        validate.require_safe(HOUSE + "\n! PythonPlugin:Instance,a,No,mod,cls;\n")

    def test_epw_problems_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "w.epw"
            path.write_text("LOCATION,A,B,C,D,1,95,40,-6,100\nnot a weather file\n", encoding="utf-8")
            try:
                self.assertTrue(validate.read_epw(path)["problems"])
            except (ValueError, IndexError):
                pass  # refused outright is as good


class HousePointTests(unittest.TestCase):
    def test_house_points_keep_their_names(self):
        table = profiles.Table({"profile": profiles.HOUSE, "points": profiles.house_points()})
        self.assertEqual(set(table.inputs), set(profiles.io_map()["inputs"]))
        with self.assertRaises(KeyError):
            table.check({"zone_a.cooling_setpoint_c": 22})
        with self.assertRaises(ValueError):
            table.check({"cooling_setpoint_c": 99})


class PublishGateTests(unittest.TestCase):
    """With an engine that can not read IDF text, the structure is still checked."""

    def test_a_broken_model_is_refused_with_a_report_and_changes_nothing(self):
        c = client(self)
        run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        before = c.get("/api/model/history").json()
        self.addCleanup(lambda: c.post(f"/api/runs/{run}/stop"))
        broken = c.post("/api/model/apply", json={"idf": HOUSE.replace("Zone,", "Zonee,", 1)})
        self.assertEqual(broken.status_code, 422)
        self.assertEqual(broken.json()["error"], "not verified")
        self.assertGreater(broken.json()["report"]["errors"], 0)
        self.assertEqual(c.get("/api/model/history").json(), before)
        self.assertEqual(c.get(f"/api/runs/{run}").json()["status"], "ready")

    def test_a_comparison_shows_the_changed_lines(self):
        c = client(self)
        staged = c.post("/api/model/candidates", json={"idf": HOUSE + "\n! a new last line\n"})
        self.assertEqual(staged.status_code, 201, staged.text)
        c.post(f"/api/model/candidates/{staged.json()['id']}/publish")
        doc = c.get("/api/model/compare", params={"a": "baseline", "b": "active"}).json()
        self.assertIn("+! a new last line", "\n".join(doc["diff"]) if isinstance(doc["diff"], list) else doc["diff"])

    def test_an_option_in_the_wrong_place_is_refused(self):
        c = client(self)
        answer = c.post("/api/runs", json={"clock_mode": "realtime", "speed": 60})
        self.assertEqual(answer.status_code, 422)
        self.assertIn("put speed inside config", answer.text)
        self.assertEqual(c.get("/api/runs").json(), [])

    def test_a_stale_token_is_refused_before_the_slow_check(self):
        c = client(self)
        answer = c.post("/api/model/apply", json={"idf": HOUSE.replace("Zone,", "Zonee,", 1)}, headers={"If-Match-Version": "other.1"})
        self.assertEqual(answer.status_code, 412)

    def test_a_comment_only_edit_of_the_scored_house_needs_no_simulation(self):
        self.assertTrue(checks.same_as_scored("! hello\n" + HOUSE))
        self.assertFalse(checks.same_as_scored(HOUSE.replace("Timestep,", "Timestep,1; !", 1)))


class ImportTests(unittest.TestCase):
    def add(self, c, **changes):
        body = {"kind": "fresh", "model": {"name": "own.idf", "text": TWO_ZONE}, **changes}
        return c.post("/api/model/imports", json=body)

    def test_original_bytes_stay_and_nothing_becomes_active(self):
        c = client(self)
        before = c.get("/health").json()["active_token"]
        raw = ("\ufeff" + TWO_ZONE.replace("\n", "\r\n")).encode("utf-8")
        doc = self.add(c, model={"name": "own.idf", "base64": base64.b64encode(raw).decode()}, evidence=[{"name": "bills.csv", "text": "month,kwh\n1,100\n"}]).json()
        self.assertEqual(c.get(f"/api/model/imports/{doc['id']}/files/own.idf").content, raw)
        self.assertEqual(c.get(f"/api/model/imports/{doc['id']}/files/bills.csv").content, b"month,kwh\n1,100\n")
        self.assertEqual(doc["files"]["own.idf"]["bytes"], len(raw))
        self.assertEqual(doc["sha256"], digest(TWO_ZONE))
        self.assertEqual(doc["readiness"], "static_ok")
        self.assertEqual(c.get("/health").json()["active_token"], before)

    def test_a_claimed_calibration_stays_a_claim(self):
        c = client(self)
        doc = self.add(c, kind="calibrated", calibration={"nmbe_pct": 0.1, "cvrmse_pct": 1.0}).json()
        self.assertEqual((doc["calibration"]["status"], doc["calibration"]["verified"]), ("declared", None))
        self.assertLessEqual({"no-weather", "no-evidence"}, {f["code"] for f in doc["findings"]})
        self.assertEqual(self.add(c).json()["calibration"]["status"], "none")

    def test_an_unreadable_or_unsupported_model_can_still_be_read_but_not_staged(self):
        c = client(self)
        for name, text in (("text.idf", "this is not a model"), ("old.idf", TWO_ZONE.replace("26.1", "9.2", 1)), ("plug.idf", TWO_ZONE + "\nPythonPlugin:Instance,a,No,m,k;\n")):
            with self.subTest(name):
                doc = self.add(c, model={"name": name, "text": text}).json()
                self.assertEqual(doc["readiness"], "inspect_only")
                self.assertEqual(c.get(f"/api/model/imports/{doc['id']}/files/{name}").content.decode(), text)
                self.assertEqual(c.post(f"/api/model/imports/{doc['id']}/candidate").status_code, 422)

    def test_a_converted_file_never_takes_the_name_of_an_original(self):
        c = client(self)
        crlf = HOUSE.replace("\n", "\r\n")
        for model_name, other in (("converted.idf", "bills.csv"), ("house.idf", "Converted.idf")):
            doc = c.post("/api/model/imports", json={"kind": "fresh", "model": {"name": model_name, "text": crlf}, "evidence": [{"name": other, "text": "mine"}]}).json()
            get = lambda name: c.get(f"/api/model/imports/{doc['id']}/files/{name}").content
            self.assertEqual((get(model_name), get(other)), (crlf.encode(), b"mine"))
            self.assertEqual(get(doc["converted_file"]), HOUSE.encode())

    def test_names_that_are_paths_and_bad_content_are_refused(self):
        c = client(self)
        for entry in ({"name": "../x.idf", "text": "a"}, {"name": "C:\\x.idf", "text": "a"}, {"name": "x.idf"}, {"name": "x.idf", "text": "a", "base64": "YQ=="}, {"name": "x.idf", "base64": "%%%"}, {"name": "x.idf", "text": ""}):
            with self.subTest(entry):
                self.assertEqual(self.add(c, model=entry).status_code, 422)

    def test_staging_and_deleting(self):
        c = client(self)
        doc = self.add(c).json()
        candidate = c.post(f"/api/model/imports/{doc['id']}/candidate")
        self.assertEqual(candidate.status_code, 201)
        self.assertEqual(c.get(f"/api/model/imports/{doc['id']}").json()["candidate_id"], candidate.json()["id"])
        self.assertEqual(c.delete(f"/api/model/imports/{doc['id']}").status_code, 200)
        self.assertEqual(c.get(f"/api/model/imports/{doc['id']}").status_code, 404)
        self.assertEqual(c.get(f"/api/model/candidates/{candidate.json()['id']}/idf").text, TWO_ZONE)
        c.delete(f"/api/model/candidates/{candidate.json()['id']}")


EPW = "LOCATION,Town,State,Country,made for a test,1,41.98,-87.92,-6,201\n" + "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0\n" * 6 + "DATA PERIODS,1,1,Data,Sunday,1/1,12/31\n" + ("2001,1,1,1,0" + ",0" * 30 + "\n") * 24


class OwnWeatherTests(unittest.TestCase):
    """An import brought its weather file. No later edit of the text may lose it without being told to."""

    def setUp(self):
        self.c = client(self)
        doc = self.c.post("/api/model/imports", json={"kind": "fresh", "model": {"name": "m.idf", "text": TWO_ZONE}, "weather": {"name": "w.epw", "text": EPW}}).json()
        candidate = self.c.post(f"/api/model/imports/{doc['id']}/candidate").json()
        self.weather = candidate["weather_sha256"]
        self.c.post(f"/api/model/candidates/{candidate['id']}/publish").raise_for_status()

    def test_edits_keep_it(self):
        edit = self.c.post("/api/model/apply", json={"idf": TWO_ZONE + "\n! x\n"}).json()
        self.assertEqual((edit["applied"], edit["weather_sha256"]), (True, self.weather))
        self.assertEqual(self.c.post("/api/model/candidates", json={"idf": TWO_ZONE + "\n! y\n"}).json()["weather_sha256"], self.weather)

    def test_another_weather_file_alone_stops_the_runs_that_used_the_old_one(self):
        run = self.c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.assertEqual(self.c.post("/api/model/apply", json={"idf": TWO_ZONE}).json()["stopped_runs"], [])
        answer = self.c.post("/api/model/apply", json={"idf": TWO_ZONE, "weather": "bundled"}).json()
        self.assertEqual((answer["applied"], answer["weather_sha256"], answer["stopped_runs"]), (True, None, [run]))


    def test_the_original_always_has_its_own_weather(self):
        house = model.calibrated_idf()
        self.assertEqual(self.c.post("/api/model/apply", json={"idf": house}).json()["weather_sha256"], self.weather)
        answer = self.c.post("/api/model/revert", json={"version_id": "baseline"}).json()
        self.assertEqual((answer["applied"], answer.get("weather_sha256")), (True, None))

    def test_a_publication_between_two_reads_can_not_mix_weather_and_revision(self):
        real = model_workspace.resolve

        def slow(selector):
            seen = real(selector)
            model_workspace.apply_idf(TWO_ZONE + "\n! other\n", weather=None)
            return seen
        with mock.patch.object(model_workspace, "resolve", slow):
            self.assertEqual(self.c.post("/api/model/candidates", json={"idf": TWO_ZONE + "\n! mine\n"}).status_code, 412)


class StoreFormatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = ModelStore.create(self.folder / "models.db", HOUSE)

    def test_down_and_up_again_keeps_models_and_pins(self):
        self.store.publish(TWO_ZONE, "second")
        self.store.pin_active("run-1")
        info = self.store.downgrade_copy(self.folder / "old.db")
        old = ModelStore(self.folder / "old.db", backup=True)
        self.assertEqual((info["format"], old.format()), (2, 2))
        old.upgrade()
        self.assertEqual(old.format(), 3)
        self.assertEqual(old.active()[1], TWO_ZONE)
        self.assertEqual(old.verify()["pinned_runs"], 1)

    def test_a_run_whose_manifest_was_left_out_does_not_block_the_server(self):
        from twin_server.store import RunLinks
        links = RunLinks("s", {"r": "a" * 64}, manifests={"r": "b" * 64})
        self.assertEqual((links.missing({"a" * 64}), links.with_model({"a" * 64}), links.with_manifest({"a" * 64})), ([], {"r": "a" * 64}, {}))
        self.assertEqual(links.missing(set()), [("r", "a" * 64)])

    def test_a_failing_upgrade_makes_one_backup(self):
        model_workspace.ensure_baseline()
        model_workspace.reset_to_baseline()  # another test may have published a model with its own weather
        path = model_workspace.store_path()
        old = path.with_name("old.db")
        ModelStore(path).downgrade_copy(old)
        with contextlib.closing(sqlite3.connect(old)) as db, db:  # as model-restore of the older version would do
            db.execute("UPDATE meta SET value = 'live' WHERE key = 'kind'")
        with mock.patch.dict("os.environ", TWIN_MODEL_DB=str(old)):
            with mock.patch.object(ModelStore, "upgrade", side_effect=OSError("disk full")):
                for _ in range(3):
                    self.assertRaises(OSError, model_workspace.upgrade_store)
            self.assertEqual(len(list(old.parent.glob("old.db.format2-*"))), 1)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["model-downgrade", str(self.folder / "copy.db")]), 0)
            self.assertEqual(ModelStore(old, backup=True).format(), 2)  # the store itself stays
            self.assertEqual(model_workspace.upgrade_store()["to"], 3)

    def test_a_model_with_its_own_weather_is_not_downgraded(self):
        staged = self.store.stage(TWO_ZONE, "w", None, b"weather bytes")
        self.store.publish_candidate(staged["id"])
        self.assertEqual(self.store.active()[0]["weather_sha256"], digest("weather bytes"))
        with self.assertRaises(StoreError):
            self.store.downgrade_copy(self.folder / "old.db")
        self.assertFalse((self.folder / "old.db").exists())

    def test_run_inputs_stay_while_the_run_is_stored_and_go_with_it(self):
        self.store.pin_active("run-1")
        shas = self.store.add_run_inputs("run-1", {WEATHER: b"w1", MANIFEST: b"{}"})
        self.store.unpin(["other"])
        self.assertEqual(self.store.blob(shas[WEATHER]), b"w1")
        with self.assertRaises(StoreError):
            self.store.add_run_inputs("run-1", {WEATHER: b"w2"})
        self.store.unpin(["run-1"])
        with self.assertRaises((KeyError, StoreError)):
            self.store.blob(shas[WEATHER])


class CrashTests(unittest.TestCase):
    def test_an_engine_that_dies_is_an_error_with_its_exit_code(self):
        from adapter_contract import AdapterState
        from twin_server.eplus_adapter import EnergyPlusAdapter
        for how in (EOFError(), BrokenPipeError()):
            process = mock.Mock(exitcode=3221225477)
            conn = mock.Mock(poll=mock.Mock(return_value=True), recv=mock.Mock(side_effect=how))
            with self.assertRaisesRegex(RuntimeError, "crashed.*3221225477"):
                EnergyPlusAdapter._receive(AdapterState(run_id="r", data={"conn": conn, "process": process}), 1)


class NumberTests(unittest.TestCase):
    def test_guideline_14_numbers(self):
        out = study.score([100.0] * 12, [95.0] * 12)
        self.assertAlmostEqual(out["nmbe_pct"], 100 * 60 / (11 * 100), places=3)
        self.assertAlmostEqual(out["cvrmse_pct"], 100 * (12 * 25 / 11) ** 0.5 / 100, places=3)
        with self.assertRaises(ValueError):
            study.score([1.0], [1.0])

    def test_comparison_of_two_runs(self):
        a = [{"step_index": i, "values": {"t": 20.0 + i}} for i in range(3)]
        b = [{"step_index": i, "values": {"t": 20.0 + i + (0.5 if i == 1 else 0)}} for i in range(4)]
        self.assertTrue(manifest.compare(a, a)["identical"])
        out = manifest.compare(a, b)
        self.assertEqual((out["identical"], out["only_in_second"], out["largest"]["point"], out["largest"]["max_difference"], out["largest"]["at_step"]), (False, 1, "t", 0.5, 1))

    def test_a_period_is_cut_out_of_the_year(self):
        m = idf.Model(study.period_text(HOUSE, (2, 27), 4, 60))
        period = m.one("RunPeriod")
        self.assertEqual([period.get(i) for i in (1, 2, 4, 5)], ["2", "27", "3", "2"])
        self.assertEqual(m.one("Timestep").get(0), "60")
        with self.assertRaises(ValueError):
            study.period_text(HOUSE, (12, 30), 5)


if __name__ == "__main__":
    unittest.main()
