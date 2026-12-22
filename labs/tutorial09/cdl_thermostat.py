"""Lesson 2 CDL zone thermostat (labs/tutorial02/models/HeatingThermostat.mo) in plain Python.

Two CDL hysteresis blocks with uLow=-0.5 K and uHigh=0.5 K:
  heating: ON when TSetHeat - TRoom > +0.5 K, OFF when < -0.5 K, hold in between
  cooling: ON when TRoom - TSetCool > +0.5 K, OFF when < -0.5 K, hold in between
"""
from __future__ import annotations

BAND_K = 0.5


class Hysteresis:
    def __init__(self, u_low: float = -BAND_K, u_high: float = BAND_K, start: bool = False):
        self.u_low, self.u_high, self.y = u_low, u_high, start

    def step(self, u: float) -> bool:
        if u > self.u_high:
            self.y = True
        elif u < self.u_low:
            self.y = False
        return self.y


class HeatingThermostat:
    """Same inputs and outputs as the CDL block: setpoints and room temperature in, two calls out."""

    def __init__(self):
        self.hys_heat = Hysteresis()
        self.hys_cool = Hysteresis()

    def step(self, t_set_heat: float, t_set_cool: float, t_room: float) -> tuple[bool, bool]:
        heating = self.hys_heat.step(t_set_heat - t_room)
        cooling = self.hys_cool.step(t_room - t_set_cool)
        return heating, cooling
