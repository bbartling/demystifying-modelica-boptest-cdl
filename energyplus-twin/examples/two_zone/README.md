# Two-zone VAV replay

The sample is a real EnergyPlus 26.1.0 simulation of an original, synthetic
building. It is not a field measurement or a calibrated building.

## Building

Zone A and Zone B are adjacent 10 × 8 × 3 m boxes, each with 80 m² of
floor area. Their shared 8 × 3 m partition is paired in the surface
boundary conditions. There are no windows. One packaged DX VAV air
system supplies both zones through VAV terminals with electric reheat.
The zones have constant internal equipment gains of 500 W and 3,500 W.
The template controls use 21 °C heating and 24 °C cooling setpoints.

## Reproduce

Install EnergyPlus 26.1, then run from the repository root.

    python energyplus-twin/examples/two_zone/generate.py --energyplus <installation-directory> --scratch <empty-scratch-directory>

Alternatively, set `ENERGYPLUS_DIR` to the installation directory and omit
`--energyplus`. The scratch directory must be new or empty. The generator
checks the executable version and refuses to reuse old results. Use
`--output <path>` to write a separate sample instead of replacing the bundled one.

The generator reads schedules, design days and HVAC template fields from
the installed EnergyPlus example HVACTemplate-5ZonePackagedVAV.idf.
Geometry and equipment loads are generated here. EnergyPlus expands the
templates and uses the installed Chicago O'Hare TMY3 weather file. No
EnergyPlus example IDF is redistributed. EnergyPlus is developed by the
U.S. Department of Energy and its national laboratories.

The sample covers July 21, 2026 in local standard time. Each row is the
end of a one-minute interval, with minute 1 ending at 00:01 and minute
1440 ending at 24:00. Zone and outdoor temperatures and supply fan outlet
temperature are in °C. Zone supply inlet mass flows are in kg/s. Supply
fan outlet temperature can be stale when the fan is off. It is upstream
of terminal reheat, so it may differ from zone inlet temperature.

The run completed with zero severe errors and one sizing warning for
Zone B's zero calculated design heating load. The model is illustrative,
uses simplified envelope assumptions and has no measured validation.
