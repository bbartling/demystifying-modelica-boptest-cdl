"""Read selected signals from OpenModelica .mat result files."""
from __future__ import annotations

from pathlib import Path


def _dymat_array(mat_path: Path, name: str):
    from DyMat import DyMatFile

    dm = DyMatFile(str(mat_path))
    names = list(dm.names())
    if name not in names:
        key = next((n for n in names if name in n), None)
        if key is None:
            raise KeyError(f"No variable {name!r} in {mat_path}")
        name = key
    return dm.abscissa(name), dm.data(name)


def value_at_end(mat_path: Path, name: str = "TRoomSensor") -> float:
    _, y = _dymat_array(mat_path, name)
    if len(y) == 0:
        raise RuntimeError(f"Empty {name} series in {mat_path}")
    return float(y[-1])