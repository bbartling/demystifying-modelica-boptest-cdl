"""Lesson 7: scalability concepts — lightweight checklist (no heavy simulation)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
house = json.loads((ROOT.parent / "house.json").read_text(encoding="utf-8"))
zones = house.get("zones") or [house.get("zone_name", "ZONE ONE")]
print(f"Course house: {len(zones)} zone(s) in labs/house.json — scale by copying one CDL instance per zone/VAV.")
print("Point mapping: one BACnet/IoT tag per sensor, setpoint, and command (see README for Brick / 223P).")
print("Runtime: co-simulation cost grows with zone count × timesteps; batch offline tests before live dispatch.")
print("\nPASS: Lesson 7 complete. Next: [Lesson 8](../tutorial08/README.md) (BOPTEST placeholder).")