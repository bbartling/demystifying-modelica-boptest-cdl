"""Regression checks for the published two-zone EnergyPlus replay."""
import importlib.util
import math
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "energyplus-twin" / "examples" / "two_zone"
spec = importlib.util.spec_from_file_location("two_zone_generator", EXAMPLE / "generate.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)


class TwoZoneReplayTests(unittest.TestCase):
    def test_sample_day(self):
        import json
        sample = json.loads((EXAMPLE / "sample_day.json").read_text(encoding="utf-8"))
        self.assertEqual(sample["date"], "2026-07-21")
        self.assertIn("EnergyPlus 26.1", sample["source"])
        rows = sample["rows"]
        self.assertEqual([r["minute"] for r in rows], list(range(1, 1441)))
        for row in rows:
            self.assertEqual(set(row), {"minute", "zoneA", "zoneB", "flowA", "flowB", "sat", "outdoor"})
            self.assertTrue(all(math.isfinite(v) for v in row.values()))
            self.assertGreaterEqual(row["flowA"], 0)
            self.assertGreaterEqual(row["flowB"], 0)
        self.assertGreater(max(r["flowB"] for r in rows), max(r["flowA"] for r in rows))
        self.assertGreater(max(r["zoneB"] for r in rows), min(r["zoneA"] for r in rows))

    def test_geometry_winding_and_partition(self):
        templates = [
            ["HVACTemplate:System:PackagedVAV", "System", "Schedule"],
            ["HVACTemplate:Zone:VAV", "Zone", "System", "Thermostat"],
        ]
        with patch.object(generator, "objects", return_value=templates):
            text = generator.build(Path("unused"))
        objects = [[v.strip() for v in s.split(",")] for s in text.split(";") if s.strip()]
        surfaces = {o[1]: o for o in objects if o[0] == "BuildingSurface:Detailed"}
        self.assertEqual(len(surfaces), 12)

        def normal(obj):
            coords = list(map(float, obj[12:]))
            a, b, c = [coords[i:i+3] for i in (0, 3, 6)]
            u, v = [b[i]-a[i] for i in range(3)], [c[i]-a[i] for i in range(3)]
            return (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])

        for i in (0, 1):
            self.assertLess(normal(surfaces[f"Floor {i}"])[2], 0)
            self.assertGreater(normal(surfaces[f"Roof {i}"])[2], 0)
        a, b = surfaces["Partition 0 1"], surfaces["Partition 1 3"]
        self.assertEqual((a[6], a[7]), ("Surface", b[1]))
        self.assertEqual((b[6], b[7]), ("Surface", a[1]))
        self.assertLess(sum(x*y for x,y in zip(normal(a), normal(b))), 0)

    def test_rejects_wrong_version_and_stale_scratch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "install"
            executable = root / ("energyplus.exe" if sys.platform == "win32" else "energyplus")
            for p in (executable, root / "ExampleFiles" / "HVACTemplate-5ZonePackagedVAV.idf",
                      root / "WeatherData" / "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.touch()
            scratch = Path(temp) / "scratch"
            with patch.object(generator.subprocess, "run", return_value=SimpleNamespace(stdout="EnergyPlus, Version 25.2.0")):
                with self.assertRaisesRegex(ValueError, "26.1"):
                    generator.prepare(root, scratch)
            scratch.mkdir(exist_ok=True)
            (scratch / "eplusout.csv").touch()
            with patch.object(generator.subprocess, "run", return_value=SimpleNamespace(stdout="EnergyPlus, Version 26.1.0-abc")):
                with self.assertRaisesRegex(ValueError, "empty"):
                    generator.prepare(root, scratch)


if __name__ == "__main__":
    unittest.main()
