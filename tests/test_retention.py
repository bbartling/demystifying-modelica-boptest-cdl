"""Room for traces and forecasts: nothing goes without an archive that was read again, a plan and its hash, and a crash never loses anything unlisted."""
from __future__ import annotations

import contextlib
import datetime as dt
import errno
import io
import json
import os
import sqlite3
import subprocess
import sys
import time
import unittest
import uuid
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import isolated_twin  # noqa: E402,F401
import test_forecast as tf  # noqa: E402
import test_forecast_jobs as jobs  # noqa: E402
from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from repo_paths import APP  # noqa: E402
import other_disk  # noqa: E402
from twin_server import second_copy  # noqa: E402
from twin_server import api_storage, auth, forecast, inbox, model_store, model_workspace as ws, recovery, retention  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.model_store import StoreError  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)
NOBODY = "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59"
RECENT = {"expected_version": 0, "keep": "recent", "older_than_days": 30}
TABLES = ("traces", "forecasts", "forecast_files", "forecast_steps", "forecast_attempts", "answers", "storage_tombstones")


class Models:
    """A model store with nothing in it but the candidates of the test."""

    def __init__(self):
        self.open = []

    def store_id(self):
        return "store"

    def candidates(self):
        return self.open

    def history(self):
        return {}

    def imports(self):
        return []


def order(plan):
    return [f["forecast_id"] for f in plan["forecasts"]]


class Base(jobs.Base):
    def setUp(self):
        super().setUp()
        other_disk.connect(self, self.folder)

    def server(self, path=None):
        s = super().server(path)
        s.models, free = Models(), Depends(lambda: None)
        s.keeper = api_storage.add_routes(s.app, s.repo, s.models, lambda code, error, detail: jobs.HTTPException(code, {"error": error, "detail": detail}), free, free)
        return s

    def made(self, s, title="a", age=100, key=None):
        """A finished forecast that looks as if it was made `age` days ago."""
        name = s.start(s.body(title=title), key).json()["forecast_id"]
        self.whole(s, name)
        s.idle()
        self.age(s, name, NOW - dt.timedelta(days=age))
        return name

    def age(self, s, key, then):
        with s.repo._transaction():
            s.repo.db.execute("UPDATE forecasts SET created_at = ? WHERE forecast_id = ?", (then.isoformat(), key))
            s.repo.db.execute("UPDATE forecast_steps SET stored_at = ? WHERE forecast_id = ?", (then.isoformat(), key))

    def refer(self, s, *keys):
        """A reference for diagnosis as an older server stored it. These forecasts are too short to learn real limits from."""
        ref = str(uuid.uuid4())
        used = [{"forecast_id": k, "chain": s.keeper._parts(k)["head"], "steps": jobs.LEAD + jobs.COUNT} for k in keys]
        with s.repo._transaction():
            s.repo.db.execute(retention.REFERENCES)
            s.repo.db.execute("INSERT INTO diagnosis_references VALUES (?, '2026-01-01', ?)", (ref, json.dumps({"reference_id": ref, "title": "healthy", "forecasts": used, "limits": {}})))
        return ref

    def ask(self, s, method, path, body=None, code=200):
        got = s.http.request(method, f"/api/storage{path}", json=body)
        self.assertEqual(got.status_code, code, got.text)
        return got.json()

    def export(self, s, *keys, code=201):
        got = self.ask(s, "POST", "/export", {"forecast_ids": keys}, code)
        if code == 201:  # and the second copy, without which nothing may go
            self.ask(s, "POST", f"/archives/{got['archive_id']}/copy", {"where": "a made-up disk"}, 201)
        return got

    def plan(self, s):
        return self.ask(s, "POST", "/cleanup/plan")

    def apply(self, s, plan, code=200, **more):
        return self.ask(s, "POST", "/cleanup/apply", {"plan_hash": plan["plan_hash"], "confirm": plan["confirm"], **more}, code)

    def ready(self, s, *titles):
        """Old forecasts, exported, and a policy that lets them go."""
        keys = [self.made(s, t) for t in titles or ("a",)]
        self.ask(s, "PUT", "/policy", RECENT)
        return keys, self.export(s, *keys)

    def why(self, plan, key):
        return next(p["why"] for p in plan["protected"] if p["id"] == key)

    def content(self, s, *more):
        return {t: s.repo._all(f"SELECT * FROM {t} ORDER BY 1, 2") for t in (*TABLES, *more)}

    def series(self, s, key):
        got = s.http.get(f"/api/forecasts/{key}/series", params={"point": "T"})
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(len(got.json()["rows"]), jobs.COUNT)
        return got.json()


class ReportTests(Base):
    def test_sizes_are_those_of_the_rows_and_agree_with_the_limit(self):
        s = self.server()
        key = self.made(s)
        self.refer(s, key)
        doc = self.ask(s, "GET", "")
        self.assertEqual({k: v["rows"] for k, v in doc["kinds"].items()}, {"traces": 1, "forecasts": 1, "inputs": 2, "steps": 5, "attempts": 1, "references": 1, "tombstones": 0})
        self.assertEqual(doc["kinds"]["steps"]["bytes"], sum(len(d) for (d,) in s.repo._all("SELECT doc FROM forecast_steps WHERE forecast_id = ?", (key,))))
        used, store = doc["limit"]["used_bytes"], object.__new__(forecast.Store)
        store.repo = s.repo
        for limit, full in ((used + 1, False), (used - 1, True)):  # the same border as the check that refuses a new trace
            with mock.patch.object(forecast, "MAX_STORED_MB", limit / 1e6):
                self.assertEqual(self.ask(s, "GET", "")["limit"]["full"], full)
                with self.assertRaises(forecast.Overfull) if full else contextlib.nullcontext():
                    store.room()
        self.assertGreater(doc["disk"]["free_bytes"], 0)
        self.assertEqual((doc["limit_reached_on"], doc["growth"]["bytes_per_day"], doc["policy"]["keep"]), ("not known", None, "everything"))

    def test_growth_is_measured_and_says_not_known_with_too_little_history(self):
        s = self.server()
        keys = [self.made(s, str(n)) for n in range(4)]
        noon = NOW.replace(hour=12, minute=0, second=0, microsecond=0)
        s.repo._all("UPDATE traces SET created_at = ?", ((noon - dt.timedelta(days=10)).isoformat(),))
        for days, known in (((10, 10, 10, 10), False), ((10, 6, 4, 0), True)):
            for key, d in zip(keys, days):
                self.age(s, key, noon - dt.timedelta(days=d))
            got = s.keeper.report(noon)
            self.assertEqual(got["growth"]["bytes_per_day"] is not None, known)  # ten days are not enough with rows on one of them
        used = got["limit"]["used_bytes"]
        self.assertEqual((got["growth"]["bytes"], got["growth"]["days"], got["growth"]["bytes_per_day"]), (used, 10.5, round(used / 10.5)))
        for limit, days in ((used * 3, 21), (used / 2, 0)):  # twice what is used is left, so twice 10.5 days
            with mock.patch.object(forecast, "MAX_STORED_MB", limit / 1e6):
                self.assertEqual(s.keeper.report(noon)["limit_reached_on"], (noon + dt.timedelta(days=days)).date().isoformat())

    def test_what_was_archived_still_counts_as_growth(self):
        s = self.server()
        keys = [self.made(s, str(n), age) for n, age in enumerate((60, 50, 40))]
        s.repo._all("UPDATE traces SET created_at = ?", ((NOW - dt.timedelta(days=60)).isoformat(),))
        self.ask(s, "PUT", "/policy", RECENT)
        self.export(s, *keys)
        before, plan = s.keeper._by_day(), self.plan(s)
        self.apply(s, plan)
        self.assertEqual(s.keeper._by_day(), before)
        self.assertEqual((self.ask(s, "GET", "")["limit"]["used_bytes"], plan["bytes_gained"]), (0, sum(before.values())))

    def test_the_inboxes_of_live_sources_are_reported(self):
        s, path = self.server(), self.folder / "live.db"
        with inbox.Inbox(path, tf.HEAD) as box:
            box.ingest({"readings": [tf.r("OA", 1, 20.0)], "cursor": 1})
        with mock.patch.dict(os.environ, TWIN_INBOX=os.pathsep.join((str(path), str(self.folder / "gone.db")))):
            live, gone = self.ask(s, "GET", "")["inboxes"]
        with mock.patch.dict(os.environ, TWIN_INBOX=os.pathsep.join((str(path), str(self.folder / "other" / "live.db")))):
            self.assertIn("same name", self.ask(s, "GET", "")["inboxes"][0]["error"])
        self.assertEqual((live["readings"], live["rows"], live["bytes"], live["growth_per_day"], gone["present"]), (1, 3, path.stat().st_size, None, False))


class RefusalTests(Base):
    def test_nothing_may_go_by_default(self):
        s = self.server()
        key = self.made(s, age=5000)
        self.export(s, key)
        plan = self.plan(s)
        self.assertEqual((plan["forecasts"], plan["traces"], plan["inputs"], plan["bytes_gained"]), ([], [], [], 0))
        self.assertEqual(self.why(plan, key), ["the policy keeps everything"])
        self.assertIn("nothing to delete", self.apply(s, plan, 409)["detail"])

    def test_a_policy_is_versioned_and_never_overwritten_unseen(self):
        s = self.server()
        self.assertEqual(self.ask(s, "PUT", "/policy", RECENT)["version"], 1)
        self.assertIn("version 1, not 0", self.ask(s, "PUT", "/policy", RECENT, 409)["detail"])
        for body in ({"keep": "recent"}, {"keep": "everything", "older_than_days": 3}, {"keep": "recent", "older_than_days": 0}, {"keep": "nothing"}):
            self.ask(s, "PUT", "/policy", {"expected_version": 1, **body}, 422)
        self.ask(s, "PUT", "/policy", {"expected_version": 1, "keep": "everything"})
        self.assertEqual([(p["version"], p["keep"]) for p in self.ask(s, "GET", "/policy")["history"]], [(1, "recent"), (2, "everything")])
        for sql in ("UPDATE storage_policy SET doc = '{}'", "DELETE FROM storage_policy"):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "only added to"):
                s.repo._all(sql)

    def test_what_is_protected_and_why(self):
        s = self.server()
        old, young, newest, unsaved, healthy, linked, staged = (self.made(s, t, age) for t, age in (("old", 100), ("young", 5), ("newest", 99), ("unsaved", 100), ("healthy", 100), ("linked", 100), ("staged", 100)))
        s.repo._all("UPDATE forecasts SET doc = json_set(doc, '$.model.sha256', ?) WHERE forecast_id = ?", ("1" * 64, staged))
        ref = self.refer(s, healthy)
        s.repo._all("CREATE TABLE some_calibration (id TEXT, doc TEXT, data BLOB)")
        s.repo._all("INSERT INTO some_calibration VALUES ('x', ?, NULL)", (json.dumps({"evidence": linked}),))
        s.models.open = [{"id": "cand", "sha256": "1" * 64, "note": ""}]
        self.ask(s, "PUT", "/policy", {**RECENT, "keep_newest": 2})
        self.export(s, old, young, newest, healthy, linked, staged)
        plan = self.plan(s)
        self.assertEqual(order(plan), [old])
        for key, words in ((young, "newer than 30 days"), (newest, "one of the newest 2"), (unsaved, "no verified archive"), (healthy, f"reference for diagnosis {ref}"), (linked, "named in some_calibration"), (staged, "open candidate cand")):
            self.assertTrue(any(words in w for w in self.why(plan, key)), (words, self.why(plan, key)))
        self.assertIn("6 forecasts that stay use it", self.why(plan, s.get(old)["trace_id"])[0])
        self.assertEqual((plan["traces"], plan["inputs"]), ([], []))
        self.apply(s, plan)
        self.assertEqual({f["forecast_id"] for f in s.all()}, {young, newest, unsaved, healthy, linked, staged})
        self.series(s, healthy)  # the recording and the inputs are still there

    def test_a_reference_named_after_the_plan_stops_it(self):
        s = self.server()
        (key,), _ = self.ready(s)
        plan = self.plan(s)
        self.refer(s, key)
        self.assertIn("something changed", self.apply(s, plan, 409)["detail"])
        self.assertEqual(order(self.plan(s)), [])

    def test_a_recording_that_no_forecast_uses_stays(self):
        s = self.server()
        trace = s.body()["trace_id"]
        self.ask(s, "PUT", "/policy", RECENT)
        self.assertIn("no archive holds it", self.why(self.plan(s), trace)[0])

    def test_a_forecast_that_waits_or_runs_is_not_exported_and_stops_every_cleanup(self):
        s = self.server()
        self.ready(s)
        plan, stop = self.plan(s), self.stop()
        with self.held(s, stop):
            running = s.start(s.body(title="b")).json()["forecast_id"]
            self.assertTrue(stop.reached.wait(20))
            self.assertIn("waiting or running", self.export(s, running, code=409)["detail"])
            now = self.plan(s)
            self.assertEqual((now["waiting_or_running"], self.why(now, running)[0]), ([running], "it is waiting or running"))
            before = self.content(s)
            for p in (plan, now):
                self.assertIn("nothing is removed meanwhile", self.apply(s, p, 409)["detail"])
            self.assertEqual(self.content(s), before)
            stop.go.set()
            self.whole(s, running)

    def test_any_change_after_the_plan_refuses_it(self):
        changes = {"policy": lambda s, key: self.ask(s, "PUT", "/policy", {**RECENT, "expected_version": 1}), "another forecast": lambda s, key: self.made(s, "b"),
                   "the forecast": lambda s, key: s.repo._all("UPDATE forecasts SET doc = json_set(doc, '$.title', 'other') WHERE forecast_id = ?", (key,)),
                   "a new link": lambda s, key: s.models.open.append({"id": "c", "sha256": "", "note": f"see {key}"}), "the archive is gone": lambda s, key: next(s.keeper.folder.glob("*.zip")).unlink()}
        for n, (name, change) in enumerate(changes.items()):
            with self.subTest(name):
                (self.folder / str(n)).mkdir()
                s = self.server(self.folder / str(n) / "runs.sqlite")
                (key,), _ = self.ready(s)
                plan = self.plan(s)
                change(s, key)
                before = self.content(s)
                self.assertIn("something changed", self.apply(s, plan, 409)["detail"])
                self.assertEqual(self.content(s), before)

    def test_the_confirmation_must_be_the_text_of_the_plan(self):
        s = self.server()
        self.ready(s, "a", "b")
        plan, before = self.plan(s), self.content(s)
        self.assertEqual(plan["confirm"], "delete 2 forecasts")
        for wrong in ("", "yes", "delete 1 forecasts", "DELETE 2 FORECASTS"):
            self.assertIn("send exactly: delete 2 forecasts", self.apply(s, plan, 409, confirm=wrong)["detail"])
        self.apply(s, plan, 409, plan_hash="0" * 64)
        self.apply(s, plan, 422, plan_hash="x")
        self.assertEqual(self.content(s), before)

    def test_an_archive_that_was_damaged_later_protects_its_forecasts(self):
        s = self.server()
        (key,), a = self.ready(s)
        path, plan = s.keeper.folder / a["name"], self.plan(s)
        good = path.read_bytes()
        path.write_bytes(good[:100] + bytes([good[100] ^ 1]) + good[101:])
        self.assertIn("no verified archive", self.why(self.plan(s), key)[0])
        self.apply(s, plan, 409)
        self.assertIn("damaged", self.ask(s, "POST", f"/archives/{a['archive_id']}/verify", code=409)["detail"])
        path.write_bytes(good)
        self.assertTrue(self.ask(s, "POST", f"/archives/{a['archive_id']}/verify")["ok"])
        with mock.patch.object(retention, "verify", side_effect=retention.Damaged("the disk failed")):
            self.assertIn("the disk failed", self.apply(s, plan, 409)["detail"])  # the right hash a moment ago, and unreadable now
        self.series(s, key)
        self.apply(s, plan)

    def test_roles(self):
        tokens, rows = {}, []
        for role in auth.ROLES:
            tokens[role], entry = auth.new_token(f"a {role}", role)
            rows.append(entry)
        (self.folder / "tokens.json").write_text(json.dumps({"tokens": rows}), encoding="utf-8")
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.folder / "m.db"), TWIN_TOKENS_FILE=str(self.folder / "tokens.json")), TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository(str(self.path)))) as c:
            calls = {"propose": [("POST", "/export", {"forecast_ids": [NOBODY]}, 404), ("POST", "/cleanup/plan", None, 200), ("POST", f"/archives/{NOBODY}/verify", None, 404), ("POST", f"/archives/{NOBODY}/copy", {"where": "a disk"}, 404)],
                     "reset": [("PUT", "/policy", {"expected_version": 99, "keep": "everything"}, 409), ("POST", "/cleanup/apply", {"plan_hash": "0" * 64, "confirm": ""}, 409)],
                     "read": [("GET", p, None, 200) for p in ("", "/policy", "/archives")]}
            for scope, asked in calls.items():
                for role in (None, *auth.ROLES):
                    for method, path, body, fine in asked:
                        with self.subTest(role=role, path=path):
                            code = c.request(method, f"/api/storage{path}", json=body, headers={"Authorization": f"Bearer {tokens[role]}"} if role else {}).status_code
                            self.assertEqual(code, fine if scope == "read" or role and scope in auth.ROLES[role] else 403 if role else 401)
            listed = {p["call"]: p["permission"] for p in c.get("/api/agent").json()["permissions"]}
            self.assertEqual((listed["PUT /api/storage/policy"], listed["POST /api/storage/cleanup/apply"], listed["POST /api/storage/export"]), ("reset", "reset", "propose"))
            self.assertEqual(c.put("/api/storage/policy", json=RECENT, headers={"Authorization": f"Bearer {tokens['admin']}"}).json()["by"], "a admin")

    def test_runs_in_memory_have_no_place_for_archives(self):
        s = self.server(":memory:")
        self.assertIn("only kept in memory", self.export(s, self.made(s), code=409)["detail"])
        self.assertIsNone(self.ask(s, "GET", "")["disk"])


class CleanupTests(Base):
    def test_a_recording_that_goes_while_a_forecast_is_prepared(self):
        s = self.server()
        self.ready(s, "a")
        real = forecast.plan
        def slow(*a, **more):
            out = real(*a, **more)
            self.assertTrue(self.apply(s, self.plan(s))["traces"])
            return out
        with mock.patch.object(forecast, "plan", slow):
            got = s.start(s.body(title="new"))
        self.assertEqual(got.status_code, 409, got.text)
        self.assertIn("upload it again", got.text)
        self.assertEqual(s.repo._all("SELECT COUNT(*) FROM forecasts"), [(0,)])

    CHANGES = {"step_ms": "UPDATE forecast_steps SET step_ms = 982.5 WHERE k = 3", "stored_at": "UPDATE forecast_steps SET stored_at = '2020-01-01T00:00:00+00:00' WHERE k = 1",
               "target": "UPDATE forecast_steps SET target = '2020-01-01T00:00:00+00:00' WHERE k = 1", "chain": "UPDATE forecast_steps SET chain = 'x' WHERE k = 1",
               "record": "UPDATE forecast_steps SET doc = (SELECT doc FROM forecast_steps WHERE k = 2) WHERE k = 1", "not readable": "UPDATE forecast_steps SET doc = x'00' WHERE k = 1",
               "recording": "UPDATE traces SET body = x'789c030000000001'", "recording date": "UPDATE traces SET created_at = '2020'", "input": "UPDATE forecast_files SET data = x'789c030000000001'"}

    def test_a_forecast_that_is_not_as_in_its_archive_stays_whatever_column_changed(self):
        for what, sql in self.CHANGES.items():
            for when in ("before the plan", "after the plan", "removing"):
                with self.subTest(what, when=when):
                    s = self.server(self.folder / f"{what}-{when}.db")
                    (key, other), _ = self.ready(s, "a", "b")
                    change = lambda: s.repo._all(sql)
                    if when == "before the plan":
                        change()
                        plan = self.plan(s)
                        self.assertEqual(plan["forecasts"], [])
                        self.assertIn("no verified archive holds it as it is now", self.why(plan, key))
                    else:
                        plan = self.plan(s)
                        self.assertEqual(len(plan["forecasts"]), 2)
                        if when == "after the plan":
                            change()
                        else:  # between the last look at the plan and the transaction, as only a program outside of this server could
                            real = s.keeper._same
                            looks = []
                            s.keeper._same = lambda *a: (real(*a), looks.append(1), len(looks) == 2 and change())
                        before = None if when == "removing" else self.content(s, "traces", "forecast_files", "storage_tombstones")
                        got = s.http.post("/api/storage/cleanup/apply", json={"plan_hash": plan["plan_hash"], "confirm": plan["confirm"]})
                        self.assertGreaterEqual(got.status_code, 400)
                        if when == "removing" and what in ("recording", "recording date", "input"):
                            # Both forecasts use it. The first may go, because its archive is right; what changed stays with the other one.
                            self.assertEqual([x["id"] for x in s.keeper.tombstones() if x["kind"] != "forecast"], [])
                            self.assertEqual([s.repo._all(f"SELECT COUNT(*) FROM {x}")[0][0] for x in ("forecasts", "traces", "forecast_files")], [1, 1, 2])
                            continue
                        self.assertEqual(s.keeper.tombstones(), [])
                        if before:
                            self.assertEqual(self.content(s, "traces", "forecast_files", "storage_tombstones"), before)
                    self.assertEqual(s.repo._all("SELECT COUNT(*) FROM forecasts"), [(2,)])
                    self.assertEqual(s.repo._all("SELECT COUNT(DISTINCT forecast_id) FROM forecast_steps"), [(2,)])

    def test_what_happens_after_the_last_look_at_the_plan_still_counts(self):
        def reserve(s, key, archive):
            s.repo._all("INSERT INTO forecasts SELECT 'new', created_at, 'queued', doc FROM forecasts WHERE forecast_id = ?", (key,))
        for what, act, reason in (("a reference", lambda s, key, _: self.refer(s, key), "is needed"), ("a reserved forecast", reserve, "waiting or running"),
                                  ("no archive", lambda s, _, a: (s.keeper.folder / a["name"]).unlink(), "")):
            with self.subTest(what):
                s = self.server(self.folder / f"{what}.db")
                (key,), archive = self.ready(s, "a")
                plan, real, looks = self.plan(s), s.keeper._same, []
                s.keeper._same = lambda *a: (real(*a), looks.append(1), len(looks) == 2 and act(s, key, archive))
                got = s.http.post("/api/storage/cleanup/apply", json={"plan_hash": plan["plan_hash"], "confirm": plan["confirm"]})
                self.assertGreaterEqual(got.status_code, 400)
                self.assertIn(reason, got.text)
                self.assertEqual((s.repo._all("SELECT COUNT(*) FROM forecasts WHERE forecast_id = ?", (key,)), s.keeper.tombstones()), ([(1,)], []))

    def test_a_copy_that_is_lost_while_the_cleanup_runs_ends_it(self):
        """Both copies are looked at for each forecast, and again right before its commit."""
        def act(s, a, kind):
            first, copy = s.keeper.folder / a["name"], s.keeper.copies / a["name"]
            path = first if kind == "first archive" else copy
            path.rename(path.with_suffix(".offline"))
        for kind in ("second copy", "first archive"):
            for when, left in (("verified", 2), ("deleted", 2), ("tombstone", 2), ("removed", 1)):
                with self.subTest(kind, when=when):
                    s = self.server(self.folder / f"{kind}-{when}.db")
                    keys, archive = self.ready(s, "a", "b")
                    plan, hit = self.plan(s), []
                    s.keeper.fault = lambda point: point == when and not hit and (hit.append(1), act(s, archive, kind))
                    got = s.http.post("/api/storage/cleanup/apply", json={"plan_hash": plan["plan_hash"], "confirm": plan["confirm"]})
                    self.assertGreaterEqual(got.status_code, 400, got.text)
                    if left == 1:
                        self.assertIn("1 forecasts were removed before that", got.text)
                    kept = [k for k in keys if s.http.get("/api/forecasts/" + k).status_code == 200]
                    self.assertEqual((len(kept), len([x for x in s.keeper.tombstones() if x["kind"] == "forecast"])), (left, 2 - left))
                    self.assertEqual(s.repo._all("SELECT COUNT(DISTINCT forecast_id) FROM forecast_steps"), [(left,)])
                    self.assertEqual(s.repo._all("SELECT COUNT(*) FROM traces"), [(1,)])

    def test_a_disk_that_nobody_can_tell_apart_deletes_nothing(self):
        s = self.server()
        keys, archive = self.ready(s, "a")
        plan = self.plan(s)
        self.assertEqual(len(plan["forecasts"]), 1)
        with mock.patch.object(second_copy, "disks", lambda p: (other_disk.disks(p)[0], None)):
            now = self.plan(s)
            self.assertEqual(now["forecasts"], [])
            self.assertIn("nobody can prove", str(self.why(now, keys[0])))
            got = s.http.post("/api/storage/cleanup/apply", json={"plan_hash": plan["plan_hash"], "confirm": plan["confirm"]})
            self.assertEqual(got.status_code, 409, got.text)
        self.assertEqual(s.http.get("/api/forecasts/" + keys[0]).status_code, 200)

    def test_an_older_archive_that_holds_the_present_state_is_used(self):
        s = self.server()
        (key,), first = self.ready(s, "a")
        was = s.repo._all("SELECT step_ms FROM forecast_steps WHERE k = 3")[0][0]
        s.repo._all("UPDATE forecast_steps SET step_ms = 1000 WHERE k = 3")
        self.export(s, key)
        s.repo._all("UPDATE forecast_steps SET step_ms = ? WHERE k = 3", (was,))
        plan = self.plan(s)
        self.assertEqual(plan["forecasts"][0]["archive"]["name"], first["name"])
        self.apply(s, plan)

    def test_an_archive_that_changes_after_its_check_stops_the_cleanup(self):
        s = self.server()
        (key,), archive = self.ready(s, "a")
        plan, path = self.plan(s), s.keeper.folder / archive["name"]
        s.keeper.fault = lambda point: path.write_bytes(b"x") if point == "verified" else None
        got = s.http.post("/api/storage/cleanup/apply", json={"plan_hash": plan["plan_hash"], "confirm": plan["confirm"]})
        self.assertGreaterEqual(got.status_code, 400)
        self.assertEqual(s.get(key)["state"], "done")

    def test_other_files_in_the_archive_folder_stay(self):
        s = self.server()
        key, folder = self.made(s), s.keeper.folder
        folder.mkdir(exist_ok=True)
        mine, left = folder / ".my download.part", folder / ".forecasts-20260101-0123abcd.zip.part"
        mine.write_text("mine")
        left.write_text("left")
        (folder / ".export-0123").mkdir()
        (folder / ".export-0123" / "x.zip").write_text("of a killed export")
        (folder / "copy.zip").write_text("by hand")
        (folder / ".forecasts-20260102-0123abcd.zip.part").mkdir()
        self.export(s, key)
        self.assertEqual((mine.read_text(), left.exists()), ("mine", True))
        self.assertEqual([u["name"] for u in s.keeper.report()["unlisted_archive_files"]], [".export-0123/x.zip", left.name, "copy.zip"])

    def test_an_error_of_the_disk_names_no_folder(self):
        s = self.server()
        key = self.made(s)
        with mock.patch.object(retention, "sync_file", side_effect=OSError(errno.EIO, "input/output error", str(s.keeper.folder / "x"))):
            got = s.http.post("/api/storage/export", json={"forecast_ids": [key]})
        self.assertEqual(got.status_code, 507)
        self.assertIn("input/output error", got.text)
        self.assertNotIn(self.folder.name, got.text)

    def test_links_to_what_is_archived_say_so(self):
        s = self.server()
        (key,), a = self.ready(s)
        trace, body = s.get(key)["trace_id"], self.series(s, key)
        self.apply(s, self.plan(s))
        for method, path in (("GET", f"/api/forecasts/{key}"), ("GET", f"/api/forecasts/{key}/series?point=T"), ("GET", f"/api/forecasts/{key.upper()}/steps/1"), ("POST", f"/api/forecasts/{key}/resume"), ("DELETE", f"/api/forecasts/{key}"), ("GET", f"/api/traces/{trace}")):
            with self.subTest(path):
                got = s.http.request(method, path)
                self.assertEqual((got.status_code, got.json()["error"], got.json()["tombstone"]["archive"]["name"]), (410, "archived", a["name"]), got.text)
        self.assertEqual(s.http.get(f"/api/forecasts/{NOBODY}").status_code, 404)
        self.assertIn(a["name"], self.export(s, key, code=404)["detail"])
        listed = self.ask(s, "GET", "/archives")
        self.assertEqual(([x["present"] for x in listed["archives"]], {x["id"] for x in listed["archived"]}), ([True], {trace, key}))
        self.assertEqual({t: len(r) for t, r in self.content(s).items() if r}, {"storage_tombstones": 2})
        target = self.folder / "look.db"
        retention.read_back(s.keeper.folder / a["name"], target)
        self.assertEqual(self.series(self.server(target), key), body)

    def test_a_reader_without_a_token_does_not_learn_of_a_tombstone(self):
        token, entry = auth.new_token("a", "viewer")
        (self.folder / "tokens.json").write_text(json.dumps({"tokens": [entry]}), encoding="utf-8")
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.folder / "m.db"), TWIN_TOKENS_FILE=str(self.folder / "tokens.json"), TWIN_PROTECT_READS="1"), TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository(str(self.path)))) as c:
            c.app.state.repo._all("INSERT INTO storage_tombstones VALUES ('forecast', ?, '', ?)", (NOBODY, json.dumps({"archived_at": "2026-01-01", "archive": {"name": "a.zip"}})))
            self.assertEqual([c.get(f"/api/forecasts/{NOBODY}", headers=h).status_code for h in ({}, {"Authorization": f"Bearer {token}"})], [401, 410])

    def test_of_several_applies_at_once_one_wins(self):
        s = self.server()
        keys, _ = self.ready(s, "a", "b", "c")
        plan = self.plan(s)
        got = jobs.together(4, lambda i: s.http.post("/api/storage/cleanup/apply", json={"plan_hash": plan["plan_hash"], "confirm": plan["confirm"]}))
        self.assertEqual(sorted(g.status_code for g in got), [200, 409, 409, 409], [g.text for g in got])
        self.assertEqual(sorted(t["id"] for t in s.keeper.tombstones() if t["kind"] == "forecast"), sorted(keys))

    def test_a_failure_between_two_forecasts_says_what_went(self):
        s = self.server()
        self.ready(s, "a", "b")
        plan, seen = self.plan(s), []
        first, second = order(plan)
        body = self.series(s, second)

        def fault(point):
            if point == "deleted":
                seen.append(point)
                if len(seen) == 2:
                    raise sqlite3.OperationalError("database or disk is full")
        s.keeper.fault = fault
        self.assertIn("1 forecasts were removed", self.apply(s, plan, 507)["detail"])
        self.assertEqual(s.http.get(f"/api/forecasts/{first}").status_code, 410)
        self.assertEqual(self.series(s, second), body)
        s.keeper.fault = lambda _: None
        self.apply(s, plan, 409)
        self.apply(s, self.plan(s))
        self.assertEqual((s.all(), self.content(s)["traces"]), ([], []))

    def test_a_killed_process_leaves_each_forecast_whole_or_with_a_tombstone(self):
        code = f"""
import os, sys
sys.path[:0] = [{str(TESTS)!r}, {str(APP)!r}]
from pathlib import Path
import test_retention as t
t.other_disk.patch()
left = int(sys.argv[3])
def die(point):
    global left
    left -= point == sys.argv[2]
    if not left: os._exit(9)
keeper = t.retention.Keeper(t.retention._Attached(Path(sys.argv[1]), True), t.Models(), fault=die)
if sys.argv[4] == 'export': keeper.export([sys.argv[5]])
else: keeper.apply(sys.argv[4], None, 'test')
"""
        for n, (point, nth, gone) in enumerate((("written", 1, None), ("verified", 1, None), ("verified", 1, 0), ("deleted", 1, 0), ("tombstone", 1, 0), ("removed", 1, 1), ("deleted", 2, 1), ("removed", 2, 2))):
            with self.subTest(point, nth=nth, gone=gone):
                path = self.folder / str(n) / "runs.sqlite"
                path.parent.mkdir()
                s = self.server(path)
                if exporting := gone is None:
                    keys, what = [self.made(s), self.made(s, "b")], "export"
                else:
                    self.ready(s, "a", "b")
                    plan = self.plan(s)
                    keys, what = order(plan), plan["plan_hash"]
                before = {k: self.series(s, k) for k in keys}
                s.close()
                end = subprocess.run([sys.executable, "-c", code, str(path), point, str(nth), what, keys[0]], capture_output=True, text=True, timeout=120)
                self.assertEqual(end.returncode, 9, end.stderr)
                s = self.server(path)
                self.assertEqual(s.repo._all("PRAGMA integrity_check"), [("ok",)])
                for i, key in enumerate(keys):
                    if i < (gone or 0):
                        self.assertEqual(s.http.get(f"/api/forecasts/{key}").status_code, 410)
                    else:
                        self.assertEqual(self.series(s, key), before[key])
                if exporting:
                    self.assertEqual(self.ask(s, "GET", "/archives")["archives"], [])
                    self.export(s, keys[0])
                    self.assertEqual(len(list(s.keeper.folder.glob("*.zip"))), 1)
                    self.assertEqual([u["name"].split("-")[0] for u in s.keeper.unlisted()], [".export"])  # what the killed one left is named, and not deleted
                elif gone < 2:
                    self.apply(s, self.plan(s))
                    self.assertEqual(s.all(), [])

    def test_a_store_at_its_limit_takes_forecasts_again_after_a_cleanup(self):
        s = self.server()
        (key,), _ = self.ready(s)
        body = s.body(title="next")
        with mock.patch.object(forecast, "MAX_STORED_MB", (self.ask(s, "GET", "")["limit"]["used_bytes"] - 1) / 1e6):
            self.assertEqual(s.start(body).status_code, 507)
            self.assertEqual(s.http.post("/api/traces", json={"text": jobs.TEXT}).status_code, 507)
            self.export(s, key)  # an export needs no room in the store
            report = self.ask(s, "GET", "")
            self.assertEqual((report["limit"]["full"], report["limit_reached_on"]), (True, dt.datetime.now(dt.timezone.utc).date().isoformat()))
            self.series(s, key)
            self.apply(s, self.plan(s))
            self.assertFalse(self.ask(s, "GET", "")["limit"]["full"])
            self.whole(s, s.start(s.body(title="next")).json()["forecast_id"])

    def test_the_key_of_an_archived_forecast_is_archived_with_it(self):
        s = self.server()
        key, body = self.made(s, key="one"), s.body(title="a")
        self.assertEqual(s.start(body, "one").json()["forecast_id"], key)
        self.ask(s, "PUT", "/policy", RECENT)
        self.export(s, key)
        plan = self.plan(s)
        self.assertEqual(plan["forecasts"][0]["keys"], 1)
        self.apply(s, plan)
        self.assertEqual(s.start(body, "one").status_code, 404)  # the recording went as well


class ArchiveTests(Base):
    def setUp(self):
        super().setUp()
        self.s = self.server()
        self.keys = [self.made(self.s, "a", key="k"), self.made(self.s, "b")]
        self.ref = self.refer(self.s, *self.keys)
        self.path = self.s.keeper.folder / self.export(self.s, *self.keys)["name"]

    def rebuilt(self, change, trust=True):
        """The archive with other content and a right hash at its end. trust: the manifest is made to agree as well."""
        with zipfile.ZipFile(self.path) as z:
            entries = {n: z.read(n) for n in z.namelist()}
        manifest = json.loads(entries.pop("manifest.json"))
        change(entries, manifest)
        out = self.folder / f"{uuid.uuid4().hex}.zip"
        w = retention._Writer(out)
        for name, data in entries.items():
            w.add(name, [data])
        listed = manifest.pop("entries")
        if not trust:
            w.entries = listed
        w.finish(manifest)
        return out

    def test_damage_anywhere_is_found(self):
        good, bad = self.path.read_bytes(), self.folder / "bad.zip"
        self.assertTrue(retention.verify(self.path)["ok"])
        for at in {*range(0, len(good), 23), *range(80), *range(len(good) - 100, len(good))}:  # local headers, content, the list of entries, and the hash at the end
            bad.write_bytes(good[:at] + bytes([good[at] ^ (1 << at % 8)]) + good[at + 1:])
            with self.assertRaises(retention.Damaged, msg=f"byte {at}"):
                retention.verify(bad)
        for data in (b"", good[:50], good[:-1], good + b"0", good[1:], good[:len(good) // 2]):
            bad.write_bytes(data)
            with self.assertRaises(retention.Damaged):
                retention.verify(bad)
        with self.assertRaises(retention.Damaged):
            retention.verify(self.folder / "none.zip")

    def test_content_with_a_new_outer_hash_is_still_checked_inside(self):
        self.assertTrue(retention.verify(self.rebuilt(lambda e, m: None))["ok"])
        with zipfile.ZipFile(self.path) as z:
            names = [n for n in z.namelist() if n != "manifest.json"]
        self.assertEqual({n.split("/")[0] for n in names}, {"traces", "inputs", "forecasts", "steps", "references"})
        for name in names:
            with self.subTest(name), self.assertRaisesRegex(retention.Damaged, "does not match|another size|is missing"):
                retention.verify(self.rebuilt(lambda e, m: e.__setitem__(name, e[name].replace(b"0", b"1", 1) if b"0" in e[name] else e[name] + b"x"), trust=False))

    def test_content_that_agrees_with_its_manifest_must_agree_with_the_chain(self):
        with zipfile.ZipFile(self.path) as z:
            trace = next(n for n in z.namelist() if n.startswith("traces") and n.endswith(".jsonl"))
        steps, doc, ref = f"steps/{self.keys[0]}.jsonl", f"forecasts/{self.keys[0]}.json", f"references/{self.ref}.json"
        lines = lambda e: e[steps].splitlines(keepends=True)

        def value(e, m):
            rows = lines(e)
            row = json.loads(rows[2])
            row["record"]["predictions"]["T"]["value"] += 0.01
            e[steps] = b"".join([*rows[:2], json.dumps(row).encode() + b"\n", *rows[3:]])
        changes = {"a value": value, "a missing minute": lambda e, m: e.__setitem__(steps, b"".join(lines(e)[:1] + lines(e)[2:])), "a cut end": lambda e, m: e.__setitem__(steps, b"".join(lines(e)[:-1])),
                   "a minute twice": lambda e, m: e.__setitem__(steps, b"".join(lines(e) + lines(e)[-1:])), "the recording": lambda e, m: e.__setitem__(trace, e[trace].replace(b"21.0", b"22.0", 1)),
                   "an attempt": lambda e, m: e.__setitem__(doc, json.dumps({**json.loads(e[doc]), "attempts": []}).encode()), "a model": lambda e, m: [e.__setitem__(n, b"texx") for n in e if e[n] == b"text"],
                   "a reference": lambda e, m: e.__setitem__(ref, e[ref].replace(self.keys[0].encode(), NOBODY.encode())), "the format": lambda e, m: m.update(format="twin-archive/v9"), "a lost entry": lambda e, m: e.pop(doc)}
        for name, change in changes.items():
            with self.subTest(name), self.assertRaises(retention.Damaged):
                retention.verify(self.rebuilt(change))

    def test_the_round_trip_gives_every_row_back(self):
        target = self.folder / "back.db"
        retention.read_back(self.path, target)
        back = self.server(target)
        plain = lambda s: {t: [tuple(zlib.decompress(v) if isinstance(v, bytes) else v for v in row) for row in rows] for t, rows in self.content(s, "diagnosis_references").items()}
        self.assertEqual(plain(self.s), plain(back))
        self.assertEqual(len(plain(back)["diagnosis_references"]), 1)
        for key in self.keys:
            self.assertEqual(self.series(back, key), self.series(self.s, key))
            self.whole(back, key)
        with self.assertRaisesRegex(retention.Refused, "only read into a new file"):
            retention.read_back(self.path, target)
        with self.assertRaises(retention.Damaged):
            retention.read_back(self.rebuilt(lambda e, m: m.update(format="x")), self.folder / "never.db")
        self.assertFalse(list(self.folder.glob("never.db*")))

    def test_a_forecast_that_does_not_fit_to_its_own_chain_is_not_exported(self):
        s, key = self.s, self.keys[1]
        row = json.loads(zlib.decompress(s.repo._all("SELECT doc FROM forecast_steps WHERE forecast_id = ? AND k = 3", (key,))[0][0]))
        row["predictions"]["T"]["value"] = 99
        s.repo._all("UPDATE forecast_steps SET doc = ? WHERE forecast_id = ? AND k = 3", (zlib.compress(json.dumps(row).encode()), key))
        self.assertIn("step 3", self.export(s, key, code=409)["detail"])
        self.assertEqual(len(list(s.keeper.folder.iterdir())), 2)  # the archive from before, and the lock

    def test_a_full_disk_keeps_nothing_half_written(self):
        s, before = self.s, self.content(self.s)
        files = sorted(p.name for p in s.keeper.folder.iterdir())
        with mock.patch.object(retention.shutil, "disk_usage", return_value=SimpleNamespace(free=1000)):
            self.assertIn("the disk has 1000", self.export(s, self.keys[0], code=507)["detail"])
        real, seen = retention._Writer.add, []

        def full(writer, name, parts):
            if name.startswith("steps/"):
                seen.append(name)
                raise OSError(errno.ENOSPC, "No space left on device")
            real(writer, name, parts)
        with mock.patch.object(retention._Writer, "add", full):
            self.assertIn("No space left", self.export(s, self.keys[0], code=507)["detail"])
        self.assertEqual(len(seen), 1)
        s.repo._all(f"PRAGMA max_page_count = {s.repo._all('PRAGMA page_count')[0][0]}")
        with contextlib.suppress(sqlite3.OperationalError):
            while True:
                s.repo._all("INSERT INTO storage_archives VALUES (?, '', ?)", (str(uuid.uuid4()), json.dumps({"name": "x", "pad": "x" * 200})))
        self.assertIn("full", self.export(s, *self.keys, code=507)["detail"])  # the archive is written, and can not be listed
        more = [p for p in s.keeper.folder.iterdir() if p.name not in files]  # whole, checked, and named as not listed
        self.assertEqual([u["name"] for u in s.keeper.unlisted()], [p.name for p in more])
        self.assertEqual(len(retention.verify(more[0])["forecasts"]), len(self.keys))
        self.assertEqual(self.content(s), before)

    def test_one_export_at_a_time(self):
        with recovery.StoreLock(self.s.keeper.folder / "archives", exclusive=True):
            self.assertIn("another export or cleanup", self.export(self.s, self.keys[0], code=409)["detail"])


    # --- a file that appears while an archive is read back ---
    def test_a_file_that_somebody_makes_meanwhile_stays_as_it_is(self):
        sides = ("", *recovery.SIDE_FILES)
        stages = [(retention, "verify", s) for s in sides] + [(retention, "SqliteRepository", s) for s in sides] + [(retention, "sync_file", s) for s in sides] + [(retention, "_place_new", "")]
        for n, (module, name, side) in enumerate(stages):
            target, real = self.folder / f"late-{n}.db", getattr(module, name)
            theirs = Path(f"{target}{side}")

            def stage(*a, **more):
                if name == "verify":
                    out = real(*a, **more)
                    self.foreign(theirs)
                    return out
                self.foreign(theirs)
                return real(*a, **more)
            with self.subTest(name, side=side), mock.patch.object(module, name, stage):
                with self.assertRaises(retention.Refused):
                    retention.read_back(self.path, target)
                self.assertEqual(theirs.read_bytes(), self.foreign(self.folder / "same.db"))
                self.assertEqual(sorted(p.name for p in self.folder.glob(f"*late-{n}.db*")), [theirs.name])  # and nothing of ours is left

    def foreign(self, path):
        path.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE theirs (a)")
            db.commit()
        return path.read_bytes()

    def test_a_failure_leaves_nothing_and_the_next_try_works(self):
        target = self.folder / "back.db"
        for name in ("sync_file", "_place_new"):
            with mock.patch.object(retention, name, side_effect=OSError("disk")), self.assertRaises(OSError):
                retention.read_back(self.path, target)
            self.assertEqual(list(self.folder.glob("*back.db*")), [])
        self.assertEqual(retention.read_back(self.path, target)["into"], str(target))

    @unittest.skipIf(os.name == "nt", "Windows renames without replacing")
    def test_a_disk_without_hard_links(self):
        target = self.folder / "stick.db"
        with mock.patch.object(os, "link", side_effect=OSError("no links")):
            with mock.patch.object(model_store, "_rename_new", side_effect=OSError("disk")), self.assertRaises(OSError):
                retention.read_back(self.path, target)
            self.assertFalse(target.exists())
            self.assertTrue(retention.read_back(self.path, target)["ok"])

    READ = "import sys, time, pathlib; sys.path[:0] = sys.argv[1:3]; import isolated_twin; from twin_server import retention\n"

    def process(self, code, *args):
        p = subprocess.Popen([sys.executable, "-c", self.READ + code, str(Path(__file__).parent), str(Path(retention.__file__).parents[1]), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        return p

    def test_of_two_processes_one_wins_and_the_other_changes_nothing(self):
        code = """
go = pathlib.Path(sys.argv[5])
print("ready", flush=True)
for n in range(6):
    while not pathlib.Path(f"{go}{n}").exists(): time.sleep(0.0005)
    target = pathlib.Path(f"{sys.argv[4]}{n}")
    try:
        retention.read_back(pathlib.Path(sys.argv[3]), target)
        print("won", retention._sha(target.read_bytes()), flush=True)
    except retention.Refused:
        print("refused", flush=True)
"""
        target, go = self.folder / "race.db", self.folder / "go"
        two = [self.process(code, self.path, target, go) for _ in range(2)]
        for p in two:
            self.assertEqual(p.stdout.readline(), "ready\n", p.poll() is not None and p.stderr.read())
        for n in range(6):
            Path(f"{go}{n}").touch()
            said = sorted(p.stdout.readline().split() for p in two)
            self.assertEqual([s[0] for s in said], ["refused", "won"])
            self.assertEqual(retention._sha(Path(f"{target}{n}").read_bytes()), said[1][1])
            with contextlib.closing(sqlite3.connect(f"{target}{n}")) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM forecasts").fetchone(), (2,))
        self.assertEqual(list(self.folder.glob(".race*")), [])

    def test_a_process_that_is_killed_leaves_no_half_database_under_the_name(self):
        for stage in ("verify", "sync_file", "_place_new"):
            target = self.folder / f"cut-{stage}.db"
            p = self.process(f"import os\nretention.{stage} = lambda *a: os._exit(7)\nretention.read_back(pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4]))", self.path, target)
            self.assertEqual((p.wait(60), target.exists()), (7, False), p.stderr.read())
            self.assertTrue(retention.read_back(self.path, target)["ok"])


class CommandTests(Base):
    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = retention.main([str(a) for a in args])
        return code, json.loads(out.getvalue() or err.getvalue())

    def test_the_whole_way_on_the_command_line(self):
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.folder / "models.db"), TWIN_DB=str(self.path)):
            ws._verified.clear()
            self.assertIn("no model store", self.cli("report")[1]["detail"])
            ws.ensure_baseline()
            s = self.server()
            key = self.made(s)
            self.ask(s, "PUT", "/policy", RECENT)
            body = self.series(s, key)
            s.repo._all("INSERT INTO runs VALUES ('r', '', 'running', ?)", (json.dumps({"run_id": "r", "status": "running", "version": 0}),))
            self.assertEqual(self.cli("report")[1]["kinds"]["steps"]["rows"], 5)  # beside a running server
            self.assertEqual(self.cli("plan")[1]["forecasts"], [])
            code, a = self.cli("export", key)
            self.assertEqual(code, 0, a)
            path = self.folder / "archives" / a["name"]
            self.assertTrue(self.cli("verify", path)[1]["ok"])
            self.assertIn("second copy", json.dumps(self.cli("plan")[1]["protected"]))
            self.assertEqual(self.cli("copy", a["archive_id"], "--where", "a made-up disk")[1]["restored"]["forecasts"], 1)
            self.assertEqual(self.cli("read", path, "--into", self.folder / "look.db")[0], 0)
            self.assertEqual(s.repo._all("SELECT status FROM runs"), [("running",)])  # none of these commands is a server that starts
            s.close()
            with recovery.StoreLock(self.path, exclusive=True):  # what a server holds
                plan = self.cli("plan")[1]
                self.assertIn("in use", self.cli("apply", "--yes-delete", plan["plan_hash"])[1]["detail"])
            self.assertEqual(self.cli("apply", "--yes-delete", "0" * 64)[0], 1)
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                retention.main(["apply"])
            self.assertEqual(self.cli("apply", "--yes-delete", plan["plan_hash"])[1]["removed"], [key])
            self.assertEqual(self.series(self.server(self.folder / "look.db"), key), body)

    def test_a_database_that_never_saw_a_forecast_can_be_reported(self):
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.folder / "models.db"), TWIN_DB=str(self.path)):
            ws._verified.clear()
            ws.ensure_baseline()
            SqliteRepository(str(self.path)).close()
            code, doc = self.cli("report")
            self.assertEqual((code, doc["limit"]["used_bytes"], doc["policy"]["keep"]), (0, 0, "everything"), doc)
            self.assertEqual(self.cli("plan")[1]["forecasts"], [])


class BackupTests(Base):
    """The paired backup of recovery.py with everything that forecasts add."""

    def setUp(self):
        super().setUp()
        self.live = self.folder / "live.db"
        self.place(self.folder / "one")
        self.path = self.volume / "twin.db"

    def place(self, volume):
        volume.mkdir()
        env = mock.patch.dict(os.environ, TWIN_MODEL_DB=str(volume / "models.db"), TWIN_DB=str(volume / "twin.db"))
        env.start()
        self.addCleanup(env.stop)
        ws._verified.clear()
        self.volume = volume

    def pair(self, repo):
        store = ws.ensure_baseline()
        repo.bind_model_store(store.store_id())
        return recovery.backup_pair(store, self.path, self.folder / "pair")

    def restore(self, **more):
        return recovery.restore(self.folder / "pair", self.volume / "models.db", self.volume / "twin.db", **more)

    def test_everything_comes_back_and_a_stopped_job_stays_stopped(self):
        s = self.server()
        (gone,), _ = self.ready(s, "gone")
        self.apply(s, self.plan(s))
        done, stop = self.made(s, key="one"), self.stop()
        ref, already = self.refer(s, done), s.engine.advances
        s.engine.hook = lambda n: stop() if n == already + 3 else None
        cut = s.start(s.body(title="cut"), "two").json()["forecast_id"]
        self.assertTrue(stop.reached.wait(20))
        self.pair(s.repo)
        before, rows = self.series(s, done), self.content(s, "diagnosis_references", "storage_policy", "storage_archives")
        stop.go.set()
        s.close()
        self.place(self.folder / "two")
        self.assertTrue(self.restore()["ok"])
        t = self.server(self.volume / "twin.db")
        self.assertEqual(self.series(t, done), before)
        after = self.content(t, "diagnosis_references", "storage_policy", "storage_archives")
        for table in set(rows) - {"forecasts", "forecast_attempts"}:  # these two say now that the job was interrupted
            self.assertEqual(after[table], rows[table], table)
        t.idle()
        self.assertEqual((t.get(cut)["state"], t.get(cut)["steps_stored"], t.engine.starts, t.keeper._busy()), ("interrupted", 2, 0, []))
        self.assertEqual(t.http.get(f"/api/forecasts/{gone}").status_code, 410)
        self.assertTrue(any(ref in w for w in self.why(self.plan(t), done)))
        t.resume(cut)
        self.whole(t, cut)

    def test_a_backup_without_these_tables_restores(self):
        repo = SqliteRepository(str(self.path))
        self.assertNotIn("inboxes", self.pair(repo))
        repo.close()
        self.place(self.folder / "two")
        self.assertTrue(self.restore()["ok"])
        s = self.server(self.volume / "twin.db")
        self.assertEqual(self.ask(s, "GET", "")["limit"]["used_bytes"], 0)
        self.whole(s, s.start(s.body()).json()["forecast_id"])

    def filled(self, *values):
        with inbox.Inbox(self.live, tf.HEAD) as box:
            for n, v in enumerate(values, box.count()):
                box.ingest({"readings": [tf.r("OA", n, v)], "cursor": n})
            return box.head()

    def test_the_inbox_is_in_the_backup_and_a_present_one_is_never_replaced(self):
        s = self.server()
        with mock.patch.dict(os.environ, TWIN_INBOX=str(self.live)):
            with self.assertRaisesRegex(StoreError, "does not exist"):
                self.pair(s.repo)
            head = self.filled(20.0, 21.0)
            self.assertEqual([(i["name"], i["entries"], i["head"]) for i in self.pair(s.repo)["inboxes"]], [("live.db", *head)])
            s.close()
            self.place(self.folder / "two")
            newer = self.filled(22.0)
            self.assertIn("kept", self.restore()["inboxes"][0]["action"])
            self.assertEqual(self.filled(), newer)
            for side in ("", "-wal", "-shm"):
                Path(f"{self.live}{side}").unlink(missing_ok=True)
            self.assertEqual(self.restore(replace=True, dry_run=True)["inboxes"][0]["action"], "restored")
            with self.assertRaisesRegex(StoreError, "use --replace"):
                self.restore()
            with mock.patch.object(recovery, "_replace", side_effect=StoreError("no")), self.assertRaises(StoreError):
                self.restore(replace=True)
            self.assertEqual(self.filled(), head)  # it has its name, so it stays, and the next restore goes on from it
            self.assertIn("kept", self.restore(replace=True)["inboxes"][0]["action"])
            self.assertEqual(self.filled(), head)
            self.live.unlink()
            self.filled(5.0, 6.0, 7.0)  # another history
            before = self.live.read_bytes()
            with self.assertRaisesRegex(StoreError, "move it to another folder"):
                self.restore(replace=True)
            self.assertEqual(self.live.read_bytes(), before)
        with self.assertRaisesRegex(StoreError, "set TWIN_INBOX"):
            self.restore(replace=True)
        copy = self.folder / "pair" / "inbox" / "live.db"
        data = copy.read_bytes()
        copy.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with mock.patch.dict(os.environ, TWIN_INBOX=str(self.live)), self.assertRaisesRegex(StoreError, "damaged: live.db"):
            self.restore(replace=True)

    # --- a program that writes while the inbox is restored ---
    WRITER = """
import sys; sys.path[:0] = sys.argv[1:3]
import isolated_twin, test_forecast as tf
from pathlib import Path
from twin_server import inbox
from twin_server.model_store import StoreError
print("ready", flush=True)
box = None
for line in sys.stdin:
    try:
        if line == "open\\n":
            box = inbox.Inbox(Path(sys.argv[3]), tf.HEAD)
        elif line == "old\\n":  # a version that knows no lock
            with __import__("unittest.mock").mock.patch.object(inbox.recovery, "StoreLock"):
                box = inbox.Inbox(Path(sys.argv[3]), tf.HEAD)
        elif line == "close\\n":
            box.close()
        else:
            box.ingest({"readings": [tf.r("OA", box.count(), 25.0)], "cursor": box.count()})
        print("ok", *(box.head() if line == "add\\n" else ()), flush=True)
    except StoreError as exc:
        print("refused", exc, flush=True)
"""

    def writer(self):
        p = subprocess.Popen([sys.executable, "-c", self.WRITER, str(Path(__file__).parent), str(Path(recovery.__file__).parents[1]), str(self.live)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        self.assertEqual(p.stdout.readline(), "ready\n", p.poll() is not None and p.stderr.read())

        def say(word):
            p.stdin.write(word + "\n")
            p.stdin.flush()
            return p.stdout.readline().strip()
        say.process = p
        return say

    def lost(self):
        """A backup with an inbox of two readings, and a new place where the inbox is missing."""
        s = self.server()
        env = mock.patch.dict(os.environ, TWIN_INBOX=str(self.live))
        env.start()
        self.addCleanup(env.stop)
        head = self.filled(20.0, 21.0)
        self.pair(s.repo)
        s.close()
        self.place(self.folder / "two")
        for side in ("", "-wal", "-shm"):
            Path(f"{self.live}{side}").unlink(missing_ok=True)
        return head

    def test_no_program_can_write_into_an_inbox_while_it_is_restored(self):
        head, say, said = self.lost(), self.writer(), []
        for name in ("_place_new", "_replace"):  # just before the inbox is there, and when the databases follow
            def fail(*a, **more):
                said.append(say("open"))
                raise StoreError("controlled failure")
            with mock.patch.object(recovery, name, fail), self.assertRaisesRegex(StoreError, "controlled failure"):
                self.restore(replace=True)
            self.assertEqual(self.live.exists(), name == "_replace")
        self.assertTrue(all(x.startswith("refused") and "is being restored" in x for x in said), said)
        self.assertIn("kept", self.restore(replace=True)["inboxes"][0]["action"])
        self.assertEqual((say("open"), say("add").split()[0]), ("ok", "ok"))  # the lock ends with the restore
        say("close")
        self.assertGreater(self.filled()[0], head[0])

    def test_a_restore_waits_for_no_program_that_has_the_inbox_open(self):
        self.lost()
        say = self.writer()
        self.assertEqual(say("open"), "ok")
        for side in ("-wal", "-shm", ""):  # the file was lost under it
            with contextlib.suppress(OSError):
                Path(f"{self.live}{side}").unlink()
        if self.live.exists():  # Windows keeps a file that is open
            with self.assertRaises(StoreError):
                self.restore(replace=True)
        else:
            with self.assertRaisesRegex(StoreError, "stop it first"):
                self.restore(replace=True)
            self.assertFalse(self.live.exists())
        say.process.kill()  # the lock of a killed program is gone
        say.process.wait()
        for side in ("", "-wal", "-shm"):
            for _ in range(100):  # Windows closes the files of a killed program a moment later
                with contextlib.suppress(PermissionError):
                    Path(f"{self.live}{side}").unlink(missing_ok=True)
                    break
                time.sleep(0.05)
        self.assertEqual(self.restore(replace=True)["inboxes"][0]["action"], "restored")

    def test_readings_of_a_program_without_the_lock_are_kept_too(self):
        for close in (False, True):
            with self.subTest(closed=close):
                head, say, added = self.lost() if not close else head, self.writer(), []
                self.assertFalse(self.live.exists())

                def fail(*a, **more):
                    self.assertEqual(say("old"), "ok")
                    added.append(say("add").split())
                    if close:
                        say("close")
                    raise StoreError("controlled failure")
                with mock.patch.object(recovery, "_replace", fail), self.assertRaisesRegex(StoreError, "stays, with everything that is in it now"):
                    self.restore(replace=True)
                if not close:
                    say("close")
                with inbox.Inbox(self.live, readonly=True) as box:
                    self.assertEqual([str(x) for x in box.head()], added[0][1:])
                    box.verify(head)
                self.assertIn("kept", self.restore(replace=True)["inboxes"][0]["action"])  # the next try goes on with them
                for side in ("", "-wal", "-shm"):
                    Path(f"{self.live}{side}").unlink(missing_ok=True)

    def test_a_restore_that_is_killed_leaves_an_inbox_that_can_be_used(self):
        head = self.lost()
        code = "import os, sys; sys.path.insert(0, sys.argv[1])\nfrom pathlib import Path\nfrom twin_server import recovery\nrecovery._replace = lambda *a, **k: os._exit(7)\nrecovery.restore(*map(Path, sys.argv[2:5]), replace=True)"
        p = subprocess.run([sys.executable, "-c", code, str(Path(recovery.__file__).parents[1]), str(self.folder / "pair"), str(self.volume / "models.db"), str(self.volume / "twin.db")], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 7, p.stderr)
        newer = self.filled(30.0)
        self.assertGreater(newer[0], head[0])
        self.assertIn("kept", self.restore(replace=True)["inboxes"][0]["action"])
        self.assertEqual(self.filled(), newer)


@unittest.skipUnless(tf.READY, "EnergyPlus 26.1 is not installed")
class EnergyPlusTests(unittest.TestCase):
    """One short forecast of the two-zone model, exported, removed and read back."""
    setUpClass = tf.ServiceTests.__dict__["setUpClass"]
    client, ready, wait = tf.ServiceTests.client, tf.ServiceTests.ready, tf.ServiceTests.wait

    def test_a_real_forecast_comes_back_from_its_archive(self):
        later = NOW + dt.timedelta(days=9)
        with self.client() as c:
            body = self.ready(c)
            key = c.post("/api/forecasts", json=body).json()["forecast_id"]
            doc = self.wait(c, key, "done", "failed")
            self.assertEqual(doc["state"], "done", doc["error"])
            series = lambda c: {p: c.get(f"/api/forecasts/{key}/series", params={"point": p}).json() for p in doc["targets"]}
            before, repo = series(c), c.app.state.repo
            a = c.post("/api/storage/export", json={"forecast_ids": [key]}).json()
            c.put("/api/storage/policy", json={"expected_version": 0, "keep": "recent", "older_than_days": 1})
            keeper = retention.Keeper(repo, ws.ensure_baseline())
            other_disk.connect(self, Path(self.folder.name))
            keeper.copy_archive(a["archive_id"], "a made-up disk", "test")
            self.assertIn("open candidate", " ".join(next(p["why"] for p in keeper.plan(later)["protected"] if p["id"] == key)))
            c.delete(f"/api/model/candidates/{body['version'].partition(':')[2]}")
            keeper.apply(keeper.plan(later)["plan_hash"], None, "test", later)
            self.assertEqual(c.get(f"/api/forecasts/{key}").status_code, 410)
        target = Path(self.folder.name) / "back.db"
        retention.read_back(keeper.folder / a["name"], target)
        with TestClient(create_app(tf.EnergyPlusAdapter(), SqliteRepository(str(target)))) as c:
            self.assertEqual(series(c), before)


if __name__ == "__main__":
    unittest.main()
