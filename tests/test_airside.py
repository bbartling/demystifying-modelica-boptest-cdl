"""Balances of coils, fan and terminals: they close with EnergyPlus, on one basis, and are not judged without air."""
from __future__ import annotations

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "forecast")]

import synthetic  # noqa: E402
from adapter_contract import RunConfig  # noqa: E402
from twin_server import airside, forecast, graph, idf, model  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok
BASE = {"zone_a.cooling_setpoint_c": 24.0, "zone_a.heating_setpoint_c": 21.0, "zone_b.cooling_setpoint_c": 24.0, "zone_b.heating_setpoint_c": 21.0}


class BasisTests(unittest.TestCase):
    def test_total_is_sensible_plus_latent_and_cooling_is_negative(self):
        q = airside.heat(0.3, 26.0, 0.011, 13.0, 0.009)
        self.assertLess(q["sensible_w"], 0)
        self.assertLess(q["latent_w"], 0)
        self.assertAlmostEqual(q["total_w"], q["sensible_w"] + q["latent_w"], places=1)

    def test_a_dry_heat_capacity_would_be_wrong(self):
        moist = airside.heat(1.0, 13.0, 0.009, 23.0, 0.009)["total_w"]
        self.assertAlmostEqual(moist / (1004.84 * 10) - 1, 1858.95 * 0.009 / 1004.84, places=4)  # 1.7 %


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = synthetic.MODEL.read_text(encoding="utf-8")
        cls.graph = graph.build(idf.Model(text, idf.schema(ADAPTER.root)))
        cls.text, cls.table = text, forecast.point_table(text, ADAPTER.root)
        warm = {"dry_bulb_c": 31.0, "relative_humidity_pct": 55.0, "direct_w_m2": 500.0, "diffuse_w_m2": 120.0, "wind_speed_m_s": 3.0, "wind_direction_deg": 200.0}
        later = lambda i, a, b: a if i >= 60 else b
        cls.base = cls.simulate("07-15", warm, lambda i: BASE)
        cls.b_cold = cls.simulate("07-15", warm, lambda i: {**BASE, "zone_b.cooling_setpoint_c": later(i, 22.0, 24.0), "zone_b.heating_setpoint_c": 18.0})
        cls.a_warm = cls.simulate("07-15", warm, lambda i: {**BASE, "zone_a.cooling_setpoint_c": 28.0, "zone_a.heating_setpoint_c": later(i, 24.0, 21.0)})
        cls.off = cls.simulate("07-15", warm, lambda i: {**BASE, "ahu.enable": later(i, 0, 1)}, 90)
        cls.winter = cls.simulate("01-14", {**warm, "dry_bulb_c": -12.0}, lambda i: BASE, 60)

    @classmethod
    def simulate(cls, day, weather, commands, minutes=120):
        date = dt.date(2026, *map(int, day.split("-")))
        files = {"model.idf": cls.text.encode(), "effective.idf": model.live_idf(cls.text, date).encode(), "weather.epw": forecast.made_weather(ADAPTER.weather(), weather), "points.json": json.dumps(cls.table).encode()}
        state = ADAPTER.start(RunConfig("airside", "test", ADAPTER.engine, ADAPTER.engine_version, 60, config={"start_at": f"{day}T11:00"}, artifacts=files))
        try:
            return [dict(ADAPTER.advance(state, 60, {**{f"weather.{k}": v for k, v in weather.items()}, **commands(i)}).points) for i in range(minutes)]
        finally:
            ADAPTER.stop(state)

    def states(self, sample):
        return {t["name"][:6]: {s["id"] for s in t["states"]} for t in airside.describe(self.graph, sample)["terminals"]}

    def test_every_balance_closes_in_every_minute_with_air(self):
        for name, run in (("base", self.base), ("B cold", self.b_cold), ("A warm", self.a_warm), ("winter", self.winter)):
            for minute, sample in enumerate(run):
                for b in airside.describe(self.graph, sample)["balances"]:
                    self.assertEqual(b["state"], "closes", (name, minute, b))
                    self.assertLess(max(abs(v) for v in b["difference_w"].values()), 10, (name, minute, b["what"]))

    def test_nothing_is_judged_when_the_fan_is_off(self):
        d = airside.describe(self.graph, self.off[-1])
        self.assertEqual({b["state"] for b in d["balances"]}, {"not judged"})
        self.assertEqual(self.states(self.off[-1]), {"Zone A": {"no air"}, "Zone B": {"no air"}})
        self.assertGreater(self.off[-1]["zone_b.temp_c"], self.base[89]["zone_b.temp_c"] + 2)

    def test_a_cooler_zone_b_opens_its_damper_and_moves_the_unit_but_not_zone_a(self):
        a, b = self.base[-1], self.b_cold[-1]
        for k in ("zone_b_vav_reheat.outlet_flow_kg_s", "ahu.supply_flow_kg_s", "ahu_supply_fan.power_w", "ahu_cooling_coil.total_cooling_w"):
            self.assertGreater(b[k], a[k] * 1.03, k)
        self.assertAlmostEqual(b["ahu.supply_temp_c"], a["ahu.supply_temp_c"], delta=0.05)
        self.assertAlmostEqual(b["zone_a.temp_c"], a["zone_a.temp_c"], delta=0.05)
        self.assertIn("fully open", self.states(b)["Zone B"])
        same = lambda s: {k: v for k, v in s.items() if "heating_setpoint" not in k}  # the lower heating setpoint is there from the start and has no effect
        self.assertEqual(same(self.b_cold[59]), same(self.base[59]))

    def test_a_warmer_zone_a_heats_air_that_was_cooled(self):
        a, b = self.base[-1], self.a_warm[-1]
        self.assertIn("reheat of cooled air", self.states(b)["Zone A"])
        self.assertGreater(b["zone_a_reheat_coil.power_w"], 500)
        self.assertAlmostEqual(b["zone_a_vav_reheat.damper_fraction"], b["zone_a_vav_reheat.min_flow_sensed_fraction"], delta=0.01)
        self.assertGreater(b["ahu_cooling_coil.total_cooling_w"], a["ahu_cooling_coil.total_cooling_w"])  # warmer return air

    def test_air_that_no_real_terminal_would_deliver_is_named(self):
        self.assertIn("very warm supply air", self.states(self.winter[-1])["Zone A"])

    def test_a_missing_value_is_unknown_and_not_zero(self):
        d = airside.describe(self.graph, {k: v for k, v in self.base[-1].items() if k != "ahu_cooling_coil.outlet_humidity_ratio"})
        row = next(b for b in d["balances"] if b["what"] == "cooling")
        self.assertEqual(row["state"], "unknown")
        self.assertIn("leaving humidity", row["why"])

    def test_a_wrong_reading_opens_the_balance(self):
        d = airside.describe(self.graph, {**self.base[-1], "ahu_cooling_coil.outlet_temp_c": self.base[-1]["ahu_cooling_coil.outlet_temp_c"] + 1.5})
        self.assertEqual(next(b for b in d["balances"] if b["what"] == "cooling")["state"], "does not close")


if __name__ == "__main__":
    unittest.main()
