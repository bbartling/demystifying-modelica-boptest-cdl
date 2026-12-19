"""Replace IdealLoads in an OpenStudio-translated IDF with the course heat pump."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from heat_pump_idf import replace_ideal_loads_hvac  # noqa: E402


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: patch_heat_pump.py <path/to/model.idf>")
    path = Path(sys.argv[1])
    text = path.read_text(encoding="utf-8")
    path.write_text(replace_ideal_loads_hvac(text), encoding="utf-8", newline="\n")
    print(f"Patched heat pump HVAC in {path}")


if __name__ == "__main__":
    main()