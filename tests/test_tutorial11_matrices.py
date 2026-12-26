"""Lesson 11 per-system HVAC point matrices: pages exist, are linked, and have well-formed matrices."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

L11 = LABS / "tutorial11"
PAGES = ("vav_box.md", "ahu.md", "central_plant.md", "chiller.md", "cooling_tower.md", "heat_pump.md")
READ_HEADER = ["BAS point", "Python API call", "API data", "Variable or meter name", "Key", "Units",
               "Keys in source", "Source example", "Notes"]
WRITE_HEADER = ["BAS point", "Component type", "Control type", "Actuator key", "Units",
                "Keys in source", "Source example", "Safe write note"]
BT = chr(96)
READ_CALLS = {BT + c + BT for c in ("get_variable_value", "get_internal_variable_value", "get_meter_value")}
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    out: list[tuple[list[str], list[list[str]]]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            header = cells(lines[i])
            rows = []
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            out.append((header, rows))
        else:
            i += 1
    return out


def slug(title: str) -> str:
    text = re.sub(r"[()]", "", title.strip().lower())
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "-", text).strip("-")


def coded(c: str) -> bool:
    return c.startswith(BT) and c.endswith(BT) and len(c) > 2


class Tutorial11MatrixTests(unittest.TestCase):
    def test_readme_links_every_system_page_and_overview_counts_match(self):
        readme = (L11 / "README.md").read_text(encoding="utf-8")
        overview = next(rows for header, rows in tables(readme) if header[:3] == ["System", "Page", "Readable"])
        linked = {m.group(1) for m in LINK.finditer(readme)}
        for page in PAGES + ("VAV_REHEAT.md", "POINTS_LIST.md"):
            self.assertIn(page, linked, page)
        by_page = {}
        for row in overview:
            m = LINK.search(row[1])
            if m:
                by_page[m.group(1)] = (int(row[2]), int(row[3]))
        self.assertEqual(set(by_page), set(PAGES))
        for page, (reads, writes) in by_page.items():
            found = {tuple(h): len(r) for h, r in tables((L11 / page).read_text(encoding="utf-8"))}
            self.assertEqual(found.get(tuple(READ_HEADER)), reads, page)
            self.assertEqual(found.get(tuple(WRITE_HEADER)), writes, page)

    def test_each_page_has_readable_and_writable_matrix(self):
        for page in PAGES:
            text = (L11 / page).read_text(encoding="utf-8")
            found = {tuple(h): rows for h, rows in tables(text)}
            self.assertIn(tuple(READ_HEADER), found, page)
            self.assertIn(tuple(WRITE_HEADER), found, page)
            reads, writes = found[tuple(READ_HEADER)], found[tuple(WRITE_HEADER)]
            self.assertGreater(len(reads), 0, page)
            self.assertGreater(len(writes), 0, page)
            for row in reads:
                self.assertEqual(len(row), len(READ_HEADER), row)
                self.assertIn(row[1], READ_CALLS, row)
                self.assertTrue(coded(row[3]), row)
                self.assertTrue(coded(row[7]), row)
            for row in writes:
                self.assertEqual(len(row), len(WRITE_HEADER), row)
                for c in row[1:4] + [row[6]]:
                    self.assertTrue(coded(c), row)
            self.assertIn("~~~python", text, page)
            for call in ("set_actuator_value", "get_actuator_value", "reset_actuator"):
                self.assertIn(call, text, (page, call))

    def test_readme_explains_get_and_set_actuator(self):
        readme = (L11 / "README.md").read_text(encoding="utf-8")
        self.assertIn("## get_actuator_value vs set_actuator_value", readme)
        self.assertIn("not** equipment feedback", readme)
        self.assertIn("get_sensor_value", readme)

    def test_vav_box_keeps_vav_reheat_link(self):
        self.assertIn("(VAV_REHEAT.md)", (L11 / "vav_box.md").read_text(encoding="utf-8"))
        self.assertTrue((L11 / "VAV_REHEAT.md").is_file())

    def test_relative_links_and_anchors_resolve(self):
        broken = []
        for md in sorted(L11.glob("*.md")):
            text = md.read_text(encoding="utf-8")
            for m in LINK.finditer(text):
                target = m.group(1).strip()
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                path_part, _, anchor = target.partition("#")
                dest = (md.parent / path_part).resolve() if path_part else md
                if not dest.exists():
                    broken.append(f"{md.name}: {target}")
                elif anchor and dest.suffix == ".md":
                    heads = {slug(l.lstrip("#").strip()) for l in dest.read_text(encoding="utf-8").splitlines()
                             if l.startswith("#")}
                    if anchor not in heads:
                        broken.append(f"{md.name}: missing anchor {target}")
        self.assertEqual(broken, [])


if __name__ == "__main__":
    unittest.main()
