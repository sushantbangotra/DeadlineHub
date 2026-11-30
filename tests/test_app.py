"""End-to-end tests for DeadlineHub.

Runs against Flask's built-in test client — no server or port needed.
Usage:
    python tests/test_app.py        # from anywhere
    pytest tests/test_app.py        # pytest-compatible
"""
import os
import re
import sqlite3
import sys
import time

# Make project imports and the relative database path work from any CWD.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import app as app_module  # noqa: E402

app = app_module.app
app.config["TESTING"] = True
ASSET_VERSION = app_module.ASSET_VERSION
THEMES = app_module.THEMES
LIGHT_THEMES = app_module.LIGHT_THEMES
DB_PATH = os.path.join(ROOT, "database", "deadlines.db")

PASSED = 0
FAILED = 0


def check(name, ok, extra=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"[PASS] {name} {extra}")
    else:
        FAILED += 1
        print(f"[FAIL] {name} {extra}")


def csrf(html):
    m = re.search(r'name="csrf_token" value="([^"]+)"', html or "")
    return m.group(1) if m else None


def body_classes(html):
    m = re.search(r'<body class="([^"]*)"', html)
    return m.group(1).split() if m else []


def cleanup_user(email):
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("DELETE FROM deadlines WHERE user_id IN (SELECT id FROM users WHERE email = ?)", (email,))
    cur.execute("DELETE FROM notes WHERE user_id IN (SELECT id FROM users WHERE email = ?)", (email,))
    cur.execute("DELETE FROM users WHERE email = ?", (email,))
    con.commit()
    con.close()


def test_all():
    EMAIL = f"uitest{str(int(time.time()))[-6:]}@t.com"
    cleanup_user(EMAIL)

    # ---------- registration & login ----------
    c = app.test_client()
    r = c.get("/register")
    check("register page renders with CSRF", r.status_code == 200 and csrf(r.text) is not None)
    r = c.post("/register", data={"csrf_token": csrf(r.text), "name": "UI Test", "email": EMAIL,
                                  "password": "secret123", "pin": "123456", "confirm_pin": "123456"},
               follow_redirects=True)
    check("register works", r.status_code == 200)

    r = c.get("/login")
    r = c.post("/login", data={"csrf_token": csrf(r.text), "email": EMAIL, "password": "secret123"},
               follow_redirects=True)
    check("login works -> dashboard", "Add a Deadline" in r.text)
    check("navbar badge present", "brand-logo" in r.text)
    check("hero badge present", "brand-logo hero-logo" in r.text)
    check("footer badge present", "brand-logo logo-xs" in r.text)

    dash = r.text
    tok = csrf(dash)

    # ---------- CSRF protection ----------
    r = c.post("/add", data={"title": "x", "category": "Other", "due_date": "2026-12-01"})
    check("CSRF rejected without token (400)", r.status_code == 400)
    r = c.post("/add", data={"csrf_token": "wrong" * 8, "title": "x", "category": "Other", "due_date": "2026-12-01"})
    check("CSRF rejected with wrong token (400)", r.status_code == 400)

    # ---------- deadlines ----------
    r = c.post("/add", data={"csrf_token": tok, "title": "Suite Task", "category": "Exam",
                             "due_date": "2026-12-25", "priority": "High"}, follow_redirects=True)
    m = re.search(r'data-id="(\d+)"[^>]*data-title="Suite Task"', r.text, re.S)
    check("add deadline", bool(m))
    did = m.group(1) if m else "0"

    check("GET /complete blocked (405)", c.get(f"/complete/{did}").status_code == 405)
    r = c.post(f"/complete/{did}", data={"csrf_token": tok}, follow_redirects=True)
    check("complete (POST)", "status-completed" in r.text)

    r = c.get(f"/edit/{did}")
    check("edit page loads", r.status_code == 200)
    r = c.post(f"/edit/{did}", data={"csrf_token": csrf(r.text), "title": "Suite Task v2", "category": "Project",
                                     "due_date": "2026-12-26", "priority": "Low"}, follow_redirects=True)
    check("edit deadline", "Suite Task v2" in r.text)

    check("GET /delete blocked (405)", c.get(f"/delete/{did}").status_code == 405)
    r = c.post(f"/delete/{did}", data={"csrf_token": tok}, follow_redirects=True)
    check("delete deadline", "Suite Task v2" not in r.text)

    # ---------- notes ----------
    r = c.post("/notes/new", data={"csrf_token": tok}, follow_redirects=True)
    m = re.search(r"/notes/(\d+)", r.request.url)
    check("create note", bool(m))
    nid = m.group(1) if m else "0"

    r = c.post(f"/notes/{nid}/save", data={"csrf_token": tok, "title": "T",
                                           "content": "<p>Hi <script>alert(1)</script></p>"},
               headers={"X-Requested-With": "XMLHttpRequest"})
    check("note autosave returns JSON", r.status_code == 200 and r.json.get("ok") is True)
    r = c.get(f"/notes/{nid}")
    check("sanitizer strips <script>", "<script>alert" not in r.text and "Hi" in r.text)

    check("notes heading badge", "brand-logo logo-inline-sm" in c.get("/notes").text)
    check("profile heading badge", "brand-logo logo-inline-sm" in c.get("/profile").text)

    r = c.post(f"/notes/{nid}/pin", data={"csrf_token": tok}, follow_redirects=True)
    check("pin note", "pinned" in r.text)
    r = c.post(f"/notes/{nid}/delete", data={"csrf_token": tok}, follow_redirects=True)
    check("delete note", r.status_code == 200)

    # ---------- themes (two-theme edition) ----------
    for t, is_light in [(t, t in LIGHT_THEMES) for t in THEMES]:
        r = c.post("/theme", data={"csrf_token": tok, "theme": t}, follow_redirects=True)
        classes = body_classes(r.text)
        check(f"theme '{t}' applies", f"theme-{t}" in classes and ("light" in classes) == is_light,
              f"-> {classes}")
        check(f"theme '{t}' badge present", f"brand-img-{t}" in r.text)

    r = c.post("/theme", data={"csrf_token": tok, "theme": "not-a-theme"}, follow_redirects=True)
    check("invalid theme -> royal (default)", "theme-royal " in body_classes(r.text).__str__()
          or "theme-royal" in " ".join(body_classes(r.text)))
    r = c.post("/theme", data={"csrf_token": tok, "theme": "dark"}, follow_redirects=True)
    check("legacy 'dark' -> royal", "theme-royal" in " ".join(body_classes(r.text)))
    r = c.post("/theme", data={"csrf_token": tok, "theme": "light"}, follow_redirects=True)
    check("legacy 'light' -> royal-bloom (light)", "light" in body_classes(r.text)
          and "theme-royal-bloom" in body_classes(r.text))

    login_page = app.test_client().get("/login")
    check("favicon map exposes all themes",
          all(f'"{t}"' in login_page.text for t in THEMES))

    # ---------- static assets ----------
    for f in ["style.css", "script.js"] + \
             [f"logo-badge-{t}.svg" for t in THEMES] + \
             [f"logo-{t}.svg" for t in THEMES] + \
             [f"favicon-{t}.svg" for t in THEMES]:
        r = c.get(f"/static/{f}?v={ASSET_VERSION}")
        check(f"asset {f}", r.status_code == 200)
    check("assets served no-cache",
          "no-cache" in c.get(f"/static/style.css?v={ASSET_VERSION}").headers.get("Cache-Control", ""))

    # ---------- security: friendly CSRF error page ----------
    anon = app.test_client()
    r = anon.post("/login", data={"email": "x@x.com", "password": "y"})
    check("CSRF fail -> friendly page", r.status_code == 400 and "Security check failed" in r.text)
    check("error page has badge + back link", "brand-img" in r.text and "Back to sign in" in r.text)

    # ---------- password brute-force lockout ----------
    c.post("/logout", data={"csrf_token": tok}, follow_redirects=True)
    check("GET /logout blocked (405)", c.get("/logout").status_code == 405)
    anon = app.test_client()
    last = None
    for _ in range(app_module.PASSWORD_MAX_ATTEMPTS):
        r = anon.get("/login")
        last = anon.post("/login", data={"csrf_token": csrf(r.text), "email": EMAIL, "password": "totally-wrong"},
                         follow_redirects=True)
    check("password lockout after max attempts", "Try again in 10 minutes" in last.text)
    r = anon.get("/login")
    r = anon.post("/login", data={"csrf_token": csrf(r.text), "email": EMAIL, "password": "secret123"},
                  follow_redirects=True)
    check("locked account refuses even correct password", "temporarily locked" in r.text)

    # simulate lock expiry directly in the DB
    con = sqlite3.connect(DB_PATH)
    con.execute("UPDATE users SET pw_locked_until = '2000-01-01T00:00:00+00:00' WHERE email = ?", (EMAIL,))
    con.commit()
    con.close()
    r = anon.get("/login")
    r = anon.post("/login", data={"csrf_token": csrf(r.text), "email": EMAIL, "password": "secret123"},
                  follow_redirects=True)
    check("login works after lock expiry", "Add a Deadline" in r.text)

    # ---------- PIN login ----------
    c.post("/logout", data={"csrf_token": csrf(c.get("/profile").text)}, follow_redirects=True)
    r = anon.get("/login")
    r = anon.post("/login-pin", data={"csrf_token": csrf(r.text), "email": EMAIL, "pin": "123456"},
                  follow_redirects=True)
    check("PIN login works", "Add a Deadline" in r.text)

    # ---------- forgot password ----------
    r = anon.get("/logout")
    check("GET /logout still blocked", r.status_code == 405)
    anon.post("/logout", data={"csrf_token": csrf(anon.get("/profile").text)}, follow_redirects=True)

    r = anon.get("/forgot-password")
    r = anon.post("/forgot-password", data={"csrf_token": csrf(r.text), "email": EMAIL, "pin": "123456",
                                            "new_password": "newpass456", "confirm_password": "newpass456"},
                  follow_redirects=True)
    check("forgot-password with PIN", "reset successfully" in r.text)
    r = anon.get("/login")
    r = anon.post("/login", data={"csrf_token": csrf(r.text), "email": EMAIL, "password": "newpass456"},
                  follow_redirects=True)
    check("login with reset password", "Add a Deadline" in r.text)

    cleanup_user(EMAIL)
    print(f"\n{'=' * 46}\nRESULT: {PASSED} passed, {FAILED} failed")
    return FAILED == 0


def test_all_pytest():
    """pytest entry point."""
    assert test_all(), f"{FAILED} test(s) failed"


if __name__ == "__main__":
    ok = test_all()
    sys.exit(0 if ok else 1)
