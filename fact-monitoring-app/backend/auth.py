"""Supabase-backed Username/Password Authentication & Role-Based Access Control (RBAC).

Roles:
- admin   : Full station access across all plants, configuration, tag CRUD, and user management.
- senior  : Plant-scoped lead access (assigned plant_scope) — operational control for own plant + common read views.
- safety  : Station-wide Safety Department access — full Plume Map & receptor management, all-plant alarms/reports/historian, read-only tags.

Passwords use pure-Python stdlib scrypt hashing with unique per-user random salt.
Session tokens are CSPRNG strings stored SHA-256 hashed in Supabase public.app_sessions
(with automatic local SQLite fallback in app_state.db if Supabase is temporarily unreachable).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.config import SUPABASE_DB_URL
from backend.db import _get_state_conn

SESSION_COOKIE_NAME = "fact_session"
SESSION_TTL_HOURS = int(os.getenv("AUTH_SESSION_TTL_HOURS", "12"))
SEED_DEFAULT_PASSWORD = os.getenv("AUTH_DEFAULT_PASSWORD", "Fact@2026")
_SESSION_CACHE_TTL_SECONDS = 30.0
_SESSION_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _invalidate_user_cache(username: str | None = None, token_hash: str | None = None) -> None:
    if token_hash:
        _SESSION_CACHE.pop(token_hash, None)
    if username:
        uname = username.lower()
        for k in [k for k, (_, u) in _SESSION_CACHE.items() if u.get("username", "").lower() == uname]:
            _SESSION_CACHE.pop(k, None)

VALID_ROLES = ("admin", "senior", "safety")
ROLE_LABELS = {
    "admin": "Administrator",
    "senior": "Senior User",
    "safety": "Safety Department",
}

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")

SEED_USERS: list[tuple[str, str, str, str]] = [
    # (username, full_name, role, plant_scope)
    ("admin", "Station Administrator", "admin", "All facilities"),
    ("safety", "Safety Department Officer", "safety", "All facilities"),
    ("senior_ammonia", "Senior Lead — Ammonia Plant", "senior", "Ammonia Plant"),
    ("senior_cpp", "Senior Lead — Captive Power Plant", "senior", "Captive Power Plant"),
    ("senior_amophos", "Senior Lead — AMOPHOS Plants", "senior", "AMOPHOS Plants"),
    ("senior_etp", "Senior Lead — Fertilizer ETP Outlet 2", "senior", "Fertilizer ETP Outlet 2"),
    ("senior_sulphuric", "Senior Lead — Sulphuric & AS Plants", "senior", "Sulphuric & AS Plants"),
]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    """Hash a plaintext password using stdlib scrypt with a unique 16-byte random salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against scrypt$<salt_hex>$<hash_hex>."""
    try:
        scheme, salt_hex, hash_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _normalize_username(username: str) -> str:
    return (username or "").strip().lower()


def _format_user(row: dict[str, Any], auth_source: str = "supabase") -> dict[str, Any]:
    def _iso(v: Any) -> str | None:
        if v is None:
            return None
        return v.isoformat() if hasattr(v, "isoformat") else str(v)

    role = str(row["role"]).lower()
    plant_scope = row.get("plant_scope") or "All facilities"
    if role in ("admin", "safety"):
        plant_scope = "All facilities"

    return {
        "id": int(row["id"]),
        "username": row["username"],
        "fullName": row.get("full_name") or row["username"],
        "role": role,
        "roleLabel": ROLE_LABELS.get(role, role.title()),
        "plantScope": plant_scope,
        "isActive": bool(row.get("is_active", True)),
        "mustChangePassword": bool(row.get("must_change_password", False)),
        "createdAt": _iso(row.get("created_at")),
        "lastLoginAt": _iso(row.get("last_login_at")),
        "authSource": auth_source,
    }


def _init_sqlite_auth() -> None:
    with _get_state_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS auth_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL,
                plant_scope TEXT NOT NULL DEFAULT 'All facilities',
                is_active INTEGER NOT NULL DEFAULT 1,
                must_change_password INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                last_login_at TEXT
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            """
        )


def _sync_user_to_sqlite(user_row: dict[str, Any]) -> None:
    """Keep a local mirror of password hash & role for offline login fallback."""
    try:
        with _get_state_conn() as conn:
            conn.execute(
                """
                INSERT INTO auth_users (
                    username, password_hash, full_name, role, plant_scope,
                    is_active, must_change_password, created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    password_hash=excluded.password_hash,
                    full_name=excluded.full_name,
                    role=excluded.role,
                    plant_scope=excluded.plant_scope,
                    is_active=excluded.is_active,
                    must_change_password=excluded.must_change_password,
                    last_login_at=COALESCE(excluded.last_login_at, auth_users.last_login_at)
                """,
                (
                    user_row["username"],
                    user_row["password_hash"],
                    user_row["full_name"],
                    user_row["role"],
                    user_row["plant_scope"],
                    1 if user_row.get("is_active", True) else 0,
                    1 if user_row.get("must_change_password", False) else 0,
                    str(user_row.get("created_at") or _now_utc().isoformat()),
                    str(user_row["last_login_at"]) if user_row.get("last_login_at") else None,
                ),
            )
    except Exception:
        pass


def init_auth_db() -> str:
    """Create auth tables in Supabase PostgreSQL (primary) + SQLite mirror and seed initial accounts if empty."""
    _init_sqlite_auth()

    if SUPABASE_DB_URL:
        try:
            with psycopg.connect(SUPABASE_DB_URL, connect_timeout=6, autocommit=True, row_factory=dict_row) as pg:
                pg.execute(
                    """
                    CREATE TABLE IF NOT EXISTS public.app_users (
                        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                        username TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        full_name TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('admin', 'senior', 'safety')),
                        plant_scope TEXT NOT NULL DEFAULT 'All facilities',
                        is_active BOOLEAN NOT NULL DEFAULT TRUE,
                        must_change_password BOOLEAN NOT NULL DEFAULT TRUE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        last_login_at TIMESTAMPTZ
                    );
                    """
                )
                pg.execute(
                    """
                    CREATE TABLE IF NOT EXISTS public.app_sessions (
                        token_hash TEXT PRIMARY KEY,
                        user_id BIGINT NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        expires_at TIMESTAMPTZ NOT NULL
                    );
                    """
                )
                pg.execute(
                    "CREATE INDEX IF NOT EXISTS idx_app_sessions_expires ON public.app_sessions (expires_at)"
                )
                # Clean expired sessions on startup
                pg.execute("DELETE FROM public.app_sessions WHERE expires_at < NOW()")

                cnt = pg.execute("SELECT COUNT(*) AS cnt FROM public.app_users").fetchone()["cnt"]
                if int(cnt) == 0:
                    pw_hash = hash_password(SEED_DEFAULT_PASSWORD)
                    for uname, fname, role, plant in SEED_USERS:
                        pg.execute(
                            """
                            INSERT INTO public.app_users (username, password_hash, full_name, role, plant_scope, is_active, must_change_password)
                            VALUES (%s, %s, %s, %s, %s, TRUE, TRUE)
                            ON CONFLICT (username) DO NOTHING
                            """,
                            (uname, pw_hash, fname, role, plant),
                        )

                # Mirror all users to local SQLite for offline resilience
                all_pg_users = pg.execute("SELECT * FROM public.app_users ORDER BY id ASC").fetchall()
                for u in all_pg_users:
                    _sync_user_to_sqlite(dict(u))
            return "supabase"
        except Exception:
            pass

    # SQLite fallback seeding if Supabase unreachable
    with _get_state_conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM auth_users").fetchone()[0]
        if cnt == 0:
            now_iso = _now_utc().isoformat()
            pw_hash = hash_password(SEED_DEFAULT_PASSWORD)
            for uname, fname, role, plant in SEED_USERS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO auth_users (
                        username, password_hash, full_name, role, plant_scope,
                        is_active, must_change_password, created_at
                    ) VALUES (?, ?, ?, ?, ?, 1, 1, ?)
                    """,
                    (uname, pw_hash, fname, role, plant, now_iso),
                )
    return "sqlite"


def authenticate_user(username: str, password: str) -> tuple[dict[str, Any], str] | None:
    """Verify username & password against Supabase (fallback SQLite), returning (user_dict, raw_session_token)."""
    uname = _normalize_username(username)
    if not uname or not password:
        return None

    now = _now_utc()
    expires = now + timedelta(hours=SESSION_TTL_HOURS)
    raw_token = secrets.token_urlsafe(32)
    t_hash = _hash_token(raw_token)

    if SUPABASE_DB_URL:
        try:
            with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, autocommit=True, row_factory=dict_row) as pg:
                row = pg.execute(
                    "SELECT * FROM public.app_users WHERE LOWER(username) = %s LIMIT 1",
                    (uname,),
                ).fetchone()
                if not row or not row.get("is_active"):
                    return None
                if not verify_password(password, row["password_hash"]):
                    return None
                pg.execute("UPDATE public.app_users SET last_login_at = %s WHERE id = %s", (now, row["id"]))
                pg.execute(
                    "INSERT INTO public.app_sessions (token_hash, user_id, created_at, expires_at) VALUES (%s, %s, %s, %s)",
                    (t_hash, row["id"], now, expires),
                )
                row["last_login_at"] = now
                _sync_user_to_sqlite(dict(row))
                return _format_user(dict(row), auth_source="supabase"), raw_token
        except Exception:
            pass

    # SQLite fallback
    with _get_state_conn() as conn:
        row = conn.execute("SELECT * FROM auth_users WHERE LOWER(username) = ? LIMIT 1", (uname,)).fetchone()
        if not row or not row["is_active"]:
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        conn.execute("UPDATE auth_users SET last_login_at = ? WHERE id = ?", (now.isoformat(), row["id"]))
        conn.execute(
            "INSERT INTO auth_sessions (token_hash, user_id, username, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (t_hash, row["id"], row["username"], now.isoformat(), expires.isoformat()),
        )
        data = dict(row)
        data["last_login_at"] = now.isoformat()
        return _format_user(data, auth_source="sqlite"), raw_token


def get_session_user(raw_token: str | None) -> dict[str, Any] | None:
    """Resolve a session token to an active user dict (cached 30s, checks Supabase first, then SQLite)."""
    if not raw_token or len(raw_token) < 16:
        return None
    t_hash = _hash_token(raw_token)

    cached = _SESSION_CACHE.get(t_hash)
    if cached and (time.monotonic() - cached[0]) < _SESSION_CACHE_TTL_SECONDS:
        return dict(cached[1])

    if SUPABASE_DB_URL:
        try:
            with psycopg.connect(SUPABASE_DB_URL, connect_timeout=4, row_factory=dict_row) as pg:
                row = pg.execute(
                    """
                    SELECT u.*
                    FROM public.app_sessions s
                    JOIN public.app_users u ON u.id = s.user_id
                    WHERE s.token_hash = %s
                      AND s.expires_at > NOW()
                      AND u.is_active = TRUE
                    LIMIT 1
                    """,
                    (t_hash,),
                ).fetchone()
                if row:
                    user = _format_user(dict(row), auth_source="supabase")
                    _SESSION_CACHE[t_hash] = (time.monotonic(), user)
                    return dict(user)
                _SESSION_CACHE.pop(t_hash, None)
                return None
        except Exception:
            pass

    now_iso = _now_utc().isoformat()
    with _get_state_conn() as conn:
        row = conn.execute(
            """
            SELECT u.*, s.expires_at
            FROM auth_sessions s
            JOIN auth_users u ON LOWER(u.username) = LOWER(s.username)
            WHERE s.token_hash = ? AND u.is_active = 1
            LIMIT 1
            """,
            (t_hash,),
        ).fetchone()
        if not row:
            _SESSION_CACHE.pop(t_hash, None)
            return None
        if str(row["expires_at"]) <= now_iso:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (t_hash,))
            _SESSION_CACHE.pop(t_hash, None)
            return None
        user = _format_user(dict(row), auth_source="sqlite")
        _SESSION_CACHE[t_hash] = (time.monotonic(), user)
        return dict(user)


def revoke_session(raw_token: str | None) -> None:
    if not raw_token:
        return
    t_hash = _hash_token(raw_token)
    _invalidate_user_cache(token_hash=t_hash)
    if SUPABASE_DB_URL:
        try:
            with psycopg.connect(SUPABASE_DB_URL, connect_timeout=4, autocommit=True) as pg:
                pg.execute("DELETE FROM public.app_sessions WHERE token_hash = %s", (t_hash,))
        except Exception:
            pass
    try:
        with _get_state_conn() as conn:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (t_hash,))
    except Exception:
        pass


def list_users() -> list[dict[str, Any]]:
    if SUPABASE_DB_URL:
        try:
            with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, row_factory=dict_row) as pg:
                rows = pg.execute("SELECT * FROM public.app_users ORDER BY role ASC, username ASC").fetchall()
                return [_format_user(dict(r), auth_source="supabase") for r in rows]
        except Exception:
            pass
    with _get_state_conn() as conn:
        rows = conn.execute("SELECT * FROM auth_users ORDER BY role ASC, username ASC").fetchall()
        return [_format_user(dict(r), auth_source="sqlite") for r in rows]


def create_user(
    username: str,
    password: str,
    full_name: str,
    role: str,
    plant_scope: str = "All facilities",
) -> dict[str, Any]:
    uname = _normalize_username(username)
    if not USERNAME_RE.fullmatch(uname):
        raise ValueError("Username must be 3–32 characters (letters, digits, '.', '_', '-').")
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters.")
    role_norm = (role or "").strip().lower()
    if role_norm not in VALID_ROLES:
        raise ValueError(f"Role must be one of: {', '.join(VALID_ROLES)}.")
    scope = "All facilities" if role_norm in ("admin", "safety") else (plant_scope or "").strip()
    if role_norm == "senior" and (not scope or scope.lower() == "all facilities"):
        raise ValueError("Senior users must be assigned to a specific plant.")

    pw_hash = hash_password(password)
    fname = (full_name or uname).strip()

    if SUPABASE_DB_URL:
        with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, autocommit=True, row_factory=dict_row) as pg:
            row = pg.execute(
                """
                INSERT INTO public.app_users (username, password_hash, full_name, role, plant_scope, is_active, must_change_password)
                VALUES (%s, %s, %s, %s, %s, TRUE, FALSE)
                RETURNING *
                """,
                (uname, pw_hash, fname, role_norm, scope),
            ).fetchone()
            _sync_user_to_sqlite(dict(row))
            return _format_user(dict(row), auth_source="supabase")

    now_iso = _now_utc().isoformat()
    with _get_state_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO auth_users (username, password_hash, full_name, role, plant_scope, is_active, must_change_password, created_at)
            VALUES (?, ?, ?, ?, ?, 1, 0, ?)
            """,
            (uname, pw_hash, fname, role_norm, scope, now_iso),
        )
        row = conn.execute("SELECT * FROM auth_users WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _format_user(dict(row), auth_source="sqlite")


def update_user(
    user_id: int,
    *,
    full_name: str | None = None,
    role: str | None = None,
    plant_scope: str | None = None,
    is_active: bool | None = None,
    new_password: str | None = None,
    actor_username: str | None = None,
) -> dict[str, Any]:
    if SUPABASE_DB_URL:
        with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, autocommit=True, row_factory=dict_row) as pg:
            existing = pg.execute("SELECT * FROM public.app_users WHERE id = %s", (user_id,)).fetchone()
            if not existing:
                raise LookupError("User not found.")

            new_role = (role or existing["role"]).strip().lower()
            if new_role not in VALID_ROLES:
                raise ValueError(f"Role must be one of: {', '.join(VALID_ROLES)}.")
            new_active = existing["is_active"] if is_active is None else bool(is_active)
            if actor_username and existing["username"] == actor_username and (not new_active or new_role != "admin"):
                raise ValueError("You cannot disable or demote your own admin account.")

            new_scope = "All facilities" if new_role in ("admin", "safety") else (
                (plant_scope if plant_scope is not None else existing["plant_scope"]).strip()
            )
            if new_role == "senior" and (not new_scope or new_scope.lower() == "all facilities"):
                raise ValueError("Senior users must be assigned to a specific plant.")

            new_fname = (full_name if full_name is not None else existing["full_name"]).strip() or existing["username"]
            pw_hash = existing["password_hash"]
            must_chg = existing["must_change_password"]
            revoke_sessions = not new_active

            if new_password is not None and new_password != "":
                if len(new_password) < 6:
                    raise ValueError("Password must be at least 6 characters.")
                pw_hash = hash_password(new_password)
                must_chg = False
                revoke_sessions = True

            updated = pg.execute(
                """
                UPDATE public.app_users
                SET full_name=%s, role=%s, plant_scope=%s, is_active=%s, password_hash=%s, must_change_password=%s
                WHERE id=%s
                RETURNING *
                """,
                (new_fname, new_role, new_scope, new_active, pw_hash, must_chg, user_id),
            ).fetchone()
            if revoke_sessions:
                pg.execute("DELETE FROM public.app_sessions WHERE user_id = %s", (user_id,))
            _invalidate_user_cache(username=existing["username"])
            _sync_user_to_sqlite(dict(updated))
            return _format_user(dict(updated), auth_source="supabase")

    with _get_state_conn() as conn:
        existing = conn.execute("SELECT * FROM auth_users WHERE id = ?", (user_id,)).fetchone()
        if not existing:
            raise LookupError("User not found.")
        new_role = (role or existing["role"]).strip().lower()
        new_active = bool(existing["is_active"]) if is_active is None else bool(is_active)
        new_scope = "All facilities" if new_role in ("admin", "safety") else (
            (plant_scope if plant_scope is not None else existing["plant_scope"]).strip()
        )
        new_fname = (full_name if full_name is not None else existing["full_name"]).strip() or existing["username"]
        pw_hash = existing["password_hash"]
        if new_password:
            if len(new_password) < 6:
                raise ValueError("Password must be at least 6 characters.")
            pw_hash = hash_password(new_password)
        conn.execute(
            """
            UPDATE auth_users SET full_name=?, role=?, plant_scope=?, is_active=?, password_hash=?, must_change_password=0
            WHERE id=?
            """,
            (new_fname, new_role, new_scope, 1 if new_active else 0, pw_hash, user_id),
        )
        row = conn.execute("SELECT * FROM auth_users WHERE id = ?", (user_id,)).fetchone()
        return _format_user(dict(row), auth_source="sqlite")


def delete_user(user_id: int, actor_username: str | None = None) -> bool:
    if SUPABASE_DB_URL:
        with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, autocommit=True, row_factory=dict_row) as pg:
            existing = pg.execute("SELECT * FROM public.app_users WHERE id = %s", (user_id,)).fetchone()
            if not existing:
                return False
            if actor_username and existing["username"] == actor_username:
                raise ValueError("You cannot delete your own active admin account.")
            pg.execute("DELETE FROM public.app_users WHERE id = %s", (user_id,))
            _invalidate_user_cache(username=existing["username"])
            with _get_state_conn() as conn:
                conn.execute("DELETE FROM auth_users WHERE LOWER(username) = ?", (existing["username"].lower(),))
                conn.execute("DELETE FROM auth_sessions WHERE LOWER(username) = ?", (existing["username"].lower(),))
            return True

    with _get_state_conn() as conn:
        existing = conn.execute("SELECT * FROM auth_users WHERE id = ?", (user_id,)).fetchone()
        if not existing:
            return False
        if actor_username and existing["username"] == actor_username:
            raise ValueError("You cannot delete your own active admin account.")
        conn.execute("DELETE FROM auth_users WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
        return True


def change_own_password(username: str, current_password: str, new_password: str) -> dict[str, Any]:
    if len(new_password or "") < 6:
        raise ValueError("New password must be at least 6 characters.")
    uname = _normalize_username(username)

    if SUPABASE_DB_URL:
        with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, autocommit=True, row_factory=dict_row) as pg:
            row = pg.execute("SELECT * FROM public.app_users WHERE LOWER(username) = %s", (uname,)).fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                raise PermissionError("Current password is incorrect.")
            new_hash = hash_password(new_password)
            updated = pg.execute(
                "UPDATE public.app_users SET password_hash=%s, must_change_password=FALSE WHERE id=%s RETURNING *",
                (new_hash, row["id"]),
            ).fetchone()
            _invalidate_user_cache(username=uname)
            _sync_user_to_sqlite(dict(updated))
            return _format_user(dict(updated), auth_source="supabase")

    with _get_state_conn() as conn:
        row = conn.execute("SELECT * FROM auth_users WHERE LOWER(username) = ?", (uname,)).fetchone()
        if not row or not verify_password(current_password, row["password_hash"]):
            raise PermissionError("Current password is incorrect.")
        new_hash = hash_password(new_password)
        conn.execute(
            "UPDATE auth_users SET password_hash=?, must_change_password=0 WHERE id=?",
            (new_hash, row["id"]),
        )
        updated = conn.execute("SELECT * FROM auth_users WHERE id = ?", (row["id"],)).fetchone()
        return _format_user(dict(updated), auth_source="sqlite")


def plant_matches(user: dict[str, Any], target_plant: str | None) -> bool:
    """Return True if the user is allowed to access data belonging to target_plant."""
    if user["role"] in ("admin", "safety"):
        return True
    scope = (user.get("plantScope") or "").strip().lower()
    if not scope or scope == "all facilities":
        return True
    tp = (target_plant or "").strip().lower()
    return scope == tp or scope in tp
