"""End-to-end smoke test for the Aetherlyn site using Flask's test client.

Runs against a throwaway SQLite database so it never touches real data.

Usage (from the aetherlyn-site folder):
    .venv\\Scripts\\python.exe tests\\smoke_test.py
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path

SITE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SITE_DIR))

TMP = SITE_DIR / f".smoke-test-{os.getpid()}"
TMP.mkdir(exist_ok=True)
os.environ["DATABASE_PATH"] = str(TMP / "test.sqlite3")
os.environ["SECRET_KEY"] = "smoke-test-secret-key-not-for-production"
os.environ["BRIDGE_SECRET"] = "smoke-test-bridge-secret-not-for-production"
os.environ["SITE_URL"] = "http://127.0.0.1:5000"
os.environ["NEXT_WIPE_AT"] = "2027-04-15T00:00:00+03:00"
os.environ["BATTLEPASS_END"] = "2027-05-15T23:59:59+03:00"
os.environ["COOKIE_SECURE"] = "0"
os.environ["TRUST_PROXY"] = "0"

import app as site  # noqa: E402

CHECKED = 0


def check(condition: bool, label: str) -> None:
    global CHECKED
    CHECKED += 1
    if not condition:
        raise AssertionError(f"FAILED: {label}")
    print(f"  ok  {label}")


def sign_headers(body: bytes, nonce: str | None = None) -> dict[str, str]:
    timestamp = str(int(time.time()))
    nonce = nonce or uuid.uuid4().hex
    signed = timestamp.encode() + b"." + nonce.encode() + b"." + body
    signature = hmac.new(site.app.config["BRIDGE_SECRET"].encode(), signed, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Bridge-Timestamp": timestamp,
        "X-Bridge-Nonce": nonce,
        "X-Bridge-Signature": signature,
    }


def bridge_post(client, path: str, payload: dict, nonce: str | None = None):
    body = json.dumps(payload).encode()
    return client.post(path, data=body, headers=sign_headers(body, nonce))


def csrf_from_session(client) -> str:
    with client.session_transaction() as sess:
        token = sess.get("_csrf")
        if token is None:
            client.get("/")
            with client.session_transaction() as sess2:
                token = sess2["_csrf"]
        return token


def main() -> int:
    client = site.app.test_client()

    print("[1] public pages")
    page = client.get("/")
    check(page.status_code == 200, "GET / 200")
    check("Хроники Бездны" in page.get_data(as_text=True), "home shows brand tagline")
    check(client.get("/news").status_code == 200, "GET /news 200")
    check(client.get("/leaderboard").status_code == 200, "GET /leaderboard 200")
    check(client.get("/healthz").get_json()["ok"] is True, "GET /healthz ok")
    missing = client.get("/totally-missing")
    check(missing.status_code == 404 and "Страница ушла в туман" in missing.get_data(as_text=True), "404 human page")

    print("[2] registration + session")
    client.get("/register")
    csrf = csrf_from_session(client)
    response = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "nickname": "SmokeTest",
            "password": "correct horse battery",
            "password_confirm": "correct horse battery",
        },
        follow_redirects=True,
    )
    html = response.get_data(as_text=True)
    check(response.status_code == 200 and "SmokeTest" in html, "register redirects to profile")
    code_match = re.search(r"AETHER-[A-Z0-9]{4}-[A-Z0-9]{4}", html)
    check(code_match is not None, "profile displays a link code")
    code = code_match.group(0) if code_match else ""
    with site.app.app_context():
        db = site.connect_db()
        try:
            row = db.execute("SELECT link_code, link_code_hash FROM users WHERE nickname = 'SmokeTest'").fetchone()
            check(row["link_code"] is None and row["link_code_hash"] is not None, "link code stored only as hash")
        finally:
            db.close()
    check(client.get("/login").status_code == 302, "authenticated user redirected away from login")
    client.post("/logout", data={"csrf_token": csrf_from_session(client)})
    check(client.get("/profile").status_code == 302, "profile requires login after logout")

    print("[3] login")
    client.get("/login")
    response = client.post(
        "/login",
        data={"csrf_token": csrf_from_session(client), "nickname": "SmokeTest", "password": "wrong-password"},
    )
    check(response.status_code == 401, "wrong password rejected")
    response = client.post(
        "/login",
        data={"csrf_token": csrf_from_session(client), "nickname": "SmokeTest", "password": "correct horse battery"},
        follow_redirects=True,
    )
    check(response.status_code == 200 and "SmokeTest" in response.get_data(as_text=True), "login returns profile")
    check(client.get("/login").status_code == 302, "logged-in login redirect")
    csrf = csrf_from_session(client)

    print("[4] bridge link + replay protection")
    player_uuid = str(uuid.uuid4())
    client.get("/profile")
    with client.session_transaction() as sess:
        code = sess["link_code"]["code"]
    link_body = json.dumps({"code": code, "nickname": "smoketest", "uuid": player_uuid}).encode()
    link_headers = sign_headers(link_body, "smoke-link-nonce-0001")
    response = client.post("/api/mc/link", data=link_body, headers=link_headers)
    check(response.status_code == 200 and response.get_json()["ok"] is True, "bridge link accepted")
    # Replay the exact signed request: the nonce is already spent.
    replay = client.post("/api/mc/link", data=link_body, headers=link_headers)
    check(replay.status_code == 401 and replay.get_json()["error"] in {"replay_detected", "code_not_found"}, "nonce replay rejected")
    bad = client.post("/api/mc/link", data=link_body, headers={"X-Bridge-Timestamp": "1", "X-Bridge-Nonce": "nonce-nonce-1", "X-Bridge-Signature": "0" * 64, "Content-Type": "application/json"})
    check(bad.status_code == 401, "bad bridge signature rejected")

    print("[5] sync + stats")
    sync_payload = {
        "uuid": player_uuid,
        "nickname": "SmokeTest",
        "seals": 7,
        "souls": 33,
        "soul_fragments": 124,
        "despair": 42.5,
        "stat_strength": 11,
        "stat_health": 22,
        "stat_speed": 3,
        "stat_luck": 4,
        "online": True,
        "online_count": 3,
        "max_players": 20,
        "battlepass_xp": 100,
        "battlepass_tier": 4,
        "battlepass_premium": True,
    }
    response = bridge_post(client, "/api/mc/sync", sync_payload)
    check(response.status_code == 200 and response.get_json()["linked"] is True, "bridge sync accepted")
    status = client.get("/api/status").get_json()
    check(status["online"] == 3 and status["linked_accounts"] == 1, "public status reflects presence and linked count")

    profile = client.get("/profile").get_data(as_text=True)
    check("42.5" in profile or "42,5" in profile or "43" in profile, "profile shows despair")
    check("124" in profile, "profile shows soul fragments")
    check("Сезон" in profile, "profile shows season block when battlepass data arrives")

    board = client.get("/leaderboard?sort=souls").get_data(as_text=True)
    check("SmokeTest" in board and "is-me" in board, "leaderboard shows player and own highlight")

    print("[6] auth safety")
    anon = site.app.test_client()
    anon.get("/register")
    check(anon.post("/register", data={"nickname": "NoCsrf"}).status_code == 400, "missing CSRF rejected")
    check(anon.get("/api/mc/link").status_code == 405, "bridge endpoint refuses GET")

    print(f"\nALL {CHECKED} CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
