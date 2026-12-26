"""Check relative markdown links and in-repo anchors across repository Markdown files."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SKIP_SCHEME_PREFIXES = ("http://", "https://", "mailto:")
SKIP_DIR_PARTS = {
    ".git",
    "node_modules",
    "dist",
    "PackageCache",
    "webgl/Build",
    "Labs/tutorial05/webgl/Build",
}
SKIP_FILE_SUFFIXES = ()  # keep reports if tracked; runner outputs are usually gitignored


def markdown_files() -> list[Path]:
    paths: list[Path] = []
    for path in sorted(ROOT.rglob("*.md")):
        if path.suffix.lower() != ".md":
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIR_PARTS for part in rel.parts):
            continue
        if any(str(rel).endswith(suf) for suf in SKIP_FILE_SUFFIXES):
            continue
        paths.append(path)
    return paths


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
        scanned = markdown_files()
        self.assertGreater(len(scanned), 10, "markdown scan found too few files")
        for md in scanned:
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