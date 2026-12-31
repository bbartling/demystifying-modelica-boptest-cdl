"""Whether the surfaces of a zone close, edge against edge, and what to look at when they do not.

A closed zone has every edge twice, walked once in each direction. An edge that is there once is a gap. An edge that two faces walk in the same
direction means that one of them is turned over. Nothing is repaired here: a volume is given only when the edges prove it.
EnergyPlus gives a surface no thickness, so the volume is what the entered planes enclose, whether they were drawn at the outer or the inner side.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from .validate import newell

Vector = tuple[float, float, float]
TOLERANCE = 0.0127  # m, the distance below which EnergyPlus takes two vertices for one
MAX_CORNERS = 600  # the search for split edges grows with the square of the corners
NEAR = 0.5  # m, how far a corner that may have been meant is looked for
MAX_EDGES = 60


def _corners(polygons: list[list[Vector]], tolerance: float) -> tuple[list[Vector], list[list[int]]]:
    corners: list[Vector] = []
    cells: dict[tuple[int, ...], list[int]] = defaultdict(list)

    def corner(p: Vector) -> int:
        key = tuple(int(math.floor(v / (2 * tolerance))) for v in p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for i in cells.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                        if math.dist(corners[i], p) <= tolerance:
                            return i
        corners.append(p)
        cells[key].append(len(corners) - 1)
        return len(corners) - 1

    return corners, [[corner(p) for p in polygon] for polygon in polygons]


def _split(corners: list[Vector], a: int, b: int, tolerance: float) -> list[int]:
    """The edge as a chain over the corners of neighbours that meet it in its middle."""
    along = tuple(q - p for p, q in zip(corners[a], corners[b]))
    length = sum(v * v for v in along)
    between = []
    for i, p in enumerate(corners):
        if i in (a, b):
            continue
        t = sum((p[k] - corners[a][k]) * along[k] for k in range(3)) / length
        if 0 < t < 1 and math.dist(p, [corners[a][k] + t * along[k] for k in range(3)]) <= tolerance:
            between.append((t, i))
    return [a, *(i for _, i in sorted(between)), b]


def _volume(polygons: list[list[Vector]], base: Vector) -> float:
    return sum(sum((p[0][k] - base[k]) * n for k, n in enumerate(newell(p))) for p in polygons) / 6


def look(faces: list[tuple[str, list[Vector]]], tolerance: float = TOLERANCE) -> dict[str, Any]:
    """status: closed, turned (closed, but faces look the wrong way), open, or unknown. volume_m3 only for the first two."""
    out: dict[str, Any] = {"status": "unknown", "volume_m3": None, "tolerance_m": tolerance, "why": None, "problems": [], "open_edges": [], "open_edge_count": 0}
    if len(faces) < 4:
        return {**out, "status": "open", "why": f"{len(faces)} surfaces can not enclose a volume"} if faces else {**out, "why": "the zone has no surface that can be drawn"}
    polygons = [p for _, p in faces]
    corners, rings = _corners(polygons, tolerance)
    if len(corners) > MAX_CORNERS:
        return {**out, "why": f"{len(corners)} corners; more than {MAX_CORNERS} are not checked"}
    uses: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)  # edge -> faces and the direction in which they walk it
    for n, ring in enumerate(rings):
        for a, b in zip(ring, ring[1:] + ring[:1]):
            if a != b:
                chain = _split(corners, a, b, tolerance)
                for c, d in zip(chain, chain[1:]):
                    uses[min(c, d), max(c, d)].append((n, 1 if c < d else -1))
    single = {edge: who for edge, who in uses.items() if len(who) % 2}
    if single:
        lost: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for edge, who in single.items():
            for n, _ in who:
                lost[n].append(edge)
        at = lambda i: [round(v, 4) + 0.0 for v in corners[i]]
        for n, edges in sorted(lost.items(), key=lambda kv: -len(kv[1])):
            ends = {i for e in edges for i in e}
            gap = min(((math.dist(corners[i], p), j) for i in ends for j, p in enumerate(corners) if j != i and j not in rings[n]), default=(math.inf, -1))
            near = f". Another corner is {gap[0]:.3f} m away and may be the one that was meant" if gap[0] < NEAR else ""
            out["problems"].append({"surface": faces[n][0], "kind": "gap", "edges": len(edges), "of": len(rings[n]), "nearest_corner_m": round(gap[0], 4) if gap[0] < NEAR else None,
                                    "why": f"no other surface of the zone meets {len(edges)} of its {len(rings[n])} edges{near}"})
        out.update(status="open", why=f"{len(single)} edges are met by an odd number of surfaces, so a surface is missing, double or has a wrong corner",
                   open_edges=[{"from": at(a), "to": at(b), "surfaces": [faces[n][0] for n, _ in who]} for (a, b), who in list(single.items())[:MAX_EDGES]], open_edge_count=len(single))
        return out
    # Closed. Now which way the faces look: neighbours over an edge of two faces must walk it in opposite directions.
    turn: dict[int, int] = {}
    apart: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for who in uses.values():
        if len(who) == 2 and who[0][0] != who[1][0]:
            (m, a), (n, b) = who
            apart[m].append((n, -a * b))
            apart[n].append((m, -a * b))
    parts: list[list[int]] = []
    for start in range(len(faces)):
        if start in turn:
            continue
        turn[start], part, waiting = 1, [], [start]
        while waiting:
            m = waiting.pop()
            part.append(m)
            for n, same in apart[m]:
                if n not in turn:
                    turn[n] = turn[m] * same
                    waiting.append(n)
        parts.append(part)
    right = [p if turn[n] > 0 else p[::-1] for n, p in enumerate(polygons)]
    if any(turn[m] * same != turn[n] for m in apart for n, same in apart[m]) or len(parts) > 1 and any(sum(d * turn[n] for n, d in who) for who in uses.values()):
        return {**out, "why": "the edges close, and the surfaces do not form one body with an inner and an outer side"}
    whole = _volume(right, corners[0])
    if whole < 0:
        turn = {n: -t for n, t in turn.items()}
    wrong = [n for n, t in turn.items() if t < 0]
    out.update(status="turned" if wrong else "closed", volume_m3=abs(whole))
    if wrong:
        out["why"] = "all surfaces look inwards" if len(wrong) == len(faces) else f"{len(wrong)} of {len(faces)} surfaces look the wrong way"
        out["problems"] = [{"surface": faces[n][0], "kind": "turned", "edges": len(rings[n]), "of": len(rings[n]), "nearest_corner_m": None,
                            "why": "its vertices run clockwise seen from outside, against its neighbours. Reverse their order"} for n in wrong]
    return out


def convex(faces: list[list[Vector]], tolerance: float = TOLERANCE) -> bool:
    """No corner lies in front of any face. Only for faces that look outwards."""
    points = [p for f in faces for p in f]
    for face in faces:
        normal = newell(face)
        size = math.sqrt(sum(v * v for v in normal))
        if size and any(sum((p[k] - face[0][k]) * normal[k] for k in range(3)) / size > tolerance for p in points):
            return False
    return True


def difference(entered: float | None, found: float | None) -> dict[str, Any]:
    """Signed: entered minus calculated."""
    if not entered or not found:
        return {"entered": entered or None, "calculated": None if found is None else round(found, 3), "difference": None, "percent": None}
    return {"entered": round(entered, 3), "calculated": round(found, 3), "difference": round(entered - found, 3), "percent": round(100 * (entered - found) / found, 2)}
