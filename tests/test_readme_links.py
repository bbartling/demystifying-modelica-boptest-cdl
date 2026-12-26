"""Check relative markdown links and in-repo anchors in course README files."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SKIP_SCHEME_PREFIXES = ("http://", "https://", "mailto:")


def markdown_files() -> list[Path]:
    paths = [ROOT / "README.md", ROOT / "AGENTS.md"]
    # Limit the scan to course sources. Unity imports third-party documentation
    # into Library/PackageCache, and runners create local Markdown reports.
    for lesson_dir in sorted((LABS).glob("tutorial[0-9][0-9]")):
        paths.extend(sorted(lesson_dir.glob("*.md")))
        paths.extend(sorted((lesson_dir / "graph_pipeline").glob("*.md")))
    seen: set[Path] = set()
    out: list[Path] = []
    for path in paths:
        if path.is_file() and path not in seen:
            seen.add(path)
            out.append(path)
    return out


def slug_heading(title: str) -> str:
    text = title.strip().lower()
    text = re.sub(r"[()]", "", text)
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "-", text).strip("-")


def heading_anchors(md_text: str) -> set[str]:
    anchors: set[str] = set()
    for line in md_text.splitlines():
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            if title:
                anchors.add(slug_heading(title))
    return anchors


class ReadmeLinkTests(unittest.TestCase):
    def test_relative_links_and_anchors_resolve(self):
        broken: list[str] = []
        for md in markdown_files():
            text = md.read_text(encoding="utf-8")
            for match in LINK.finditer(text):
                target = match.group(1).strip()
                if not target or any(target.startswith(p) for p in SKIP_SCHEME_PREFIXES):
                    continue
                path_part, _, anchor = target.partition("#")
                if path_part:
                    resolved = (md.parent / path_part).resolve()
                    if not resolved.exists():
                        broken.append(f"{md.relative_to(ROOT)}: {target}")
                        continue
                    if anchor:
                        if anchor not in heading_anchors(resolved.read_text(encoding="utf-8")):
                            broken.append(f"{md.relative_to(ROOT)}: missing anchor #{anchor} in {path_part}")
                elif anchor:
                    if anchor not in heading_anchors(text):
                        broken.append(f"{md.relative_to(ROOT)}: missing anchor #{anchor}")
        self.assertEqual(broken, [], "Broken links:\n" + "\n".join(broken))


if __name__ == "__main__":
    unittest.main()
