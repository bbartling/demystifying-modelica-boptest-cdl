"""CDL edge thermostat parity: Python, JS, and Lesson 2 reference."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1] / "demystifying-modelica-boptest-cdl" / "labs"
L15 = LESSON / "tutorial15"
L2 = LESSON / "tutorial02"
sys.path.insert(0, str(L15))
sys.path.insert(0, str(L2))


class Lesson15CdlParityTests(unittest.TestCase):
    def test_python_matches_lesson2_cdl_step(self) -> None:
        from cdl_edge import EdgeMemory, step  # noqa: WPS433
        from export_sequence import U_HIGH, U_LOW, cdl_step  # noqa: WPS433

        mem = EdgeMemory()
        ref_h, ref_c = False, False
        rooms = (19.0, 20.0, 21.0, 22.0, 24.0, 25.0, 26.0)
        for room_c in rooms:
            got = step(mem, heat_sp_k=294.15, cool_sp_k=297.15, zone_k=room_c + 273.15)
            ref_h, ref_c = cdl_step(ref_h, ref_c, room_c, u_low=U_LOW, u_high=U_HIGH)
            self.assertEqual(got, (ref_h, ref_c), f"room {room_c} C")

    def test_js_matches_python(self) -> None:
        node = subprocess.run(
            [
                "node",
                "-e",
                """
                const { stepHvac, resetHvac } = require('./edge_cdl.js');
                resetHvac();
                const rooms = [19,20,21,22,24,25,26];
                const out = rooms.map((t) => stepHvac(21, 24, t));
                console.log(JSON.stringify(out));
                """,
            ],
            cwd=L15,
            capture_output=True,
            text=True,
            check=True,
        )
        js_rows = json.loads(node.stdout.strip())
        from cdl_edge import EdgeMemory, step  # noqa: WPS433

        mem = EdgeMemory()
        for t, js in zip([19, 20, 21, 22, 24, 25, 26], js_rows):
            py_h, py_c = step(mem, heat_sp_k=294.15, cool_sp_k=297.15, zone_k=t + 273.15)
            self.assertEqual(py_h, js["heating"], f"heat @ {t}C")
            self.assertEqual(py_c, js["cooling"], f"cool @ {t}C")


if __name__ == "__main__":
    unittest.main()