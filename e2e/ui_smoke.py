"""Browser end-to-end smoke test (needs: playwright, Chrome, running API + `vite preview` on :5173).

Usage:  python e2e/ui_smoke.py  [--chrome /usr/bin/google-chrome]
Env:    API=http://localhost:8000  WEB=http://localhost:5173  SHOT_DIR=/tmp/shots
Asserts UI behaviour AND checks the database through the API's own availability endpoint.
"""
import os, re, sys, time, uuid
from datetime import datetime, timedelta, timezone

import httpx
from playwright.sync_api import expect, sync_playwright

API = os.environ.get("API", "http://localhost:8000")
WEB = os.environ.get("WEB", "http://localhost:5173")
SHOTS = os.environ.get("SHOT_DIR", "/tmp/shots")
CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")
os.makedirs(SHOTS, exist_ok=True)

def secs(txt):  # "01:59" -> 119
    m, s = txt.strip().split(":"); return int(m) * 60 + int(s)

# ---- seed an organizer + event through the real API
suffix = uuid.uuid4().hex[:6]
org = httpx.post(f"{API}/api/auth/register", json={"name": "Olga Organizer", "email": f"org-{suffix}@e2e.dev", "password": "password123", "role": "ORGANIZER"}).json()
oh = {"Authorization": f"Bearer {org['access_token']}"}
ev = httpx.post(f"{API}/api/events", headers=oh, json={
    "event_name": f"E2E Concert {suffix}", "description": "Live music night", "venue": "Riverside Hall",
    "event_date": (datetime.now(timezone.utc) + timedelta(days=14)).isoformat(), "capacity": 10}).json()
avail = lambda: httpx.get(f"{API}/api/events/{ev['id']}/availability", headers=oh).json()

with sync_playwright() as p:
    br = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    ctx = br.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    errors, bad = [], []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("response", lambda r: r.status >= 400 and bad.append(f"{r.status} {r.request.method} {r.url}"))
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))

    # 1. register through the UI (validation first)
    pg.goto(f"{WEB}/register")
    pg.get_by_role("button", name="Create account").click()
    expect(pg.get_by_role("alert")).to_contain_text("name")
    pg.get_by_label("Name").fill("Una User")
    pg.get_by_label("Email").fill(f"user-{suffix}@e2e.dev")
    pg.get_by_label(re.compile("Password")).fill("password123")
    pg.get_by_role("button", name="Create account").click()
    expect(pg.get_by_text("Total events")).to_be_visible()
    pg.screenshot(path=f"{SHOTS}/1_dashboard.png")
    print("OK register + dashboard")

    # 2. browse + search + open event
    pg.get_by_role("link", name="Browse").click()
    pg.get_by_placeholder(re.compile("Search")).fill(suffix)
    card = pg.get_by_role("link", name=re.compile(f"E2E Concert {suffix}"))
    expect(card).to_be_visible()
    pg.screenshot(path=f"{SHOTS}/2_browse.png")
    card.click()
    expect(pg.get_by_role("heading", name=f"E2E Concert {suffix}")).to_be_visible()

    # 3. hold 2 seats -> visible, ticking countdown; inventory drops
    pg.locator("select").select_option("2")
    pg.get_by_role("button", name="Hold seats").click()
    expect(pg.get_by_text("temporarily reserved")).to_be_visible()
    cd = pg.get_by_test_id("countdown")
    t1 = secs(cd.inner_text()); time.sleep(2.2); t2 = secs(cd.inner_text())
    assert 0 < t2 < t1, (t1, t2)
    assert avail()["available_seats"] == 8 and avail()["active_held_seats"] == 2
    pg.screenshot(path=f"{SHOTS}/3_hold.png")
    print(f"OK hold + countdown {t1}s -> {t2}s, available=8")

    # 4. page refresh resumes the same hold
    pg.reload()
    expect(pg.get_by_text("temporarily reserved")).to_be_visible()

    # 5. DOUBLE-CLICK confirm -> still exactly one booking
    pg.get_by_role("button", name="Confirm Booking").dblclick()
    expect(pg.get_by_text("Booking confirmed")).to_be_visible()
    a = avail(); assert a["confirmed_booked_seats"] == 2 and a["available_seats"] == 8, a
    print("OK double-click confirm -> 1 booking, 2 seats confirmed")

    # 6. My bookings: confirmed shown; cancel restores inventory
    pg.get_by_role("link", name="My bookings").click()
    expect(pg.get_by_role("heading", name=re.compile("Confirmed bookings"))).to_be_visible()
    expect(pg.get_by_text(f"E2E Concert {suffix}").first).to_be_visible()
    pg.screenshot(path=f"{SHOTS}/4_my_bookings.png")
    pg.once("dialog", lambda d: d.accept())
    pg.get_by_role("button", name="Cancel booking").click()
    expect(pg.get_by_text("Booking cancelled.")).to_be_visible()
    a = avail(); assert a["available_seats"] == 10 and a["confirmed_booked_seats"] == 0, a
    print("OK cancel booking -> inventory restored to 10")

    # 7. hold, then let it expire in the UI
    pg.goto(f"{WEB}/events"); pg.get_by_placeholder(re.compile("Search")).fill(suffix)
    pg.get_by_role("link", name=re.compile(f"E2E Concert {suffix}")).click()
    pg.get_by_role("button", name="Hold seats").click()
    expect(pg.get_by_text("temporarily reserved")).to_be_visible()
    assert avail()["available_seats"] == 9
    expect(pg.get_by_text("hold expired")).to_be_visible(timeout=40_000)
    time.sleep(1.5)
    a = avail(); assert a["available_seats"] == 10 and a["active_held_seats"] == 0, a
    pg.screenshot(path=f"{SHOTS}/5_expired.png")
    print("OK expiry: UI notified, seats back to 10")

    # 8. organizer view (mobile viewport) + reconciliation badge
    octx = br.new_context(viewport={"width": 390, "height": 844})
    op = octx.new_page()
    op.on("response", lambda r: r.status >= 400 and bad.append(f"[organizer] {r.status} {r.request.method} {r.url}"))
    op.on("console", lambda m: m.type == "error" and errors.append(m.text))
    op.goto(f"{WEB}/login")
    op.get_by_label("Email").fill(f"org-{suffix}@e2e.dev"); op.get_by_label("Password").fill("password123")
    op.get_by_role("button", name="Sign in").click()
    op.get_by_role("link", name="Organizer").click()
    expect(op.get_by_text("Inventory consistent").first).to_be_visible(timeout=15_000)
    op.screenshot(path=f"{SHOTS}/6_organizer_mobile.png", full_page=True)
    print("OK organizer dashboard (mobile) shows inventory consistent")

    print("HTTP >=400 seen by browser:", bad or "none")
    assert not errors, errors
    assert not bad, bad  # no 4xx/5xx anywhere in the happy path
    br.close()
print("ALL UI CHECKS PASSED")
