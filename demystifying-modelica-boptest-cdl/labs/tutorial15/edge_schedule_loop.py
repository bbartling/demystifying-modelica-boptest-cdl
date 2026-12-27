"""Edge CDL loop (FMI co-simulation; no OpenModelica -iif restarts)."""
from __future__ import annotations

from edge_fmu_loop import (
    assert_commands_reachable,
    causal_edge_closed_loop,
)

# Backward-compatible names for callers/tests.
fixed_point_edge_closed_loop = causal_edge_closed_loop

__all__ = [
    "assert_commands_reachable",
    "causal_edge_closed_loop",
    "fixed_point_edge_closed_loop",
]