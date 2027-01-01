"""Prove on real containers that model revisions outlive a container. Standard library and the docker command only.

  python energyplus-twin/examples/persistence_check.py energyplus-twin:0.4

It makes its own containers and volumes with a random name, on a free loopback port, and removes only those. It never
touches a Compose project or a server that is already running.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid


def docker(*args: str, ok: bool = True) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    if ok and done.returncode:
        raise SystemExit(f"FAIL: docker {' '.join(args)}\n{done.stdout}{done.stderr}")
    return done.stdout + ("" if ok else done.stderr)


class Twin:
    """One disposable container on one disposable volume."""

    def __init__(self, image: str, volume: str):
        self.name = f"twin-check-{uuid.uuid4().hex[:12]}"
        docker("run", "-d", "--name", self.name, "-p", "127.0.0.1::5010", "-v", f"{volume}:/data", image)
        self.base = "http://" + docker("port", self.name, "5010/tcp").split()[0]
        for _ in range(60):
            try:
                self.health = json.loads(self.call("/health"))
                return
            except OSError:
                time.sleep(0.5)
        raise SystemExit("FAIL: no healthy answer\n" + docker("logs", self.name, ok=False))

    def call(self, path: str, body: dict | None = None, headers: dict | None = None) -> str:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return answer.read().decode()

    def refused(self, path: str, body: dict, headers: dict | None = None) -> int:
        try:
            self.call(path, body, headers)
        except urllib.error.HTTPError as exc:
            return exc.code
        return 200

    def history(self) -> dict:
        return json.loads(self.call("/api/model/history"))

    def simulate(self, minutes: int = 10) -> dict:
        run = json.loads(self.call("/api/runs", {"clock_mode": "batch", "duration_s": 60 * minutes, "config": {"start_at": "01-15"}}))["run_id"]
        for _ in range(240):
            doc = json.loads(self.call(f"/api/runs/{run}"))
            if doc["finished"] or doc["status"] == "failed":
                break
            time.sleep(0.25)
        check(doc["step_index"] == minutes and not doc["error_text"], f"EnergyPlus ran {minutes} minutes on model {doc['model_version_id']}")
        return doc

    def cli(self, *args: str, ok: bool = True) -> str:
        return docker("exec", self.name, "python", "-m", "twin_server.cli", *args, ok=ok)

    def remove(self) -> None:
        docker("rm", "-f", self.name)


# Replaces the model store, then stops as if someone pressed Ctrl-C before the run database followed.
INTERRUPT = """
import pathlib
from twin_server import recovery
real = recovery.os.replace
def replace(a, b):
    if str(b) == "/data/twin.db":
        raise KeyboardInterrupt
    return real(a, b)
recovery.os.replace = replace
recovery.restore(*map(pathlib.Path, ("/data/pair", "/data/models.db", "/data/twin.db")), replace=True)
"""


def check(ok: bool, what: str) -> None:
    print("ok  " if ok else "FAIL", what)
    if not ok:
        raise SystemExit(1)


def main() -> int:
    image = sys.argv[1] if len(sys.argv) > 1 else "energyplus-twin:0.4"
    mark = uuid.uuid4().hex[:12]
    volumes = [f"twin-check-{mark}-{n}" for n in ("a", "b", "small")]
    twins: list[Twin] = []

    def start(volume: str) -> Twin:
        twins.append(Twin(image, volume))
        return twins[-1]

    try:
        for volume in volumes[:2]:
            docker("volume", "create", volume)
        docker("volume", "create", "--driver", "local", "--opt", "type=tmpfs", "--opt", "device=tmpfs", "--opt", "o=size=1m,mode=1777", volumes[2])

        one = start(volumes[0])
        scored = one.call("/api/model/idf")
        first = one.history()
        one.cli("model-backup", "/data/before-edits.db")
        check(first["active_sha256"] == one.health["calibrated_sha256"], f"an empty volume starts with the scored model {first['active_version_id']}")
        edits = [scored + f"\n! persistence check edit {n}\n" for n in (1, 2)]
        answers = [json.loads(one.call("/api/model/apply", {"idf": text, "note": "persistence check"})) for text in edits]
        check([a["revision"] for a in answers] == [2, 3], "two edits published: " + ", ".join(a["version_id"] for a in answers))
        check(one.refused("/api/model/apply", {"idf": scored + "\n! late\n"}, {"If-Match-Version": first["active_token"]}) == 412, "an edit based on revision 1 is refused")
        ran = one.simulate()
        before = one.history()
        docker("kill", "--signal", "KILL", one.name)
        one.remove()

        two = start(volumes[0])
        check(two.history() == before, "a new container on the same volume has the same history")
        check(two.call("/api/model/idf") == edits[1], f"and the exact active text {before['active_sha256'][:12]}")
        check(json.loads(two.call(f"/api/runs/{ran['run_id']}"))["model_sha256"] == answers[1]["sha256"], "the earlier run still names its model")
        model_id = json.loads(two.call("/api/models"))[0]["model_id"]
        check(two.call(f"/api/models/{model_id}/artifact") == scored, "the scored original is still available")
        writable = docker("exec", two.name, "sh", "-c", "test -w model/house.idf && echo yes || echo no").strip()
        check(writable == "no", "the server cannot write the bundled original")
        back = json.loads(two.call("/api/model/revert", {"version_id": "baseline"}))
        check(back["matches_calibrated_sha256"] and two.simulate()["model_sha256"] == two.health["calibrated_sha256"], "reverted to the scored model")

        other = start(volumes[1])
        check(len(other.history()["versions"]) == 1, "a second empty volume sees none of it")
        two_token = two.history()["active_token"]
        two.cli("model-backup", "/data/pair", "--with-runs")
        check("stop the server" in two.cli("model-restore", "/data/pair", "--replace", ok=False), "a restore under a running server is refused")
        docker("exec", two.name, "rm", "/data/models.db")
        docker("restart", two.name)
        time.sleep(4)
        check("is missing" in docker("logs", two.name, ok=False), "a lost store stops the server; the bundled model does not replace it")
        two.remove()
        restore = ("run", "--rm", "-v", f"{volumes[0]}:/data", image, "python", "-m", "twin_server.cli", "model-restore")
        refused = docker(*restore, "/data/before-edits.db", "--replace", ok=False)
        check(ran["run_id"] in refused, "a backup without the model of a stored run is refused, and names the run")
        inside = ("run", "--rm", "-v", f"{volumes[0]}:/data", image)
        stopped = docker(*inside, "python", "-c", INTERRUPT, ok=False)
        check("KeyboardInterrupt" in stopped, "a restore is interrupted between the two files")
        late = docker(*inside, "python", "-c", "import twin_server.api as a; a.app", ok=False)
        check("was interrupted" in late, "the server refuses to start on the mixed files")
        docker(*restore, "--abort", "--dry-run")
        docker(*restore, "--abort")
        check(docker(*inside, "ls", "/data").split().count("models.db") == 0, "abort puts back the state from before, here a missing store")
        docker(*inside, "python", "-c", INTERRUPT, ok=False)
        docker(*inside, "sh", "-c", "rm /data/twin.db.incoming-* && echo changed >> /data/twin.db")
        stuck = [docker(*restore, option, ok=False) for option in ("--resume", "--abort")]
        check("is missing" in stuck[0] and "neither the old nor the new" in stuck[1], "a damaged restore is neither completed nor taken back")
        docker(*restore, "/data/pair", "--set-aside")
        moved = docker(*inside, "sh", "-c", "ls /data/set-aside-*").split()
        check({"twin.db", "models.db", "models.db.restoring"} <= set(moved), "setting everything aside keeps every file and restores the pair")
        # As root, which is easy to do by accident. The files must still belong to the server's user.
        docker("run", "--rm", "--user", "root", "-v", f"{volumes[0]}:/data", image, "python", "-m", "twin_server.cli", "model-restore", "/data/pair", "--replace")
        three = start(volumes[0])
        check(len(three.history()["publications"]) == 4, "the paired backup brings back every revision")
        check(three.history()["active_token"] != two_token, "and ends the tokens from before it")
        check(json.loads(three.cli("model-status"))["pinned_runs"] == 2, "and both stored runs keep their models")

        small = start(volumes[2])
        kept = small.history()["active_sha256"]
        check(small.refused("/api/model/apply", {"idf": scored + "! fill\n" * 300_000}) == 503, "a full disk refuses the edit")
        check(small.history()["active_sha256"] == kept, "and leaves the active model in place")
        print("PASS")
        return 0
    finally:
        for twin in twins:
            docker("rm", "-f", twin.name, ok=False)
        for volume in volumes:
            docker("volume", "rm", volume, ok=False)


if __name__ == "__main__":
    raise SystemExit(main())
