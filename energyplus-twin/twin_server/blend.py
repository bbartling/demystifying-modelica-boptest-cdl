"""How far to follow EnergyPlus from the last reading on, learned for each sensor from the readings that have arrived.

    value at the target = last reading + w1 * (change that EnergyPlus computes since the reading)
                                       + w2 * (mean of the last five readings - last reading)
                                       - w3 * (the same of EnergyPlus)
                                       + w4 * (usual difference between sensor and EnergyPlus - present difference)

Weights 0 0 0 0 are "it stays as it is" (persistence), 1 0 0 0 follow the physics from the last reading on, and 1 1 1 0 are about the correction
of the earlier versions, which followed the physics fully however wrong its speed was. A model whose rooms warm up six times too fast then did
worse than no model. Here the weights come from ridge regression over the minutes that are over, for the same distance between reading and target:

- Only pairs whose target reading had arrived are used, so nothing of the future is in a weight.
- Neighbouring pairs overlap, so a pair counts 1/distance.
- It starts at 1 0 0 0, and this start counts as much as PRIOR independent pairs. A pair loses its weight with a memory of MEMORY minutes.

PRIOR and MEMORY were chosen once, on made buildings (examples/forecast/ACCURACY.md), and are part of the name of this rule: change them and
the name has to change, because predictions of two rules must not be added up.
"""
from __future__ import annotations

import math
from typing import Sequence

RULE = "learned-v1"
MEMORY, PRIOR, SLOW, SHORT = 4320.0, 5.0, 720.0, 5
START = (1.0, 0.0, 0.0, 0.0)
GRID = (1, 2, 3, 4, 6, 8, 11, 16, 22, 31, 45, 61, 90, 121, 180, 241, 360, 480, 720, 1440)  # distances that have weights of their own; others take the nearest
N = len(START)


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    """A symmetric positive system, by elimination."""
    n = len(b)
    a, b = [row[:] for row in a], b[:]
    for i in range(n):
        p = a[i][i]
        for r in range(i + 1, n):
            if f := a[r][i] / p:
                for c in range(i, n):
                    a[r][c] -= f * a[i][c]
                b[r] -= f * b[i]
    for i in reversed(range(n)):
        b[i] = (b[i] - sum(a[i][c] * b[c] for c in range(i + 1, n))) / a[i][i]
    return b


class _Weights:
    """Sums of one distance."""

    def __init__(self, distance: int):
        self.distance, self.done = distance, 0  # pairs whose target is before `done` are in
        self.a = [[0.0] * N for _ in range(N)]
        self.b, self.sum, self.pairs, self._w = [0.0] * N, 0.0, 0, None

    def add(self, x: Sequence[float], y: float) -> None:
        w = 1 / self.distance
        for i in range(N):
            for j in range(N):
                self.a[i][j] += w * x[i] * x[j]
            self.b[i] += w * x[i] * y
        self.sum += w
        self.pairs += 1
        self._w = None

    def fade(self, by: float) -> None:
        for row in self.a:
            for j in range(N):
                row[j] *= by
        self.b = [v * by for v in self.b]
        self.sum *= by

    def weights(self) -> list[float]:
        if self._w is None:
            if not self.pairs or self.sum <= 0:
                return list(START)
            a, b = [row[:] for row in self.a], self.b[:]
            for i in range(N):
                ridge = a[i][i] / self.sum * PRIOR + 1e-6
                a[i][i] += ridge
                b[i] += ridge * START[i]
            self._w = solve(a, b)
        return self._w


class Blend:
    """One sensor. Minutes are numbered from the begin of the simulation; `put` a reading, `predict` a minute that EnergyPlus has computed."""

    def __init__(self) -> None:
        self.measured: dict[int, float] = {}
        self.newest = -1
        self._simulated: list[float | None] = []
        self._restart()

    def _restart(self) -> None:
        self._slow: dict[int, float] = {}  # the usual difference after each reading
        self._at, self._last = 0, None
        self._of: dict[int, _Weights] = {}

    def put(self, minute: int, value: float | None) -> None:
        """A reading, or None when it was withdrawn. One that changes the past makes everything after it be computed again."""
        if self.measured.get(minute) == value:
            return
        if value is None:
            self.measured.pop(minute, None)
        else:
            self.measured[minute] = value
        if minute < self._at:
            self._restart()
        self.newest = max(self.measured, default=-1) if value is None else max(self.newest, minute)

    def _usual(self, simulated: Sequence[float | None]) -> None:
        for m in range(self._at, self.newest + 1):
            if (y := self.measured.get(m)) is not None and m < len(simulated) and (s := simulated[m]) is not None:
                old = self._last
                self._slow[m] = now = y - s if old is None else old[1] + (1 - math.exp(-(m - old[0]) / SLOW)) * (y - s - old[1])
                self._last = (m, now)
        self._at = max(self._at, self.newest + 1)

    def _features(self, simulated: Sequence[float | None], base: int, target: int) -> list[float] | None:
        y, s, ahead, usual = self.measured.get(base), simulated[base], simulated[target], self._slow.get(base)
        if y is None or s is None or ahead is None or usual is None:
            return None
        near = [m for m in range(max(0, base - SHORT + 1), base + 1) if m in self.measured and simulated[m] is not None]
        ys, ss = sum(self.measured[m] for m in near) / len(near), sum(simulated[m] for m in near) / len(near)
        return [ahead - s, ys - y, s - ss, usual - (y - s)]

    def _learned(self, simulated: Sequence[float | None], distance: int) -> _Weights:
        distance = min(GRID, key=lambda d: abs(math.log(d / distance)))
        w = self._of.setdefault(distance, _Weights(distance))
        fade = math.exp(-1 / MEMORY)
        for target in range(w.done, self.newest + 1):
            w.fade(fade)
            if target >= distance and target in self.measured and (x := self._features(simulated, target - distance, target)) is not None:
                w.add(x, self.measured[target] - self.measured[target - distance])
        w.done = max(w.done, self.newest + 1)
        return w

    def predict(self, simulated: Sequence[float | None], target: int) -> tuple[float, dict] | None:
        """The value at a minute that is simulated and lies after the newest reading. None without a reading to begin from."""
        if self.newest < 0 or target <= self.newest:
            return None
        self._usual(simulated)
        x = self._features(simulated, self.newest, target)
        if x is None:
            return None
        learned = self._learned(simulated, target - self.newest)
        w = learned.weights()
        return self.measured[self.newest] + sum(a * b for a, b in zip(w, x)), {"weights": [round(v, 4) for v in w], "pairs": learned.pairs, "distance": learned.distance}
