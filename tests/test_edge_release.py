"""The way of one reviewed package to an edge device and back, on the loopback double. No device is contacted."""
from __future__ import annotations

import base64
import contextlib
import copy
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import LABS  # noqa: E402

sys.path.insert(0, str(LABS / "tutorial10"))

import deploy_nf  # noqa: E402
import edge_release as er  # noqa: E402
import rehearse_deploy as rd  # noqa: E402
from test_rehearse_deploy import GOOD  # noqa: E402

CONFIG = base64.b64encode(json.dumps({"mode": "shadow", "zone": {"name": "MADE ZONE"}}).encode()).decode()


def package(root: Path, text: str, outputs: str = "false") -> Path:
    for rel, body in {"app.json": json.dumps({"id": deploy_nf.EPLUS_APP, "name": "EnergyPlus Twin", "description": "", "runtime": "node", "auth": "", "hooks": [{"id": deploy_nf.TWIN_HOOK}, {"id": deploy_nf.EDGE_HOOK}]}),
                      "hooks/eplus_twin.js": f"// {text}\n", "hooks/edge_twin.js": f"'use strict';\nconst FIELD_OUTPUTS = {outputs};\n",
                      "static/index.html": f"<p>{text}</p>\n", "static/twin_config.json": '{"twin": "http://made:1"}\n', f"static/{text}.js": f"// {text}\n"}.items():
        p = root / text / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8", newline="\n")
    return root / text


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        double = rd.mock_nf()
        self.nf = double.__enter__()
        self.addCleanup(double.__exit__, None, None, None)
        self.old, self.new = package(self.root, "old"), package(self.root, "new")
        self.nf.add_app(rd.OTHER_APP, rd.OTHER_FILES)
        self.nf.keys[er.CONFIG_KEYS[0]] = CONFIG
        self.device = er.Device(self.nf.url, self.nf.token)
        deploy_nf.deploy(self.nf.url, self.nf.token, from_dir=self.old)
        self.before = {**self.device.look(), "kept": str(self.old)}
        self.nf.log.clear()
        self.approval = {"by": "a made reviewer", "device": self.nf.url, "package": er.list_sha(self.new), "physical_outputs": False,
                         "valid_until": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}

    def install(self, room=lambda last=False: None, **changes):
        given = {"package": self.new, "before": self.before, "facts": GOOD, "approval": self.approval, **changes}
        return er.install(self.device, given["package"], given["before"], given["facts"], given["approval"], room)

    def test_install_check_and_way_back_leave_everything_else_alone(self):
        other = self.nf.snapshot(rd.OTHER_APP)
        self.assertEqual(self.install(), [])
        self.assertIsNone(self.device.static("static/old.js"))
        deploy_nf.deploy(self.nf.url, self.nf.token, from_dir=self.old, replaces=self.new)
        self.assertEqual(er.findings(self.device, self.old, self.before), [])
        self.assertIsNone(self.device.static("static/new.js"))
        self.assertEqual(self.nf.snapshot(rd.OTHER_APP), other)
        self.assertEqual(self.nf.keys, {er.CONFIG_KEYS[0]: CONFIG})
        for method, path in self.nf.writes():  # no licence, no point, no command, no other application
            self.assertTrue(path.startswith(f"/api/v1/apps/{deploy_nf.EPLUS_APP}/"), f"{method} {path}")

    def test_the_commands_do_the_same(self):
        kept = self.root / "kept"
        with mock.patch.dict("os.environ", {"NF_TOKEN": self.nf.token}), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(er.main(["look", "--url", self.nf.url, "--out", str(kept), "--package", str(self.new)]), 2)  # not what is installed
            shutil.rmtree(kept)
            self.assertEqual(er.main(["look", "--url", self.nf.url, "--out", str(kept), "--package", str(self.old)]), 0)
            self.assertEqual(er.main(["number", "--package", str(self.new)]), 0)
            self.assertIn(self.approval["package"], out.getvalue())
            (self.root / "facts.json").write_text(json.dumps(GOOD), encoding="utf-8")
            (self.root / "approval.json").write_text(json.dumps(self.approval), encoding="utf-8")
            files = ["--url", self.nf.url, "--package", str(self.new), "--before", str(kept)]
            with mock.patch.object(deploy_nf, "MemoryGuard", lambda command: lambda last=False: None):
                self.assertEqual(er.main(["install", *files, "--facts", str(self.root / "facts.json"), "--approval", str(self.root / "approval.json"), "--memory-command", "made"]), 0)
            self.assertEqual(er.main(["check", *files]), 0)
            self.assertEqual(er.main(["back", "--url", self.nf.url, "--package", str(self.old), "--before", str(kept), "--replaces", str(self.new)]), 0)
            self.assertEqual(er.main(["check", *files]), 1)

    def test_looking_and_checking_only_read(self):
        self.device.look()
        er.findings(self.device, self.old, self.before)
        self.assertEqual(self.nf.writes(), [])

    def test_every_missing_condition_refuses_before_anything_is_sent(self):
        later = time.time() + 7200
        field = base64.b64encode(b'{"mode": "field"}').decode()
        cases = {
            "memory": dict(facts={**GOOD, "mem_available_mb": 119}), "unknown fact": dict(facts={}),
            "no way back": dict(before={**self.before, "kept": None}), "old look": dict(before={**self.before, "at": time.time() - 7200}),
            "other device": dict(before={**self.before, "device": "http://other"}), "field mode": dict(before={**self.before, "keys": {er.CONFIG_KEYS[0]: field}}),
            "real outputs": dict(package=package(self.root / "bad", "live", "true")),
            **{f"approval without {k}": dict(approval={x: v for x, v in self.approval.items() if x != k}) for k in self.approval},
            "outputs approved": dict(approval={**self.approval, "physical_outputs": True}), "other package": dict(approval={**self.approval, "package": "0" * 64}),
            "expired": dict(approval={**self.approval, "valid_until": "2020-01-01T00:00:00Z"}), "no zone": dict(approval={**self.approval, "valid_until": "2099-01-01T00:00:00"}),
        }
        for name, change in cases.items():
            with self.subTest(name), self.assertRaisesRegex(SystemExit, "REFUSED, nothing was sent"):
                self.install(**change)
        self.assertEqual(self.nf.writes(), [])
        self.assertTrue(er.refusals(self.device, self.new, self.before, GOOD, self.approval, now=later))

    def test_a_reviewed_folder_that_changed_is_another_package(self):
        (self.new / "static" / "new.js").write_text("// changed after the review\n", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "does not name this package"):
            self.install()

    def test_other_settings_need_a_word_in_the_approval(self):
        (self.new / "static" / "twin_config.json").write_text('{"twin": "http://made:2"}\n', encoding="utf-8")
        approval = {**self.approval, "package": er.list_sha(self.new)}
        with self.assertRaisesRegex(SystemExit, "settings_change"):
            self.install(approval=approval)
        self.assertEqual(self.install(approval={**approval, "settings_change": True}), [])

    def test_a_device_that_changed_since_the_look_is_looked_at_again(self):
        self.nf.add_app("newcomer", {})
        with self.assertRaisesRegex(SystemExit, "changed since the look"):
            self.install()
        self.assertEqual(self.nf.writes(), [])

    def test_memory_that_runs_out_on_the_way_ends_an_install_and_not_a_way_back(self):
        asked = []

        def room(last=False):
            asked.append(last)
            if len(asked) > 3:
                raise SystemExit("FAIL: too little memory")
        with self.assertRaisesRegex(SystemExit, "too little memory"):
            self.install(room=room)
        self.assertNotEqual(er.findings(self.device, self.new, self.before), [])
        deploy_nf.deploy(self.nf.url, self.nf.token, from_dir=self.old, replaces=self.new, room=room)
        self.assertEqual(er.findings(self.device, self.old, self.before), [])

    def test_the_check_finds_what_is_wrong(self):
        self.install()
        broken = copy.deepcopy(self.nf.files)
        app = self.nf.files[deploy_nf.EPLUS_APP]
        app["static/new.js"] = b"// chanced\n"
        del app["static/index.html"]
        del self.nf.files[rd.OTHER_APP]
        self.nf.keys.clear()
        self.assertEqual(len(er.findings(self.device, self.new, self.before)), 4)
        self.nf.files = broken


if __name__ == "__main__":
    unittest.main()
