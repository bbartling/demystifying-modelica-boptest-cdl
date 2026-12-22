"""Lesson 10 functional performance test (FPT) of the CDL thermostat through the Normal Framework API.

  NF_URL=http://<bosspi>:8090 python fpt.py --boptest http://<windows-lan-ip>:5000

The script only calls Normal Framework (/api/v1/apps/boptest-twin/hooks/...). NF's hook calls BOPTEST.
Each check is PASS, FAIL or INCONCLUSIVE (the evidence cannot support either answer):
  1  NF hook starts a BOPTEST 0.9 session on the peak heating day
  2  every applied thermostat call matches an independent replay, and the payload matches the call
  3  setpoint step: the CDL run ends warmer than a setback run at the same model time
  4a release: requested, then applied on the next successful advance with _activate = 0
  4b effective setpoint at the overwrite block output matches a matched native run after release
  4c physical recovery: floor heat comes back and the zone returns towards the native run
  5  NF points match the sample by UUID, value, quality and timestamp, read independently of the hook
  6  BOPTEST KPI discomfort and energy are finite numbers
  7  every BOPTEST session created by this test is confirmed stopped
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tutorial09"))
from cdl_thermostat import HeatingThermostat  # noqa: E402

APP = "boptest-twin"
RESULTS = HERE / "results"
FINAL_STATES = ("STATE_SUCCESS", "STATE_FAILED", "STATE_ABORTED")
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
BATCH = 8                 # intervals per hook run; every interval is still recorded
SETTLE_S = 4 * 3600.0     # radiant floor lag: do not judge recovery earlier than this
MIN_GAP_K = 0.5           # setback must have moved the zone at least this far before recovery can be judged
REQUIRED_POINTS = ("bop_zone_temp_c", "bop_outdoor_temp_c", "bop_supply_water_c", "bop_hp_power_w",
                   "bop_floor_heat_w", "bop_setpoint_c", "bop_override_active", "bop_baseline_setpoint_c",
                   "bop_cdl_heating", "bop_cdl_cooling", "bop_next_heating", "bop_next_cooling",
                   "bop_heat_setpoint_c", "bop_mode", "bop_sim_time_h", "bop_running")


class HookFailed(RuntimeError):
    """The hook run finished and reported a failure."""


class HookOutcomeUnknown(RuntimeError):
    """The hook run may or may not have acted. It is never triggered again blindly."""


def finite_number(value) -> bool:
    """True for a real, finite number. NaN, infinity and Python booleans are not measurements."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def whole_steps(hours: float, step_s: float) -> int:
    """Number of communication steps in the duration; it has to be a positive whole number."""
    if not finite_number(hours) or hours <= 0:
        raise ValueError(f"duration must be more than zero hours, got {hours}")
    if not finite_number(step_s) or step_s <= 0:
        raise ValueError(f"communication step must be more than zero seconds, got {step_s}")
    steps = hours * 3600.0 / step_s
    if abs(steps - round(steps)) > 1e-6 or round(steps) < 1:
        raise ValueError(f"{hours} h is not a whole number of {step_s:g} s steps")
    return int(round(steps))


def parse_ts(text) -> float | None:
    try:
        # fromisoformat before Python 3.11 takes neither Z nor 1-9 digit fractions
        head, _, rest = str(text).replace("Z", "+00:00").partition(".")
        if rest:
            digits = "".join(ch for ch in rest.split("+")[0].split("-")[0])
            head = f"{head}.{(digits + '000000')[:6]}{rest[len(digits):]}"
        return datetime.fromisoformat(head).timestamp()
    except ValueError:
        return None


def auth_header() -> str:
    """Same environment variables as deploy_nf.py. Values are never printed."""
    token, user, password = (os.environ.get(k, "") for k in ("NF_TOKEN", "NF_USER", "NF_PASS"))
    if token:
        return "Bearer " + token
    if user and password:
        return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    return ""


class NF:
    def __init__(self, url: str, poll_s: float = 1.0):
        self.url = url.rstrip("/")
        self.auth = auth_header()
        self.poll_s = poll_s
        self.test_double = False

    def call(self, method: str, path: str, body=None):
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.auth:
            headers["Authorization"] = self.auth
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=120) as resp:
            self.test_double = self.test_double or resp.headers.get("X-Test-Double") is not None
            raw = resp.read().decode()
            return json.loads(raw) if raw.strip() else {}

    def pages(self, path: str, key: str, size: int, limit: int = 50):
        """Yield items over all pages. Stops on a short page or when the server ignores the offset."""
        first = None
        for n in range(limit):
            sep = "&" if "?" in path else "?"
            items = self.call("GET", f"{path}{sep}page_size={size}&page_offset={n * size}").get(key) or []
            if n and items and items[0] == first:
                return
            first = items[0] if items and not n else first
            yield from items
            if len(items) < size:
                return

    def find_run(self, pid: str, request_id: str) -> dict | None:
        """The run this script started: same pid, or our request id inside its result. Never just the newest run."""
        for run in self.pages(f"/api/v1/apps/{APP}/hooks/{APP}/runs?include_results=true", "runs", 25, limit=8):
            if pid:
                if str(run.get("pid", "")) == pid:
                    return run
            elif request_id in json.dumps([run.get("results"), run.get("result"), run.get("error")]):
                return run
        return None

    def hook(self, args: dict, timeout_s: float = 900) -> dict:
        """Trigger the hook once and wait for the result of exactly that run."""
        request_id = uuid.uuid4().hex
        body = {k: str(v) for k, v in args.items()} | {"request_id": request_id}
        try:
            trig = self.call("POST", f"/api/v1/apps/{APP}/hooks/{APP}", body)
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise HookFailed(f"hook {args}: trigger refused, HTTP {exc.code}") from exc
            trig = {}  # the hook may be running; look for our request id
        except (urllib.error.URLError, TimeoutError, OSError):
            trig = {}
        pid = str((trig or {}).get("pid") or "")
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                run = self.find_run(pid, request_id)
            except (urllib.error.URLError, TimeoutError, OSError):
                run = None
            if run and run.get("state") in FINAL_STATES:
                result = run.get("results", run.get("result"))
                if run["state"] != "STATE_SUCCESS":
                    raise HookFailed(f"hook {args} {run['state']}: {result or run.get('error')}")
                result = json.loads(result) if isinstance(result, str) else (result or {})
                if result.get("request_id") not in (None, request_id):
                    raise HookOutcomeUnknown(f"hook {args}: run {pid} answered another request")
                return result
            if time.monotonic() > deadline:
                raise HookOutcomeUnknown(f"hook {args}: no finished run with pid={pid or 'missing'} request_id={request_id}")
            time.sleep(self.poll_s)

    def points(self) -> dict:
        """Read point values straight from NF, keyed by UUID. This never triggers the hook."""
        found = {}
        for p in self.pages("/api/v1/point/points?layer=automation", "points", 200):
            lv = p.get("latestValue") or {}
            value = next((float(lv[k]) for k in ("double", "real", "int", "value") if finite_number(lv.get(k))), None)
            found[str(p.get("uuid"))] = {"name": str(p.get("name")), "value": value, "ts": lv.get("ts"),
                                         "quality": lv.get("quality", p.get("quality"))}
        return found


class Report:
    def __init__(self):
        self.checks = []

    def check(self, name: str, verdict, detail: str) -> None:
        verdict = verdict if isinstance(verdict, str) else (PASS if verdict else FAIL)
        self.checks.append({"check": name, "result": verdict, "detail": detail})
        print(f"{verdict}: {name} - {detail}", flush=True)

    @property
    def verdict(self) -> str:
        results = [c["result"] for c in self.checks]
        if not results or FAIL in results:
            return FAIL
        return INCONCLUSIVE if INCONCLUSIVE in results else PASS

    @property
    def ok(self) -> bool:
        return self.verdict == PASS


# --- Evidence rules (pure functions, unit tested without a plant) ---------------------------------
def check_commands(intervals: list[dict]) -> tuple[str, str]:
    """Replay every interval through the independent Python port and compare call, payload and next decision."""
    if not intervals:
        return FAIL, "no intervals recorded"
    stat = HeatingThermostat()
    problems, heating = [], 0
    for i, r in enumerate(intervals):
        heat, cool = stat.step(r["heat_sp_c"], r["cool_sp_c"], r["input_temp_k"] - 273.15)
        call = r["applied_call"]
        if (call["heating"], call["cooling"]) != (heat, cool):
            problems.append(f"interval {r['index']}: call {call} at {r['input_temp_c']} C, replay heating={heat} cooling={cool}")
        want = {"oveTSet_u": round(273.15 + (r["heat_sp_c"] if heat else 16.0), 2), "oveTSet_activate": 1}
        if r["mode"] != "cdl" or r["actual_override_payload"] != want:
            problems.append(f"interval {r['index']}: mode {r['mode']} payload {r['actual_override_payload']}, expected {want}")
        if i and intervals[i - 1]["next_call"]["heating"] != call["heating"]:
            problems.append(f"interval {r['index']}: applied call differs from the decision announced before it")
        heating += heat
    if problems:
        return FAIL, problems[0]
    if not heating or heating == len(intervals):
        return INCONCLUSIVE, f"no switch in {len(intervals)} intervals; the thermostat was not exercised"
    return PASS, f"{len(intervals)} intervals replayed, {heating} with heating applied"


def check_release(release: dict | None) -> tuple[str, str]:
    r = release or {}
    if not r.get("requested"):
        return FAIL, "release was not requested"
    if not r.get("override_was_active"):
        return FAIL, "nothing was released: the overwrite was not active before the request"
    if r.get("returned_activate") is None:
        return INCONCLUSIVE if r.get("applied_end_s") else FAIL, "no activation readback after the request"
    if not r.get("applied"):
        return FAIL, f"BOPTEST still reports activate={r['returned_activate']}"
    return PASS, f"requested at t={r['requested_at_s']:.0f} s, applied {r['applied_start_s']:.0f}-{r['applied_end_s']:.0f} s, returned activate=0"


def align(run: list[dict], native: list[dict]) -> list[tuple[dict, dict]]:
    """Pair two runs by model time."""
    by_time = {round(r["end_time_s"], 3): r for r in native}
    return [(r, by_time[round(r["end_time_s"], 3)]) for r in run if round(r["end_time_s"], 3) in by_time]


def check_effective_setpoint(released: list[dict], native: list[dict]) -> tuple[str, str]:
    """Overwrite block output (oveTSet_u) against the native run; reaTSetHea_y is not used as evidence."""
    pairs = align(released, native)
    values = [(a["result"].get("bop_setpoint_c"), b["result"].get("bop_setpoint_c")) for a, b in pairs]
    if not pairs or len(pairs) != len(released) or any(not finite_number(x) or not finite_number(y) for x, y in values):
        return INCONCLUSIVE, "no independent effective setpoint for every matched interval"
    worst = max(abs(x - y) for x, y in values)
    return (PASS if worst <= 0.05 else FAIL), \
        f"{len(pairs)} matched intervals, last {values[-1][0]:.2f} C vs native {values[-1][1]:.2f} C, largest difference {worst:.2f} K"


def check_recovery(held: list[dict], released: list[dict], native: list[dict], settle_s: float = SETTLE_S) -> tuple[str, str]:
    """Did the plant recover? Uses floor heat and zone temperature against a native run at the same model times."""
    start = align(held[-1:], native)
    pairs = align(released, native)
    if not start or not pairs or len(pairs) != len(released):
        return INCONCLUSIVE, "no matched native run"
    needed = [r["result"].get(k) for pair in start + pairs for r in pair for k in ("bop_zone_temp_c", "bop_floor_heat_w")]
    needed += [r["result"].get("bop_floor_heat_w") for r in held]
    if not all(finite_number(v) for v in needed):
        return INCONCLUSIVE, "zone temperature or floor heat readback is missing"
    gap = lambda pair: pair[1]["result"]["bop_zone_temp_c"] - pair[0]["result"]["bop_zone_temp_c"]
    gap0, gap1 = gap(start[0]), gap(pairs[-1])
    hours = (released[-1]["end_time_s"] - held[-1]["end_time_s"]) / 3600
    heat = lambda rows: sum(r["result"]["bop_floor_heat_w"] for r in rows) / len(rows)
    q0, q1 = heat(held), heat(released)
    detail = (f"zone was {gap0:.2f} K below native at release and {gap1:.2f} K after {hours:g} h; "
              f"mean floor heat {q0:.0f} W held, {q1:.0f} W released")
    if gap0 < MIN_GAP_K:
        return INCONCLUSIVE, detail + "; the setback did not move the zone enough"
    if hours * 3600 < settle_s:
        return INCONCLUSIVE, detail + f"; shorter than the {settle_s / 3600:g} h floor settling time"
    if q1 <= q0 + 100.0:
        return FAIL, detail + "; floor heat did not come back"
    if abs(gap1) <= 0.5 * gap0:
        return PASS, detail
    return (INCONCLUSIVE if gap1 < gap0 - 0.1 else FAIL), detail + "; not recovered"


def verify_points(step: dict, nf_points: dict, required=REQUIRED_POINTS) -> dict[str, str]:
    """Compare one hook sample with an independent NF read. Returns the problems, keyed by label."""
    pub = step.get("publication") or {}
    problems = {}
    if not pub.get("complete") or not pub.get("sample_id_written"):
        problems["publication"] = f"state {pub.get('state', 'missing')}"
    acked = {a["label"]: a for a in pub.get("acknowledged", [])}
    want_ts = parse_ts(pub.get("ts"))
    expected = {**{k: v for k, v in step.get("points", {}).items() if v is not None}, "bop_seq": step.get("sample_id")}
    for label in required:
        if label not in expected:
            problems[label] = "no value in the hook result"
    for label, value in expected.items():
        unit = acked.get(label, {}).get("uuid")
        got = nf_points.get(str(unit)) if unit else None
        if got is None:
            problems[label] = "no acknowledged UUID" if not unit else f"UUID {unit} not found in NF"
        elif got["name"] != label:
            problems[label] = f"UUID {unit} is named {got['name']}"
        elif not finite_number(got["value"]) or not finite_number(value) or abs(got["value"] - value) > 1e-3:
            problems[label] = f"hook {value}, NF {got['value']}"
        elif got["quality"] not in (None, "", "good", "GOOD", "QUALITY_GOOD"):
            problems[label] = f"quality {got['quality']}"
        elif want_ts is None or parse_ts(got["ts"]) is None or abs(parse_ts(got["ts"]) - want_ts) > 0.002:
            problems[label] = f"timestamp {got['ts']} is not from sample {pub.get('ts')}"
    return problems


# --- Test run -------------------------------------------------------------------------------------
class OwnedSessions:
    """BOPTEST sessions created by this test, and only those."""

    def __init__(self, nf: NF, boptest_url: str):
        self.nf, self.url = nf, boptest_url
        self.owner = "fpt-" + uuid.uuid4().hex[:12]
        self.testid = None
        self.instance = None
        self.started = False
        self.confirmed = 0

    def _same_instance(self, out: dict) -> dict:
        if self.instance and out.get("instance_id") != self.instance:
            raise HookOutcomeUnknown("Normal Framework restarted the hook; its BOPTEST session state is lost")
        self.instance = out.get("instance_id")
        return out

    def start(self, **args) -> dict:
        if self.started:
            self.stop()
        self.started = True  # set first: a start that fails half way still needs cleanup
        out = self.nf.hook({"action": "start", "boptest_url": self.url, "owner": self.owner, **args})
        self.testid = out.get("testid")
        return self._same_instance(out)

    def do(self, action: str, **args) -> dict:
        return self._same_instance(self.nf.hook({"action": action, **args}))

    def steps(self, n: int) -> tuple[list[dict], dict]:
        """n intervals. A step whose outcome is unknown raises and is not repeated."""
        rows, last = [], {}
        while len(rows) < n:
            last = self.do("step", steps=min(BATCH, n - len(rows)))
            if not last.get("intervals"):
                raise HookFailed("step returned no interval records")
            rows += last["intervals"]
        return rows, last

    def stop(self, wait_s: float = 120.0) -> dict:
        """Stop our session. Waits while the hook is busy with an earlier action."""
        args = {"action": "stop", "owner": self.owner, "boptest_url": self.url}
        if self.testid:
            args["testid"] = self.testid
        deadline = time.monotonic() + wait_s
        while True:
            try:
                out = self.nf.hook(args, timeout_s=wait_s)
                break
            except HookFailed as exc:
                if "still running" not in str(exc) or time.monotonic() > deadline:
                    raise
                time.sleep(self.nf.poll_s)
        self.started, self.testid = False, None
        self.confirmed += 1
        return out


def fpt(nf: NF, boptest_url: str, hours: float = 6.0, recovery_hours: float = 6.0, trace: dict | None = None,
        rep: Report | None = None) -> Report:
    rep = Report() if rep is None else rep  # pass one in to keep the finished checks when this raises
    trace = {} if trace is None else trace
    whole_steps(hours, 60), whole_steps(recovery_hours, 60)  # reject nonsense before a session exists
    own = OwnedSessions(nf, boptest_url)
    failed = True
    try:
        _checks(own, rep, hours, recovery_hours, trace)
        failed = False
    finally:
        problem = None
        if own.started:
            try:
                own.stop()
            except Exception as exc:  # report it, but never hide the failure that brought us here
                problem = f"{type(exc).__name__}: {exc}"
        if problem or not failed:
            rep.check("7 BOPTEST sessions of this test confirmed stopped", problem is None,
                      problem or f"{own.confirmed} sessions stopped")
    return rep


def _checks(own: OwnedSessions, rep: Report, hours: float, recovery_hours: float, trace: dict) -> None:
    begin = own.start(mode="cdl", heat_sp_c=21)
    trace["test_double"] = bool(begin.get("test_double"))
    trace["instance_id"] = begin.get("instance_id")
    steps, more = whole_steps(hours, begin["step_s"]), whole_steps(recovery_hours, begin["step_s"])
    rep.check("1 NF hook starts BOPTEST session", begin.get("status") == "running" and bool(begin.get("testid")),
              f"testid={begin.get('testid')} t0={begin['points']['bop_sim_time_h']} h zone={begin['points']['bop_zone_temp_c']} C")
    cdl, _ = own.steps(steps)
    rep.check("2 applied CDL calls match independent replay", *check_commands(cdl))

    own.start(mode="setback", heat_sp_c=21)
    held, _ = own.steps(steps)
    same_time = cdl[-1]["end_time_s"] == held[-1]["end_time_s"]
    warm, cold = cdl[-1]["result"]["bop_zone_temp_c"], held[-1]["result"]["bop_zone_temp_c"]
    rep.check("3 setpoint step response", same_time and warm > cold + 1.0,
              f"after {hours:g} h at the same model time: CDL zone {warm:.2f} C vs setback zone {cold:.2f} C")
    own.do("release")
    released, after = own.steps(more)

    own.start(mode="baseline")
    native, last = own.steps(steps + more)
    points = own.nf.points()  # read before any other hook call
    trace.update(cdl=cdl, held=held, released=released, native=native)
    rep.check("4a release requested and applied", *check_release(after.get("release")))
    rep.check("4b effective setpoint equals matched native run", *check_effective_setpoint(released, native))
    rep.check("4c physical recovery towards native run", *check_recovery(held, released, native))

    problems = verify_points(last, points)
    rep.check("5 NF points match the sample (independent read)", not problems,
              f"problems: {problems}" if problems else
              f"{len(last['publication']['acknowledged'])} points of sample {last['sample_id']} match by UUID, value and timestamp")

    kpi = own.do("kpi").get("kpi") or {}
    rep.check("6 BOPTEST KPIs finite", all(finite_number(kpi.get(k)) for k in ("ener_tot", "tdis_tot")),
              f"native run KPI ener_tot={kpi.get('ener_tot')} kWh/m2 tdis_tot={kpi.get('tdis_tot')} Kh/zone")


def evidence_tier(nf_double: bool, plant_double: bool) -> str:
    """What the result is evidence for: mocked < docker < live_nf."""
    if plant_double:
        return "mocked"
    return "docker" if nf_double else "live_nf"


def write_report(rep: Report, nf: NF, trace: dict, error: str | None = None) -> dict:
    RESULTS.mkdir(exist_ok=True)
    out = {
        "verdict": "ERROR" if error else rep.verdict, "error": error,
        "evidence_tier": evidence_tier(nf.test_double, trace["test_double"]) if "test_double" in trace else "none",
        "normal_framework": "test double" if nf.test_double else "live",
        "boptest": {True: "test double", False: "BOPTEST service", None: "not reached"}[trace.get("test_double")],
        "checks": rep.checks,
    }
    (RESULTS / "fpt_report.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    (RESULTS / "fpt_trace.json").write_text(json.dumps(trace), encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nf", default=os.environ.get("NF_URL", "http://127.0.0.1:8090"))
    ap.add_argument("--boptest", default=os.environ.get("BOPTEST_URL", "http://127.0.0.1:5000"),
                    help="BOPTEST URL as reachable from Normal Framework")
    ap.add_argument("--hours", type=float, default=6.0, help="length of the CDL and setback runs")
    ap.add_argument("--recovery-hours", type=float, default=6.0, help="time watched after release")
    ap.add_argument("--poll", type=float, default=1.0, help="seconds between run history polls")
    args = ap.parse_args()
    try:
        whole_steps(args.hours, 60), whole_steps(args.recovery_hours, 60)
    except ValueError as exc:
        ap.error(str(exc))
    nf, rep, trace = NF(args.nf, args.poll), Report(), {}
    try:
        fpt(nf, args.boptest, args.hours, args.recovery_hours, trace, rep)
    except BaseException as exc:
        write_report(rep, nf, trace, f"{type(exc).__name__}: {exc}")
        print(f"ERROR: Lesson 10 FPT stopped: {type(exc).__name__}: {exc}", flush=True)
        if not isinstance(exc, Exception):
            raise
        return 1
    out = write_report(rep, nf, trace)
    n = sum(c["result"] == PASS for c in rep.checks)
    print(f"{rep.verdict}: Lesson 10 FPT {n}/{len(rep.checks)} checks passed; evidence tier {out['evidence_tier']} "
          f"(Normal Framework: {out['normal_framework']}, plant: {out['boptest']})")
    return {PASS: 0, FAIL: 1, INCONCLUSIVE: 3}[rep.verdict]


if __name__ == "__main__":
    sys.exit(main())
