"""Headless Chrome end-to-end and responsive check for the Aetherlyn site.

Starts from a running test server (see tests/README or DEPLOY.md):
    PORT=5055 DATABASE_PATH=tests/browser-test.sqlite3 python app.py

Run:
    python tests/browser_test.py
It registers a fresh user, links it through the signed bridge API, syncs stats
and walks through the UI at 320/375/390/768/1440 px, taking screenshots into
tests/screenshots/.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parent.parent
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "screenshots"
OUT.mkdir(exist_ok=True)

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:5055").rstrip("/")
CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
VIEWPORTS = [(320, 720), (375, 812), (390, 844), (768, 1024), (1440, 900)]
FORBIDDEN_WORDS = re.compile(r"(?i)\b(босс\w*|boss\w*|ранг\w*|зван\w*|rank_points|rank_tier)\b")
NICK = "T" + str(int(time.time()))[-9:]
PASSWORD = "Bezdna-Test-7421"
MC_UUID = str(uuid.uuid4())

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(condition), detail))
    mark = "PASS" if condition else "FAIL"
    print(f"{mark}  {name}" + (f"  [{detail}]" if detail and not condition else ""))


def bridge_secret() -> str:
    if os.environ.get("BRIDGE_SECRET"):
        return os.environ["BRIDGE_SECRET"]
    for line in (SITE / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("BRIDGE_SECRET="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("BRIDGE_SECRET not found")


def bridge_post(path: str, payload: dict) -> tuple[int, dict]:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    signature = hmac.new(
        bridge_secret().encode("utf-8"),
        timestamp.encode("ascii") + b"." + nonce.encode("ascii") + b"." + body,
        hashlib.sha256,
    ).hexdigest()
    request = urllib.request.Request(
        BASE + path,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-Bridge-Timestamp": timestamp,
            "X-Bridge-Nonce": nonce,
            "X-Bridge-Signature": signature,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8") or "{}")


def watch(page, bag: dict) -> None:
    page.on("pageerror", lambda exc: bag["js"].append(str(exc)))
    page.on(
        "console",
        lambda msg: bag["console"].append(msg.text) if msg.type == "error" else None,
    )


def overflow(page) -> dict:
    return page.evaluate(
        """() => ({
            sw: document.documentElement.scrollWidth,
            iw: window.innerWidth,
            bodySw: document.body.scrollWidth,
            wide: Array.from(document.querySelectorAll('body *')).filter(el => {
                const r = el.getBoundingClientRect();
                return r.width > 0 && (r.right > window.innerWidth + 2 || r.left < -2);
            }).slice(0, 5).map(el => el.tagName + '.' + el.className)
        })"""
    )


def no_overflow(page) -> bool:
    m = overflow(page)
    return m["sw"] <= m["iw"] + 1 and m["bodySw"] <= m["iw"] + 1


def no_forbidden(page) -> bool:
    text = page.locator("body").inner_text()
    match = FORBIDDEN_WORDS.search(text)
    if match:
        print(f"      forbidden word in page text: {match.group(0)!r}")
    return match is None


def scroll_through(page, pause_ms: int = 120, final_wait_ms: int = 1300) -> None:
    page.evaluate(
        """async (pause) => {
            const sleep = (ms) => new Promise(r => setTimeout(r, ms));
            const step = Math.max(220, Math.floor(window.innerHeight * 0.55));
            const max = document.documentElement.scrollHeight;
            for (let y = 0; y <= max; y += step) {
                window.scrollTo(0, y);
                await sleep(pause);
            }
            window.scrollTo(0, 0);
        }""",
        pause_ms,
    )
    page.wait_for_timeout(final_wait_ms)


def hidden_reveals(page) -> int:
    return page.evaluate(
        """() => Array.from(document.querySelectorAll('.reveal')).filter(el => {
            const style = getComputedStyle(el);
            return parseFloat(style.opacity) < 0.99;
        }).length"""
    )


def shot(page, name: str, full: bool = False) -> None:
    page.screenshot(path=str(OUT / name), full_page=full)


def main() -> int:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=CHROME, headless=True)

        # ---------- responsive sweep: all pages at every width ----------
        for width, height in VIEWPORTS:
            bag = {"js": [], "console": []}
            context = browser.new_context(viewport={"width": width, "height": height}, locale="ru-RU")
            page = context.new_page()
            watch(page, bag)
            for path in ["/", "/leaderboard", "/news", "/register", "/login"]:
                response = page.goto(BASE + path, wait_until="domcontentloaded")
                page.wait_for_timeout(450)
                check(f"{width}px {path} loads", response is not None and response.status == 200)
                m = overflow(page)
                check(
                    f"{width}px {path} no horizontal scroll",
                    m["sw"] <= m["iw"] + 1 and m["bodySw"] <= m["iw"] + 1,
                    f"scrollWidth={m['sw']} body={m['bodySw']} inner={m['iw']} wide={m['wide']}",
                )
                check(f"{width}px {path} no forbidden words", no_forbidden(page))

            response = page.goto(BASE + "/this-page-does-not-exist", wait_until="domcontentloaded")
            page.wait_for_timeout(300)
            check(f"{width}px 404 status", response is not None and response.status == 404)
            check(f"{width}px 404 page text", "Страница ушла в туман" in page.locator("body").inner_text())
            check(f"{width}px 404 no horizontal scroll", no_overflow(page))
            if width == 390:
                shot(page, "404-390.png")
            # The intentional 404 navigation logs a 404 resource error; it must not
            # count against the home page console check.
            bag["console"].clear()
            bag["js"].clear()

            # Home page behaviour
            page.goto(BASE + "/", wait_until="domcontentloaded")
            page.wait_for_timeout(500)
            check(f"{width}px home title", "Хроники Бездны" in page.title())
            check(
                f"{width}px hero heading",
                "AETHERLYN" in page.locator("h1").first.inner_text().upper(),
            )
            check(f"{width}px canvas background", page.evaluate("() => !!document.getElementById('embers')"))
            anim = page.evaluate("() => getComputedStyle(document.querySelector('.site-main')).animationName")
            check(f"{width}px page-enter animation", "page-in" in (anim or ""), str(anim))
            scroll_through(page)
            check(f"{width}px all reveals visible after scroll", hidden_reveals(page) == 0, str(hidden_reveals(page)))
            check(f"{width}px countdown rendered", bool(re.search(r"\d", page.locator("[data-wipe]").first.inner_text())))
            page.evaluate("() => window.scrollTo(0, 480)")
            page.wait_for_timeout(250)
            check(
                f"{width}px header compact on scroll",
                page.evaluate("() => document.getElementById('site-header').classList.contains('is-scrolled')"),
            )
            progress_value = page.evaluate(
                "() => getComputedStyle(document.getElementById('scroll-progress')).getPropertyValue('--progress').trim()"
            )
            check(f"{width}px scroll progress updates", bool(progress_value) and float(progress_value) > 0, progress_value)
            if width == 390:
                page.evaluate("() => window.scrollTo(0, 0)")
                page.wait_for_timeout(200)
                toggle = page.locator("#nav-toggle")
                check("390px nav toggle visible", toggle.is_visible())
                toggle.click()
                page.wait_for_timeout(420)
                check(
                    "390px mobile menu opens",
                    page.evaluate("() => document.getElementById('main-nav').classList.contains('is-open')")
                    and page.locator("#main-nav a").first.is_visible(),
                )
                page.keyboard.press("Escape")
                page.wait_for_timeout(420)
                check(
                    "390px mobile menu closes with Escape",
                    not page.evaluate("() => document.getElementById('main-nav').classList.contains('is-open')"),
                )
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(250)
            shot(page, f"home-{width}.png")
            if width in (390, 1440):
                shot(page, f"home-{width}-full.png", full=True)

            check(f"{width}px home console errors", not bag["console"], "; ".join(bag["console"][:3]))
            check(f"{width}px home JS errors", not bag["js"], "; ".join(bag["js"][:3]))
            context.close()

        # ---------- no-JS and reduced-motion fallbacks ----------
        bag = {"js": [], "console": []}
        context = browser.new_context(viewport={"width": 390, "height": 844}, java_script_enabled=False)
        page = context.new_page()
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_timeout(300)
        no_js_opacity = page.evaluate("() => getComputedStyle(document.querySelector('.reveal')).opacity")
        check(
            "no-JS content visible",
            page.locator("h1").first.is_visible() and float(no_js_opacity) > 0.99,
            f"opacity={no_js_opacity}",
        )
        check("no-JS no horizontal scroll", no_overflow(page))
        context.close()

        context = browser.new_context(
            viewport={"width": 390, "height": 844}, locale="ru-RU", reduced_motion="reduce"
        )
        page = context.new_page()
        watch(page, bag)
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_timeout(350)
        reduced_opacity = page.evaluate("() => getComputedStyle(document.querySelector('.reveal')).opacity")
        reduced_anim = page.evaluate("() => getComputedStyle(document.querySelector('.site-main')).animationName")
        check("reduced motion keeps reveal content visible", float(reduced_opacity) > 0.99, f"opacity={reduced_opacity}")
        check("reduced motion disables page-enter", reduced_anim in ("none", ""), str(reduced_anim))
        check("reduced motion no horizontal scroll", no_overflow(page))
        check("reduced motion JS errors", not bag["js"], "; ".join(bag["js"][:3]))
        context.close()

        # ---------- account flow: register -> link via bridge -> sync -> profile ----------
        bag = {"js": [], "console": []}
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ru-RU")
        page = context.new_page()
        watch(page, bag)
        page.goto(BASE + "/register", wait_until="domcontentloaded")
        page.fill('input[name="nickname"]', NICK)
        page.fill('input[name="password"]', PASSWORD)
        page.fill('input[name="password_confirm"]', PASSWORD)
        page.click('form.form button[type="submit"]')
        page.wait_for_url("**/profile", wait_until="domcontentloaded")
        page.wait_for_timeout(500)
        check("register redirects to profile", page.url.endswith("/profile"), page.url)
        body = page.locator("body").inner_text()
        check("profile greets new user", NICK in body and "Профиль ещё не привязан" in body)
        code = page.locator(".link-code strong").inner_text().strip()
        check("link code displayed", re.fullmatch(r"AETHER-[A-Z0-9]{4}-[A-Z0-9]{4}", code) is not None, code)
        check("profile has /web link instruction", f"/web link {code}" in body)
        check("profile 1440 no overflow", no_overflow(page))
        shot(page, "profile-empty-1440.png", full=True)

        status, payload = bridge_post(
            "/api/mc/link",
            {"code": code, "nickname": NICK, "uuid": MC_UUID},
        )
        check("bridge link accepted", status == 200 and payload.get("ok") is True, f"{status} {payload}")
        status, payload = bridge_post(
            "/api/mc/sync",
            {
                "uuid": MC_UUID,
                "nickname": NICK,
                "seals": 137,
                "souls": 4820,
                "soul_fragments": 42,
                "despair": 63.5,
                "stat_strength": 2,
                "stat_health": 3,
                "stat_speed": 1,
                "stat_luck": 4,
                "online": True,
                "online_count": 7,
                "max_players": 20,
                "battlepass_xp": 12450,
                "battlepass_tier": 37,
                "battlepass_premium": True,
            },
        )
        check("bridge sync accepted", status == 200 and payload.get("ok") is True, f"{status} {payload}")

        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(500)
        body = page.locator("body").inner_text()
        check("linked profile shows status", "в сети" in body.lower() and "Привязан к персонажу" in body)
        check("linked profile has no link panel", page.locator(".link-code").count() == 0)
        page.locator(".stats-grid").scroll_into_view_if_needed()
        page.wait_for_timeout(2200)
        stats_text = page.locator(".stats-grid").inner_text().replace("\u00a0", " ")
        check("stats render seals/souls/despair", "137" in stats_text and "4 820" in stats_text and "63.5%" in stats_text, stats_text)
        check("season card renders tier", "37" in stats_text and "/100" in stats_text, stats_text)
        check("characteristic bars animated in", page.evaluate(
            "() => Array.from(document.querySelectorAll('.power-track i')).every(el => parseFloat(getComputedStyle(el).transform.split(',')[0].replace('matrix(', '')) > 0)"
        ))
        check("profile brand in nav", page.locator(".nav-profile").inner_text().strip() == NICK)
        check("forbidden words absent in linked profile", no_forbidden(page))
        check("profile 1440 no overflow after link", no_overflow(page))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        shot(page, "profile-1440.png")
        shot(page, "profile-1440-full.png", full=True)
        page.locator(".stats-grid").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        shot(page, "profile-stats-1440.png")

        # mobile profile with the same session
        state = context.storage_state()
        mobile = browser.new_context(
            viewport={"width": 390, "height": 844}, locale="ru-RU", storage_state=state
        )
        mpage = mobile.new_page()
        mbag = {"js": [], "console": []}
        watch(mpage, mbag)
        mpage.goto(BASE + "/profile", wait_until="domcontentloaded")
        mpage.wait_for_timeout(500)
        scroll_through(mpage)
        check("390px profile no horizontal scroll", no_overflow(mpage))
        check("390px profile all reveals visible", hidden_reveals(mpage) == 0, str(hidden_reveals(mpage)))
        check("390px profile nickname visible", NICK in mpage.locator("body").inner_text())
        mpage.evaluate("() => window.scrollTo(0, 0)")
        mpage.wait_for_timeout(300)
        shot(mpage, "profile-390.png")
        shot(mpage, "profile-390-full.png", full=True)
        check("390px profile JS errors", not mbag["js"], "; ".join(mbag["js"][:3]))
        mobile.close()

        # leaderboard
        page.goto(BASE + "/leaderboard?sort=seals", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        scroll_through(page)
        board_text = page.locator("body").inner_text()
        check("leaderboard lists the player", NICK in board_text)
        check("leaderboard highlights own row", page.locator(".board__row.is-me").count() == 1)
        check("leaderboard has 3 sort tabs", page.locator(".board-tabs a").count() == 3)
        page.locator(".board-tabs a", has_text="Души").click()
        page.wait_for_url("**sort=souls**", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        check("leaderboard sort switches", "sort=souls" in page.url)
        check(
            "leaderboard sort active",
            page.locator(".board-tabs a.is-active").inner_text().strip().lower() == "души",
        )
        check("leaderboard forbidden words absent", no_forbidden(page))
        check("leaderboard no overflow", no_overflow(page))
        scroll_through(page)
        shot(page, "leaderboard-1440.png")
        state = context.storage_state()
        mobile = browser.new_context(
            viewport={"width": 390, "height": 844}, locale="ru-RU", storage_state=state
        )
        mpage = mobile.new_page()
        mpage.goto(BASE + "/leaderboard", wait_until="domcontentloaded")
        mpage.wait_for_timeout(400)
        scroll_through(mpage)
        check("390px leaderboard no horizontal scroll", no_overflow(mpage))
        shot(mpage, "leaderboard-390.png", full=True)
        mobile.close()

        # news
        page.goto(BASE + "/news", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        check("news page has entries", page.locator(".news-entry").count() >= 1)
        check("news forbidden words absent", no_forbidden(page))
        scroll_through(page)
        check("news reveals visible", hidden_reveals(page) == 0, str(hidden_reveals(page)))
        shot(page, "news-1440.png")

        # logout -> login
        page.goto(BASE + "/profile", wait_until="domcontentloaded")
        page.wait_for_timeout(300)
        page.locator('button:has-text("Выйти")').click()
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(300)
        check("logout leaves profile", "/profile" not in page.url, page.url)
        page.goto(BASE + "/login", wait_until="domcontentloaded")
        page.fill('input[name="nickname"]', NICK)
        page.fill('input[name="password"]', PASSWORD)
        page.click('form button[type="submit"]')
        page.wait_for_url("**/profile", wait_until="domcontentloaded")
        page.wait_for_timeout(1600)
        check("login returns to profile", page.url.endswith("/profile"), page.url)
        check("profile still has data after re-login", "137" in page.locator("body").inner_text())
        check("flow console errors", not bag["console"], "; ".join(bag["console"][:4]))
        check("flow JS errors", not bag["js"], "; ".join(bag["js"][:4]))
        context.close()

        browser.close()

    failed = [item for item in RESULTS if not item[1]]
    print(f"\n{'=' * 60}\nTOTAL {len(RESULTS)}  PASS {len(RESULTS) - len(failed)}  FAIL {len(failed)}")
    for name, _, detail in failed:
        print(f"FAILED: {name}  [{detail}]")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
