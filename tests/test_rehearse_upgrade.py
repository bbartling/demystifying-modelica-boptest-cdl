"""The decision of the paired upgrade: what makes it refuse, and what two servers offer. Containers are used only when TWIN_TEST_IMAGES names them."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP, LABS  # noqa: E402

sys.path[:0] = [str(LABS / "tutorial10"), str(APP)]
import deploy_nf  # noqa: E402
import rehearse_deploy as edge  # noqa: E402
import rehearse_upgrade as up  # noqa: E402


def api(version, **calls):
    paths: dict = {}
    for name, body in calls.items():
        method, path = name.split("_", 1)
        op = {} if body is None else {"requestBody": {"content": {"application/json": {"schema": body}}}}
        paths.setdefault("/api/" + path, {})[method] = op
    return {"info": {"version": version}, "paths": paths}


class ContractTests(unittest.TestCase):
    needs = {"live": ["GET /api/runs", "POST /api/runs"], "forecast": ["GET /api/forecasts"]}

    def test_a_newer_server_that_only_adds_works_with_the_older_page(self):
        body = {"properties": {"a": {}}, "required": ["a"]}
        c = up.contract(api("1", get_runs=None, post_runs=body), api("2", get_runs=None, post_runs=body, get_forecasts=None), self.needs)
        self.assertEqual((c["removed"], c["stricter"], c["added"]), ([], [], ["GET /api/forecasts"]))
        self.assertEqual([p["ok"] for p in up.pairs(c)], [True] * 4)
        self.assertEqual(up.pairs(c)[2]["closed"], ["forecast"])

    def test_a_call_that_went_away_or_asks_for_more_is_named(self):
        old, new = {"properties": {"a": {}, "b": {}}, "required": []}, {"properties": {"a": {}}, "required": ["a"], "additionalProperties": False}
        c = up.contract(api("1", get_runs=None, post_runs=old, delete_runs=None), api("2", get_runs=None, post_runs=new, get_forecasts=None), self.needs)
        self.assertEqual(c["removed"], ["DELETE /api/runs"])
        self.assertEqual(c["stricter"], [{"call": "POST /api/runs", "now_required": ["a"], "no_longer_accepted": ["b"]}])
        self.assertFalse(up.pairs(c)[1]["ok"])

    def test_a_path_without_its_method_is_missing(self):
        c = up.contract(api("1", get_runs=None), api("2", get_runs=None, post_runs=None, get_forecasts=None), self.needs)
        self.assertEqual(c["features"]["live"]["missing_in_old"], ["POST /api/runs"])
        self.assertFalse(up.pairs(c)[2]["ok"])

    def test_the_server_of_this_checkout_has_every_call_of_the_page(self):
        from twin_server.api import create_app

        doc = create_app().openapi()
        for feature, m in up.contract(doc, doc)["features"].items():
            with self.subTest(feature):
                self.assertEqual(m["missing_in_new"], [])


class DecisionTests(unittest.TestCase):
    def test_every_gate_must_be_proven(self):
        good = dict.fromkeys(up.GATES, True)
        self.assertEqual(up.verdict(good), {"decision": "ready for a person to decide", "missing": []})
        for gate, text in up.GATES.items():
            for bad in ({**good, gate: False}, {k: v for k, v in good.items() if k != gate}, {**good, gate: "yes"}):
                with self.subTest(gate, bad=bad.get(gate)):
                    self.assertEqual(up.verdict(bad), {"decision": "refused", "missing": [text]})

    def test_without_the_installed_package_nothing_starts(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(up, "docker") as docker:
            with self.assertRaisesRegex(SystemExit, "REFUSED.*no way back"):
                up.main(["pair", "--old-image", "a", "--new-image", "b", "--old-package", tmp, "--new-package", tmp, "--out", tmp + "/new"])
            docker.assert_not_called()

    def test_it_removes_only_what_it_made(self):
        calls = []
        lab = up.Lab()
        with mock.patch.object(up, "docker", lambda *a, **k: calls.append(a) or ""):
            lab.create("one", "image", lab.volume("one"))
        with mock.patch.object(up.subprocess, "run", lambda a, **k: calls.append(tuple(a)) or mock.Mock(returncode=0)):
            lab.close()
        removed = [c for c in calls if "rm" in c]
        self.assertEqual(removed, [("docker", "rm", "-f", lab.name("one")), ("docker", "volume", "rm", lab.name("one"))])
        self.assertIn("127.0.0.1::5010", next(c for c in calls if c[0] == "create"))


class MemoryTests(unittest.TestCase):
    """The installer asks the device for its free memory. The answers come from a made command."""

    def package(self, folder: Path) -> Path:
        (folder / "static").mkdir(parents=True)
        (folder / "app.json").write_text(json.dumps({"id": edge.APP_ID, "name": edge.APP_ID, "description": "", "runtime": "x", "auth": {}, "hooks": []}))
        for n in range(6):
            (folder / "static" / f"{n}.js").write_text(f"// {n}")
        return folder

    def install(self, answers):
        """Free memory before, during and after, as the device would say it."""
        left = iter(answers)
        guard = deploy_nf.MemoryGuard("made", every_s=0)
        with tempfile.TemporaryDirectory() as tmp, edge.mock_nf() as nf, mock.patch.object(deploy_nf.subprocess, "run", lambda *a, **k: mock.Mock(returncode=0, stdout=str(next(left)))):
            nf.add_app(edge.APP_ID, {})
            error = ""
            try:
                deploy_nf.deploy(nf.url, nf.token, from_dir=self.package(Path(tmp) / "p"), room=guard)
            except SystemExit as exc:
                error = str(exc)
            return error, nf.writes(), guard.seen

    def test_enough_memory_all_the_time(self):
        error, writes, seen = self.install([229] * 8)
        self.assertEqual(error, "")
        self.assertEqual(len(seen), 8)  # before, before each of six files, after

    def test_too_little_before_the_start_sends_nothing(self):
        error, writes, _ = self.install([119])
        self.assertIn("119 MB of memory left", error)
        self.assertEqual(writes, [])

    def test_too_little_on_the_way_stops_at_once(self):
        error, writes, _ = self.install([229, 200, 90])
        self.assertIn("roll back", error)
        self.assertEqual(sum("/files/static/" in p and p.endswith(".js") for _, p in writes), 1)

    def test_an_answer_that_is_no_number_counts_as_too_little(self):
        for answer in ("", "about 200", "nan"):
            with self.subTest(answer):
                self.assertTrue(self.install([answer])[0].startswith("FAIL"))


@unittest.skipUnless(os.environ.get("TWIN_TEST_IMAGES"), "the paired rehearsal is NOT run here: TWIN_TEST_IMAGES=<installed>,<proposed>,<kept package>,<new package> is not set")
class PairTests(unittest.TestCase):
    def test_the_whole_pair(self):
        old, new, kept, fresh = os.environ["TWIN_TEST_IMAGES"].split(",")
        with tempfile.TemporaryDirectory() as tmp:
            report = up.pair(old, new, Path(kept), Path(fresh), Path(tmp) / "out")
        self.assertEqual(report["verdict"]["missing"], [], json.dumps(report["steps"], indent=1))


if __name__ == "__main__":
    unittest.main()
