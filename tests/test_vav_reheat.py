"""Lesson 11 VAV reheat bench: the acceptance checks, without EnergyPlus or BOPTEST."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import COURSE  # noqa: E402

sys.path.insert(0, str(COURSE))
from labs.tutorial11 import vav_reheat as vav


def box(c):
    """A coil that heats the air by water flow times temperature difference, in place of a simulator."""
    leaving = c["supply"] + 0.1 * c["valve"] / 0.02 * (c["water"] - c["supply"]) * 0.15 / c["air"]
    return {"supply_c": c["supply"], "airflow": c["air"], "valve": c["valve"], "water_c": c["water"], "leaving_c": leaving, "zone_c": 20.0}


class VavReheatTests(unittest.TestCase):
    def rows(self, run=box, writable=vav.EP_BASE):
        return vav.experiment(run, vav.EP_BASE, vav.EP_STEP, writable)

    def test_each_case_changes_one_command(self):
        rows = self.rows()
        self.assertEqual(len(rows), 5)
        for r in rows[1:]:
            self.assertEqual([k for k in r["commands"] if r["commands"][k] != vav.EP_BASE[k]], [r["key"]])
        self.assertEqual(vav.problems(rows, vav.EP_BASE), [])

    def test_a_case_without_hot_water_input_has_no_hot_water_step(self):
        self.assertNotIn("water", [r["key"] for r in self.rows(writable=vav.SIMPLE["write"])])

    def test_a_command_that_is_not_reached_fails(self):
        rows = self.rows(lambda c: {**box(c), "supply_c": 16.6})
        self.assertTrue(any("commanded" in p for p in vav.problems(rows, vav.EP_BASE)))

    def test_a_box_that_does_not_respond_fails(self):
        rows = self.rows(lambda c: {**box(c), "leaving_c": 28.0})
        self.assertEqual(sum("leaving air did not respond" in p for p in vav.problems(rows, vav.EP_BASE)), 4)

    def test_a_missing_reading_stops_the_run(self):
        with self.assertRaises(SystemExit):
            self.rows(lambda c: {**box(c), "zone_c": float("nan")})

    def test_paper_quotes_the_committed_results(self):
        paper = (vav.HERE.parents[1] / "paper" / "main.typ").read_text(encoding="utf-8").replace("*", "")
        rows = [line for line in vav.OUT.read_text(encoding="utf-8").splitlines()
                if line.startswith("| ") and line.split(" | ")[0][2:] in ("base", *vav.STEPS)]
        self.assertEqual(len(rows), 14)
        for line in rows:
            values = line.strip("| ").split(" | ")[1:]
            self.assertIn(", ".join(f"[{v}]" for v in values), paper, line)


if __name__ == "__main__":
    unittest.main()
