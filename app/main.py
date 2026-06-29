"""
Phase 3: Secure Remote Admin Portal
- FastAPI app with HTTP Basic auth (secrets.compare_digest)
- /admin GET + PUT against terengganu_dataset.json
- File lock prevents concurrent-write collisions
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response, status
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse)
from filelock import FileLock, Timeout
from starlette.middleware.sessions import SessionMiddleware

sys_path_add = str(Path(__file__).resolve().parent.parent / "scripts")
import sys as _sys
if sys_path_add not in _sys.path:
    _sys.path.insert(0, sys_path_add)
from validate_data import validate as run_validate  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def _resolve_data_path() -> Path:
    """Find master_dataset.json wherever it lives: explicit env override,
    a Render Secret File, or alongside the repo. First existing wins."""
    candidates = [
        os.environ.get("TRG_DATA_PATH"),
        "/etc/secrets/terengganu_dataset.json",
        str(ROOT / "terengganu_dataset.json"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return Path(c)
    # default (may not exist yet) — load_data() handles missing gracefully
    return ROOT / "terengganu_dataset.json"


DATA_PATH = _resolve_data_path()
# Co-locate the write lock with the data file so the lock and the file it guards
# always live on the same filesystem (matters when DATA_PATH is an env override
# or a Render Secret File, not the in-repo copy).
LOCK_PATH = DATA_PATH.parent / (DATA_PATH.name + ".lock")

ADMIN_USER = os.environ.get("ADMIN_USER", "puteramohdnilam")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "changeme")

# Fail closed in production: a real deploy must never run on the default
# password. Render sets the RENDER env var, so there we hard-refuse to boot.
# Locally we only warn (so dev/preview still runs without extra config).
# ALLOW_DEFAULT_ADMIN=1 force-allows the default anywhere.
_ALLOW_DEFAULT = os.environ.get("ALLOW_DEFAULT_ADMIN", "").lower() in ("1", "true", "yes")
_IS_PROD = bool(os.environ.get("RENDER"))
if ADMIN_PASS == "changeme" and not _ALLOW_DEFAULT:
    _msg = ("ADMIN_PASS is the default 'changeme' — set a strong ADMIN_PASS "
            "environment variable.")
    if _IS_PROD:
        raise RuntimeError("Refusing to start in production: " + _msg)
    import warnings
    warnings.warn("[INSECURE] " + _msg + " (allowed for local dev only)", stacklevel=2)

# Read-only deploy guard: when set, the dataset-write endpoint is disabled.
READONLY = os.environ.get("TRG_READONLY", "").lower() in ("1", "true", "yes")
AUDIT_LOG    = ROOT / "logs" / "admin_audit.log"
LOGIN_LOG      = ROOT / "logs" / "login_log.jsonl"
LOG_LOCK_PATH  = ROOT / "logs" / "login_log.jsonl.lock"
DATABASE_URL = os.environ.get("DATABASE_URL")  # Supabase Postgres — optional, fallback to JSONL


def _db_conn():
    """Return a psycopg2 connection or None if DATABASE_URL not set."""
    if not DATABASE_URL:
        return None
    try:
        import psycopg2
        return psycopg2.connect(DATABASE_URL, connect_timeout=5)
    except Exception:
        return None


def _db_ensure_table() -> None:
    """Create login_log table if it doesn't exist. Called once at startup."""
    conn = _db_conn()
    if not conn:
        return
    try:
        with conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS login_log (
                    id          SERIAL PRIMARY KEY,
                    ts          TIMESTAMPTZ NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'ok',
                    username    TEXT NOT NULL,
                    role        TEXT,
                    ip          TEXT,
                    browser     TEXT,
                    os          TEXT,
                    device      TEXT,
                    lang        TEXT,
                    ref         TEXT,
                    country     TEXT,
                    country_code TEXT,
                    city        TEXT,
                    region      TEXT,
                    isp         TEXT,
                    is_vpn      BOOLEAN DEFAULT FALSE,
                    tz          TEXT,
                    screen      TEXT,
                    connection  TEXT,
                    mem_gb      REAL,
                    cpu_cores   INTEGER,
                    touch       BOOLEAN,
                    lat         REAL,
                    lng         REAL,
                    geo_acc     INTEGER
                )
            """)
            # Add new columns if table existed before this version (cursor is still open here)
            for col, typedef in [("lat", "REAL"), ("lng", "REAL"), ("geo_acc", "INTEGER")]:
                try:
                    cur.execute(f"ALTER TABLE login_log ADD COLUMN IF NOT EXISTS {col} {typedef}")
                except Exception:
                    pass
    except Exception:
        pass
    finally:
        conn.close()


def _db_insert_login(entry: dict) -> None:
    """Insert one login entry into Supabase. Silently skips on error."""
    conn = _db_conn()
    if not conn:
        return
    try:
        with conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO login_log
                  (ts, status, username, role, ip, browser, os, device, lang, ref)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                entry.get("ts"), entry.get("status", "ok"),
                entry.get("user"), entry.get("role"),
                entry.get("ip"), entry.get("browser"),
                entry.get("os"), entry.get("device"),
                entry.get("lang"), entry.get("ref"),
            ))
    except Exception:
        pass
    finally:
        conn.close()


def _db_patch_login(ts: str, fields: dict) -> None:
    """Update geo or client-meta fields on an existing row by ts."""
    conn = _db_conn()
    if not conn:
        return
    try:
        allowed = {"country", "country_code", "city", "region", "isp", "is_vpn",
                   "tz", "screen", "connection", "mem_gb", "cpu_cores", "touch",
                   "lat", "lng", "geo_acc"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        set_clause = ", ".join(f"{k} = %s" for k in updates)
        with conn, conn.cursor() as cur:
            cur.execute(
                f"UPDATE login_log SET {set_clause} WHERE ts = %s",
                (*updates.values(), ts)
            )
    except Exception:
        pass
    finally:
        conn.close()


def _db_read_logins(since_ts: str = "") -> list[dict]:
    """Read all login rows (or entries newer than since_ts) from Supabase.
    Normalizes `username` column → `user` key to match JSONL schema."""
    conn = _db_conn()
    if not conn:
        return []
    try:
        with conn, conn.cursor() as cur:
            if since_ts:
                cur.execute(
                    "SELECT * FROM login_log WHERE ts > %s ORDER BY ts DESC", (since_ts,)
                )
            else:
                cur.execute("SELECT * FROM login_log ORDER BY ts DESC")
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
        # Normalize ts to ISO string and rename username → user
        for r in rows:
            if hasattr(r.get("ts"), "isoformat"):
                r["ts"] = r["ts"].isoformat()
            if "username" in r:
                r["user"] = r.pop("username")
        return rows
    except Exception:
        return []
    finally:
        conn.close()


# Ensure table exists at startup (no-op if DATABASE_URL not set or table already exists)
_db_ensure_table()

# Session cookie signing key. This MUST be independent of ADMIN_PASS: the cookie
# is the sole identity/role/scope carrier for browser logins, so if the signing
# key were derived from the admin password, anyone who learned ADMIN_PASS could
# forge a super_admin session cookie offline. In production we therefore REFUSE
# to boot without an explicit SESSION_SECRET (mirrors the ADMIN_PASS guard). For
# local dev/tests we mint a random per-process key (sessions just don't survive
# a restart, which is fine off-prod).
_env_session_secret = os.environ.get("SESSION_SECRET")
if _env_session_secret:
    SESSION_SECRET = _env_session_secret
elif _IS_PROD and not _ALLOW_DEFAULT:
    raise RuntimeError(
        "Refusing to start in production: set a strong SESSION_SECRET environment "
        "variable (independent of ADMIN_PASS) so session cookies cannot be forged.")
else:
    SESSION_SECRET = secrets.token_hex(32)  # ephemeral dev/test key
# Secure cookies require HTTPS. In production (Render) cookies are secure; for
# local http dev they default to insecure so the session still stores.
# TRG_COOKIE_INSECURE=1 forces insecure anywhere.
_COOKIE_INSECURE = (not _IS_PROD) or os.environ.get(
    "TRG_COOKIE_INSECURE", "").lower() in ("1", "true", "yes")

app = FastAPI(title="BN Terengganu Platform")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    https_only=not _COOKIE_INSECURE,
    same_site="strict",   # CSRF defence: cookie never rides a cross-site request
    max_age=8 * 60 * 60,  # 8-hour session
)

from app import auth  # noqa: E402  — file-based RBAC: per-user accounts + roles

# ---- auth: session cookie OR HTTP Basic (Basic kept for API / report engine) ----

_LOGIN_FAILS: dict[str, list[float]] = {}
_FAIL_WINDOW = 300.0   # seconds
_FAIL_LIMIT = 8        # max failed logins per IP per window


def _valid_creds(username: str, password: str) -> bool:
    user_ok = secrets.compare_digest(username.encode(), ADMIN_USER.encode())
    pass_ok = secrets.compare_digest(password.encode(), ADMIN_PASS.encode())
    return user_ok and pass_ok


def _basic_user(request: Request) -> str | None:
    """Validate an HTTP Basic Authorization header (used by API clients and the
    Playwright snapshot engine). Returns the username or None."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Basic "):
        return None
    try:
        raw = base64.b64decode(header[6:]).decode("utf-8")
        username, _, password = raw.partition(":")
    except Exception:
        return None
    return username if _valid_creds(username, password) else None


def _current_user(request: Request) -> str | None:
    """The authenticated principal: a still-valid session user, else a valid HTTP
    Basic admin. A session whose underlying account has since been deactivated or
    removed in users.json (``role_for_user`` -> ``None``) is treated as logged
    out, so admin revocation takes effect immediately rather than at session
    expiry."""
    user = request.session.get("user")
    if user and auth.role_for_user(user) is not None:
        return user
    return _basic_user(request)


def api_auth(request: Request) -> str:
    """Dependency for API/admin routes. 401 WITHOUT a WWW-Authenticate challenge
    so browsers don't pop the native Basic dialog — the SPA redirects to /login.
    This is the lowest gate (any authenticated user = viewer or above)."""
    user = _current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="not authenticated")
    return user


def _current_role(request: Request) -> str | None:
    """Resolve the caller's role LIVE from users.json (NOT the role frozen into
    the session at login), so a downgrade or deactivation in users.json applies
    to existing sessions immediately. Falls back to super_admin for the
    Basic-auth break-glass admin (env ADMIN_USER, used by the report engine)."""
    user = request.session.get("user")
    if user:
        role = auth.role_for_user(user)
        if role is not None:
            return role
        # session user is no longer a valid account — fall through (unauthenticated
        # unless a Basic header is also present)
    if _basic_user(request):
        return "super_admin"
    return None


def require_role(minimum: str):
    """Dependency factory: 401 if not logged in, 403 if the role is below
    `minimum` (viewer < operator < super_admin)."""
    def _dep(request: Request) -> str:
        user = _current_user(request)
        if not user:
            raise HTTPException(status_code=401, detail="not authenticated")
        if not auth.has_at_least(_current_role(request), minimum):
            raise HTTPException(status_code=403, detail="insufficient role for this action")
        return user
    return _dep


def _rate_limited(ip: str) -> bool:
    now = time.time()
    hits = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < _FAIL_WINDOW]
    _LOGIN_FAILS[ip] = hits
    return len(hits) >= _FAIL_LIMIT


def _record_fail(ip: str) -> None:
    _LOGIN_FAILS.setdefault(ip, []).append(time.time())


def _real_ip(request: Request) -> str:
    """Extract the real client IP from X-Forwarded-For (Render terminates TLS at
    a reverse proxy, so request.client.host is always the proxy, not the user)."""
    xff = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return xff if xff else (request.client.host if request.client else "?")


def _csrf_check(request: Request) -> None:
    """Reject cross-site state-changing requests. Browsers always send an
    ``Origin`` header on POST; if present, its host must match the request host.
    Requests with no ``Origin`` (curl / the internal report engine, which use
    HTTP Basic and carry no ambient session cookie) are not CSRF-prone, so they
    pass. Complements the SameSite=strict cookie as defence-in-depth."""
    origin = request.headers.get("Origin")
    if not origin:
        return
    if origin == "null":   # sandboxed iframe / file:// / data: URI — never our app
        raise HTTPException(status_code=403, detail="cross-origin request blocked")
    origin_host = urlparse(origin).netloc
    request_host = request.headers.get("Host", "")
    if origin_host and request_host and origin_host != request_host:
        raise HTTPException(status_code=403, detail="cross-origin request blocked")


@app.middleware("http")
async def _security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    # CDN libs (Alpine, ApexCharts, Tailwind JIT) need inline + eval; restrict
    # script origins to self + those CDNs, and forbid framing (anti-clickjacking).
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' "
        "https://cdn.tailwindcss.com https://cdn.jsdelivr.net https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' "
        "https://fonts.googleapis.com https://cdn.jsdelivr.net https://unpkg.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "img-src 'self' data: https:; connect-src 'self' https:; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
    )
    return resp


_DATA_CACHE: dict[str, Any] = {"mtime": None, "data": None}


def load_data() -> dict[str, Any]:
    """Parsed dataset, cached in memory and refreshed only when the file changes.

    The ~4 MB JSON was previously re-read AND re-parsed on *every* request — the
    main scaling bottleneck under load. We now parse once and reuse it until the
    file's mtime changes (a redeploy or ``save_data`` swap).

    IMPORTANT: the returned dict is shared — **treat it as read-only**. Callers
    that need to reshape it (e.g. per-bahagian slicing) must copy first. All
    current consumers (summary, CSV, PDF builders) only read.
    """
    if not DATA_PATH.exists():
        return {"state": None, "parliaments": {}}
    try:
        mtime = DATA_PATH.stat().st_mtime_ns
    except OSError:
        mtime = None
    cached = _DATA_CACHE["data"]
    if cached is not None and _DATA_CACHE["mtime"] == mtime:
        return cached
    data = json.loads(DATA_PATH.read_text())
    _DATA_CACHE["data"] = data
    _DATA_CACHE["mtime"] = mtime
    return data


def _data_version() -> str:
    """Opaque version token for optimistic concurrency: the data file's mtime in
    nanoseconds (bumped on every ``save_data`` swap). ``"0"`` when absent."""
    try:
        return str(DATA_PATH.stat().st_mtime_ns)
    except OSError:
        return "0"


def save_data(payload: dict[str, Any], lock_timeout: float = 5.0,
              expected_version: "str | None" = None) -> None:
    """Atomically persist the dataset under a cross-process file lock.

    ``expected_version`` (optional) enables optimistic concurrency: the caller
    passes the version it originally read; if the on-disk file changed since
    then, we reject with 409 instead of silently clobbering another writer's
    edits (lost-update protection). The JSON is serialised OUTSIDE the lock, so
    the critical section is only write + atomic rename + fsync.
    """
    blob = json.dumps(payload, indent=2, ensure_ascii=False)
    lock = FileLock(str(LOCK_PATH), timeout=lock_timeout)
    try:
        with lock:
            if expected_version is not None and _data_version() != expected_version:
                raise HTTPException(
                    status_code=409,
                    detail="dataset changed since you loaded it — reload and retry")
            tmp = DATA_PATH.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(blob)
                fh.flush()
                os.fsync(fh.fileno())        # force data to disk before the rename
            tmp.replace(DATA_PATH)
            try:                             # make the rename itself durable
                dir_fd = os.open(str(DATA_PATH.parent), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass                         # directory fsync unsupported on some FSes
    except Timeout:
        raise HTTPException(status_code=409, detail="dataset locked, retry")
    except OSError as e:                      # e.g. read-only mount under a misconfig
        raise HTTPException(status_code=500, detail="could not write dataset") from e


@app.api_route("/health", methods=["GET", "HEAD"])
def health() -> dict[str, str]:
    # HEAD as well as GET: free-tier uptime monitors (Better Stack et al.) can
    # only send HEAD, and a GET-only route answers HEAD with 405. Starlette drops
    # the body for HEAD automatically, so this stays a cheap 200 liveness ping.
    return {"status": "ok"}


STATIC_DIR = Path(__file__).resolve().parent / "static"


# App-shell HTML must never be heuristically cached: without Cache-Control,
# browsers may keep serving a pre-deploy dashboard.html (stale UI after a
# release). no-cache still allows ETag revalidation → cheap 304s when unchanged.
_NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if _current_user(request):
        return RedirectResponse("/", status_code=302)
    return FileResponse(STATIC_DIR / "login.html", headers=_NO_CACHE)


@app.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    _csrf_check(request)   # block login-CSRF (forcing a victim into the attacker's session)
    ip = _real_ip(request)
    if _rate_limited(ip):
        return RedirectResponse("/login?e=rate", status_code=302)
    role = auth.authenticate(username, password)
    if role:
        request.session["user"] = username
        request.session["role"] = role
        request.session["scope"] = auth.scope_for_user(username)
        _log_login(username, role, request)
        return RedirectResponse("/", status_code=302)
    _log_login(username, "?", request, status="failed")
    _record_fail(ip)
    return RedirectResponse("/login?e=1", status_code=302)


@app.post("/logout")
def logout(request: Request):
    _csrf_check(request)
    _log_login(request.session.get("user", "?"), request.session.get("role", "?"), request, status="logout")
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@app.post("/api/session-meta")
async def session_meta(request: Request, user: str = Depends(api_auth)) -> dict:
    """Accept client-side telemetry (timezone, screen, connection) collected by dashboard.html.
    Patches the most recent successful login entry for this user in the login log."""
    try:
        data = await request.json()
        if not LOGIN_LOG.exists():
            return {"ok": True}
        meta_patch = {
            "tz":         data.get("tz"),
            "screen":     data.get("screen"),
            "connection": data.get("connection"),
            "mem_gb":     data.get("mem_gb"),
            "cpu_cores":  data.get("cpu_cores"),
            "touch":      data.get("touch"),
            "lat":        data.get("lat"),
            "lng":        data.get("lng"),
            "geo_acc":    data.get("geo_acc"),
        }
        # Patch JSONL file (lock guards concurrent geo-enrich + session_meta writes)
        if LOGIN_LOG.exists():
            with FileLock(str(LOG_LOCK_PATH), timeout=5):
                lines = LOGIN_LOG.read_text().splitlines()
                for i in range(len(lines) - 1, -1, -1):
                    try:
                        e = json.loads(lines[i])
                        if e.get("user") == user and e.get("status", "ok") == "ok":
                            e.update(meta_patch)
                            lines[i] = json.dumps(e)
                            LOGIN_LOG.write_text("\n".join(lines) + "\n")
                            # Patch DB row using same ts
                            _db_patch_login(e["ts"], meta_patch)
                            break
                    except Exception:
                        pass
    except Exception:
        pass
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    if not _current_user(request):
        return RedirectResponse("/login", status_code=302)
    return FileResponse(STATIC_DIR / "dashboard.html", headers=_NO_CACHE)


@app.get("/api/tree")
def api_tree(request: Request, user: str = Depends(api_auth)) -> JSONResponse:
    # Fenced callers receive ONLY their parliament; state-wide get the full tree.
    # Viewer-role callers also have phone numbers stripped (PDPA); operator+ keep.
    return JSONResponse(_strip_tel_for_role(request, _scoped_tree(request)))


# Device-level "first visit" cookie. Opaque random id, NOT tied to the account —
# lets the SPA show onboarding the first time on a given device/browser regardless
# of who logs in. Non-httpOnly on purpose so the client can clear it from
# "Set semula panduan" (it carries no auth value, just an onboarding marker).
DEVICE_COOKIE = "trg_device"
DEVICE_COOKIE_MAX_AGE = 60 * 60 * 24 * 730   # ~2 years


@app.get("/api/me")
def api_me(request: Request, response: Response,
           user: str = Depends(api_auth)) -> dict[str, Any]:
    """Current user + role + EFFECTIVE data scope (honours a super-admin 'view as'
    preview), so the SPA can fence the UI and show the preview banner."""
    fence = _fence_parl(request)
    # First-time-on-this-device detection (device, not account): if the device
    # cookie is missing, this browser/device is new — flag it and plant the cookie.
    device_first_seen = request.cookies.get(DEVICE_COOKIE) is None
    if device_first_seen:
        response.set_cookie(
            DEVICE_COOKIE, secrets.token_hex(16),
            max_age=DEVICE_COOKIE_MAX_AGE, samesite="lax",
            httponly=False, path="/",
        )
    return {
        "user": user,
        "role": _current_role(request) or "viewer",
        "scope": {"parl": fence} if fence is not None else "state",
        "view_as": request.session.get("view_as_parl"),   # set only during a super-admin preview
        # Live (Render) runs TRG_READONLY=1 — all write endpoints 403. The SPA reads
        # this to hide write affordances (e.g. roster "Tambah ahli") so operators
        # never hit a dead-end button; edits there land via git + redeploy.
        "readonly": READONLY,
        # True only on the very first /api/me from this device/browser (no cookie yet).
        # The SPA combines this with localStorage so onboarding shows once per device.
        "first_seen": device_first_seen,
    }


from app.aggregate import summary as _summary  # noqa: E402


from typing import Optional  # noqa: E402


# ---- data scope (fenced access) -------------------------------------------
# A login may be limited to ONE parliament (a bahagian). The fence is enforced
# HERE, on the server — UI hiding is cosmetic only. Mirrors the role helpers.

def _current_scope(request: Request) -> "str | dict[str, int]":
    """Caller's data scope LIVE from users.json: ``"state"`` or ``{"parl": N}``.
    Derived fresh each request (NOT the scope frozen into the session at login) so
    tightening a bahagian fence in users.json constrains existing sessions
    immediately. State-wide for the Basic-auth break-glass / report engine /
    anonymous caller."""
    user = request.session.get("user")
    if user:
        return auth.scope_for_user(user)
    return "state"


def _fence_parl(request: Request) -> Optional[int]:
    """The single parliament the caller is fenced to, or ``None`` = no fence.

    A super_admin may set a "view as bahagian" preview (``view_as_parl`` in the
    session). It may only ever NARROW: a state-wide super_admin can preview any
    one parliament, but a super_admin who is *themselves* fenced to a bahagian
    can never use view-as to escape that fence — the preview is clamped to their
    own parliament. So view-as can never escalate access.
    """
    sc = _current_scope(request)
    own_fence: Optional[int] = None
    if isinstance(sc, dict) and "parl" in sc:
        try:
            own_fence = int(sc["parl"])
        except (TypeError, ValueError):
            own_fence = None

    va = request.session.get("view_as_parl")
    if va is not None and auth.has_at_least(_current_role(request), "super_admin"):
        try:
            target: Optional[int] = int(va)
        except (TypeError, ValueError):
            target = None
        if target is not None:
            # narrow-only: state-wide -> any parl; fenced -> own parl only
            if own_fence is None or target == own_fence:
                return target
            return own_fence
    return own_fence


def _enforce_parl(request: Request, parl: Optional[int]) -> None:
    """403 if a fenced caller asks for a parliament that is not theirs — including
    the state-wide ``parl=None``. No-op for state-wide callers."""
    fence = _fence_parl(request)
    if fence is None:
        return
    if parl is None or int(parl) != fence:
        _audit(request.session.get("user") or "?", "scope_denied",
               f"parl={parl} fence=P{fence}")
        raise HTTPException(status_code=403, detail="outside your bahagian scope")


def _scoped_tree(request: Request) -> dict[str, Any]:
    """`load_data()` filtered to the caller's fence; full tree for state-wide.
    Returns a SHALLOW COPY so the shared cached dataset is never mutated."""
    data = load_data()
    fence = _fence_parl(request)
    if fence is None:
        return data
    mine = data.get("parliaments", {}).get(str(fence))
    sliced = dict(data)
    sliced["parliaments"] = {str(fence): mine} if mine else {}
    return sliced


def _strip_tel(obj: Any) -> Any:
    """Return a NEW structure with every ``tel`` / ``*_tel`` key removed at any
    depth. Rebuilds dicts/lists as it goes, so the shared cached dataset (which
    these objects are references into) is NEVER mutated."""
    if isinstance(obj, dict):
        return {k: _strip_tel(v) for k, v in obj.items()
                if k != "tel" and not k.endswith("_tel")}
    if isinstance(obj, list):
        return [_strip_tel(i) for i in obj]
    return obj


def _strip_tel_for_role(request: Request, payload: Any) -> Any:
    """Phone-number visibility gate by role. As of the client's 2026-06-15
    decision, ALL roles (including viewers) may see every tel — ketua_pdm.tel,
    cawangan.*_tel, biropol.tel — across all bahagian, so this is a passthrough.

    Kept as the single toggle point: to re-hide phones from viewers (reinstating
    the earlier PDPA item-2 strip), restore the role gate below::

        if auth.has_at_least(_current_role(request) or "viewer", "operator"):
            return payload
        return _strip_tel(payload)
    """
    return payload


@app.post("/api/view-as")
def api_view_as(request: Request, payload: Optional[dict[str, Any]] = None,
                user: str = Depends(require_role("super_admin"))) -> dict[str, Any]:
    """Super-admin "view as bahagian" preview. POST ``{"parl": N}`` to see exactly
    what that bahagian sees; POST ``{"parl": null}`` (or omit) to exit. Stored in
    the session; it only NARROWS the caller's own view — never grants extra access."""
    _csrf_check(request)
    payload = payload or {}
    parl = payload.get("parl")
    if parl in (None, "", 0):
        request.session.pop("view_as_parl", None)
        return {"view_as": None}
    if str(parl) not in load_data().get("parliaments", {}):
        raise HTTPException(status_code=404, detail=f"parliament {parl} not found")
    # A fenced super_admin may only preview their OWN bahagian — view-as must
    # never widen access beyond the caller's own scope (defence-in-depth; the
    # narrowing is also enforced in _fence_parl).
    own = _current_scope(request)
    if isinstance(own, dict) and "parl" in own and int(parl) != int(own["parl"]):
        raise HTTPException(status_code=403, detail="view-as cannot exceed your own bahagian scope")
    request.session["view_as_parl"] = int(parl)
    _audit(user, "view_as", f"P{parl}")
    return {"view_as": int(parl)}


@app.get("/api/summary")
def api_summary(
    request: Request,
    parl: Optional[int] = None,
    dun: Optional[int] = None,
    pdm: Optional[int] = None,
    user: str = Depends(api_auth),
) -> JSONResponse:
    _enforce_parl(request, parl)   # fenced callers may only ask for their own parliament
    return JSONResponse(_strip_tel_for_role(request, _summary(load_data(), parl, dun, pdm)))


from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.responses import PlainTextResponse  # noqa: E402
from starlette.background import BackgroundTask  # noqa: E402
from starlette.responses import Response  # noqa: E402
from starlette.types import Scope  # noqa: E402


class _NoCacheHTMLStatic(StaticFiles):
    """StaticFiles that sends ``Cache-Control: no-cache`` for ``.html`` files.

    The app shell (dashboard.html / login.html) is normally entered via the
    no-cache ``/`` and ``/login`` routes. But a direct hit on ``/static/*.html``
    (a bookmark, a shared link, a manual URL) is served by this mount, which
    would otherwise be heuristically cacheable — letting a browser keep a
    pre-deploy shell that still shows the viewer-hidden export/battleground UI.
    Force ETag revalidation on HTML only; JS/CSS/geo assets keep their default
    cacheable headers (they are effectively immutable per release).
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if path.endswith(".html"):
            response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/geo", StaticFiles(directory=str(STATIC_DIR / "geo")), name="geo")
app.mount("/static", _NoCacheHTMLStatic(directory=str(STATIC_DIR)), name="static")


@app.get("/api/raw.csv", response_class=PlainTextResponse)
def api_raw_csv(request: Request, user: str = Depends(require_role("operator"))) -> PlainTextResponse:
    tree = _scoped_tree(request)   # fenced callers get only their parlimen's rows
    out = ["kod_parlimen,nama_parlimen,kod_dun,nama_dun,kod_pdm,nama_pdm,"
           "pemilih,melayu,cina,india,lainlain,lelaki,perempuan,"
           "umur_18_20,umur_21_40,umur_41_60,umur_61_up,"
           "umno_biasa,umno_wanita,umno_pemuda,umno_puteri,umno_jumlah,"
           "muda_jumlah,felda_jumlah"]
    def s(v): return "" if v is None else str(v)
    for parl in tree.get("parliaments", {}).values():
        for dun in parl.get("duns", {}).values():
            for pdm in dun.get("pdms", {}).values():
                k = pdm.get("data", {}).get("kaum", {}) or {}
                u = pdm.get("data", {}).get("umno", {}) or {}
                m = pdm.get("data", {}).get("muda", {}) or {}
                f = pdm.get("data", {}).get("felda", {}) or {}
                row = [
                    parl["kod"], parl["nama"].replace(",", " "),
                    dun["kod"], dun["nama"].replace(",", " "),
                    pdm["kod"], pdm["nama"].replace(",", " "),
                    k.get("jumlah"), k.get("melayu"), k.get("cina"), k.get("india"), k.get("lainlain"),
                    k.get("lelaki"), k.get("perempuan"),
                    k.get("age_18_20"), k.get("age_21_40"), k.get("age_41_60"), k.get("age_61_up"),
                    u.get("ahli_biasa"), u.get("ahli_wanita"), u.get("ahli_pemuda"), u.get("ahli_puteri"), u.get("jumlah_umno"),
                    m.get("jumlah"), f.get("jumlah"),
                ]
                out.append(",".join(s(v) for v in row))
    return PlainTextResponse("\n".join(out), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=trg_raw.csv"})


from app import export_engine  # noqa: E402


def _internal_base_url() -> str:
    port = os.environ.get("PORT", "8000")
    return f"http://127.0.0.1:{port}"


def _report_workdir() -> Path:
    """A fresh per-request scratch dir under EXPORT_DIR. The synchronous report
    builders write FIXED filenames (Profil_Parlimen.pdf, Profil_DUN.pdf, …), so
    giving each request its own directory stops two concurrent exports from
    overwriting each other's PDF mid-stream — which could otherwise hand one
    bahagian another bahagian's data. Cleaned up after the response is sent."""
    export_engine.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="rpt_", dir=str(export_engine.EXPORT_DIR)))


def _cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


@app.post("/api/export")
def api_export_start(
    request: Request,
    payload: Optional[dict[str, Any]] = None,
    user: str = Depends(require_role("operator")),
) -> dict[str, Any]:
    _csrf_check(request)
    payload = payload or {}
    scope = {
        "level": payload.get("level", "state"),
        "parl": payload.get("parl"),
        "dun": payload.get("dun"),
        "pdm": payload.get("pdm"),
        "label": payload.get("label", ""),
    }
    _enforce_parl(request, scope["parl"])   # fenced callers may only export their own parlimen
    # owner = the requesting user; status/download are gated to them so one
    # operator cannot fetch another operator's export.
    job_id = export_engine.start_export(_internal_base_url(), ADMIN_USER, ADMIN_PASS, scope, owner=user)
    return {"job_id": job_id, "scope": scope}


@app.get("/api/export/status/{job_id}")
def api_export_status(job_id: str, user: str = Depends(require_role("operator"))) -> JSONResponse:
    job = export_engine.get_job(job_id)
    if not job or job.owner != user:   # 404 (not 403) on mismatch — don't reveal the job exists
        raise HTTPException(status_code=404, detail="job not found")
    return JSONResponse(job.public())


@app.get("/api/export/download/{job_id}")
def api_export_download(job_id: str, user: str = Depends(require_role("operator"))) -> FileResponse:
    job = export_engine.get_job(job_id)
    if not job or job.owner != user or job.state != "done" or not job.zip_path:
        raise HTTPException(status_code=404, detail="report not ready")
    return FileResponse(
        job.zip_path,
        media_type="application/zip",
        filename="Full_Report.zip",
    )


@app.get("/api/export/profil")
def api_export_profil(request: Request, parl: int, user: str = Depends(require_role("operator"))) -> FileResponse:
    """Generate the branded PROFIL PARLIMEN book for one parliament and stream
    it back as a single PDF — synchronous (no job queue, no snapshots)."""
    from app import profile_report
    _enforce_parl(request, parl)   # scope guard: fenced callers only their own parlimen

    tree = load_data()
    node = tree.get("parliaments", {}).get(str(parl))
    if not node:
        raise HTTPException(status_code=404, detail=f"parliament {parl} not found")

    scope = {"level": "parlimen", "parl": parl, "label": f"P{parl} {node['nama']}"}
    work = _report_workdir()
    try:
        pdf = profile_report.build_profile_pdf(work, tree, scope)
    except Exception:
        _cleanup(work)
        raise
    safe = "".join(c if c.isalnum() else "_" for c in node["nama"]).strip("_")
    return FileResponse(
        pdf,
        media_type="application/pdf",
        filename=f"Profil_P{parl}_{safe}.pdf",
        background=BackgroundTask(_cleanup, work),
    )


@app.get("/api/export/profil/bundle")
def api_export_profil_bundle(request: Request, parls: str, front: bool = False, combine: bool = False,
                             user: str = Depends(require_role("operator"))) -> FileResponse:
    """Generate Profil Parlimen books for a comma-separated list of parliament codes.
    `front`   -> prepend the 2 state-summary pages (Ringkasan Keseluruhan).
    `combine` -> merge all selected into ONE PDF; otherwise several -> ZIP of
                 separate PDFs (one per parliament). One code is always a single PDF."""
    import tempfile
    import zipfile
    from app import full_report

    tree = load_data()
    available = tree.get("parliaments", {})
    kods = [int(x) for x in (parls or "").replace(" ", "").split(",")
            if x.isdigit() and x in available]
    if not kods:
        raise HTTPException(status_code=400, detail="no valid parliaments selected")
    for _k in kods:                  # scope guard: every requested parlimen must be the caller's
        _enforce_parl(request, _k)

    def _safe(nm: str) -> str:
        return "".join(c if c.isalnum() else "_" for c in nm).strip("_")

    def _name(k: int) -> str:
        return f"Profil_P{k}_{_safe(available[str(k)]['nama'])}.pdf"

    work = _report_workdir()
    bg = BackgroundTask(_cleanup, work)
    try:
        if len(kods) == 1:
            pdf = full_report.build_parlimen(work, tree, [kods[0]], front=front)
            return FileResponse(pdf, media_type="application/pdf",
                                filename=_name(kods[0]), background=bg)

        if combine:
            pdf = full_report.build_parlimen(work, tree, kods, front=front)
            return FileResponse(pdf, media_type="application/pdf",
                                filename=f"Profil_Parlimen_{len(kods)}kawasan_gabung.pdf",
                                background=bg)

        zip_path = work / f"Profil_Parlimen_{len(kods)}kawasan.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for k in kods:
                with tempfile.TemporaryDirectory() as td:
                    pdf = full_report.build_parlimen(Path(td), tree, [k], front=front)
                    zf.write(pdf, arcname=_name(k))
        return FileResponse(zip_path, media_type="application/zip",
                            filename=f"Profil_Parlimen_{len(kods)}kawasan.zip",
                            background=bg)
    except Exception:
        _cleanup(work)
        raise


@app.get("/api/export/ringkasan")
def api_export_ringkasan(request: Request, user: str = Depends(require_role("operator"))) -> FileResponse:
    """Generate the branded RINGKASAN KESELURUHAN (whole-Terengganu summary) book and
    stream it back as a single PDF — main summary page + kaum/jantina/umur
    breakdown. Synchronous (no job queue, no snapshots)."""
    from app import state_report
    _enforce_parl(request, None)   # statewide report — blocked for fenced callers

    tree = load_data()
    work = _report_workdir()
    try:
        pdf = state_report.build_state_pdf(work, tree)
    except Exception:
        _cleanup(work)
        raise
    return FileResponse(
        pdf,
        media_type="application/pdf",
        filename="Ringkasan_Keseluruhan_Terengganu.pdf",
        background=BackgroundTask(_cleanup, work),
    )


@app.get("/api/export/dun")
def api_export_dun(request: Request, duns: str = "", combine: bool = False, front: bool = True,
                   user: str = Depends(require_role("operator"))) -> FileResponse:
    """Generate PROFIL DUN.
    `front`   -> prepend the 2 state-summary pages (Ringkasan Keseluruhan) — optional.
    `combine` -> merge all selected DUN into ONE PDF; else several -> ZIP of separate
                 per-DUN PDFs. One DUN is always a single PDF.
    `duns` = comma-separated composite kods (parl*100+N)."""
    import tempfile
    import zipfile
    from app import dun_report

    tree = load_data()
    nodes = {d["kod"]: (p, d) for p in tree.get("parliaments", {}).values()
             for d in p.get("duns", {}).values()}
    kods = sorted(int(x) for x in duns.replace(" ", "").split(",")
                  if x.isdigit() and int(x) in nodes)
    if not kods:
        raise HTTPException(status_code=400, detail="no valid DUN selected")
    for _k in kods:                  # scope guard: each DUN's parlimen must be the caller's
        _enforce_parl(request, nodes[_k][0]["kod"])

    def _name(kod: int) -> str:
        _, d = nodes[kod]
        safe = "".join(c if c.isalnum() else "_" for c in d["nama"]).strip("_")
        return f"Profil_DUN_N{kod % 100:02d}_{safe}.pdf"

    def _build(outdir: Path, ks: list[int]) -> Path:
        if front:
            return dun_report.build_dun_with_front(outdir, tree, ks)
        return dun_report.build_dun_pdf(outdir, tree, ks)

    work = _report_workdir()
    bg = BackgroundTask(_cleanup, work)
    try:
        if len(kods) == 1:
            return FileResponse(_build(work, [kods[0]]), media_type="application/pdf",
                                filename=_name(kods[0]), background=bg)

        if combine:
            return FileResponse(_build(work, kods), media_type="application/pdf",
                                filename=f"Profil_DUN_{len(kods)}DUN_gabung.pdf",
                                background=bg)

        zip_path = work / f"Profil_DUN_{len(kods)}kawasan.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for kod in kods:
                with tempfile.TemporaryDirectory() as td:
                    zf.write(_build(Path(td), [kod]), arcname=_name(kod))
        return FileResponse(zip_path, media_type="application/zip",
                            filename=f"Profil_DUN_{len(kods)}kawasan.zip",
                            background=bg)
    except Exception:
        _cleanup(work)
        raise


@app.get("/api/export/lengkap")
def api_export_lengkap(request: Request, user: str = Depends(require_role("operator"))) -> FileResponse:
    """Generate the REPORT LENGKAP — one PDF: whole-state summary front matter
    (main summary + kaum/jantina/umur) followed by every parliament's Profil
    Parlimen with its DUN detail. Synchronous; ~20-30s for all 8 kawasan."""
    from app import full_report
    _enforce_parl(request, None)   # whole-state report — blocked for fenced callers

    tree = load_data()
    work = _report_workdir()
    try:
        pdf = full_report.build_full_report(work, tree)
    except Exception:
        _cleanup(work)
        raise
    return FileResponse(
        pdf,
        media_type="application/pdf",
        filename="Report_Lengkap_Terengganu.pdf",
        background=BackgroundTask(_cleanup, work),
    )


_RIVALS = ("ph", "pn", "pejuang", "warisan")


def _seat_metrics(kep_tag: Optional[dict]) -> dict[str, Any]:
    """BN-centric metrics for one election: lead, status, undi-to-flip."""
    e = kep_tag or {}
    valid = e.get("jumlah") or 0
    bn = e.get("bn") or 0
    rivals = {p: (e.get(p) or 0) for p in _RIVALS}
    top_party = max(rivals, key=rivals.get) if rivals else None
    top = rivals.get(top_party, 0) if top_party else 0
    lead = bn - top
    lead_pct = (lead / valid * 100) if valid else 0.0
    if bn >= top:
        status = "selamat" if lead_pct >= 10 else "marginal"
    else:
        status = "kalah" if -lead_pct >= 10 else "marginal"
    return {
        "bn": bn, "valid": valid, "winner": e.get("winner"),
        "top_party": top_party if top else None, "top": top,
        "lead": lead, "lead_pct": round(lead_pct, 1),
        "status": status,
        "undi_flip": (top - bn + 1) if bn < top else 0,   # >0 = votes BN still needs
    }


@app.get("/api/battleground")
def api_battleground(request: Request, level: str = "parlimen",
                     user: str = Depends(require_role("viewer"))) -> JSONResponse:
    """Ranked war-room list: every seat with BN status, momentum (PRN→PRU swing),
    and undi-to-flip. level=parlimen (PRU15 primary) or dun (PRN15 primary).
    Statewide by nature — blocked for fenced (single-parliament) callers."""
    if _fence_parl(request) is not None:
        raise HTTPException(status_code=403, detail="statewide view not in your scope")
    tree = load_data()
    rows: list[dict[str, Any]] = []
    if level == "dun":
        for parl in tree["parliaments"].values():
            for dun in parl["duns"].values():
                kep = _summary(tree, parl["kod"], dun["kod"]).get("keputusan", {}) or {}
                prn, pru = _seat_metrics(kep.get("prn15")), _seat_metrics(kep.get("pru15"))
                rows.append({"kod": dun["kod"], "nama": dun["nama"], "parl": parl["nama"],
                             "primary": prn, "other": pru,
                             "swing": round(pru["lead_pct"] - prn["lead_pct"], 1), "election": "PRN15"})
    else:
        for parl in tree["parliaments"].values():
            kep = _summary(tree, parl["kod"]).get("keputusan", {}) or {}
            prn, pru = _seat_metrics(kep.get("prn15")), _seat_metrics(kep.get("pru15"))
            rows.append({"kod": parl["kod"], "nama": parl["nama"], "parl": None,
                         "primary": pru, "other": prn,
                         "swing": round(pru["lead_pct"] - prn["lead_pct"], 1), "election": "PRU15"})
    rows.sort(key=lambda r: r["primary"]["lead_pct"])   # most vulnerable first
    won = sum(1 for r in rows if r["primary"]["lead"] >= 0)
    return JSONResponse({"level": level, "rows": rows,
                         "summary": {"total": len(rows), "bn_menang": won, "bn_kalah": len(rows) - won}})


@app.get("/admin", response_class=HTMLResponse)
def admin_home(user: str = Depends(require_role("super_admin"))) -> str:
    data = load_data()
    n_parl = len(data.get("parliaments", {}))
    return (
        f"<h1>Admin ({user})</h1>"
        f"<p>State: {data.get('state')}</p>"
        f"<p>Parliaments: {n_parl}</p>"
        f"<p>API: <code>GET /admin/dataset</code>, <code>PUT /admin/dataset</code></p>"
        f"<p><a href='/admin/logins'>Login audit log</a></p>"
    )


@app.get("/admin/logins", response_class=HTMLResponse)
def admin_logins(user: str = Depends(require_role("super_admin"))) -> str:
    """Login audit log — super_admin only."""
    from datetime import datetime, timezone, timedelta
    from collections import defaultdict

    # ── Load & annotate ──────────────────────────────────────────────────────
    entries: list[dict] = _db_read_logins() if DATABASE_URL else []
    if not entries and LOGIN_LOG.exists():
        for line in LOGIN_LOG.read_text().splitlines():
            try:
                entries.append(json.loads(line))
            except Exception:
                pass
    # DB returns newest-first; reverse to chronological for new-IP detection
    if DATABASE_URL and entries:
        entries = list(reversed(entries))
    # Process chronologically (file order = oldest first) for new-IP detection
    user_seen: dict[str, set] = {}
    ip_fails: dict[str, int] = {}
    for e in entries:
        st = e.get("status", "ok")
        ip = e.get("ip", "?")
        u  = e.get("user", "")
        if st == "failed":
            ip_fails[ip] = ip_fails.get(ip, 0) + 1
            e["is_new_ip"] = False
        elif st == "ok":
            seen = user_seen.setdefault(u, set())
            e["is_new_ip"] = ip not in seen
            seen.add(ip)
        else:
            e["is_new_ip"] = False
    for e in entries:
        e["ip_fail_count"] = ip_fails.get(e.get("ip", "?"), 0)
    entries.reverse()  # newest first

    # ── Stats ────────────────────────────────────────────────────────────────
    today     = datetime.now(timezone.utc).date().isoformat()
    total_ok  = sum(1 for e in entries if e.get("status", "ok") == "ok")
    total_fail= sum(1 for e in entries if e.get("status") == "failed")
    today_ok  = sum(1 for e in entries if e.get("status", "ok") == "ok" and e.get("ts", "").startswith(today))
    unique_u  = len({e["user"] for e in entries if e.get("status", "ok") == "ok" and "user" in e})

    # ── Chart: logins per day, last 14 days ──────────────────────────────────
    daily: dict[str, int] = defaultdict(int)
    for e in entries:
        if e.get("status", "ok") == "ok":
            day = e.get("ts", "")[:10]
            if day:
                daily[day] += 1
    today_dt    = datetime.now(timezone.utc).date()
    chart_days  = [(today_dt - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    chart_counts= [daily.get(d, 0) for d in chart_days]

    # ── Per-user summary ─────────────────────────────────────────────────────
    user_stats: dict[str, dict] = {}
    for e in entries:  # newest first → first occurrence = most recent
        if e.get("status", "ok") != "ok":
            continue
        u = e.get("user", "?")
        if u not in user_stats:
            user_stats[u] = {"user": u, "role": e.get("role", "?"),
                             "total": 0, "last_ts": e.get("ts", ""),
                             "last_ip": e.get("ip", "?"),
                             "devices": set(), "browsers": set()}
        s = user_stats[u]
        s["total"] += 1
        s["devices"].add(e.get("device", "?"))
        s["browsers"].add(e.get("browser", "?"))
    user_summary = sorted(
        [{"user": s["user"], "role": s["role"], "total": s["total"],
          "last_ts": s["last_ts"], "last_ip": s["last_ip"],
          "devices": list(s["devices"]), "browsers": list(s["browsers"])}
         for s in user_stats.values()],
        key=lambda x: x["last_ts"], reverse=True
    )

    # ── JSON payloads for Alpine ──────────────────────────────────────────────
    entries_json     = (
        json.dumps([{k: v for k, v in e.items() if k != "ua"} for e in entries])
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    user_summary_json= json.dumps(user_summary)
    chart_days_json  = json.dumps(chart_days)
    chart_counts_json= json.dumps(chart_counts)

    # ── Stats cards ───────────────────────────────────────────────────────────
    def stat_card(label: str, value: int, color: str = "text-slate-800") -> str:
        return (
            f'<div class="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">'
            f'<p class="text-xs font-medium text-slate-400 uppercase tracking-wider mb-1">{label}</p>'
            f'<p class="text-3xl font-bold {color}">{value}</p>'
            f'</div>'
        )

    fail_color = "text-red-500" if total_fail else "text-slate-800"
    stats_html = (
        stat_card("Logins today (UTC)", today_ok) +
        stat_card("All-time logins", total_ok, "text-emerald-600") +
        stat_card("Failed attempts", total_fail, fail_color) +
        stat_card("Unique users", unique_u)
    )
    total = len(entries)

    return f"""<!doctype html>
<html lang="ms">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Login Log — Admin</title>
<script src="https://cdn.tailwindcss.com"></script>
<script defer src="https://unpkg.com/alpinejs@3/dist/cdn.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/apexcharts"></script>
</head>
<body class="bg-slate-50 min-h-screen" x-data="loginLog()">
<div class="max-w-6xl mx-auto px-4 py-8">

  <!-- Header -->
  <div class="flex items-start justify-between mb-6">
    <div>
      <a href="/admin" class="text-sm text-slate-400 hover:text-slate-600">← Admin</a>
      <div class="flex items-center gap-3 mt-1">
        <h1 class="text-2xl font-bold text-slate-800">Login Audit Log</h1>
        <span x-show="liveStatus === 'live'" class="inline-flex items-center gap-1.5 text-xs text-emerald-600 font-medium">
          <span class="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse"></span>Live
        </span>
        <span x-show="liveStatus === 'error'" class="inline-flex items-center gap-1.5 text-xs text-red-400 font-medium">
          <span class="w-1.5 h-1.5 rounded-full bg-red-400"></span>Offline
        </span>
      </div>
      <p class="text-sm text-slate-400 mt-0.5">{total} total records (on load)</p>
    </div>
    <div class="flex items-center gap-2 mt-6">
      <button @click="toggleMyt()" class="text-xs px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 transition-colors" x-text="myt ? 'MYT +8' : 'UTC'"></button>
      <a href="/admin/logins/export.csv" class="text-xs px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 transition-colors">⬇ Export CSV</a>
    </div>
  </div>

  <!-- Stats cards -->
  <div class="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
    {stats_html}
  </div>

  <!-- Chart -->
  <div class="bg-white rounded-2xl border border-slate-100 shadow-sm p-5 mb-6">
    <p class="text-xs font-medium text-slate-400 uppercase tracking-wider mb-3">Successful logins — last 14 days</p>
    <div id="loginChart"></div>
  </div>

  <!-- Tabs -->
  <div class="flex gap-1 mb-4">
    <button @click="tab='log'" :class="tab==='log' ? 'bg-white border border-slate-200 text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700 border border-transparent'" class="px-4 py-2 text-sm font-medium rounded-xl transition-colors">Activity Log</button>
    <button @click="tab='users'" :class="tab==='users' ? 'bg-white border border-slate-200 text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700 border border-transparent'" class="px-4 py-2 text-sm font-medium rounded-xl transition-colors">Per User</button>
  </div>

  <!-- Filter bar -->
  <div x-show="tab === 'log'" class="flex gap-3 mb-4">
    <input x-model="search" type="text" placeholder="Search user or IP…" class="flex-1 text-sm px-3 py-2 rounded-xl border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-emerald-400">
    <select x-model="statusFilter" class="text-sm px-3 py-2 rounded-xl border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-emerald-400">
      <option value="">All events</option>
      <option value="ok">Logins only</option>
      <option value="failed">Failed only</option>
      <option value="logout">Logouts only</option>
    </select>
  </div>

  <!-- Activity log table -->
  <div x-show="tab === 'log'" class="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
    <table class="w-full text-sm">
      <thead>
        <tr class="border-b border-slate-100 bg-slate-50/60">
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Time</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Event</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">User</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Role</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">IP</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Browser</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">OS / Device</th>
        </tr>
      </thead>
      <tbody>
        <template x-for="(e, i) in filtered" :key="i">
          <tr class="border-b border-slate-50 transition-colors"
              :class="(e.status||'ok')==='failed' ? 'bg-red-50/40 hover:bg-red-50/60' : e.status==='logout' ? 'bg-slate-50/60 hover:bg-slate-100/40' : 'hover:bg-slate-50/50'">
            <td class="px-4 py-3 text-slate-400 text-xs whitespace-nowrap" x-text="fmt(e.ts)"></td>
            <td class="px-4 py-3">
              <span x-show="(e.status||'ok')==='ok'" class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700">✓ Login</span>
              <span x-show="e.status==='failed'" class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-red-50 text-red-600">✗ Failed</span>
              <span x-show="e.status==='logout'" class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-500">↩ Logout</span>
            </td>
            <td class="px-4 py-3 font-medium text-slate-800" x-text="e.user || '?'"></td>
            <td class="px-4 py-3" x-html="roleBadge(e.role)"></td>
            <td class="px-4 py-3 text-xs">
              <div class="flex items-center gap-1">
                <a :href="'https://ipinfo.io/'+e.ip" target="_blank" rel="noopener" class="text-blue-600 hover:underline font-mono" x-text="e.ip"></a>
                <span x-show="e.is_vpn" title="VPN / proxy detected">🛡️</span>
                <span x-show="e.ip_fail_count >= 3" title="3+ failed attempts from this IP">⚠️</span>
                <span x-show="e.is_new_ip && (e.status||'ok')==='ok'" title="New IP for this user">🆕</span>
              </div>
              <div x-show="e.city" class="text-slate-400 mt-0.5" x-text="[e.city, e.country_code].filter(Boolean).join(', ')"></div>
              <div x-show="e.isp" class="text-slate-400 truncate max-w-xs" x-text="e.isp"></div>
              <template x-if="e.lat && e.lng">
                <a :href="'https://www.google.com/maps?q='+e.lat+','+e.lng" target="_blank" rel="noopener"
                   class="text-emerald-600 hover:underline text-xs mt-0.5 inline-block">
                  📍 <span x-text="'GPS (±'+e.geo_acc+'m)'"></span>
                </a>
              </template>
            </td>
            <td class="px-4 py-3 text-slate-600 text-xs" x-text="browserIcon(e.browser) + ' ' + (e.browser||'?')"></td>
            <td class="px-4 py-3 text-slate-600 text-xs">
              <div x-text="(e.device==='Mobile'?'📱':'🖥️') + ' ' + (e.os||'?')"></div>
              <div x-show="e.tz" class="text-slate-400 mt-0.5" x-text="e.tz"></div>
              <div x-show="e.screen||e.connection" class="text-slate-400" x-text="[e.screen,e.connection].filter(Boolean).join(' · ')"></div>
            </td>
          </tr>
        </template>
        <tr x-show="filtered.length === 0">
          <td colspan="7" class="px-4 py-10 text-center text-slate-400">No matching entries.</td>
        </tr>
      </tbody>
    </table>
  </div>

  <!-- Per-user summary -->
  <div x-show="tab === 'users'" class="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
    <table class="w-full text-sm">
      <thead>
        <tr class="border-b border-slate-100 bg-slate-50/60">
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">User</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Role</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Total Logins</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Last Login</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Last IP</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Browsers</th>
          <th class="px-4 py-3 text-left text-xs font-medium text-slate-400 uppercase tracking-wider">Devices</th>
        </tr>
      </thead>
      <tbody>
        <template x-for="(u, i) in userSummary" :key="u.user">
          <tr class="border-b border-slate-50 hover:bg-slate-50/60 transition-colors">
            <td class="px-4 py-3 font-medium text-slate-800" x-text="u.user"></td>
            <td class="px-4 py-3" x-html="roleBadge(u.role)"></td>
            <td class="px-4 py-3 font-bold text-slate-700" x-text="u.total"></td>
            <td class="px-4 py-3 text-slate-400 text-xs whitespace-nowrap" x-text="fmt(u.last_ts)"></td>
            <td class="px-4 py-3 text-xs">
              <a :href="'https://ipinfo.io/'+u.last_ip" target="_blank" rel="noopener" class="text-blue-600 hover:underline font-mono" x-text="u.last_ip"></a>
            </td>
            <td class="px-4 py-3 text-slate-600 text-xs" x-text="u.browsers.join(', ')"></td>
            <td class="px-4 py-3 text-slate-600 text-xs" x-text="u.devices.join(', ')"></td>
          </tr>
        </template>
        <tr x-show="userSummary.length === 0">
          <td colspan="7" class="px-4 py-10 text-center text-slate-400">No logins recorded yet.</td>
        </tr>
      </tbody>
    </table>
  </div>

</div>

<script>
  const ENTRIES      = {entries_json};
  const USER_SUMMARY = {user_summary_json};
  const CHART_DAYS   = {chart_days_json};
  const CHART_COUNTS = {chart_counts_json};

  function loginLog() {{
    return {{
      tab: 'log',
      myt: localStorage.getItem('trg_myt') === '1',
      search: '',
      statusFilter: '',
      liveStatus: 'live',
      entries: ENTRIES,
      userSummary: USER_SUMMARY,
      init() {{
        let lastTs = this.entries.length ? this.entries[0].ts : '';
        setInterval(async () => {{
          try {{
            const r = await fetch('/api/admin/logins/since?ts=' + encodeURIComponent(lastTs));
            if (!r.ok) {{ this.liveStatus = 'error'; return; }}
            const fresh = await r.json();
            if (fresh.length) {{
              this.entries = [...fresh, ...this.entries];
              lastTs = fresh[0].ts;
            }}
            this.liveStatus = 'live';
          }} catch(e) {{
            this.liveStatus = 'error';
          }}
        }}, 10000);
      }},
      get filtered() {{
        const q  = this.search.toLowerCase();
        const sf = this.statusFilter;
        return this.entries.filter(e => {{
          if (sf && (e.status || 'ok') !== sf) return false;
          if (q) return (e.user || '').toLowerCase().includes(q) || (e.ip || '').includes(q);
          return true;
        }});
      }},
      toggleMyt() {{
        this.myt = !this.myt;
        localStorage.setItem('trg_myt', this.myt ? '1' : '0');
      }},
      fmt(ts) {{
        if (!ts) return '';
        if (this.myt) {{
          const d   = new Date(ts);
          const myt = new Date(d.getTime() + 8 * 3600 * 1000);
          return myt.toISOString().slice(0, 19).replace('T', ' ') + ' MYT';
        }}
        return ts.slice(0, 19).replace('T', ' ') + ' UTC';
      }},
      roleBadge(role) {{
        const map = {{
          'super_admin': ['bg-purple-100 text-purple-700', 'Super Admin'],
          'operator':    ['bg-blue-100 text-blue-700',    'Operator'],
          'viewer':      ['bg-gray-100 text-gray-600',    'Viewer'],
        }};
        const [cls, lbl] = map[role] || ['bg-gray-100 text-gray-500', role || '?'];
        return `<span class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${{cls}}">${{lbl}}</span>`;
      }},
      browserIcon(b) {{
        return ({{'Chrome':'🌐','Firefox':'🦊','Safari':'🧭','Edge':'🔷'}})[b] || '🌐';
      }},
    }};
  }}

  document.addEventListener('DOMContentLoaded', () => {{
    new ApexCharts(document.getElementById('loginChart'), {{
      series: [{{ name: 'Logins', data: CHART_COUNTS }}],
      chart: {{ type: 'bar', height: 130, toolbar: {{ show: false }}, background: 'transparent' }},
      xaxis: {{
        categories: CHART_DAYS.map(d => d.slice(5)),
        labels: {{ style: {{ fontSize: '10px', colors: Array(14).fill('#94a3b8') }} }},
      }},
      yaxis: {{ labels: {{ formatter: v => Math.round(v), style: {{ fontSize: '10px', colors: ['#94a3b8'] }} }} }},
      colors: ['#10b981'],
      plotOptions: {{ bar: {{ borderRadius: 3, columnWidth: '55%' }} }},
      dataLabels: {{ enabled: false }},
      grid: {{ borderColor: '#f1f5f9', strokeDashArray: 3, padding: {{ left: 0, right: 0 }} }},
      tooltip: {{ y: {{ formatter: v => v + ' logins' }} }},
    }}).render();
  }});
</script>
</body>
</html>"""


@app.get("/api/admin/logins/since")
def logins_since(ts: str = "", user: str = Depends(require_role("super_admin"))) -> JSONResponse:
    """Return entries newer than `ts` ISO timestamp. Used by live-poll on admin/logins."""
    all_entries: list[dict] = _db_read_logins() if DATABASE_URL else []
    if not all_entries and LOGIN_LOG.exists():
        for line in LOGIN_LOG.read_text().splitlines():
            try:
                all_entries.append(json.loads(line))
            except Exception:
                pass
    ip_fails: dict[str, int] = {}
    for e in all_entries:
        if e.get("status") == "failed":
            ip_fails[e.get("ip", "?")] = ip_fails.get(e.get("ip", "?"), 0) + 1
    fresh = [
        {**{k: v for k, v in e.items() if k != "ua"},
         "ip_fail_count": ip_fails.get(e.get("ip", "?"), 0),
         "is_new_ip": False}  # new-IP detection needs full history; skip for live entries
        for e in all_entries if e.get("ts", "") > ts
    ]
    fresh.reverse()  # newest first
    return JSONResponse(fresh)


@app.get("/admin/logins/export.csv")
def export_logins(user: str = Depends(require_role("super_admin"))) -> Response:
    """Download login log as CSV — super_admin only."""
    import csv, io
    entries: list[dict] = _db_read_logins() if DATABASE_URL else []
    if not entries and LOGIN_LOG.exists():
        for line in LOGIN_LOG.read_text().splitlines():
            try:
                entries.append(json.loads(line))
            except Exception:
                pass
    buf = io.StringIO()
    fields = ["ts", "status", "user", "role", "ip", "browser", "os", "device",
              "country", "city", "region", "isp", "is_vpn",
              "lat", "lng", "geo_acc",
              "tz", "screen", "connection", "mem_gb", "cpu_cores", "touch",
              "lang", "ref"]
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows(entries)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=login_log.csv"},
    )


@app.get("/admin/dataset")
def get_dataset(user: str = Depends(require_role("super_admin"))) -> JSONResponse:
    # ETag = the current data version; the editor sends it back as If-Match on
    # PUT so a concurrent edit by another super_admin is rejected, not clobbered.
    return JSONResponse(load_data(), headers={"ETag": _data_version()})


def _parse_ua(ua: str) -> tuple[str, str, str]:
    """Return (browser, os, device) parsed from User-Agent string."""
    device = "Mobile" if any(x in ua for x in ("Mobile", "Android", "iPhone", "iPad")) else "Desktop"
    ua_l = ua.lower()
    if "windows" in ua_l:       os_n = "Windows"
    elif "iphone" in ua_l:      os_n = "iOS"
    elif "ipad" in ua_l:        os_n = "iPadOS"
    elif "android" in ua_l:     os_n = "Android"
    elif "mac os x" in ua_l:    os_n = "macOS"
    elif "linux" in ua_l:       os_n = "Linux"
    else:                       os_n = "?"
    # Order matters: Edge contains "Chrome", Chrome contains "Safari"
    if "edg/" in ua_l:          br = "Edge"
    elif "chrome/" in ua_l:     br = "Chrome"
    elif "firefox/" in ua_l:    br = "Firefox"
    elif "safari/" in ua_l:     br = "Safari"
    else:                       br = "?"
    return br, os_n, device


def _geo_enrich(ts: str, ip: str) -> None:
    """Background thread: geo-lookup ip-api.com then patch the matching log entry."""
    import ipaddress
    try:
        if ipaddress.ip_address(ip).is_private:
            return
    except ValueError:
        return  # malformed IP — skip
    try:
        import httpx as _httpx
        resp = _httpx.get(
            f"http://ip-api.com/json/{ip}"
            "?fields=country,countryCode,city,regionName,isp,proxy,hosting",
            timeout=4.0,
        )
        if resp.status_code != 200:
            return
        geo = resp.json()
        if not LOGIN_LOG.exists():
            return
        with FileLock(str(LOG_LOCK_PATH), timeout=5):
            lines = LOGIN_LOG.read_text().splitlines()
            patched = False
            for i, line in enumerate(lines):
                try:
                    e = json.loads(line)
                    if e.get("ts") == ts:
                        e.update({
                            "country":    geo.get("country"),
                            "country_code": geo.get("countryCode"),
                            "city":       geo.get("city"),
                            "region":     geo.get("regionName"),
                            "isp":        geo.get("isp"),
                            "is_vpn":     bool(geo.get("proxy") or geo.get("hosting")),
                        })
                        lines[i] = json.dumps(e)
                        patched = True
                        break
                except Exception:
                    pass
            if patched:
                LOGIN_LOG.write_text("\n".join(lines) + "\n")
        # Also patch Supabase row
        _db_patch_login(ts, {
            "country":      geo.get("country"),
            "country_code": geo.get("countryCode"),
            "city":         geo.get("city"),
            "region":       geo.get("regionName"),
            "isp":          geo.get("isp"),
            "is_vpn":       bool(geo.get("proxy") or geo.get("hosting")),
        })
    except Exception:
        pass


def _log_login(username: str, role: str, request: Request, *, status: str = "ok") -> None:
    """Append one JSONL record per login attempt. Super-admin eyes only."""
    try:
        import logging as _lg
        import threading
        from datetime import datetime, timezone
        real_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else "?")
        )
        ua = request.headers.get("User-Agent", "?")
        browser, os_name, device = _parse_ua(ua)
        entry = {
            "ts":     datetime.now(timezone.utc).isoformat(),
            "status": status,
            "user":   username,
            "role":   role,
            "ip":     real_ip,
            "ua":     ua,
            "browser": browser,
            "os":     os_name,
            "device": device,
            "lang":   request.headers.get("Accept-Language", "").split(",")[0].strip() or None,
            "ref":    request.headers.get("Referer") or None,
        }
        LOGIN_LOG.parent.mkdir(exist_ok=True)
        with LOGIN_LOG.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")
        _lg.getLogger("trg.login").info(json.dumps(entry))
        # Persist to Supabase (best-effort, non-blocking)
        threading.Thread(target=_db_insert_login, args=(entry,), daemon=True).start()
        # Geo lookup in background — patches the entry we just wrote
        if status == "ok":
            threading.Thread(target=_geo_enrich, args=(entry["ts"], real_ip),
                             daemon=True).start()
    except Exception:
        pass  # never let logging break the login flow


def _audit(user: str, action: str, detail: str) -> None:
    """Append an accountability record for every dataset mutation."""
    try:
        AUDIT_LOG.parent.mkdir(exist_ok=True)
        from datetime import datetime, timezone
        line = f"{datetime.now(timezone.utc).isoformat()}\t{user}\t{action}\t{detail}\n"
        with AUDIT_LOG.open("a") as fh:
            fh.write(line)
    except Exception:
        pass  # never let audit logging break the request


@app.put("/admin/dataset")
def put_dataset(payload: dict[str, Any], request: Request,
                user: str = Depends(require_role("super_admin"))) -> dict[str, Any]:
    # Highest-impact action (overwrites the whole dataset). Blocked entirely on
    # read-only deploys; every accepted write is audit-logged with who + when.
    _csrf_check(request)
    if READONLY:
        _audit(user, "WRITE_BLOCKED", "TRG_READONLY enabled")
        raise HTTPException(status_code=403, detail="read-only deployment — dataset edits disabled")
    if "parliaments" not in payload:
        raise HTTPException(status_code=400, detail="payload missing 'parliaments'")
    # Optimistic concurrency: the client may send the version it loaded (If-Match
    # header, or a top-level _version field) so a stale full-document overwrite is
    # rejected with 409 rather than silently discarding another admin's edits.
    expected_version = request.headers.get("If-Match") or payload.pop("_version", None)
    try:
        hard, soft = run_validate(payload)
    except HTTPException:
        raise
    except Exception:
        # Malformed value types (e.g. a string where a count is expected) must not
        # crash into an opaque 500 — report a clean 422 to the admin instead.
        _audit(user, "WRITE_REJECTED", "validator error (malformed payload)")
        raise HTTPException(
            status_code=422,
            detail={"message": "integrity check could not run — payload malformed"})
    if hard:
        _audit(user, "WRITE_REJECTED", f"{len(hard)} hard violations")
        raise HTTPException(
            status_code=422,
            detail={
                "message": "integrity check failed — save aborted",
                "hard_violations": hard[:20],
                "hard_count": len(hard),
            },
        )
    save_data(payload, expected_version=expected_version)
    _audit(user, "WRITE_OK", f"parliaments={len(payload['parliaments'])} soft={len(soft)}")
    return {"ok": True, "by": user, "parliaments": len(payload["parliaments"]), "soft_warnings": len(soft)}
