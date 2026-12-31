# Live sources, read only

`twin_server/inbox.py` takes readings from a source that keeps delivering and feeds them to the one-minute forecast. It writes nothing
to a building. No real system was connected: both sources here are made.

A source has a `header`, as a trace has, and one call:

    poll(after_cursor, limit) -> {"readings": [...], "cursor": ..., "more": bool, "source_time": ... or None}

| File | What it stands for |
| --- | --- |
| `http_double.py` | A history API of an example framework on 127.0.0.1: GET only, page tokens, millisecond times, device units, status words |
| `csv_folder.py` | A folder of CSV files that grows. Files are written one after another in name order; only the newest grows. A half line in a file that is no longer the newest is skipped |

    from twin_server import inbox
    box = inbox.Inbox(Path("readings.db"), source.header)
    for decision, readings in inbox.follow(source, box):
        ...

For forecasts, give `inbox.LiveForecaster` an `inbox.Follower(source, box)` as its source.

## What the Inbox keeps

- One SQLite file. Readings, refused rows, cursors, notes and decisions are only added; triggers forbid change and deletion.
  Each entry carries the hash of the one before it, and `verify()` checks them. Anybody who can write the file can rewrite the whole
  chain. Keep `head()` elsewhere and give it to `verify()` to notice a rewritten or cut-off end.
- A page and its cursor are committed together.
- `receipt_kind` is `source`, `observed` (seen by this process then) or `assumed` (the event time; for loading history).
- A reading with an impossible clock is kept and marked. One that claims to have arrived before it happened is never used, as in a trace file.
- A local time without offset needs the time zone of the header. A time that did not exist, or happened twice without `fold`, is refused.
- Limits: rows and bytes per poll, readings and bytes per file. Beyond them nothing of the page is kept and an error says why.
  Nothing is thinned or removed to make room: start a new inbox.

## Time

The loop reads the source 5 s before each minute and again at the minute, then decides with what the Inbox holds and records
`issued_at_wall`. Later than 60 s the minute is `missed` and stays so; a forecast step for it is withheld. A reading without a receipt
time that is taken in at or after the minute counts for the next one.

## What the tests show (`tests/test_live_sources.py`)

- A file, the framework double and the CSV folder with the same made readings give the same forecast records and hash chain, with the
  test double for the building and, where EnergyPlus 26.1 is installed, with a short EnergyPlus run.
- A crash at each write step, raised or by ending the process, neither loses nor doubles a reading.
- Two processes read while one writes.

## What they do not show

- Nothing about a real building system, its API, its time stamps, its load or its failures.
- The clock is injected: real waiting, a clock that the computer sets back, and drift were not tried.
- Power loss and a full disk were not tried. Runs over several days were not tried.
- The service has no route for this; the API and the viewer do not use it.
- The plan of a forecast (which points exist and can be bound) is made from the header and what is known when it starts.
