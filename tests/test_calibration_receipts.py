"""A verified score belongs to the weather that was simulated, not to the one that is installed when somebody asks."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
import test_provenance as base  # noqa: E402
from twin_server import imports, model, model_store, model_workspace, receipts, score, snapshot, study  # noqa: E402
from twin_server.model_store import ModelStore  # noqa: E402

BILLS = [100.0 + 10 * m for m in range(12)]
TEXT = base.TWO_ZONE + "\n! receipts\n"


class Installed(base.ModelAdapter):
    """An installation whose weather file and build can be replaced."""
    engine = "energyplus"

    def __init__(self):
        super().__init__()
        self.file, self.version = base.epw(2), "test"

    def weather(self):
        return self.file

    def build(self):
        return {"name": "energyplus", "version": "26.1.0", "build": self.version, "schema_sha256": None}


class Case(base.Case):
    house = base.epw()

    def setUp(self):
        super().setUp()
        if self.house:
            doc = json.loads(json.dumps(model.calibration()))
            doc["model"] |= {"weather_identity": score.weather_identity(self.house), "engine_full_version": "26.1.0", "engine_build": "test"}
            patch = mock.patch.object(model, "calibration", return_value=doc)
            patch.start()
            self.addCleanup(patch.stop)
        self.adapter, self.store = Installed(), model_workspace.ensure_baseline()
        self.used: list[bytes] = []

    def bring_in(self, weather: bytes | None = None, text: str = TEXT) -> str:
        body = {"kind": "calibrated", "model": {"name": "m.idf", "text": text}, "calibration": {"cvrmse_pct": 3}}
        if weather is not None:
            body["weather"] = {"name": "w.epw", "base64": base64.b64encode(weather).decode()}
        key = self.c.post("/api/model/imports", json=body).json()["id"]
        self.addCleanup(lambda: self.c.delete(f"/api/model/imports/{key}"))
        return key

    def verify(self, key: str, factor: float = 1.0, fuel: str = "electricity") -> dict:
        def run(cases, weather, adapter, *_):
            self.used.append(weather)
            return {name: {"monthly_kwh": {f: [v * factor for v in BILLS] for f in ("electricity", "natural_gas")}, "case_sha256": study.case_key(text, weather, adapter.build())} for name, text in cases}
        with mock.patch.object(study, "run_cases", run):
            return imports.verify_calibration(self.store, self.adapter, key, BILLS, fuel)

    def ask(self, weather: bytes | None, text: str = TEXT, store: ModelStore | None = None) -> dict:
        return score.for_inputs(model.sha256(text), weather, score.engine_of(self.adapter), store or self.store)


class OrderTests(Case):
    """Which check of the same inputs is the newest one. All of them happen in one second here."""

    def setUp(self):
        super().setUp()
        for module in (imports, model_store):
            patch = mock.patch.object(module, "utc", return_value="2026-12-29T12:00:00+00:00")
            patch.start()
            self.addCleanup(patch.stop)

    def without_numbers(self, *keys: str) -> None:
        for key in keys:  # as the version before stored them
            cal = dict(self.store.imported(key)["calibration"])
            cal.pop("receipt_order")
            self.store.update_import(key, calibration=cal)

    def test_the_last_check_counts_whatever_import_came_first(self):
        first, second = self.bring_in(), self.bring_in()
        for order in ((second, first), (first, second), (first, first)):
            for last in (1.5, 1.0):  # a failure last, then a success last
                self.verify(order[0], factor=2.5 - last)
                self.verify(order[1], factor=last)
                for store in (self.store, ModelStore(self.store.path)):  # also after a restart
                    got = self.ask(base.epw(2), store=store)
                    self.assertEqual((got["status"], got["applies"]), ("verified", True) if last == 1.0 else ("not_reproduced", False))
                    self.assertEqual((got["evidence"]["import_id"], got["evidence"]["verified"]["pass"]), (order[1], last == 1.0))

    def test_the_order_goes_on_after_a_backup_and_a_deleted_import(self):
        first, second = self.bring_in(), self.bring_in()
        self.verify(second)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        copy = Path(folder.name) / "copy.db"
        self.store.backup(copy)
        self.verify(first, factor=1.5)
        self.assertEqual(self.ask(base.epw(2))["status"], "not_reproduced")
        self.assertEqual(self.ask(base.epw(2), store=ModelStore(copy, backup=True))["status"], "verified")
        numbers = lambda key: list(self.store.imported(key)["calibration"]["receipt_order"].values())
        (one,), (two,) = numbers(second), numbers(first)
        self.assertEqual(two, one + 1)
        self.c.delete(f"/api/model/imports/{first}")
        self.verify(second)
        self.assertEqual(numbers(second), [one + 2])  # the number of the deleted one is not given again; the same receipt again is the same receipt

    def test_a_clock_that_went_back_can_not_put_the_checks_in_a_circle(self):
        check = lambda key, number, second, ok: ({"import_id": key, "number": number, "checked_at": f"2026-12-29T12:00:{second}", "place": (1, 0), "pass": ok}, {})
        a, b, old = check("a", 1, "10", True), check("b", 2, "05", False), check("c", None, "07", True)
        self.assertEqual(score._newest([a, b]), [b])
        self.assertEqual(score._newest([a, b, old]), [a, b, old])  # b after a by number, a after old and old after b by time

    def test_the_number_is_not_part_of_the_receipt(self):
        doc = self.verify(self.bring_in())["calibration"]
        self.assertTrue(receipts.intact(doc["receipts"][0]))
        self.assertNotIn("number", doc["receipts"][0])
        self.assertEqual(list(doc["receipt_order"]), [doc["receipts"][0]["id"]])

    def test_the_fuels_have_nothing_to_do_with_each_other(self):
        first, second = self.bring_in(), self.bring_in()
        self.verify(second, factor=1.5)
        self.verify(first, fuel="natural_gas")
        self.assertEqual((self.ask(base.epw(2))["status"], self.ask(base.epw(2))["evidence"]["fuels"]), ("not_reproduced", {"electricity": False, "natural_gas": True}))
        self.verify(first)
        self.assertEqual(self.ask(base.epw(2))["evidence"]["fuels"], {"electricity": True, "natural_gas": True})

    def test_old_receipts_of_one_second_that_disagree_are_not_put_in_an_order(self):
        first, second = self.bring_in(), self.bring_in()
        self.verify(second)
        self.verify(first, factor=1.5)
        self.without_numbers(first, second)
        got = self.ask(base.epw(2))
        self.assertEqual((got["status"], got["applies"], got["evidence"]["fuels"]), ("unknown", None, {"electricity": None}))
        self.assertIn("did not record which came last", got["reason"])
        with mock.patch.object(imports, "utc", return_value="2026-12-29T12:00:01+00:00"):
            self.verify(second)
        self.assertEqual(self.ask(base.epw(2))["status"], "verified")

    def test_old_receipts_of_one_second_that_agree_or_share_an_import_are_clear(self):
        first, second = self.bring_in(), self.bring_in()
        self.verify(second)
        self.verify(first)
        self.without_numbers(first, second)
        self.assertEqual(self.ask(base.epw(2))["status"], "verified")
        self.c.delete(f"/api/model/imports/{first}")
        self.verify(second, factor=1.5)
        self.without_numbers(second)
        self.assertEqual(self.ask(base.epw(2))["status"], "not_reproduced")  # an import keeps its receipts in their order


class ReceiptTests(Case):
    def test_the_simulated_weather_counts_and_not_the_one_of_the_house(self):
        self.verify(self.bring_in())
        used, house = self.ask(base.epw(2)), self.ask(base.epw())
        self.assertEqual((used["status"], used["applies"]), ("verified", True))
        self.assertEqual((house["status"], house["applies"], house["changed_inputs"]), ("changed", False, ["weather"]))

    def test_the_receipt_says_what_was_simulated(self):
        key = self.bring_in()
        doc = self.verify(key)
        r = doc["calibration"]["receipts"][0]
        self.assertEqual((r["weather"]["sha256"], r["weather"]["identity"], r["weather"]["source"]), (base.sha(self.used[0]), score.weather_identity(self.used[0]), "installation"))
        self.assertEqual((r["model_sha256"], r["engine"], r["bills"]["fuel"]), (model.sha256(TEXT), self.adapter.build(), "electricity"))
        self.assertTrue(receipts.intact(r))
        name, = doc["check_files"]
        self.assertEqual(self.store.import_file(key, name), base.epw(2))  # the weather can be used again after the installation changed
        self.assertEqual(self.c.get(f"/api/model/imports/{key}/files/{name}").content, base.epw(2))

    def test_line_ends_and_names_do_not_matter(self):
        self.verify(self.bring_in())
        self.assertEqual(self.ask(base.epw(2).replace(b"\n", b"\r\n"))["status"], "verified")
        self.verify(self.bring_in(base.epw(5).replace(b"\n", b"\r\n")))
        self.assertEqual(self.ask(base.epw(5))["status"], "verified")

    def test_each_receipt_keeps_its_own_weather(self):
        key = self.bring_in()
        first = self.verify(key)["calibration"]["receipts"][0]
        self.adapter.file = base.epw(7)
        doc = self.verify(key)
        self.assertEqual(doc["calibration"]["receipts"][0], first)
        self.assertEqual([self.ask(base.epw(o))["status"] for o in (2, 7, 0)], ["verified", "verified", "changed"])
        self.assertEqual(self.ask(base.epw(2))["evidence"]["verified"]["weather"]["identity"], score.weather_identity(base.epw(2)))

    def test_a_later_failure_with_other_weather_does_not_end_an_earlier_success(self):
        key = self.bring_in()
        self.verify(key)
        self.adapter.file = base.epw(7)
        self.verify(key, factor=1.5)
        self.assertEqual([self.ask(base.epw(o))["status"] for o in (2, 7)], ["verified", "not_reproduced"])

    def test_the_newest_check_of_a_fuel_counts_and_no_fuel_hides_another(self):
        key = self.bring_in()
        self.verify(key, factor=1.5)
        self.verify(key)
        self.assertEqual(self.ask(base.epw(2))["status"], "verified")
        self.verify(key, factor=1.5, fuel="natural_gas")
        now = self.ask(base.epw(2))
        self.assertEqual((now["status"], now["applies"], now["evidence"]["fuels"]), ("not_reproduced", False, {"electricity": True, "natural_gas": False}))
        self.assertEqual(len(now["evidence"]["receipts"]), 3)

    def test_another_engine_build_ends_it(self):
        self.verify(self.bring_in())
        self.adapter.version = "other"
        self.assertEqual((self.ask(base.epw(2))["status"], self.ask(base.epw(2))["changed_inputs"]), ("changed", ["engine"]))

    def test_after_a_restart_and_a_replaced_installation(self):
        self.verify(self.bring_in())
        self.adapter.file = base.epw()
        model_workspace._verified.clear()  # what a new process knows
        self.assertEqual([self.ask(base.epw(o), store=model_workspace.ensure_baseline())["status"] for o in (2, 0)], ["verified", "changed"])

    def test_a_changed_receipt_proves_nothing(self):
        key = self.bring_in()
        cal = json.loads(json.dumps(self.verify(key)["calibration"]))
        cal["receipts"][0]["weather"]["identity"] = score.weather_identity(base.epw())
        self.store.update_import(key, calibration=cal)
        self.assertEqual([self.ask(base.epw(o))["status"] for o in (0, 2)], ["unknown", "unknown"])

    def test_a_run_keeps_the_engine_it_was_made_with(self):
        self.verify(self.bring_in())
        for run, build in (("r1", "test"), ("r2", "newer")):
            record = json.dumps({"engine": {**self.adapter.build(), "build": build}}).encode()
            self.store.add_run_inputs(run, {"weather.epw": base.epw(2), "manifest.json": record})
        of = lambda run: model_workspace.score_of(snapshot.of(f"run:{run}", "run", TEXT, weather=base.epw(2), weather_rule="run"), self.adapter)
        for installed in ("test", "newer"):
            self.adapter.version = installed
            self.assertEqual([of(r)["status"] for r in ("r1", "r2", "r3")], ["verified", "changed", "unknown"], installed)

    def test_a_failed_check_of_another_import_with_the_same_inputs_counts(self):
        bad = self.bring_in()
        self.verify(bad, factor=1.5)
        self.verify(self.bring_in(), fuel="natural_gas")
        now = self.ask(base.epw(2))
        self.assertEqual((now["status"], now["evidence"]["import_id"], now["evidence"]["fuels"]), ("not_reproduced", bad, {"electricity": False, "natural_gas": True}))
        self.assertEqual(len(now["evidence"]["receipts"]), 2)

    def test_a_damaged_failure_does_not_become_a_success(self):
        key = self.bring_in()
        self.verify(key)
        cal = json.loads(json.dumps(self.verify(key, factor=1.5)["calibration"]))
        self.assertEqual(self.ask(base.epw(2))["status"], "not_reproduced")
        cal["receipts"][1]["result"]["pass"] = True
        self.store.update_import(key, calibration=cal)
        self.assertEqual((self.ask(base.epw(2))["status"], self.ask(base.epw(2))["applies"]), ("unknown", None))

    def test_an_import_that_is_deleted_while_the_question_is_answered(self):
        self.bring_in(base.epw(2))
        with mock.patch.object(self.store, "import_file", side_effect=KeyError("gone")):
            self.assertEqual(self.ask(base.epw(2))["status"], "none")

    def test_nothing_is_stored_when_the_engine_changed_during_the_run(self):
        key = self.bring_in()
        builds = iter([{"name": "energyplus", "version": "26.1.0", "build": b, "schema_sha256": None} for b in ("test", "test", "new")])
        with mock.patch.object(self.adapter, "build", lambda: next(builds)), self.assertRaisesRegex(ValueError, "changed during"):
            self.verify(key)
        self.assertNotIn("receipts", self.store.imported(key)["calibration"])


class LegacyTests(Case):
    """Checks that an older version stored without a receipt."""

    def old(self, own: bool, **changes) -> str:
        key = self.bring_in(base.epw(2) if own else None)
        cal = self.verify(key)["calibration"]
        self.store.update_import(key, calibration={**{k: v for k, v in cal.items() if k != "receipts"}, "verified": {**cal["verified"], **changes}})
        return key

    def test_the_digest_of_the_case_is_proof(self):
        self.old(False)
        self.assertEqual([self.ask(w)["status"] for w in (base.epw(2), base.epw(2).replace(b"\n", b"\r\n"))], ["verified", "verified"])

    def test_without_proof_it_is_unknown_also_for_the_weather_of_the_house(self):
        self.old(False)
        for w in (base.epw(), base.epw(9), None):
            now = self.ask(w)
            self.assertEqual((now["status"], now["applies"], now["unknown_inputs"]), ("unknown", None, ["weather"]))
        self.old(False, case_sha256=None)
        self.assertEqual(self.ask(base.epw())["status"], "unknown")

    def test_the_first_receipt_does_not_erase_the_older_result(self):
        self.adapter.file = base.epw(2)
        key = self.old(False, **{"pass": False})
        self.assertEqual(self.ask(base.epw(2))["status"], "not_reproduced")
        self.verify(key, fuel="natural_gas")
        self.verify(key, fuel="natural_gas")
        now = self.ask(base.epw(2))
        self.assertEqual((now["status"], now["evidence"]["fuels"]), ("not_reproduced", {"electricity": False, "natural_gas": True}))
        self.assertEqual(len(self.store.imported(key)["calibration"]["without_receipt"]), 1)

    def test_a_newer_result_of_an_older_version_counts(self):
        key = self.bring_in()
        cal = self.verify(key)["calibration"]
        later = {**cal["verified"], "pass": False, "checked_at": cal["verified"]["checked_at"].replace("20", "21", 1)}
        self.store.update_import(key, calibration={**cal, "status": "not_reproduced", "verified": later})  # what a version without receipts writes
        self.assertEqual(self.ask(base.epw(2))["status"], "not_reproduced")

    def test_an_own_weather_file_of_the_import_is_still_there(self):
        self.old(True, case_sha256=None)
        self.assertEqual([self.ask(base.epw(o))["status"] for o in (2, 0)], ["verified", "changed"])


@unittest.skipUnless(os.environ.get("ENERGYPLUS_DIR"), "needs EnergyPlus")
class EngineTests(Case):
    house = None  # the score of the house as it is shipped

    def test_a_year_with_two_degrees_more(self):
        """Only the reader of the installed weather is replaced. Simulation, bills and check are real."""
        from twin_server.eplus_adapter import EnergyPlusAdapter
        real = EnergyPlusAdapter()
        original = real.weather()
        rows = original.decode("latin-1").splitlines(keepends=True)
        for i in range(8, len(rows)):
            cells = rows[i].split(",")
            if len(cells) > 30:
                cells[6] = f"{float(cells[6]) + 2:.1f}"
                rows[i] = ",".join(cells)
        warm = "".join(rows).encode("latin-1")
        text, n = re.subn(r"(?m)^(Timestep,\s*)\d+;", r"\g<1>4;", base.TWO_ZONE)
        self.assertEqual(n, 1)
        key = self.bring_in(text=text)
        with mock.patch.object(EnergyPlusAdapter, "weather", lambda _self: warm):
            year = study.run_cases([("year", study.period_text(text))], warm, real, 1)["year"]
            doc = imports.verify_calibration(self.store, real, key, year["monthly_kwh"]["electricity"])
        self.assertEqual(doc["calibration"]["status"], "verified")
        answers = {name: score.for_inputs(model.sha256(text), data, real.build(), self.store) for name, data in (("used", warm), ("installed now", original))}
        self.assertEqual({k: (v["status"], v["applies"]) for k, v in answers.items()}, {"used": ("verified", True), "installed now": ("changed", False)})


if __name__ == "__main__":
    unittest.main()
