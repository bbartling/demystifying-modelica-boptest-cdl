"""Check relative markdown links in course README files."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SKIP_SCHEMES = ("http://", "https://", "mailto:", "#")


def markdown_files() -> list[Path]:
    paths = [ROOT / "README.md", ROOT / "AGENTS.md"]
    paths.extend(sorted((ROOT / "labs").rglob("README.md")))
    paths.extend(sorted((ROOT / "labs").rglob("*.md")))
  # dedupe
    seen: set[Path] = set()
    out: list[Path] = []
    for path in paths:
        if path.is_file() and path not in seen:
            seen.add(path)
            out.append(path)
    return out


class ReadmeLinkTests(unittest.TestCase):
    def test_relative_links_resolve(self):
        broken: list[str] = []
        for md in markdown_files():
            text = md.read_text(encoding="utf-8")
            for match in LINK.finditer(text):
                target = match.group(1).strip()
                if not target or target.startswith(SKIP_SCHEMES):
                    continue
                path_part = target.split("#", 1)[0]
                if not path_part:
                    continue
                resolved = (md.parent / path_part).resolve()
                if not resolved.exists():
                    broken.append(f"{md.relative_to(ROOT)}: {target}")
        self.assertEqual(broken, [], "Broken links:\n" + "\n".join(broken))


if __name__ == "__main__":
    unittest.main()