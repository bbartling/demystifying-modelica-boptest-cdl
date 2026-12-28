"""A model text and its weather file always travel together, and a score is claimed only for the inputs that earned it."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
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
from twin_server import checks, cli, drawing, experiments, identifiability, idf, model, model_workspace, physics, score  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.model_store import ModelStore  # noqa: E402

HOUSE = model.calibrated_idf()
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
sha = lambda data: hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def epw(offset: float = 0.0) -> bytes:
    """A year of weather that is legal in form. The offset makes another file of it."""
    head = ["LOCATION,Test,IL,USA,TMY3,725300,41.98,-87.92,-6.0,201.0", "DESIGN CONDITIONS,0", "TYPICAL/EXTREME PERIODS,0", "GROUND TEMPERATURES,0",
            "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0", "COMMENTS 1,test", "COMMENTS 2,test", "DATA PERIODS,1,1,Data,Sunday, 1/ 1,12/31"]
    rows = []
    for month, days in enumerate((31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31), 1):
        rows += [f"2001,{month},{d},{h},60,?,{10 + offset:.1f},5.0,70,99000,0,0,300,0,0,0,0,0,0,0,180,3.0,5,5,16.0,77777,9,999999999,120,0.1,0,88,0.2,0,1" for d in range(1, days + 1) for h in range(1, 25)]
    return ("\n".join(head + rows) + "\n").encode()


class ModelAdapter(FirstOrderLagAdapter):
    """The test engine, with the parts of the EnergyPlus adapter that fix the inputs of a run. It simulates no building."""
    root = Path("no-energyplus")

    def build(self):
        return {"name": self.engine, "version": "26.1.0", "build": "test", "schema_sha256": None}

    def weather(self):
        return BUNDLED

    def prepare(self, *_):
        raise ValueError("this engine simulates no building")


BUNDLED = epw()


class Case(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(create_app(FirstOrderLagAdapter()))
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.addCleanup(model_workspace.reset_to_baseline)  # all tests of this file share one store

    def bring(self, text: str, weather: bytes | None = None, name: str = "site.epw", publish: bool = True) -> dict:
        body = {"kind": "fresh", "model": {"name": "m.idf", "text": text}}
        if weather is not None:
            body["weather"] = {"name": name, "base64": base64.b64encode(weather).decode()}
        doc = self.c.post("/api/model/imports", json=body).json()
        candidate = self.c.post(f"/api/model/imports/{doc['id']}/candidate").json()
        if publish:
            r = self.c.post(f"/api/model/candidates/{candidate['id']}/publish")
            self.assertEqual(r.status_code, 200, r.text)
        return candidate

    def pair(self, version: str = "active") -> tuple[str, str | None]:
        doc = self.c.get(f"/api/model/export?version={version}").json()
        if doc["weather"]:
            self.assertEqual(sha(base64.b64decode(doc["weather"]["base64"])), doc["weather"]["sha256"])
        self.assertEqual(sha(doc["model"]["text"]), doc["sha256"])
        return doc["sha256"], doc["weather"] and doc["weather"]["sha256"]


class HybridTests(Case):
    """H1: a publication between two reads must never produce a pair that was not active together."""

    def setUp(self):
        self.adapter = ModelAdapter()
        self.c = TestClient(create_app(self.adapter), raise_server_exceptions=False)
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.addCleanup(model_workspace.reset_to_baseline)
        for target in (mock.patch.object(checks, "ensure"), mock.patch.object(idf, "schema", return_value=object()), mock.patch.object(identifiability, "plan"),
                       mock.patch.object(experiments, "plan", return_value=[{}])):
            target.start()
            self.addCleanup(target.stop)
        self.first, self.second = (TWO_ZONE + "\n! A\n", epw(1)), (TWO_ZONE + "\n! B\n", epw(2))

    def publish(self, pair: tuple[str, bytes]) -> None:
        store = model_workspace.ensure_baseline()
        candidate = store.stage(pair[0], "", None, pair[1])
        store.publish_candidate(candidate["id"])

    def seen_with_a_publication_after(self, reads: int, ask) -> tuple[bool, object]:
        """Publish the second pair as soon as the request has finished this many store reads."""
        self.publish(self.first)
        real, count = ModelStore._open, [0]

        @contextlib.contextmanager
        def watched(store, *args, **kwargs):
            with real(store, *args, **kwargs) as db:
                yield db
            count[0] += 1
            if count[0] == reads:
                self.publish(self.second)
        with mock.patch.object(ModelStore, "_open", watched):
            answer = ask()
        return count[0] >= reads, answer

    def through(self, ask) -> None:
        """Every gap between two reads of one request."""
        legal = {(sha(t), sha(w)) for t, w in (self.first, self.second)}
        used = set()
        for reads in range(1, 40):
            with self.subTest(reads=reads):
                reached, seen = self.seen_with_a_publication_after(reads, ask)
                self.assertIn(seen, legal)
                used.add(seen)
            if not reached:
                break
        else:
            self.fail("the request never ends")
        self.assertGreater(reads, 1, "no read was seen")
        self.assertIn((sha(self.first[0]), sha(self.first[1])), used)

    def test_export(self):
        self.through(self.pair)

    def test_report(self):
        seen = []
        with mock.patch.object(ModelStore, "report", lambda _self, model_sha, weather, _engine: seen.append((model_sha, weather))):
            self.through(lambda: (self.c.get("/api/model/report"), seen[-1])[1])

    def test_check_of_the_active_pair(self):
        with mock.patch.object(checks, "verify", side_effect=RuntimeError) as verify:
            def ask():
                with contextlib.suppress(RuntimeError):
                    checks.run_and_store(model_workspace.resolve("active"), self.adapter, model_workspace.ensure_baseline())
                return sha(verify.call_args.args[0]), sha(verify.call_args.args[2])
            self.through(ask)

    def test_experiment(self):
        def ask():
            doc = self.c.post("/api/experiments", json={}).json()
            self.c.delete(f"/api/experiments/{doc['id']}")
            return doc["model_sha256"], doc["weather_sha256"]
        self.through(ask)

    def test_identifiability(self):
        def ask():
            doc = self.c.post("/api/calibration/identifiability", json={"parameters": [{"id": "a", "object": "Lights", "name": "x", "field": "watts", "low": 1, "high": 2}]}).json()
            self.c.delete(f"/api/experiments/{doc['id']}")
            return doc["model_sha256"], doc["weather_sha256"]
        self.through(ask)

    def test_physics_change_keeps_the_weather_of_its_text_or_is_refused(self):
        for reads in range(1, 12):
            with self.subTest(reads=reads):
                _, r = self.seen_with_a_publication_after(reads, lambda: self.c.post("/api/model/physics/stage", json={"changes": [{"id": "inside_convection", "value": "AdaptiveConvectionAlgorithm"}]}))
                self.assertIn(r.status_code, (201, 412), r.text)
                if r.status_code == 201:
                    text = self.c.get(f"/api/model/candidates/{r.json()['id']}/idf").text
                    self.assertEqual(r.json()["weather_sha256"], sha(self.first[1]) if "! A" in text else sha(self.second[1]))

    def test_revert_publishes_the_pair_that_was_checked(self):
        """The same text is published with other weather while the old pair is being checked."""
        self.publish(self.first)
        self.publish(self.second)

        def slow(snap, *_):
            self.publish((self.first[0], epw(3)))
            self.publish(self.second)
        with mock.patch.object(checks, "ensure", side_effect=slow) as ensure:
            r = self.c.post("/api/model/revert", json={"version_id": sha(self.first[0])[:12]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.pair(), (sha(self.first[0]), sha(self.first[1])))
        self.assertEqual(ensure.call_args.args[0].weather_sha256, sha(self.first[1]))


class SelectorTests(Case):
    """Every way to name a model, and what is said when the name alone is not enough."""

    def test_the_same_text_with_two_weather_files(self):
        text = TWO_ZONE + "\n! only in this test, so that no other test has published it\n"
        self.bring(text, epw(1))
        one = self.c.get("/api/model/history").json()["active_revision"]
        self.bring(text, epw(2))
        two = self.c.get("/api/model/history").json()["active_revision"]
        vid = sha(text)[:12]
        self.assertEqual((self.pair(f"revision:{one}")[1], self.pair(f"revision:{two}")[1]), (sha(epw(1)), sha(epw(2))))
        last = self.c.get(f"/api/model/score?version={vid}").json()
        self.assertEqual((last["weather_sha256"], last["weather_rule"], last["ambiguous"], last["other_weather"]), (sha(epw(2)), "last_publication", True, [sha(epw(1))]))
        self.assertFalse(self.c.get(f"/api/model/score?version=revision:{one}").json()["ambiguous"])
        back = self.c.post("/api/model/revert", json={"version_id": f"revision:{one}"})
        self.assertEqual((back.status_code, self.pair()), (200, (sha(text), sha(epw(1)))))

    def test_names_that_lead_nowhere(self):
        for name in ("revision:99999", "revision:-1", "revision:x", "revision:", "run:nobody", "candidate:none", "0" * 12, "nonsense"):
            with self.subTest(name):
                self.assertEqual(self.c.get(f"/api/model/export?version={name}").status_code, 404)
        run = self.c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.assertEqual(self.c.post("/api/model/revert", json={"version_id": f"run:{run}"}).status_code, 422)

    def test_a_run_without_recorded_weather_says_so(self):
        """Runs of older versions, and of engines without a weather file."""
        run = self.c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        doc = self.c.get(f"/api/model/export?version=run:{run}").json()
        self.assertEqual((doc["source"]["weather_rule"], doc["weather"], "weather" in doc["score"]["unknown_inputs"]), ("unrecorded", None, True))
        self.assertIsNot(doc["score"]["applies"], True)
        self.assertIn("did not record", doc["weather_note"])
        with self.assertRaises(ValueError):
            model_workspace.resolve(f"run:{run}").weather_bytes(ModelAdapter())

    def test_a_copy_comes_back_the_same(self):
        self.bring(HOUSE, epw(2))
        doc = self.c.get("/api/model/export").json()
        self.c.post("/api/model/revert", json={"version_id": "baseline"})
        self.assertEqual(self.pair(), (sha(HOUSE), None))
        self.bring(doc["model"]["text"], base64.b64decode(doc["weather"]["base64"]))
        self.assertEqual(self.pair(), (doc["sha256"], doc["weather"]["sha256"]))

    def test_pruning_and_a_new_process_keep_the_pairs(self):
        self.bring(TWO_ZONE, epw(1))
        revision = self.c.get("/api/model/history").json()["active_revision"]
        run = self.c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.c.post("/api/model/revert", json={"version_id": "baseline"})
        model_workspace.prune(1, dry_run=False)
        model_workspace._verified.clear()
        self.assertEqual(model_workspace.resolve(f"revision:{revision}").weather, epw(1))
        self.assertEqual(model_workspace.resolve(f"run:{run}").sha256, sha(TWO_ZONE))
        self.assertIsNone(model_workspace.resolve("baseline").weather_sha256)

    def test_the_command_line_uses_the_same_rule(self):
        self.bring(HOUSE, epw(2))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cli, "_adapter", ModelAdapter), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["model-export", "baseline", str(Path(folder) / "a")]), 0)
            self.assertFalse((Path(folder) / "a" / "weather.epw").exists())
            self.assertEqual(cli.main(["model-export", "active", str(Path(folder) / "b")]), 0)
            self.assertEqual((Path(folder) / "b" / "weather.epw").read_bytes(), epw(2))
        self.assertIn('"status": "changed"', out.getvalue())


class BaselineTests(Case):
    """H2: 'baseline' is the scored house with the weather of its score, whatever was published since."""

    def test_the_alias_never_takes_the_weather_of_a_later_import(self):
        self.bring(HOUSE, epw(2))
        self.assertEqual(self.pair("active"), (sha(HOUSE), sha(epw(2))))
        self.assertEqual(self.pair("baseline"), (sha(HOUSE), None))
        self.assertEqual(self.pair("calibrated"), (sha(HOUSE), None))


class DrawingTests(Case):
    """M3: the viewer may draw the house only for the house."""

    def kind(self, version: str = "active"):
        return self.c.get(f"/api/model/identity?version={version}").json()["drawing"]["kind"]

    def test_the_drawing_follows_the_model_and_the_run(self):
        self.assertEqual(self.kind(), "bundled_house")
        old = self.c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.bring(TWO_ZONE, epw(1))
        doc = self.c.get("/api/model/identity").json()
        self.assertEqual((doc["drawing"]["kind"], len(doc["drawing"]["zones"])), (None, 2))
        self.assertEqual(self.kind(f"run:{old}"), "bundled_house")

    def test_only_geometry_decides(self):
        same = HOUSE.replace("\n", "\r\n") + "\n! comment\n"
        other_ach = physics.preview(HOUSE, [{"id": "max_warmup", "value": 40}])["idf"]
        first = next(i for i in idf.parse(HOUSE) if i.kind.casefold() == "buildingsurface:detailed")
        a, b = first.spans[-1]
        moved = HOUSE[:a] + "9.5" + HOUSE[b:]
        more = HOUSE + "\nShading:Zone:Detailed, S, " + first.fields[0] + ", , 4, 0,0,0, 0,0,1, 0,1,1, 0,1,0;\n"
        self.assertEqual([drawing.of(t)["kind"] for t in (same, other_ach, moved, more, "Zone, broken")], ["bundled_house", "bundled_house", None, None, None])


class ScoreTests(Case):
    """H3: a score belongs to text, weather, EnergyPlus and bills together."""

    def setUp(self):
        super().setUp()
        doc = json.loads(json.dumps(model.calibration()))
        doc["model"] |= {"weather_identity": score.weather_identity(BUNDLED), "engine_full_version": "26.1.0", "engine_build": "test"}
        patch = mock.patch.object(model, "calibration", return_value=doc)
        patch.start()
        self.addCleanup(patch.stop)
        self.adapter = ModelAdapter()
        self.adapter.engine = "energyplus"

    def judge(self, version: str = "active") -> dict:
        return model_workspace.score_of(model_workspace.resolve(version), self.adapter)

    def test_no_answer_says_calibrated_after_the_weather_changed(self):
        candidate = self.bring(HOUSE, epw(2), publish=False)
        self.assertFalse(self.c.get(f"/api/model/export?version=candidate:{candidate['id']}").json()["matches_calibrated"])
        self.assertFalse(self.c.get(f"/api/model/physics?version=candidate:{candidate['id']}").json()["matches_calibrated"])
        self.c.post(f"/api/model/candidates/{candidate['id']}/publish").raise_for_status()
        self.assertFalse(self.c.get("/api/calibration/guideline14").json()["same_model_as_live_twin"])
        self.assertFalse(self.c.get("/api/model/export").json()["matches_calibrated"])
        self.assertFalse(self.c.get("/api/model/physics").json()["matches_calibrated"])
        self.assertFalse(self.c.get("/api/config").json()["calibration"]["matches_guideline14_baseline"])

    def test_which_input_changed(self):
        self.assertEqual((self.judge()["status"], self.judge()["applies"], self.judge()["changed_inputs"]), ("reference", True, []))
        self.bring(HOUSE, epw(2))
        now = self.judge()
        self.assertEqual((now["status"], now["applies"], now["changed_inputs"], now["text_matches_reference"]), ("changed", False, ["weather"], True))
        self.assertEqual(self.judge("baseline")["status"], "reference")
        self.adapter.build = lambda: {"name": "energyplus", "version": "26.2.0", "build": "test"}
        self.assertEqual(self.judge("baseline")["changed_inputs"], ["engine"])
        self.adapter.build = lambda: {"name": "energyplus", "version": "26.1.0", "build": None}
        self.assertEqual((self.judge("baseline")["status"], self.judge("baseline")["applies"]), ("unknown", None))

    def test_a_renamed_copy_of_the_same_weather_is_the_same_weather(self):
        for data in (BUNDLED, BUNDLED.replace(b"\n", b"\r\n")):
            with self.subTest(crlf=b"\r" in data):
                self.bring(HOUSE, data, name="another-name.epw")
                self.assertEqual((self.judge()["status"], self.judge()["applies"]), ("reference", True))

    def test_a_weather_file_that_can_not_be_read_is_unknown_and_not_the_same(self):
        with mock.patch.object(ModelAdapter, "weather", side_effect=OSError):
            self.assertEqual((self.judge()["status"], self.judge()["applies"], self.judge()["unknown_inputs"]), ("unknown", None, ["weather"]))

    def test_claims_of_an_import(self):
        text = TWO_ZONE + "\n! claimed\n"
        self.assertEqual(self.judge_after(text)["status"], "none")
        doc = self.c.post("/api/model/imports", json={"kind": "calibrated", "model": {"name": "m.idf", "text": text}, "weather": {"name": "w.epw", "base64": base64.b64encode(epw(1)).decode()},
                                                      "calibration": {"cvrmse_pct": 3}}).json()
        candidate = self.c.post(f"/api/model/imports/{doc['id']}/candidate").json()
        self.c.post(f"/api/model/candidates/{candidate['id']}/publish").raise_for_status()
        self.assertEqual((self.judge()["status"], self.judge()["applies"], self.judge()["evidence"]["import_id"]), ("claimed", None, doc["id"]))
        checked = {"nmbe_pct": 0.1, "cvrmse_pct": 2.0, "pass": True, "fuel": "electricity", "checked_at": "x", "caveats": [], "engine": self.adapter.build()}
        store = model_workspace.ensure_baseline()
        store.update_import(doc["id"], calibration={**doc["calibration"], "status": "verified", "verified": checked})
        self.assertEqual((self.judge()["status"], self.judge()["applies"]), ("verified", True))
        self.bring(text, epw(4))
        self.assertEqual((self.judge()["status"], self.judge()["changed_inputs"]), ("changed", ["weather"]))
        store.update_import(doc["id"], calibration={**doc["calibration"], "status": "not_reproduced", "verified": {**checked, "pass": False}})
        self.assertEqual(self.judge(f"candidate:{self.bring(text, epw(1), publish=False)['id']}")["status"], "not_reproduced")
        self.assertEqual(self.c.delete(f"/api/model/imports/{doc['id']}").status_code, 200)
        self.assertEqual(self.judge()["status"], "none")

    def judge_after(self, text: str) -> dict:
        self.bring(text, epw(1))
        return self.judge()


if __name__ == "__main__":
    unittest.main()
