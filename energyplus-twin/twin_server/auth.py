"""Who may do what. Without any token the server is open, which fits one computer; with tokens every change needs one.

TWIN_API_KEY       one key with every permission, as before
TWIN_TOKENS_FILE   JSON {"tokens": [{"name": "...", "role": "...", "sha256": "..."}]}; it holds hashes, never tokens
TWIN_PROTECT_READS 1: reading needs a token as well
Make a token with 'python -m twin_server.cli make-token <name> --role <role>'.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

# What each role adds to the one before it.
SCOPES = ("read", "run", "control", "propose", "publish", "reset")
ROLES = {
    "viewer": ("read",),
    "operator": ("read", "run", "control"),  # simulate and override simulated equipment
    "engineer": ("read", "run", "control", "propose"),  # also stage and test models; a fitting role for an AI agent
    "publisher": SCOPES,  # also change the active model and stop the runs of others
    "admin": SCOPES,
}
LOOPBACK = re.compile(r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?")


def public_name(host: str) -> bool:
    """A name that anybody can register and point at this computer (DNS rebinding), so an equal Origin proves nothing without a token.
    Addresses, names without a dot, as in Compose, and .local and .internal names are not of that kind."""
    name = host[1:].partition("]")[0] if host.startswith("[") else host.rsplit(":", 1)[0] if host.rpartition(":")[2].isdigit() else host
    name = name.lower().rstrip(".")
    try:
        ipaddress.ip_address(name)
        return False
    except ValueError:
        return "." in name and not name.endswith((".local", ".internal", ".localhost"))


class AuthError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


@dataclass(frozen=True)
class Caller:
    name: str
    role: str

    def may(self, scope: str) -> bool:
        return scope in ROLES[self.role]


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token(name: str, role: str) -> tuple[str, dict]:
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    token = "obt_" + secrets.token_urlsafe(32)
    return token, {"name": name, "role": role, "sha256": token_hash(token)}


class Gatekeeper:
    """Read once at the start, so a damaged or changed file can not open a running server."""

    def __init__(self, env: dict | None = None):
        env = os.environ if env is None else env
        self.entries: list[tuple[str, Caller]] = []
        key = (env.get("TWIN_API_KEY") or "").strip()
        if key:
            self.entries.append((token_hash(key), Caller("TWIN_API_KEY", "admin")))
        path = (env.get("TWIN_TOKENS_FILE") or "").strip()
        if path:
            self.entries += self._read(Path(path))
        self.protect_reads = (env.get("TWIN_PROTECT_READS") or "").strip().lower() in ("1", "true", "yes")
        if self.protect_reads and not self.entries:
            raise ValueError("TWIN_PROTECT_READS needs TWIN_API_KEY or TWIN_TOKENS_FILE")
        self.origins = [o.strip().rstrip("/") for o in (env.get("TWIN_CORS") or "").split(",") if o.strip()]

    @staticmethod
    def _read(path: Path) -> list[tuple[str, Caller]]:
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))["tokens"]
            out = []
            for row in rows:
                if row["role"] not in ROLES or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
                    raise ValueError(f"the entry {row.get('name')!r} has no valid role or sha256")
                out.append((row["sha256"], Caller(str(row["name"]), row["role"])))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"TWIN_TOKENS_FILE can not be used, so the server does not start: {type(exc).__name__}: {exc}") from exc
        if not out:
            raise ValueError("TWIN_TOKENS_FILE has no tokens, so the server does not start")
        return out

    @property
    def is_open(self) -> bool:
        return not self.entries

    def identify(self, authorization: str | None) -> Caller | None:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        given, found = token_hash(token.strip()), None
        for known, caller in self.entries:  # always the whole list, so the time says nothing about a match
            if hmac.compare_digest(given, known):
                found = found or caller
        return found

    def require(self, scope: str, authorization: str | None) -> Caller | None:
        if self.is_open or (scope == "read" and not self.protect_reads):
            return None
        caller = self.identify(authorization)
        if caller is None:
            raise AuthError(401, "this server needs a valid token: send Authorization: Bearer <token>")
        if not caller.may(scope):
            raise AuthError(403, f"the role {caller.role} may not do this; it needs the permission '{scope}'")
        return caller

    def origin_allowed(self, origin: str, host: str) -> bool:
        """A page of another site must not steer a server on the reader's own computer or network."""
        if "*" in self.origins or origin.rstrip("/") in self.origins or LOOPBACK.fullmatch(origin):
            return True
        if origin.partition("://")[2].lower() != host.lower() or not host:
            return False
        return not self.is_open or not public_name(host)

    def public(self) -> dict:
        return {"mode": "open" if self.is_open else "token", "reads": "token" if self.protect_reads else "open", "roles": {k: list(v) for k, v in ROLES.items()}}
