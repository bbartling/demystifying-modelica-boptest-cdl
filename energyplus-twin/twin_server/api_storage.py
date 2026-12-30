"""Routes for the room that traces and forecasts take. create_app() in api.py adds them. Nothing here deletes without a plan, its hash and a typed confirmation."""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import forecast, retention
from .body import RequestBody

LINK = re.compile(r"/api/(forecast|trace)s/([0-9a-fA-F-]{36})(?:/|$)")
READING = ("GET /api/storage says how full the store is and when it will be. Nothing is deleted by itself and the default policy keeps everything. To make room a person sets a policy, exports forecasts, makes the second copy on another disk, "
           "looks at the plan and applies it with its hash. An agent may report and export; do not set a policy or apply a plan without being told so by a person.")


class PolicyBody(RequestBody):
    expected_version: int = Field(ge=0, description="The version that GET showed, so that nobody overwrites what they did not see")
    keep: Literal["everything", "recent"]
    older_than_days: Optional[int] = Field(None, ge=1, le=36500, description="With recent: a plan may list what had no new minute for this long")
    keep_newest: int = Field(0, ge=0, le=100000, description="With recent: this many of the newest forecasts stay whatever their age")


class ExportBody(RequestBody):
    forecast_ids: list[uuid.UUID] = Field(min_length=1, max_length=retention.MOST_IN_ONE)


class CopyBody(RequestBody):
    where: str = Field(min_length=3, max_length=200, description="Where the second copy lies, in words: 'USB disk in the office'. Kept in the receipt")


class ApplyBody(RequestBody):
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: str = Field(max_length=100, description="The text that the plan gives as confirm")


class ArchivedLinks:
    """A link to something that was archived answers 410 and names the archive. It only replaces a 404, so whoever may not read learns nothing."""

    def __init__(self, app, keeper: retention.Keeper):
        self.app, self.keeper = app, keeper

    async def __call__(self, scope, receive, send):
        match = LINK.match(scope["path"]) if scope["type"] == "http" else None
        if not match:
            return await self.app(scope, receive, send)
        replaced = False

        async def answer(message):
            nonlocal replaced
            if message["type"] == "http.response.start" and message["status"] == 404:
                try:
                    gone = await run_in_threadpool(self.keeper.tombstone, match[1], str(uuid.UUID(match[2])))
                except ValueError:
                    gone = None
                if gone:
                    replaced = True
                    body = json.dumps({"error": "archived", "detail": f"this {match[1]} was archived on {gone['archived_at'][:10]} in {gone['archive']['name']}; read it with 'python -m twin_server.retention read'", "tombstone": gone}).encode()
                    headers = [(k, v) for k, v in message["headers"] if k.lower() not in (b"content-length", b"content-type")]
                    await send({**message, "status": 410, "headers": [*headers, (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                    return await send({"type": "http.response.body", "body": body})
            if not replaced:
                await send(message)
        await self.app(scope, receive, answer)


def add_routes(app: FastAPI, repo: Any, revisions: Any, fail: Any, may_propose: Any, may_reset: Any, folder: Path | None = None) -> retention.Keeper:
    keeper = retention.Keeper(repo, revisions, folder)
    app.add_middleware(ArchivedLinks, keeper=keeper)

    def told(work: Any) -> Any:
        try:
            return work()
        except KeyError as exc:
            raise fail(404, "not found", str(exc.args[0])) from exc
        except (retention.Refused, retention.Damaged) as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc
        except (forecast.Overfull, retention.Partly) as exc:
            raise fail(507, "storage full" if isinstance(exc, forecast.Overfull) else "stopped", str(exc)) from exc

    @app.get("/api/storage", tags=["storage"])
    def storage():
        """Bytes and rows of each kind, the limit, the free disk, the growth measured from the stored rows, and the day on which the limit is reached if that goes on."""
        return keeper.report()

    @app.get("/api/storage/policy", tags=["storage"])
    def read_policy():
        """What a cleanup plan may list. The default keeps everything. A policy never deletes anything itself."""
        return {**keeper.policy(), "history": keeper.policies()}

    @app.put("/api/storage/policy", tags=["storage"])
    def write_policy(body: PolicyBody, caller: Any = may_reset):
        """Store a new version of the policy. Earlier versions stay."""
        return told(lambda: keeper.set_policy(body.expected_version, body.keep, body.older_than_days, body.keep_newest, caller.name if caller else "no token"))

    @app.post("/api/storage/export", tags=["storage"], status_code=201, dependencies=[may_propose])
    def export(body: ExportBody):
        """Write forecasts with recording, model, weather, minutes and attempts to an archive in the archive folder, and read it again. Nothing is deleted."""
        return told(lambda: keeper.export([str(i) for i in body.forecast_ids]))

    @app.get("/api/storage/archives", tags=["storage"])
    def archives():
        """Archives that were written, whether their files are still there, and what was removed after it was archived."""
        return {"archives": keeper.archives(), "archived": keeper.tombstones()}

    @app.post("/api/storage/archives/{archive_id}/verify", tags=["storage"], dependencies=[may_propose])
    def verify_archive(archive_id: uuid.UUID):
        """Read an archive again: every byte, every entry and every chain."""
        row = next((a for a in keeper.archives() if a["archive_id"] == str(archive_id)), None)
        if row is None:
            raise fail(404, "not found", "no such archive")

        def work() -> dict:
            seen = retention.verify(keeper.folder / row["name"])
            if seen["sha256"] != row["sha256"]:
                raise retention.Damaged(f"{row['name']} is another archive than the one that was written")
            return seen
        return told(work)

    @app.post("/api/storage/archives/{archive_id}/copy", tags=["storage"], status_code=201)
    def copy_archive(archive_id: uuid.UUID, body: CopyBody, caller: Any = may_propose):
        """Copy an archive to TWIN_ARCHIVE_COPY_DIR on another disk, read it there, and restore it into a new database for a test. Without this a plan lists nothing."""
        return told(lambda: keeper.copy_archive(str(archive_id), body.where, caller.name if caller else "no token"))

    @app.post("/api/storage/cleanup/plan", tags=["storage"], dependencies=[may_propose])
    def plan():
        """A dry run: exactly what would go, the bytes, what stays and why, and the hash that apply needs."""
        return told(keeper.plan)

    @app.post("/api/storage/cleanup/apply", tags=["storage"])
    def apply(body: ApplyBody, caller: Any = may_reset):
        """Delete what the plan with this hash lists. Refused when anything changed, an archive does not verify, or a forecast waits or runs. Links then answer 410 and name the archive."""
        return told(lambda: keeper.apply(body.plan_hash, body.confirm, caller.name if caller else "no token"))

    return keeper
