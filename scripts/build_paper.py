"""Build the course paper PDF from paper/main.typ with the Typst Python package.

  python -m pip install typst
  python scripts/build_paper.py          # writes paper/demystifying-modelica-boptest-cdl.pdf
  python scripts/build_paper.py --check  # fail instead of skip when typst is not installed
  python scripts/build_paper.py --output other.pdf  # leave the committed PDF alone
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "paper" / "main.typ"
PDF = ROOT / "paper" / "demystifying-modelica-boptest-cdl.pdf"


def image_paths() -> list[Path]:
    import re
    return [ROOT / "paper" / p for p in re.findall(r"image\(\"([^\"]+)\"", SOURCE.read_text(encoding="utf-8"))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--output", type=Path, default=PDF)
    args = ap.parse_args()
    missing = [str(p) for p in image_paths() if not p.resolve().is_file()]
    if missing:
        print(f"FAIL: paper images missing: {missing}")
        return 1
    try:
        import typst
    except ImportError:
        print("SKIP: typst is not installed (python -m pip install typst)")
        return 0 if not args.check else 1
    pdf, warnings = typst.compile_with_warnings(str(SOURCE), root=str(ROOT))
    for w in warnings:
        print(f"WARNING: {w.message}")
    if warnings:
        print(f"FAIL: Typst reported {len(warnings)} warning(s)")
        return 1
    args.output.write_bytes(pdf)
    print(f"PASS: wrote {args.output.name} ({len(pdf) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
