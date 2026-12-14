# Lesson 6 — Study the generated deployment code

[Course home](../../README.md) | [Previous: Lesson 5](../tutorial05/README.md) | [Next: Lesson 7](../tutorial07/README.md)

**Purpose.** Walk the end-to-end pipeline from CDL through the graph JSONL to the Niagara wire sheet and Normal Framework JavaScript hook. You already built these files in Lesson 4; here you learn what to open in Workbench and how the hook maps points.

**Prerequisites.** Lesson 4 passed (`labs/tutorial04/results/` populated).

**Run (Windows).**

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py
~~~

**Run (Linux/macOS).**

~~~bash
python labs/tutorial06/run_all.py
~~~

**Expected output.** A short listing of graph edges, link counts in the `.bog`, and `PASS: Lesson 6 complete`.

**What to look at.** `labs/tutorial04/results/HeatingThermostat.bog`, `wire_sheet.json`, `normal_hook.js`, and the tracked `labs/tutorial04/normal_hook.js`. Match each CDL port name to a BACnet-style tag in your head before you deploy to a live site.

**Next.** [Lesson 7 — Scalability](../tutorial07/README.md).