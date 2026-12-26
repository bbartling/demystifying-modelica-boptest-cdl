"""Write LittleHouse/EdgeScheduleImpl.mo from CDL schedule rows."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "LittleHouse" / "EdgeScheduleImpl.mo"


def write(rows: list[tuple[float, bool, bool]]) -> None:
    matrix_rows = [f"{t:.1f}, {1 if h else 0}, {1 if c else 0}" for t, h, c in rows]
    if rows:
        t_end = rows[-1][0] + 600.0
        h_end, c_end = rows[-1][1], rows[-1][2]
        matrix_rows.append(f"{t_end:.1f}, {1 if h_end else 0}, {1 if c_end else 0}")
    body = ";\n    ".join(matrix_rows)
    text = f"""within LittleHouse;
model EdgeScheduleImpl "Generated edge uHeat/uCool schedule (10-minute CDL steps)."
  extends EdgeSchedule;
  Modelica.Blocks.Sources.CombiTimeTable tab(
    table=[
    {body}],
    columns={{2, 3}},
    extrapolation=Modelica.Blocks.Types.Extrapolation.HoldLastPoint);

equation
  uHeat = tab.y[1] > 0.5;
  uCool = tab.y[2] > 0.5;
end EdgeScheduleImpl;
"""
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {OUT.relative_to(ROOT)} ({len(rows)} points)")