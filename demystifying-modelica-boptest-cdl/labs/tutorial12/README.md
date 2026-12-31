# Lesson 12 · Offline field-comparison pilot

[Course home](../../README.md) | [Previous: Lesson 11](../tutorial11/README.md) | [Next: Lesson 13](../tutorial13/README.md)

**Files:** [`replay.py`](replay.py) compares · [`REPORT.md`](REPORT.md) is its result · [`data/manifest.json`](data/manifest.json) names every column, period and model · [`record_benchmark.py`](record_benchmark.py) made the data.

## The question

You have a trend log from a heat pump and a digital twin. The two lines differ. Is that the controls, a sensor, the clock or the heat pump? This lesson shows how far a log can answer that, and when the honest answer is **inconclusive**.

> **The log is synthetic.** It comes from the public BOPTEST heat-pump house with sensor errors added. No building, client or private data is in this folder, and nothing here connects to one. Log and twin use the same plant model, so the close match tests the method. It says nothing about how well the twin would match a real house.

## Run

~~~bash
python labs/tutorial12/replay.py
~~~

It needs only numpy and matplotlib, and Node.js for the JavaScript check. No Docker, EnergyPlus or FMU tools.

![Offline replay of the synthetic heating log](images/field_replay.png)

## Two replays

**Control replay.** The design sequence gets the logged room temperature and starts with the same memory. Three routes are compared: the compiled CDL FMU (its calls are saved in [`fmu_calls.csv`](data/fmu_calls.csv)), the generated JavaScript of Lesson 4 and the Python port. All three agree. The BAS differs in 129 of the 356 intervals without an override, because this stand-in BAS runs a ±0.3 K band and the design says ±0.5 K. The 28 override intervals are counted apart.

The logged temperature is the result of the BAS calls. If the design sequence had been in charge, the room would have followed another path. The replay shows different decisions, not saved energy.

**Plant replay.** The twin gets the setpoint that was really in effect, overrides included, and the same weather. Now the control difference is out of the way and the plant can be compared. If the twin cannot take a logged command, the result is marked *supervisory only* and no heat or power is compared.

## Check the data before the equipment

| Check for each 4 h window | If it fails |
| --- | --- |
| Is the stored heat at the start known? | The first 12 h are not judged. The floor was cold and the log does not say so |
| Is every value there? | The window is invalid. A gap is never filled with zero |
| Do measurements and commands share a clock? | All windows are invalid |
| Is the weather the same? | The window is invalid |
| Does flow × specific heat × temperature difference agree with the heat meter within 10%? | The window is invalid. It is checked only at steady flow |

"No load" means that the heat pump did not run long enough at steady flow to check the meter.

The script then adds three known faults to the log, one at a time: a clock 30 minutes late, a flow signal that is missing for 6 h and a supply sensor that reads 1 K high after hour 48. Each one is reported as a data problem in the right windows.

## A small correction, tested on other days

Two numbers are fitted on hours 12 to 48: a room temperature offset and a heat gain. They are accepted only if they stay inside fixed limits and reduce both errors on hours 48 to 96. The prior stays in the report, so you can go back. The twin itself does not change.

The fit finds −0.15 K and 0.974. The errors that were put in were −0.15 K and 0.96 ([`synthetic_truth.json`](data/synthetic_truth.json), which `replay.py` never reads). The heat gain is not exact: the BAS acts every 5 minutes and the log only has every third setpoint. On a real site there is no truth file, and the correction does not tell you whether the sensor, the meter or the equipment is off.

## Why capacity stays inconclusive

The log has two hours in a row at full compressor speed. A capacity verdict also needs a calibrated heat meter, defrost and lockout status, and rated conditions. They are missing, so the report lists them and stops. A thermostat call, a warmer room or floor heat alone would not be enough either.

## Before anyone uses this on a real site

- Get permission, and remove names, addresses, dates and tags before a log leaves the site. Do not commit it here.
- Work offline from an export. Read-only shadow points come next, if at all.
- A live test is a different job. It needs written site authorization, named equipment, working interlocks, commands that expire, a manual abort and a verified release.
- Never write a setpoint or retune a loop because of a residual.

Lesson 10 tests lost communication, a restarted worker, a second operator and release, but [on simulators only](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/README.md#what-the-hook-promises).

## Record the data again

~~~bash
# BOPTEST Docker from Lesson 9, the FMU from Lesson 2 and FMPy
python labs/tutorial12/record_benchmark.py --url http://127.0.0.1:5000
python labs/tutorial12/replay.py --publish
~~~
