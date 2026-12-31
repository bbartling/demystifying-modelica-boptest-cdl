"""The learned correction: nothing of the future in it, the same answer whatever order readings came in, and no worse than the last reading when the model's speed is wrong."""
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "energyplus-twin"))
import isolated_twin  # noqa: E402,F401
from twin_server import blend  # noqa: E402


def rmse(e):
    return math.sqrt(sum(x * x for x in e) / len(e))


def building(minutes, speed, seed=1, noise=0.0):
    """A room that a heater warms and the air outside cools; the model does the same `speed` times as fast around its own level."""
    rng, heat, y, room, simulated = random.Random(seed), False, 20.0, [], []
    for m in range(minutes):
        heat = y < 19.5 or (heat and y < 20.5)
        y += 0.09 if heat else -0.035
        room.append(round(y + rng.gauss(0, noise), 4))
        simulated.append(20.0 + speed * (y - 20.0) + 1.3)
    return room, simulated


def errors(room, simulated, ahead, begin):
    b, mine, last = blend.Blend(), [], []
    for m, y in enumerate(room[:-ahead]):
        b.put(m, y)
        if m >= begin:
            v, _ = b.predict(simulated, m + ahead)
            mine.append(v - room[m + ahead])
            last.append(y - room[m + ahead])
    return rmse(mine), rmse(last)


class BlendTests(unittest.TestCase):
    def test_before_anything_is_learned_it_follows_the_physics_from_the_reading_on(self):
        b = blend.Blend()
        b.put(0, 21.0)
        value, learned = b.predict([25.0, 25.5], 1)
        self.assertAlmostEqual(value, 21.5)
        self.assertEqual((learned["weights"], learned["pairs"]), ([1.0, 0.0, 0.0, 0.0], 0))

    def test_a_model_that_is_six_times_too_fast_is_no_worse_than_the_last_reading(self):
        room, simulated = building(2400, 6.0, noise=0.03)
        for ahead in (1, 2, 15, 60):
            with self.subTest(ahead):
                mine, last = errors(room, simulated, ahead, 900)
                self.assertLess(mine, last * 1.02)

    def test_a_right_model_is_followed(self):
        room, simulated = building(2400, 1.0)
        for ahead in (1, 15, 60):
            mine, last = errors(room, simulated, ahead, 900)
            self.assertLess(mine, last * 0.05)

    def test_nothing_later_than_the_newest_reading_is_used(self):
        room, simulated = building(800, 3.0)
        a, b = blend.Blend(), blend.Blend()
        for m in range(600):
            a.put(m, room[m])
            b.put(m, room[m])
        other = simulated[:631] + [99.0] * 169  # what EnergyPlus says after the target
        self.assertEqual(a.predict(simulated, 630), b.predict(other, 630))

    def test_order_of_arrival_and_corrections_do_not_change_the_answer(self):
        room, simulated = building(700, 3.0, noise=0.02)
        plain, late = blend.Blend(), blend.Blend()
        for m in range(650):
            plain.put(m, room[m])
        order = list(range(650))
        random.Random(4).shuffle(order)
        for n, m in enumerate(order):
            late.put(m, 50.0 if m % 7 == 0 else room[m])  # wrong at first
            if n % 100 == 0:
                late.predict(simulated, late.newest + 5)  # learned from what was there then
        for m in range(0, 650, 7):
            late.put(m, room[m])
        self.assertEqual(plain.predict(simulated, 655), late.predict(simulated, 655))

    def test_a_withdrawn_reading_leaves_no_trace(self):
        room, simulated = building(400, 2.0)
        plain, other = blend.Blend(), blend.Blend()
        for m in range(300):
            if m not in (150, 299):
                plain.put(m, room[m])
            other.put(m, room[m] + 5 * (m in (150, 299)))
        other.predict(simulated, 310)
        other.put(150, None)
        other.put(299, None)
        self.assertEqual(plain.predict(simulated, 310), other.predict(simulated, 310))

    def test_no_reading_or_no_simulation_gives_no_answer(self):
        b = blend.Blend()
        self.assertIsNone(b.predict([20.0, 20.0], 1))
        b.put(0, 20.0)
        self.assertIsNone(b.predict([None, 20.0], 1))
        self.assertIsNone(b.predict([20.0, None], 1))
        self.assertIsNone(b.predict([20.0], 0))  # not after the reading

    def test_a_far_target_has_the_weights_of_its_own_distance(self):
        room, simulated = building(1200, 3.0)
        b = blend.Blend()
        for m in range(900):
            b.put(m, room[m])
        asked = [b.predict(simulated, 899 + d)[1]["distance"] for d in range(1, 242)]  # in the order of a look ahead
        self.assertEqual([asked[d - 1] for d in (1, 16, 31, 61, 100, 121, 241)], [1, 16, 31, 61, 90, 121, 241])

    def test_gaps_in_the_readings(self):
        room, simulated = building(900, 2.0)
        b = blend.Blend()
        for m in range(800):
            if not 300 <= m < 420:
                b.put(m, room[m])
        value, learned = b.predict(simulated, 830)
        self.assertLess(abs(value - room[830]), 0.4)
        self.assertEqual(learned["pairs"], sum(1 for t in range(31, 800) if not 300 <= t < 420 and not 300 <= t - 31 < 420))  # 799 is the newest reading, so the target is 31 away


if __name__ == "__main__":
    unittest.main()
