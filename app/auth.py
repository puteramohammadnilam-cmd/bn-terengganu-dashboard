"""
Stage-1 RBAC — file-based user store + role logic (no database).

Users live in ``app/users.json`` (committed to the private repo). Passwords are
hashed with PBKDF2-HMAC-SHA256 from the standard library — no extra dependency,
no C-extension, nothing to break the build.

The single ``ADMIN_USER`` / ``ADMIN_PASS`` env pair stays as a *break-glass*
super_admin: it always works even if ``users.json`` is empty or broken, so the
app can never be locked out and the Render boot guard still applies.

Adding a user: run ``scripts/make_user.py`` (hashes the password locally and
appends an entry), commit ``users.json``, redeploy. There is no live add-user
UI on this tier by design — that is the database-backed Stage 2.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
from typing import Optional

_USERS_PATH = Path(__file__).resolve().parent / "users.json"

# Role name -> privilege rank (higher rank can do everything a lower rank can).
ROLES: dict[str, int] = {"viewer": 0, "operator": 1, "super_admin": 2}

_PBKDF2_ITERATIONS = 200_000


def hash_password(password: str, *, salt: Optional[bytes] = None,
                  iterations: int = _PBKDF2_ITERATIONS) -> str:
    """Return a self-describing ``pbkdf2_sha256$iters$salt$hash`` string."""
    if salt is None:
        salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against a stored PBKDF2 string."""
    try:
        algo, iter_s, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iter_s))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# users.json is re-read on EVERY authenticated request now (live role/scope so
# deactivation and fence changes take effect immediately — see app.main). It is a
# tiny file, but cache it by mtime anyway so the per-request reads are free until
# the file actually changes (an admin edit + redeploy).
_USERS_CACHE: dict[str, object] = {"mtime": None, "data": None}


def load_users() -> dict[str, dict]:
    """Return ``{username: entry}``. A missing/invalid file means no file users
    (the env break-glass admin still works). Cached in memory until the file's
    mtime changes."""
    try:
        mtime = _USERS_PATH.stat().st_mtime_ns
    except OSError:
        mtime = None
    cached = _USERS_CACHE["data"]
    if cached is not None and _USERS_CACHE["mtime"] == mtime:
        return cached  # type: ignore[return-value]
    try:
        raw = json.loads(_USERS_PATH.read_text())
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for entry in raw if isinstance(raw, list) else []:
        name = str(entry.get("username", "")).strip()
        if name:
            out[name] = entry
    _USERS_CACHE["data"] = out
    _USERS_CACHE["mtime"] = mtime
    return out


def _env_admin() -> tuple[str, str]:
    return (os.environ.get("ADMIN_USER", "admin"),
            os.environ.get("ADMIN_PASS", "changeme"))


def authenticate(username: str, password: str) -> Optional[str]:
    """Return the role if the credentials are valid, else ``None``.

    File users are checked first, then the env break-glass admin (super_admin).
    """
    users = load_users()
    entry = users.get(username)
    if entry and entry.get("active", True) and verify_password(
            password, str(entry.get("password", ""))):
        role = entry.get("role", "viewer")
        return role if role in ROLES else "viewer"
    admin_user, admin_pass = _env_admin()
    if (secrets.compare_digest(username.encode(), admin_user.encode())
            and secrets.compare_digest(password.encode(), admin_pass.encode())):
        return "super_admin"
    return None


def role_for_user(username: str) -> Optional[str]:
    """Role for an already-authenticated username (no password check). Used to
    re-derive the role for older session cookies created before roles existed."""
    entry = load_users().get(username)
    if entry and entry.get("active", True):
        role = entry.get("role", "viewer")
        return role if role in ROLES else "viewer"
    if username == _env_admin()[0]:
        return "super_admin"
    return None


def has_at_least(role: Optional[str], minimum: str) -> bool:
    """True if ``role`` ranks at or above ``minimum``."""
    return role is not None and ROLES.get(role, -1) >= ROLES.get(minimum, 99)


def scope_for_user(username: str) -> str | dict[str, int]:
    """Data scope for an authenticated username — orthogonal to role.

    Returns ``"state"`` (sees all parliaments) or ``{"parl": N}`` (fenced to one
    parliament, e.g. a bahagian login). Defaults to ``"state"`` when the account
    has no ``scope`` (back-compat) or is the env break-glass admin (no file entry).
    """
    entry = load_users().get(username)
    if entry and entry.get("active", True):
        sc = entry.get("scope")
        if isinstance(sc, dict) and "parl" in sc:
            try:
                return {"parl": int(sc["parl"])}
            except (TypeError, ValueError):
                return "state"
    return "state"
