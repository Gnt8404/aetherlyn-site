from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen
from uuid import UUID

from dotenv import load_dotenv
from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from content import NEWS

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

log = logging.getLogger("aetherlyn.site")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

PLAYER_ONLINE_TTL_SECONDS = 180
PRESENCE_TTL_SECONDS = 180
BRIDGE_CLOCK_SKEW_SECONDS = 300
LINK_CODE_TTL_MINUTES = 15
BRIDGE_NONCE_TTL_SECONDS = 600


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


app = Flask(__name__, instance_relative_config=False)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-this-secret-in-env"),
    BRIDGE_SECRET=os.getenv("BRIDGE_SECRET", ""),
    DATABASE_PATH=os.getenv("DATABASE_PATH", str(BASE_DIR / "instance" / "aetherlyn.sqlite3")),
    SERVER_HOST=os.getenv("SERVER_HOST", "107.161.154.218"),
    SERVER_PORT=int(os.getenv("SERVER_PORT", "25646")),
    SERVER_ADDRESS=os.getenv("SERVER_ADDRESS", "107.161.154.218:25646"),
    SERVER_NAME=os.getenv("SERVER_NAME", "Aetherlyn"),
    SERVER_VERSION=os.getenv("SERVER_VERSION", "Paper 1.21.11 · Java 25"),
    MAX_PLAYERS=int(os.getenv("MAX_PLAYERS", "20")),
    NEXT_WIPE_AT=os.getenv("NEXT_WIPE_AT", "2027-04-15T00:00:00+03:00"),
    BATTLEPASS_END=os.getenv("BATTLEPASS_END", "2027-05-15T23:59:59+03:00"),
    TG_URL=os.getenv("TG_URL", "https://t.me/aetherlyn"),
    SITE_URL=os.getenv("SITE_URL", "http://127.0.0.1:5000").rstrip("/"),
    TRUST_PROXY=env_bool("TRUST_PROXY", False),
    MAX_CONTENT_LENGTH=64 * 1024,
    GITHUB_BACKUP_TOKEN=os.getenv("GITHUB_BACKUP_TOKEN", "").strip(),
    GITHUB_BACKUP_REPO=os.getenv("GITHUB_BACKUP_REPO", "").strip(),
    GITHUB_BACKUP_BRANCH=os.getenv("GITHUB_BACKUP_BRANCH", "main").strip() or "main",
    GITHUB_BACKUP_PATH=os.getenv("GITHUB_BACKUP_PATH", "aetherlyn.sqlite3").strip().lstrip("/") or "aetherlyn.sqlite3",
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = env_bool("COOKIE_SECURE", False)
app.config["SESSION_COOKIE_NAME"] = "aetherlyn_session"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)

if app.config["TRUST_PROXY"]:
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nickname TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    mc_uuid TEXT,
    link_code TEXT,
    link_code_hash TEXT,
    link_expires TEXT,
    linked_at TEXT,
    created_at TEXT NOT NULL,
    last_login TEXT
);

CREATE TABLE IF NOT EXISTS player_stats (
    user_id INTEGER PRIMARY KEY,
    mc_nickname TEXT,
    mc_uuid TEXT,
    seals INTEGER NOT NULL DEFAULT 0,
    souls INTEGER NOT NULL DEFAULT 0,
    soul_fragments INTEGER NOT NULL DEFAULT 0,
    despair REAL NOT NULL DEFAULT 0,
    stat_strength INTEGER NOT NULL DEFAULT 0,
    stat_health INTEGER NOT NULL DEFAULT 0,
    stat_speed INTEGER NOT NULL DEFAULT 0,
    stat_luck INTEGER NOT NULL DEFAULT 0,
    battlepass_xp INTEGER NOT NULL DEFAULT 0,
    battlepass_tier INTEGER NOT NULL DEFAULT 0,
    battlepass_premium INTEGER NOT NULL DEFAULT 0,
    battlepass_available INTEGER NOT NULL DEFAULT 0,
    online INTEGER NOT NULL DEFAULT 0,
    last_seen TEXT,
    updated_at TEXT,
    extra_json TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS server_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    online_players INTEGER NOT NULL DEFAULT 0,
    max_players INTEGER NOT NULL DEFAULT 20,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS bridge_nonces (
    nonce TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket TEXT NOT NULL,
    key TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (bucket, key, window_start)
);

INSERT OR IGNORE INTO server_state (id, online_players, max_players) VALUES (1, 0, 20);
"""


def db_path() -> Path:
    return Path(app.config["DATABASE_PATH"])


# --- Optional off-machine SQLite persistence for hosts with an ephemeral disk -----
# When GITHUB_BACKUP_REPO + GITHUB_BACKUP_TOKEN are set, the site restores its
# database from a private GitHub repository on a cold start and uploads a fresh
# snapshot after writes. This keeps Render Free (no persistent disk) usable.
GITHUB_API = "https://api.github.com"
_github_timer: threading.Timer | None = None
_github_timer_lock = threading.Lock()
_github_upload_lock = threading.Lock()
_github_state = {"restore_ok": False, "sha": None}


def github_backup_configured() -> bool:
    return bool(app.config["GITHUB_BACKUP_TOKEN"] and app.config["GITHUB_BACKUP_REPO"])


def _github_path() -> str:
    repo = app.config["GITHUB_BACKUP_REPO"]
    path = quote(app.config["GITHUB_BACKUP_PATH"], safe="/")
    return f"/repos/{repo}/contents/{path}"


def _github_request(method: str, path: str, payload: dict | None = None, timeout: int = 25):
    headers = {
        "Authorization": f"Bearer {app.config['GITHUB_BACKUP_TOKEN']}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "aetherlyn-site",
    }
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    request = Request(GITHUB_API + path, data=body, method=method, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        raw = response.read()
        return response.status, (json.loads(raw.decode("utf-8")) if raw else None)


def _github_ref() -> str:
    return f"?ref={quote(app.config['GITHUB_BACKUP_BRANCH'])}"


def _valid_sqlite_snapshot(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            if handle.read(16) != b"SQLite format 3\x00":
                return False
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
        return bool(row and row[0] == "ok")
    except (OSError, sqlite3.Error):
        return False


def restore_database_from_github() -> None:
    if not github_backup_configured():
        return
    destination = db_path()
    try:
        _status, meta = _github_request("GET", _github_path() + _github_ref())
    except HTTPError as exc:
        if exc.code == 404:
            _github_state.update(restore_ok=True, sha=None)
            log.info("github backup: no database in %s yet", app.config["GITHUB_BACKUP_REPO"])
            return
        log.warning("github backup: restore skipped, HTTP %s", exc.code)
        return
    except Exception as exc:  # network errors must never prevent the site from starting
        log.warning("github backup: restore skipped, %s", type(exc).__name__)
        return
    if not isinstance(meta, dict) or not meta.get("content") or not meta.get("sha"):
        log.warning("github backup: unexpected restore response, skipping")
        return
    if destination.exists() and destination.stat().st_size > 0:
        _github_state.update(restore_ok=True, sha=meta["sha"])
        log.info("github backup: local database found, restore skipped")
        return
    try:
        raw = base64.b64decode(meta["content"])
    except Exception as exc:
        log.warning("github backup: invalid base64 payload, %s", type(exc).__name__)
        return
    temporary = destination.with_name(destination.name + ".github-restore")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(raw)
        if not _valid_sqlite_snapshot(temporary):
            log.warning("github backup: downloaded database failed integrity check")
            return
        os.replace(temporary, destination)
        for suffix in ("-wal", "-shm"):
            stale = Path(str(destination) + suffix)
            if stale.exists():
                stale.unlink()
        _github_state.update(restore_ok=True, sha=meta["sha"])
        log.info("github backup: database restored (%d bytes)", len(raw))
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def _database_snapshot() -> bytes | None:
    source = db_path()
    if not source.exists() or source.stat().st_size == 0:
        return None
    temporary = source.with_name(source.name + ".github-upload")
    try:
        if temporary.exists():
            temporary.unlink()
        src = sqlite3.connect(source, timeout=15)
        dst = sqlite3.connect(temporary)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return temporary.read_bytes()
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def _refresh_github_sha() -> bool:
    try:
        _status, meta = _github_request("GET", _github_path() + _github_ref())
    except HTTPError as exc:
        if exc.code == 404:
            _github_state["sha"] = None
            return True
        log.warning("github backup: sha refresh failed, HTTP %s", exc.code)
        return False
    except Exception as exc:
        log.warning("github backup: sha refresh failed, %s", type(exc).__name__)
        return False
    if isinstance(meta, dict) and meta.get("sha"):
        _github_state["sha"] = meta["sha"]
        return True
    return False


def upload_database_to_github() -> None:
    if not github_backup_configured() or not _github_state["restore_ok"]:
        return
    data = _database_snapshot()
    if data is None:
        return
    if len(data) > 900_000:
        log.error("github backup: snapshot is %d bytes, too large for the contents API", len(data))
        return
    encoded = base64.b64encode(data).decode("ascii")
    with _github_upload_lock:
        if not _github_state["restore_ok"]:
            return
        for _attempt in range(3):
            payload = {
                "message": "Update Aetherlyn database snapshot",
                "content": encoded,
                "branch": app.config["GITHUB_BACKUP_BRANCH"],
            }
            sha = _github_state.get("sha")
            if sha:
                payload["sha"] = sha
            try:
                _status, response = _github_request("PUT", _github_path(), payload, timeout=40)
            except HTTPError as exc:
                if exc.code in (409, 422) and _refresh_github_sha():
                    continue
                log.warning("github backup: upload failed, HTTP %s", exc.code)
                return
            except Exception as exc:
                log.warning("github backup: upload failed, %s", type(exc).__name__)
                return
            content = response.get("content") if isinstance(response, dict) else None
            if isinstance(content, dict) and content.get("sha"):
                _github_state["sha"] = content["sha"]
            log.info("github backup: uploaded %d bytes", len(data))
            return


def schedule_github_backup(delay: float = 1.5) -> None:
    global _github_timer
    if not github_backup_configured() or not _github_state["restore_ok"]:
        return
    with _github_timer_lock:
        if _github_timer is not None:
            _github_timer.cancel()
        timer = threading.Timer(delay, upload_database_to_github)
        timer.daemon = True
        _github_timer = timer
        timer.start()


def commit_db() -> None:
    """Commit the request-scoped SQLite connection and queue a remote snapshot."""
    g.db.commit()
    schedule_github_backup()


def connect_db() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    return connection


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect_db()
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def backup_database(reason: str) -> Path | None:
    source = db_path()
    if not source.exists() or source.stat().st_size == 0:
        return None
    backup_dir = source.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"{source.stem}-{stamp}-{reason}.sqlite3"
    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    backups = sorted(backup_dir.glob(f"{source.stem}-*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in backups[20:]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def init_db() -> None:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(path, timeout=15)
    raw.row_factory = sqlite3.Row
    try:
        raw.execute("PRAGMA journal_mode = WAL")
        raw.executescript(SCHEMA)
        user_cols = {row["name"] for row in raw.execute("PRAGMA table_info(users)")}
        stats_cols = {row["name"] for row in raw.execute("PRAGMA table_info(player_stats)")}
        alters = []
        if "link_code_hash" not in user_cols:
            alters.append("ALTER TABLE users ADD COLUMN link_code_hash TEXT")
        if "battlepass_available" not in stats_cols:
            alters.append("ALTER TABLE player_stats ADD COLUMN battlepass_available INTEGER NOT NULL DEFAULT 0")
        legacy_codes = raw.execute(
            "SELECT id, link_code FROM users WHERE link_code IS NOT NULL AND link_code <> '' AND link_code_hash IS NULL"
        ).fetchall()
        if alters or legacy_codes:
            backup = backup_database("pre-migration")
            if backup:
                log.info("database backup before migration: %s", backup.name)
            for statement in alters:
                raw.execute(statement)
            for row in legacy_codes:
                raw.execute(
                    "UPDATE users SET link_code_hash = ?, link_code = NULL WHERE id = ?",
                    (hash_link_code(str(row["link_code"]).strip().upper()), row["id"]),
                )
            if stats_cols and "battlepass_available" in alters:
                raw.execute(
                    "UPDATE player_stats SET battlepass_available = 1 "
                    "WHERE battlepass_xp > 0 OR battlepass_tier > 0 OR battlepass_premium > 0"
                )
            raw.commit()
        raw.execute("INSERT OR IGNORE INTO server_state (id, online_players, max_players) VALUES (1, 0, ?)", (app.config["MAX_PLAYERS"],))
        raw.commit()
    finally:
        raw.close()


app.teardown_appcontext(close_db)


def client_ip() -> str:
    return (request.remote_addr or "unknown")[:64]


def rate_limited(bucket: str, limit: int, window_seconds: int, key: str) -> bool:
    """Fixed-window limiter persisted in SQLite so it works across workers."""
    now = int(time.time())
    window_start = now - (now % window_seconds)
    db = get_db()
    try:
        db.execute(
            "INSERT INTO rate_limits (bucket, key, window_start, count) VALUES (?, ?, ?, 1) "
            "ON CONFLICT(bucket, key, window_start) DO UPDATE SET count = count + 1",
            (bucket, key[:200], window_start),
        )
        row = db.execute(
            "SELECT count FROM rate_limits WHERE bucket = ? AND key = ? AND window_start = ?",
            (bucket, key[:200], window_start),
        ).fetchone()
        if secrets.randbelow(100) == 0:
            db.execute("DELETE FROM rate_limits WHERE window_start < ?", (now - 86400,))
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return False
    return bool(row and row["count"] > limit)


@app.before_request
def before_request() -> None:
    g.db = get_db()
    g.user = None
    user_id = session.get("user_id")
    if user_id:
        user = g.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            session.clear()
        else:
            g.user = user


def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def check_csrf() -> None:
    expected = session.get("_csrf")
    received = request.form.get("csrf_token", "")
    if not expected or not received or not hmac.compare_digest(expected, received):
        abort(400, "Некорректный CSRF-токен. Обновите страницу и попробуйте снова.")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Сначала войдите в профиль.", "info")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def normalize_nickname(value: str) -> str:
    return (value or "").strip()


def valid_nickname(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", value))


def generate_link_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"AETHER-{raw[:4]}-{raw[4:]}"


def hash_link_code(code: str) -> str:
    key = str(app.config["SECRET_KEY"]).encode("utf-8")
    normalized = re.sub(r"\s+", "", code or "").upper().encode("utf-8")
    return hmac.new(key, b"aetherlyn-link-code:" + normalized, hashlib.sha256).hexdigest()


def get_avatar(nickname: str) -> str:
    safe = normalize_nickname(nickname) or "Steve"
    return f"https://mc-heads.net/avatar/{safe}/256"


def get_user_stats(user_id: int):
    return g.db.execute("SELECT * FROM player_stats WHERE user_id = ?", (user_id,)).fetchone()


def issue_link_code(user_id: int) -> str:
    code = generate_link_code()
    expires = utcnow() + timedelta(minutes=LINK_CODE_TTL_MINUTES)
    g.db.execute(
        "UPDATE users SET link_code_hash = ?, link_code = NULL, link_expires = ? WHERE id = ?",
        (hash_link_code(code), iso(expires), user_id),
    )
    commit_db()
    session["link_code"] = {"uid": user_id, "code": code, "exp": iso(expires)}
    return code


def ensure_link_code(user) -> str | None:
    """Returns the code to display. Only an HMAC hash of the code is stored in the database."""
    if user["linked_at"]:
        session.pop("link_code", None)
        return None
    expires = parse_iso(user["link_expires"])
    stored_hash = user["link_code_hash"]
    if not stored_hash or not expires or expires <= utcnow():
        return issue_link_code(user["id"])
    shown = session.get("link_code")
    if isinstance(shown, dict) and shown.get("uid") == user["id"] and shown.get("code"):
        shown_exp = parse_iso(shown.get("exp"))
        if (
            shown_exp
            and shown_exp > utcnow()
            and hmac.compare_digest(hash_link_code(str(shown["code"])), stored_hash)
        ):
            return str(shown["code"])
    return issue_link_code(user["id"])


def player_online(stats) -> bool:
    if stats is None:
        return False
    try:
        if not stats["online"]:
            return False
    except (KeyError, IndexError, TypeError):
        return False
    seen = parse_iso(stats["last_seen"])
    return bool(seen and (utcnow() - seen).total_seconds() <= PLAYER_ONLINE_TTL_SECONDS)


def server_presence(db=None) -> dict:
    db = db or g.db
    row = db.execute("SELECT * FROM server_state WHERE id = 1").fetchone()
    updated = parse_iso(row["updated_at"]) if row else None
    bridge_online = bool(updated and (utcnow() - updated).total_seconds() <= PRESENCE_TTL_SECONDS)
    return {
        "online": row["online_players"] if (row and bridge_online) else 0,
        "max": row["max_players"] if row else app.config["MAX_PLAYERS"],
        "bridge_online": bridge_online,
        "updated_at": iso(updated) if updated else None,
    }


def wipe_info() -> dict:
    target = parse_iso(app.config["NEXT_WIPE_AT"]) or (utcnow() + timedelta(days=120))
    delta = target - utcnow()
    total_seconds = max(0, int(delta.total_seconds()))
    return {
        "target": target,
        "days": total_seconds // 86400,
        "hours": (total_seconds // 3600) % 24,
        "minutes": (total_seconds // 60) % 60,
        "seconds": total_seconds % 60,
        "passed": delta.total_seconds() <= 0,
    }


def season_info(stats) -> dict | None:
    if stats is None:
        return None
    try:
        available = bool(stats["battlepass_available"])
    except (KeyError, IndexError, TypeError):
        available = False
    if not available:
        return None
    tier = int(stats["battlepass_tier"] or 0)
    xp = int(stats["battlepass_xp"] or 0)
    end = parse_iso(app.config["BATTLEPASS_END"])
    return {
        "available": True,
        "tier": tier,
        "xp": xp,
        "premium": bool(stats["battlepass_premium"]),
        "progress": max(0, min(100, tier)),
        "ends": end,
        "active": bool(end and end > utcnow()),
    }


@app.template_filter("dt")
def datetime_filter(value):
    parsed = parse_iso(value) if isinstance(value, str) else value
    if not parsed:
        return "—"
    return parsed.strftime("%d.%m.%Y %H:%M UTC")


@app.template_filter("day")
def day_filter(value):
    parsed = parse_iso(value) if isinstance(value, str) else value
    if not parsed:
        return "—"
    return parsed.strftime("%d.%m.%Y")


@app.template_filter("num")
def number_filter(value):
    try:
        return f"{int(value):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


def public_site_config() -> dict:
    keys = (
        "SERVER_NAME", "SERVER_HOST", "SERVER_PORT", "SERVER_ADDRESS", "SERVER_VERSION",
        "MAX_PLAYERS", "NEXT_WIPE_AT", "BATTLEPASS_END", "TG_URL", "SITE_URL",
    )
    return {key: app.config[key] for key in keys}


app.jinja_env.globals.update(
    csrf_token=csrf_token,
    site=public_site_config(),
    wipe=wipe_info,
    get_avatar=get_avatar,
    player_online=player_online,
    season_info=season_info,
)


@app.context_processor
def inject_globals():
    presence = server_presence(g.db) if g.get("db") else {"online": 0, "max": app.config["MAX_PLAYERS"], "bridge_online": False, "updated_at": None}
    return {
        "current_user": g.get("user"),
        "server_online": presence["online"],
        "server_max": presence["max"],
        "bridge_online": presence["bridge_online"],
        "server_updated_at": presence["updated_at"],
        "wipe_data": wipe_info(),
        "site_url": app.config["SITE_URL"],
    }


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: https://mc-heads.net https://crafatar.com; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
        "font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    if app.config["SITE_URL"].startswith("https://") or request.is_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.endpoint in {"profile", "leaderboard", "login", "register", "api_status", "mc_link", "mc_sync", "mc_profile"}:
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.route("/")
def index():
    top = g.db.execute(
        """
        SELECT u.id AS user_id, u.nickname, u.mc_uuid, p.*
        FROM users u JOIN player_stats p ON p.user_id = u.id
        WHERE u.linked_at IS NOT NULL
        ORDER BY p.seals DESC, p.souls DESC, u.nickname COLLATE NOCASE
        LIMIT 5
        """
    ).fetchall()
    linked_count = g.db.execute("SELECT COUNT(*) AS c FROM users WHERE linked_at IS NOT NULL").fetchone()["c"]
    return render_template(
        "index.html",
        top=top,
        linked_count=linked_count,
        news=NEWS[:2],
        season_end=parse_iso(app.config["BATTLEPASS_END"]),
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("profile"))
    if request.method == "POST":
        if rate_limited("register", 5, 3600, client_ip()):
            flash("Слишком много попыток регистрации. Попробуйте через час.", "error")
            return render_template("register.html", nickname=""), 429
        check_csrf()
        nickname = normalize_nickname(request.form.get("nickname", ""))
        password = request.form.get("password", "")
        confirm = request.form.get("password_confirm", "")
        errors = []
        if not valid_nickname(nickname):
            errors.append("Ник: 3–16 символов, только латиница, цифры и подчёркивание.")
        if len(password) < 8:
            errors.append("Пароль должен быть не короче 8 символов.")
        if len(password) > 128:
            errors.append("Пароль слишком длинный.")
        if password != confirm:
            errors.append("Пароли не совпадают.")
        if not errors:
            existing = g.db.execute("SELECT id FROM users WHERE nickname = ?", (nickname,)).fetchone()
            if existing:
                errors.append("Этот ник уже зарегистрирован на сайте. Попробуйте войти.")
        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("register.html", nickname=nickname), 422
        cursor = g.db.execute(
            "INSERT INTO users (nickname, password_hash, created_at) VALUES (?, ?, ?)",
            (nickname, generate_password_hash(password), iso(utcnow())),
        )
        g.db.commit()
        session.clear()
        session["user_id"] = cursor.lastrowid
        session.permanent = True
        issue_link_code(cursor.lastrowid)
        flash("Профиль создан. Теперь привяжите его к персонажу в игре.", "success")
        return redirect(url_for("profile"))
    return render_template("register.html", nickname="")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("profile"))
    next_url = request.args.get("next") or request.form.get("next") or ""
    if next_url and (urlparse(next_url).netloc or not next_url.startswith("/") or next_url.startswith("//")):
        next_url = ""
    if request.method == "POST":
        nickname = normalize_nickname(request.form.get("nickname", ""))
        if rate_limited("login", 15, 600, f"{client_ip()}|{nickname.lower()}"):
            flash("Слишком много попыток входа. Подождите десять минут.", "error")
            return render_template("login.html", nickname=nickname, next_url=next_url), 429
        check_csrf()
        password = request.form.get("password", "")
        user = g.db.execute("SELECT * FROM users WHERE nickname = ?", (nickname,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Неверный ник или пароль.", "error")
            return render_template("login.html", nickname=nickname, next_url=next_url), 401
        session.clear()
        session["user_id"] = user["id"]
        session.permanent = True
        g.db.execute("UPDATE users SET last_login = ? WHERE id = ?", (iso(utcnow()), user["id"]))
        commit_db()
        flash("С возвращением в Aetherlyn.", "success")
        return redirect(next_url or url_for("profile"))
    return render_template("login.html", nickname="", next_url=next_url)


@app.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    flash("Вы вышли из профиля.", "info")
    return redirect(url_for("index"))


@app.route("/profile")
@login_required
def profile():
    code = ensure_link_code(g.user)
    stats = get_user_stats(g.user["id"])
    user = g.db.execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    return render_template(
        "profile.html",
        user=user,
        stats=stats,
        link_code=code,
        online_now=player_online(stats),
        season=season_info(stats),
    )


@app.route("/profile/link-code", methods=["POST"])
@login_required
def regenerate_link_code():
    check_csrf()
    if rate_limited("link-code", 8, 900, str(g.user["id"])):
        flash("Слишком часто. Новый код можно запросить через несколько минут.", "error")
        return redirect(url_for("profile"))
    if g.user["linked_at"]:
        flash("Профиль уже привязан к персонажу.", "info")
        return redirect(url_for("profile"))
    issue_link_code(g.user["id"])
    flash("Новый код привязки создан. Он действует 15 минут.", "success")
    return redirect(url_for("profile"))


@app.route("/leaderboard")
def leaderboard():
    sort = request.args.get("sort", "seals")
    if sort not in {"seals", "souls", "despair"}:
        sort = "seals"
    order = {
        "seals": "p.seals DESC, p.souls DESC, p.despair DESC",
        "souls": "p.souls DESC, p.seals DESC, p.despair DESC",
        "despair": "p.despair DESC, p.seals DESC, p.souls DESC",
    }[sort]
    positioned_sql = f"""
        WITH positioned AS (
            SELECT u.id AS user_id, u.nickname, p.*,
                   ROW_NUMBER() OVER (ORDER BY {order}, u.nickname COLLATE NOCASE) AS pos
            FROM users u JOIN player_stats p ON p.user_id = u.id
            WHERE u.linked_at IS NOT NULL
        )
    """
    rows = g.db.execute(positioned_sql + " SELECT * FROM positioned ORDER BY pos LIMIT 100").fetchall()
    my_position = None
    if g.user is not None:
        my_row = g.db.execute(positioned_sql + " SELECT pos FROM positioned WHERE user_id = ?", (g.user["id"],)).fetchone()
        my_position = my_row["pos"] if my_row else None
    total = g.db.execute("SELECT COUNT(*) AS c FROM users WHERE linked_at IS NOT NULL").fetchone()["c"]
    return render_template("leaderboard.html", rows=rows, sort=sort, my_position=my_position, total=total)


@app.route("/news")
def news():
    return render_template("news.html", news=NEWS)


@app.route("/api/status")
def api_status():
    db = g.db
    presence = server_presence(db)
    season_end = parse_iso(app.config["BATTLEPASS_END"])
    return jsonify(
        {
            "server": app.config["SERVER_NAME"],
            "address": app.config["SERVER_ADDRESS"],
            "online": presence["online"],
            "max": presence["max"],
            "bridge_online": presence["bridge_online"],
            "status_updated_at": presence["updated_at"],
            "wipe": wipe_info()["target"].isoformat(),
            "battlepass_end": season_end.isoformat() if season_end else None,
            "linked_accounts": db.execute("SELECT COUNT(*) AS c FROM users WHERE linked_at IS NOT NULL").fetchone()["c"],
        }
    )


@app.route("/healthz")
def healthz():
    g.db.execute("SELECT 1").fetchone()
    return jsonify({"ok": True, "service": "aetherlyn-site"})


def binary_body() -> bytes:
    return request.get_data(cache=True)


def verify_bridge() -> tuple[bool, tuple | None]:
    if rate_limited("bridge-api", 600, 60, client_ip()):
        return False, (jsonify({"ok": False, "error": "rate_limited"}), 429)
    secret = app.config["BRIDGE_SECRET"]
    if not secret:
        return False, (jsonify({"ok": False, "error": "bridge_disabled"}), 503)
    timestamp = request.headers.get("X-Bridge-Timestamp", "").strip()
    nonce = request.headers.get("X-Bridge-Nonce", "").strip()
    signature = request.headers.get("X-Bridge-Signature", "").strip()
    if not timestamp or not signature or not nonce:
        return False, (jsonify({"ok": False, "error": "missing_signature"}), 401)
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", nonce):
        return False, (jsonify({"ok": False, "error": "bad_nonce"}), 401)
    try:
        timestamp_int = int(timestamp)
    except ValueError:
        return False, (jsonify({"ok": False, "error": "bad_timestamp"}), 401)
    if abs(time.time() - timestamp_int) > BRIDGE_CLOCK_SKEW_SECONDS:
        return False, (jsonify({"ok": False, "error": "stale_timestamp"}), 401)
    body = binary_body()
    signed = timestamp.encode("ascii") + b"." + nonce.encode("ascii") + b"." + body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return False, (jsonify({"ok": False, "error": "bad_signature"}), 401)
    now = int(time.time())
    try:
        g.db.execute("DELETE FROM bridge_nonces WHERE expires_at < ?", (now,))
        g.db.execute(
            "INSERT INTO bridge_nonces (nonce, expires_at) VALUES (?, ?)",
            (nonce, now + BRIDGE_NONCE_TTL_SECONDS),
        )
        g.db.commit()
    except sqlite3.IntegrityError:
        g.db.rollback()
        return False, (jsonify({"ok": False, "error": "replay_detected"}), 401)
    return True, None


def canonical_uuid(value) -> str | None:
    try:
        return str(UUID(str(value).strip()))
    except (ValueError, AttributeError, TypeError):
        return None


@app.route("/api/mc/link", methods=["POST"])
def mc_link():
    ok, error = verify_bridge()
    if not ok:
        return error
    payload = request.get_json(silent=True) or {}
    code = re.sub(r"\s+", "", str(payload.get("code", ""))).upper()
    nickname = normalize_nickname(str(payload.get("nickname", "")))
    uuid = canonical_uuid(payload.get("uuid"))
    if not code or not uuid or not nickname:
        return jsonify({"ok": False, "error": "missing_fields"}), 400
    user = g.db.execute("SELECT * FROM users WHERE link_code_hash = ?", (hash_link_code(code),)).fetchone()
    if user is None:
        return jsonify({"ok": False, "error": "code_not_found"}), 404
    expires = parse_iso(user["link_expires"])
    if not expires or expires < utcnow():
        return jsonify({"ok": False, "error": "code_expired"}), 410
    if user["linked_at"]:
        return jsonify({"ok": False, "error": "already_linked"}), 409
    if user["nickname"].casefold() != nickname.casefold():
        return jsonify({"ok": False, "error": "nickname_mismatch"}), 403
    taken = g.db.execute(
        "SELECT id FROM users WHERE lower(mc_uuid) = lower(?) AND linked_at IS NOT NULL AND id <> ?",
        (uuid, user["id"]),
    ).fetchone()
    if taken:
        return jsonify({"ok": False, "error": "uuid_taken"}), 409
    now = iso(utcnow())
    g.db.execute(
        "UPDATE users SET mc_uuid = ?, linked_at = ?, link_code = NULL, link_code_hash = NULL, link_expires = NULL WHERE id = ?",
        (uuid, now, user["id"]),
    )
    g.db.execute(
        """
        INSERT INTO player_stats (user_id, mc_nickname, mc_uuid, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET mc_nickname = excluded.mc_nickname, mc_uuid = excluded.mc_uuid
        """,
        (user["id"], user["nickname"], uuid, now),
    )
    commit_db()
    shown = session.get("link_code")
    if isinstance(shown, dict) and shown.get("uid") == user["id"]:
        session.pop("link_code", None)
    return jsonify({"ok": True, "nickname": user["nickname"], "linked_at": now})


def to_int(value, default: int = 0, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = default
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def to_float(value, default: float = 0.0, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


@app.route("/api/mc/sync", methods=["POST"])
def mc_sync():
    ok, error = verify_bridge()
    if not ok:
        return error
    payload = request.get_json(silent=True) or {}
    has_presence = "online_count" in payload or "max_players" in payload
    uuid = payload.get("uuid")
    now = iso(utcnow())
    if not uuid:
        if not has_presence:
            return jsonify({"ok": False, "error": "missing_uuid"}), 400
        g.db.execute(
            "UPDATE server_state SET online_players = ?, max_players = ?, updated_at = ? WHERE id = 1",
            (
                to_int(payload.get("online_count"), minimum=0, maximum=10_000),
                to_int(payload.get("max_players"), default=app.config["MAX_PLAYERS"], minimum=1, maximum=10_000),
                now,
            ),
        )
        commit_db()
        return jsonify({"ok": True, "presence": True, "updated_at": now})
    uuid = canonical_uuid(uuid)
    if not uuid:
        return jsonify({"ok": False, "error": "bad_uuid"}), 400
    user = g.db.execute(
        "SELECT * FROM users WHERE lower(mc_uuid) = lower(?) AND linked_at IS NOT NULL", (uuid,)
    ).fetchone()
    if user is None:
        return jsonify({"ok": False, "error": "not_linked"}), 404
    bp_keys = ("battlepass_xp", "battlepass_tier", "battlepass_premium")
    bp_available = 1 if any(key in payload for key in bp_keys) else 0
    nickname = normalize_nickname(str(payload.get("nickname", user["nickname"])))
    if not valid_nickname(nickname):
        nickname = user["nickname"]
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    g.db.execute(
        """
        INSERT INTO player_stats (
            user_id, mc_nickname, mc_uuid, seals, souls, soul_fragments, despair,
            stat_strength, stat_health, stat_speed, stat_luck,
            battlepass_xp, battlepass_tier, battlepass_premium, battlepass_available,
            online, last_seen, updated_at, extra_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            mc_nickname = excluded.mc_nickname,
            mc_uuid = excluded.mc_uuid,
            seals = excluded.seals,
            souls = excluded.souls,
            soul_fragments = excluded.soul_fragments,
            despair = excluded.despair,
            stat_strength = excluded.stat_strength,
            stat_health = excluded.stat_health,
            stat_speed = excluded.stat_speed,
            stat_luck = excluded.stat_luck,
            battlepass_xp = excluded.battlepass_xp,
            battlepass_tier = excluded.battlepass_tier,
            battlepass_premium = excluded.battlepass_premium,
            battlepass_available = excluded.battlepass_available,
            online = excluded.online,
            last_seen = excluded.last_seen,
            updated_at = excluded.updated_at,
            extra_json = excluded.extra_json
        """,
        (
            user["id"],
            nickname,
            uuid,
            to_int(payload.get("seals"), maximum=2_000_000_000),
            to_int(payload.get("souls"), maximum=2_000_000_000),
            to_int(payload.get("soul_fragments"), maximum=2_000_000_000),
            to_float(payload.get("despair"), minimum=0, maximum=100),
            to_int(payload.get("stat_strength"), maximum=10_000),
            to_int(payload.get("stat_health"), maximum=10_000),
            to_int(payload.get("stat_speed"), maximum=10_000),
            to_int(payload.get("stat_luck"), maximum=10_000),
            to_int(payload.get("battlepass_xp"), maximum=2_000_000_000),
            to_int(payload.get("battlepass_tier"), maximum=10_000),
            1 if payload.get("battlepass_premium") else 0,
            bp_available,
            1 if payload.get("online") else 0,
            now,
            now,
            json.dumps(extra, ensure_ascii=False)[:4000],
        ),
    )
    if has_presence:
        g.db.execute(
            "UPDATE server_state SET online_players = ?, max_players = ?, updated_at = ? WHERE id = 1",
            (
                to_int(payload.get("online_count"), minimum=0, maximum=10_000),
                to_int(payload.get("max_players"), default=app.config["MAX_PLAYERS"], minimum=1, maximum=10_000),
                now,
            ),
        )
    commit_db()
    return jsonify({"ok": True, "nickname": user["nickname"], "linked": True, "updated_at": now})


@app.route("/api/mc/profile", methods=["POST"])
def mc_profile():
    ok, error = verify_bridge()
    if not ok:
        return error
    payload = request.get_json(silent=True) or {}
    uuid = canonical_uuid(payload.get("uuid"))
    if not uuid:
        return jsonify({"ok": False, "error": "bad_uuid"}), 400
    user = g.db.execute(
        "SELECT * FROM users WHERE lower(mc_uuid) = lower(?) AND linked_at IS NOT NULL", (uuid,)
    ).fetchone()
    if user is None:
        return jsonify({"ok": True, "linked": False})
    stats = g.db.execute("SELECT * FROM player_stats WHERE user_id = ?", (user["id"],)).fetchone()
    return jsonify(
        {
            "ok": True,
            "linked": True,
            "nickname": user["nickname"],
            "linked_at": user["linked_at"],
            "online": player_online(stats),
            "stats": {
                "seals": stats["seals"] if stats else 0,
                "souls": stats["souls"] if stats else 0,
                "soul_fragments": stats["soul_fragments"] if stats else 0,
                "despair": stats["despair"] if stats else 0,
                "battlepass": season_info(stats),
                "updated_at": stats["updated_at"] if stats else None,
            },
        }
    )


def error_page(code: int, title: str, message: str):
    return render_template("error.html", code=code, title=title, message=message), code


@app.errorhandler(400)
def bad_request(error):
    return error_page(400, "Запрос не понят", str(getattr(error, "description", "")) or "Проверьте запрос и попробуйте снова.")


@app.errorhandler(403)
def forbidden(_error):
    return error_page(403, "Закрытая дверь", "У вас нет доступа к этому разделу.")


@app.errorhandler(404)
def not_found(_error):
    return error_page(404, "Страница ушла в туман", "Такой страницы нет. Возможно, её унесло течением Бездны.")


@app.errorhandler(405)
def method_not_allowed(_error):
    return error_page(405, "Так нельзя", "Этот адрес не принимает такой запрос.")


@app.errorhandler(413)
def request_too_large(_error):
    return error_page(413, "Слишком много", "Запрос оказался больше, чем сайт готов принять.")


@app.errorhandler(429)
def too_many_requests(_error):
    return error_page(429, "Слишком часто", "Сделайте паузу на пару минут и попробуйте снова.")


@app.errorhandler(500)
def server_error(_error):
    try:
        g.db.rollback()
    except Exception:
        pass
    return error_page(500, "Что-то сломалось", "Сайт споткнулся о собственные руны. Мы уже смотрим, что не так.")


restore_database_from_github()
init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=env_bool("FLASK_DEBUG", False))
