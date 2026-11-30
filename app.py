from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
import secrets
import sqlite3
import os
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser

from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)


def load_or_create_secret_key():
    """Use SECRET_KEY from the environment when set; otherwise create and
    persist a strong random key so sessions survive server restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secret_key")
    try:
        with open(key_path, "r") as handle:
            key = handle.read().strip()
        if key:
            return key
    except FileNotFoundError:
        pass

    key = secrets.token_hex(32)
    with open(key_path, "w") as handle:
        handle.write(key)
    return key


app.secret_key = load_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Serve static files without long browser caching so style/JS updates show up
# immediately (browsers otherwise cache dev assets for up to 12 hours).
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

# Bump this when static assets change; it becomes ?v=... on CSS/JS/favicon URLs
# so browsers fetch fresh copies instead of using stale cache.
ASSET_VERSION = "9"

# Two-theme edition: Royal Purple (dark) and Royal Bloom (light).
THEMES = ["royal", "royal-bloom"]
LIGHT_THEMES = {"royal-bloom"}


def normalize_theme(value):
    """Map legacy theme names and validate; unknown values fall back to royal."""
    legacy = {
        "dark": "royal", "midnight": "royal", "ocean": "royal",
        "sunset": "royal", "forest": "royal",
        "light": "royal-bloom", "daylight": "royal-bloom",
        "rose": "royal-bloom", "nordic": "royal-bloom",
    }
    theme = legacy.get(value, value)
    return theme if theme in THEMES else "royal"

DATABASE = os.path.join("database", "deadlines.db")


ALLOWED_NOTE_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u",
    "h1", "h2", "h3", "ul", "ol", "li",
    "blockquote", "code", "pre", "div"
}


class NoteSanitizer(HTMLParser):
    """Keep a small safe formatting subset for notes and remove all attributes."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"script", "style", "iframe", "object", "embed", "svg", "math"}:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in ALLOWED_NOTE_TAGS:
            self.parts.append(f"<{tag}>")

    def handle_startendtag(self, tag, attrs):
        if tag.lower() == "br" and not self.skip_depth:
            self.parts.append("<br>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "iframe", "object", "embed", "svg", "math"} and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag in ALLOWED_NOTE_TAGS and tag != "br":
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(escape(data))

    def get_html(self):
        return "".join(self.parts).strip()


def sanitize_note_html(value):
    parser = NoteSanitizer()
    parser.feed(value or "")
    parser.close()
    return parser.get_html()


def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    os.makedirs("database", exist_ok=True)
    connection = get_db()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            theme TEXT DEFAULT 'dark',
            pin_hash TEXT,
            pin_failed_attempts INTEGER DEFAULT 0,
            pin_locked_until TEXT,
            pw_failed_attempts INTEGER DEFAULT 0,
            pw_locked_until TEXT
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS deadlines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            due_date TEXT NOT NULL,
            completed INTEGER DEFAULT 0,
            priority TEXT DEFAULT 'Medium',
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT 'Untitled',
            content TEXT NOT NULL DEFAULT '',
            pinned INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)

    # Safe migrations for databases created by older DeadlineHub versions.
    user_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(users)").fetchall()
    }
    deadline_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(deadlines)").fetchall()
    }

    if "theme" not in user_columns:
        connection.execute(
            "ALTER TABLE users ADD COLUMN theme TEXT DEFAULT 'dark'"
        )

    if "priority" not in deadline_columns:
        connection.execute(
            "ALTER TABLE deadlines ADD COLUMN priority TEXT DEFAULT 'Medium'"
        )
        connection.execute(
            "UPDATE deadlines SET priority = 'Medium' WHERE priority IS NULL"
        )

    if "pin_hash" not in user_columns:
        connection.execute("ALTER TABLE users ADD COLUMN pin_hash TEXT")
    if "pin_failed_attempts" not in user_columns:
        connection.execute("ALTER TABLE users ADD COLUMN pin_failed_attempts INTEGER DEFAULT 0")
    if "pin_locked_until" not in user_columns:
        connection.execute("ALTER TABLE users ADD COLUMN pin_locked_until TEXT")
    if "pw_failed_attempts" not in user_columns:
        connection.execute("ALTER TABLE users ADD COLUMN pw_failed_attempts INTEGER DEFAULT 0")
    if "pw_locked_until" not in user_columns:
        connection.execute("ALTER TABLE users ADD COLUMN pw_locked_until TEXT")

    # Migrate any stored theme (legacy two-mode or earlier multi-theme set)
    # into the two-theme edition.
    connection.execute(
        "UPDATE users SET theme = 'royal-bloom' WHERE theme IN "
        "('light', 'daylight', 'rose', 'nordic')"
    )
    connection.execute(
        "UPDATE users SET theme = 'royal' WHERE theme NOT IN ('royal', 'royal-bloom')"
    )

    connection.commit()
    connection.close()


def get_deadline_status(due_date, completed):
    if completed:
        return {"text": "Completed", "class": "status-completed"}

    today = date.today()
    deadline_date = datetime.strptime(due_date, "%Y-%m-%d").date()
    days_left = (deadline_date - today).days

    if days_left < 0:
        return {"text": "Overdue", "class": "status-overdue"}
    if days_left == 0:
        return {"text": "Due Today", "class": "status-today"}
    if days_left == 1:
        return {"text": "Due Tomorrow", "class": "status-tomorrow"}

    return {"text": f"{days_left} days left", "class": "status-upcoming"}


def enrich_deadlines(rows):
    result = []
    for row in rows:
        item = dict(row)
        item["status"] = get_deadline_status(
            item["due_date"], item["completed"]
        )
        item["priority"] = item.get("priority") or "Medium"
        result.append(item)
    return result


def login_required():
    return "user_id" in session


def get_current_user():
    if not login_required():
        return None

    connection = get_db()
    user = connection.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()
    connection.close()
    return user


@app.context_processor
def inject_globals():
    user = get_current_user()
    current_theme = normalize_theme(user["theme"]) if user is not None else "midnight"
    favicon_map = {
        theme: url_for("static", filename=f"favicon-{theme}.svg")
        for theme in THEMES
    }
    return {
        "current_user": user,
        "current_theme": current_theme,
        "is_light_theme": current_theme in LIGHT_THEMES,
        "all_themes": THEMES,
        "favicon_map": favicon_map,
        "today_iso": date.today().isoformat(),
        "today_display": date.today().strftime("%d %b %Y"),
        "asset_version": ASSET_VERSION
    }


@app.before_request
def configure_session_cookie():
    """Cookie policy that works locally AND inside the embedded https preview.

    The preview serves the app on https://<port>-<id>.e2b.app inside a
    cross-site context: browsers drop SameSite=Lax cookies there, so the
    session never persisted and every login/register hit the CSRF check.
    For embedded/https contexts we switch the session cookie to
    SameSite=None; Secure (+ Partitioned for modern Chrome), while plain
    local http keeps the stricter SameSite=Lax.
    """
    host = (request.host or "").lower()
    proto = request.headers.get("X-Forwarded-Proto", "")
    embedded = proto == "https" or host.endswith(".e2b.app")
    if embedded:
        app.config["SESSION_COOKIE_SAMESITE"] = "None"
        app.config["SESSION_COOKIE_SECURE"] = True
        app.config["SESSION_COOKIE_PARTITIONED"] = True
    else:
        app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
        app.config["SESSION_COOKIE_SECURE"] = False
        # Flask 3.1+ reads this key with direct access (KeyError if absent),
        # so always set it explicitly instead of removing it.
        app.config["SESSION_COOKIE_PARTITIONED"] = False


@app.after_request
def partition_session_cookie(response):
    """Ensure the Partitioned attribute on embedded session cookies even if
    this Flask/Werkzeug version lacks native SESSION_COOKIE_PARTITIONED
    support (required by Chrome's CHIPS in third-party contexts)."""
    cookie = response.headers.get("Set-Cookie", "")
    if (cookie.startswith("session=")
            and "SameSite=None" in cookie
            and "Partitioned" not in cookie):
        response.headers["Set-Cookie"] = cookie.rstrip("; ") + "; Partitioned"
    return response


def get_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


# Used to equalize response timing when an unknown email is submitted, so
# attackers can't enumerate registered accounts by measuring response speed.
_DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(16))

# Password login locks for 10 minutes after this many failed attempts.
PASSWORD_MAX_ATTEMPTS = 8


@app.before_request
def csrf_protect():
    """Reject any state-changing request that does not carry the session's CSRF token."""
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not sent or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Go back, refresh the page and try again.")


def utc_now():
    return datetime.now(timezone.utc)


@app.errorhandler(400)
def csrf_failure(error):
    """Friendly recovery page when a stale/cached form fails the security check."""
    description = getattr(error, "description", "") or ""
    if "CSRF" not in description:
        return render_template("error.html", title="Bad Request",
                               message="Something went wrong with that request."), 400
    return render_template(
        "error.html",
        title="Security check failed",
        message=("Your page was opened from an old cache or the session was refreshed, "
                 "so the form's security token didn't match. Just sign in again — nothing is wrong with your account.")
    ), 400


def parse_lock_timestamp(value):
    """Parse a stored lockout timestamp; treat naive values (older rows) as UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


@app.route("/")
def home():
    if not login_required():
        return redirect(url_for("login"))

    connection = get_db()

    deadlines = connection.execute("""
        SELECT *
        FROM deadlines
        WHERE user_id = ?
        ORDER BY due_date ASC, id DESC
    """, (session["user_id"],)).fetchall()

    connection.close()

    deadline_list = enrich_deadlines(deadlines)

    total = len(deadline_list)
    completed = sum(1 for item in deadline_list if item["completed"])
    pending = total - completed
    overdue = sum(
        1 for item in deadline_list
        if not item["completed"] and item["status"]["class"] == "status-overdue"
    )
    due_today = sum(
        1 for item in deadline_list
        if not item["completed"] and item["status"]["class"] == "status-today"
    )
    high_priority = sum(
        1 for item in deadline_list
        if not item["completed"] and item["priority"] == "High"
    )
    upcoming_count = sum(
        1 for item in deadline_list
        if not item["completed"] and item["due_date"] >= date.today().isoformat()
    )
    current_hour = datetime.now().hour
    if current_hour < 12:
        greeting = "Good Morning"
    elif current_hour < 17:
        greeting = "Good Afternoon"
    elif current_hour < 21:
        greeting = "Good Evening"
    else:
        greeting = "Good Night"
    completion = round((completed / total) * 100) if total else 0

    reminders = sorted(
        [item for item in deadline_list if not item["completed"]],
        key=lambda item: (
            0 if item["status"]["class"] == "status-overdue" else
            1 if item["status"]["class"] == "status-today" else
            2 if item["priority"] == "High" else 3,
            item["due_date"]
        )
    )[:6]

    calendar_events = [
        {
            "id": item["id"],
            "title": item["title"],
            "category": item["category"],
            "due_date": item["due_date"],
            "completed": bool(item["completed"]),
            "priority": item["priority"],
            "status": item["status"]["text"],
        }
        for item in deadline_list
    ]

    return render_template(
        "index.html",
        deadlines=deadline_list,
        reminders=reminders,
        total=total,
        completed=completed,
        pending=pending,
        overdue=overdue,
        due_today=due_today,
        high_priority=high_priority,
        upcoming_count=upcoming_count,
        greeting=greeting,
        completion=completion,
        calendar_events=calendar_events,
        name=session.get("user_name", "User")
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        pin = request.form.get("pin", "").strip()
        confirm_pin = request.form.get("confirm_pin", "").strip()

        if not name or not email or not password or not pin or not confirm_pin:
            return render_template("register.html", error="Please fill in all fields.")
        if len(password) < 6:
            return render_template("register.html", error="Password must be at least 6 characters.")
        if not pin.isdigit() or len(pin) != 6:
            return render_template("register.html", error="PIN must be exactly 6 digits.")
        if pin != confirm_pin:
            return render_template("register.html", error="PINs do not match.")

        connection = get_db()
        try:
            connection.execute("""
                INSERT INTO users (name, email, password, theme, pin_hash, pin_failed_attempts, pin_locked_until)
                VALUES (?, ?, ?, ?, ?, 0, NULL)
            """, (name, email, generate_password_hash(password), "dark", generate_password_hash(pin)))
            connection.commit()
        except sqlite3.IntegrityError:
            connection.close()
            return render_template("register.html", error="An account with this email already exists.")

        connection.close()
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        connection = get_db()
        user = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user is None:
            connection.close()
            # Burn the same hashing time as a real check would, so unknown
            # emails and wrong passwords are indistinguishable by timing.
            check_password_hash(_DUMMY_PASSWORD_HASH, password)
            return render_template("login.html", error="Incorrect email or password.")

        locked_until = user["pw_locked_until"]
        if locked_until:
            try:
                if parse_lock_timestamp(locked_until) > utc_now():
                    connection.close()
                    return render_template("login.html", error="Too many failed attempts. Sign-in is temporarily locked. Try again later.")
            except ValueError:
                pass

        if check_password_hash(user["password"], password):
            connection.execute(
                "UPDATE users SET pw_failed_attempts = 0, pw_locked_until = NULL WHERE id = ?",
                (user["id"],)
            )
            connection.commit()
            connection.close()
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            return redirect(url_for("home"))

        attempts = (user["pw_failed_attempts"] or 0) + 1
        if attempts >= PASSWORD_MAX_ATTEMPTS:
            locked_until = (utc_now() + timedelta(minutes=10)).isoformat()
            connection.execute(
                "UPDATE users SET pw_failed_attempts = 0, pw_locked_until = ? WHERE id = ?",
                (locked_until, user["id"])
            )
            connection.commit()
            connection.close()
            return render_template("login.html", error="Too many incorrect password attempts. Try again in 10 minutes.")

        connection.execute(
            "UPDATE users SET pw_failed_attempts = ? WHERE id = ?",
            (attempts, user["id"])
        )
        connection.commit()
        connection.close()

        remaining = PASSWORD_MAX_ATTEMPTS - attempts
        return render_template("login.html", error=f"Incorrect email or password. {remaining} attempt(s) remaining.")

    return render_template("login.html")


@app.route("/login-pin", methods=["POST"])
def login_pin():
    email = request.form.get("email", "").strip().lower()
    pin = request.form.get("pin", "").strip()

    if not email or not pin:
        return render_template("login.html", error="Enter your email and 6-digit PIN.", login_mode="pin", login_email=email)
    if not pin.isdigit() or len(pin) != 6:
        return render_template("login.html", error="PIN must be exactly 6 digits.", login_mode="pin", login_email=email)

    connection = get_db()
    user = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    if not user:
        connection.close()
        return render_template("login.html", error="Incorrect email or PIN.", login_mode="pin", login_email=email)

    locked_until = user["pin_locked_until"]
    if locked_until:
        try:
            if parse_lock_timestamp(locked_until) > utc_now():
                connection.close()
                return render_template("login.html", error="PIN login is temporarily locked. Try again later.", login_mode="pin", login_email=email)
        except ValueError:
            pass

    valid_pin = bool(user["pin_hash"]) and check_password_hash(user["pin_hash"], pin)

    if valid_pin:
        connection.execute("UPDATE users SET pin_failed_attempts = 0, pin_locked_until = NULL WHERE id = ?", (user["id"],))
        connection.commit()
        connection.close()
        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        return redirect(url_for("home"))

    attempts = (user["pin_failed_attempts"] or 0) + 1
    if attempts >= 5:
        locked_until = (utc_now() + timedelta(minutes=10)).isoformat()
        connection.execute("UPDATE users SET pin_failed_attempts = 0, pin_locked_until = ? WHERE id = ?", (locked_until, user["id"]))
        connection.commit()
        connection.close()
        return render_template("login.html", error="Too many incorrect PIN attempts. Try again in 10 minutes.", login_mode="pin", login_email=email)

    connection.execute("UPDATE users SET pin_failed_attempts = ? WHERE id = ?", (attempts, user["id"]))
    connection.commit()
    connection.close()
    remaining = 5 - attempts
    return render_template("login.html", error=f"Incorrect email or PIN. {remaining} attempt(s) remaining.", login_mode="pin", login_email=email)


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pin = request.form.get("pin", "").strip()
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not email or not pin or not new_password or not confirm_password:
            return render_template("forgot_password.html", error="Please fill in all fields.", email=email)
        if not pin.isdigit() or len(pin) != 6:
            return render_template("forgot_password.html", error="PIN must be exactly 6 digits.", email=email)
        if len(new_password) < 6:
            return render_template("forgot_password.html", error="New password must be at least 6 characters.", email=email)
        if new_password != confirm_password:
            return render_template("forgot_password.html", error="Passwords do not match.", email=email)

        connection = get_db()
        user = connection.execute("SELECT id, pin_hash FROM users WHERE email = ?", (email,)).fetchone()
        if not user or not user["pin_hash"] or not check_password_hash(user["pin_hash"], pin):
            connection.close()
            return render_template("forgot_password.html", error="The email or PIN is incorrect.", email=email)

        connection.execute("UPDATE users SET password = ? WHERE id = ?", (generate_password_hash(new_password), user["id"]))
        connection.commit()
        connection.close()
        flash("Password reset successfully. You can now sign in.", "success")
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/add", methods=["POST"])
def add_deadline():
    if not login_required():
        return redirect(url_for("login"))

    title = request.form.get("title", "").strip()
    category = request.form.get("category", "").strip()
    due_date = request.form.get("due_date", "").strip()
    priority = request.form.get("priority", "Medium").strip()

    if priority not in {"High", "Medium", "Low"}:
        priority = "Medium"

    if not title or not category or not due_date:
        flash("Please fill in all deadline fields.", "error")
        return redirect(url_for("home"))

    try:
        datetime.strptime(due_date, "%Y-%m-%d")
    except ValueError:
        flash("Please enter a valid date.", "error")
        return redirect(url_for("home"))

    connection = get_db()
    connection.execute("""
        INSERT INTO deadlines
        (user_id, title, category, due_date, priority)
        VALUES (?, ?, ?, ?, ?)
    """, (
        session["user_id"],
        title,
        category,
        due_date,
        priority
    ))
    connection.commit()
    connection.close()

    flash("Deadline added successfully.", "success")
    return redirect(url_for("home"))


@app.route("/complete/<int:deadline_id>", methods=["POST"])
def complete(deadline_id):
    if not login_required():
        return redirect(url_for("login"))

    connection = get_db()
    connection.execute("""
        UPDATE deadlines
        SET completed = CASE WHEN completed = 1 THEN 0 ELSE 1 END
        WHERE id = ? AND user_id = ?
    """, (deadline_id, session["user_id"]))
    connection.commit()
    connection.close()

    flash("Deadline status updated.", "success")
    return redirect(url_for("home"))


@app.route("/edit/<int:deadline_id>", methods=["GET", "POST"])
def edit_deadline(deadline_id):
    if not login_required():
        return redirect(url_for("login"))

    connection = get_db()

    deadline = connection.execute("""
        SELECT *
        FROM deadlines
        WHERE id = ? AND user_id = ?
    """, (deadline_id, session["user_id"])).fetchone()

    if deadline is None:
        connection.close()
        flash("Deadline not found.", "error")
        return redirect(url_for("home"))

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        due_date = request.form.get("due_date", "").strip()
        priority = request.form.get("priority", "Medium").strip()

        if priority not in {"High", "Medium", "Low"}:
            priority = "Medium"

        if not title or not category or not due_date:
            connection.close()
            return render_template(
                "edit.html",
                deadline=deadline,
                error="Please fill in all fields."
            )

        try:
            datetime.strptime(due_date, "%Y-%m-%d")
        except ValueError:
            connection.close()
            return render_template(
                "edit.html",
                deadline=deadline,
                error="Please enter a valid date."
            )

        connection.execute("""
            UPDATE deadlines
            SET title = ?, category = ?, due_date = ?, priority = ?
            WHERE id = ? AND user_id = ?
        """, (
            title,
            category,
            due_date,
            priority,
            deadline_id,
            session["user_id"]
        ))

        connection.commit()
        connection.close()

        flash("Deadline updated successfully.", "success")
        return redirect(url_for("home"))

    connection.close()
    return render_template("edit.html", deadline=deadline)


@app.route("/delete/<int:deadline_id>", methods=["POST"])
def delete(deadline_id):
    if not login_required():
        return redirect(url_for("login"))

    connection = get_db()
    connection.execute("""
        DELETE FROM deadlines
        WHERE id = ? AND user_id = ?
    """, (deadline_id, session["user_id"]))
    connection.commit()
    connection.close()

    flash("Deadline deleted.", "success")
    return redirect(url_for("home"))


@app.route("/profile")
def profile():
    if not login_required():
        return redirect(url_for("login"))

    connection = get_db()

    user = connection.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    stats = connection.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN completed = 1 THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN completed = 0 AND due_date < ? THEN 1 ELSE 0 END) AS overdue
        FROM deadlines
        WHERE user_id = ?
    """, (date.today().isoformat(), session["user_id"])).fetchone()

    connection.close()

    return render_template(
        "profile.html",
        user=user,
        stats=stats
    )


@app.route("/profile/update", methods=["POST"])
def update_profile():
    if not login_required():
        return redirect(url_for("login"))

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()

    if not name or not email:
        flash("Name and email cannot be empty.", "error")
        return redirect(url_for("profile"))

    connection = get_db()
    existing = connection.execute(
        "SELECT id FROM users WHERE email = ? AND id != ?",
        (email, session["user_id"])
    ).fetchone()

    if existing:
        connection.close()
        flash("That email is already being used by another account.", "error")
        return redirect(url_for("profile"))

    connection.execute(
        "UPDATE users SET name = ?, email = ? WHERE id = ?",
        (name, email, session["user_id"])
    )
    connection.commit()
    connection.close()

    session["user_name"] = name
    flash("Profile details updated successfully.", "success")
    return redirect(url_for("profile"))


@app.route("/profile/password", methods=["POST"])
def change_password():
    if not login_required():
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    connection = get_db()
    user = connection.execute(
        "SELECT password FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if not user or not check_password_hash(user["password"], current_password):
        connection.close()
        flash("Current password is incorrect.", "error")
        return redirect(url_for("profile"))

    if len(new_password) < 6:
        connection.close()
        flash("New password must be at least 6 characters.", "error")
        return redirect(url_for("profile"))

    if new_password != confirm_password:
        connection.close()
        flash("New passwords do not match.", "error")
        return redirect(url_for("profile"))

    connection.execute(
        "UPDATE users SET password = ? WHERE id = ?",
        (generate_password_hash(new_password), session["user_id"])
    )
    connection.commit()
    connection.close()

    flash("Password changed successfully.", "success")
    return redirect(url_for("profile"))


@app.route("/profile/pin", methods=["POST"])
def update_pin():
    if not login_required():
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", "")
    pin = request.form.get("pin", "").strip()
    confirm_pin = request.form.get("confirm_pin", "").strip()

    connection = get_db()
    user = connection.execute("SELECT password FROM users WHERE id = ?", (session["user_id"],)).fetchone()

    if not user or not check_password_hash(user["password"], current_password):
        connection.close()
        flash("Current password is incorrect.", "error")
        return redirect(url_for("profile"))
    if not pin.isdigit() or len(pin) != 6:
        connection.close()
        flash("PIN must be exactly 6 digits.", "error")
        return redirect(url_for("profile"))
    if pin != confirm_pin:
        connection.close()
        flash("PINs do not match.", "error")
        return redirect(url_for("profile"))

    connection.execute("UPDATE users SET pin_hash = ?, pin_failed_attempts = 0, pin_locked_until = NULL WHERE id = ?", (generate_password_hash(pin), session["user_id"]))
    connection.commit()
    connection.close()
    flash("Login PIN updated successfully.", "success")
    return redirect(url_for("profile"))



@app.route("/notes")
def notes():
    if not login_required():
        return redirect(url_for("login"))

    query = request.args.get("q", "").strip()
    connection = get_db()

    if query:
        like = f"%{query}%"
        notes_rows = connection.execute("""
            SELECT *
            FROM notes
            WHERE user_id = ?
              AND (title LIKE ? OR content LIKE ?)
            ORDER BY pinned DESC, updated_at DESC
        """, (session["user_id"], like, like)).fetchall()
    else:
        notes_rows = connection.execute("""
            SELECT *
            FROM notes
            WHERE user_id = ?
            ORDER BY pinned DESC, updated_at DESC
        """, (session["user_id"],)).fetchall()

    connection.close()

    return render_template(
        "notes.html",
        notes=notes_rows,
        query=query
    )


@app.route("/notes/new", methods=["POST"])
def create_note():
    if not login_required():
        return redirect(url_for("login"))

    now = datetime.now().isoformat(timespec="seconds")
    connection = get_db()
    cursor = connection.execute("""
        INSERT INTO notes (user_id, title, content, pinned, created_at, updated_at)
        VALUES (?, 'Untitled', '', 0, ?, ?)
    """, (session["user_id"], now, now))
    note_id = cursor.lastrowid
    connection.commit()
    connection.close()

    return redirect(url_for("note_editor", note_id=note_id))


@app.route("/notes/<int:note_id>")
def note_editor(note_id):
    if not login_required():
        return redirect(url_for("login"))

    connection = get_db()
    note = connection.execute("""
        SELECT *
        FROM notes
        WHERE id = ? AND user_id = ?
    """, (note_id, session["user_id"])).fetchone()
    connection.close()

    if note is None:
        flash("Note not found.", "error")
        return redirect(url_for("notes"))

    return render_template("note_editor.html", note=note)


@app.route("/notes/<int:note_id>/save", methods=["POST"])
def save_note(note_id):
    if not login_required():
        return redirect(url_for("login"))

    title = request.form.get("title", "").strip() or "Untitled"
    content = sanitize_note_html(request.form.get("content", ""))
    now = datetime.now().isoformat(timespec="seconds")

    connection = get_db()
    existing = connection.execute(
        "SELECT id FROM notes WHERE id = ? AND user_id = ?",
        (note_id, session["user_id"])
    ).fetchone()

    if existing is None:
        connection.close()
        return redirect(url_for("notes"))

    connection.execute("""
        UPDATE notes
        SET title = ?, content = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
    """, (title, content, now, note_id, session["user_id"]))
    connection.commit()
    connection.close()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return {"ok": True, "saved_at": now}

    flash("Note saved.", "success")
    return redirect(url_for("note_editor", note_id=note_id))


@app.route("/notes/<int:note_id>/pin", methods=["POST"])
def toggle_note_pin(note_id):
    if not login_required():
        return redirect(url_for("notes"))

    connection = get_db()
    connection.execute("""
        UPDATE notes
        SET pinned = CASE WHEN pinned = 1 THEN 0 ELSE 1 END
        WHERE id = ? AND user_id = ?
    """, (note_id, session["user_id"]))
    connection.commit()
    connection.close()

    return redirect(request.referrer or url_for("notes"))


@app.route("/notes/<int:note_id>/delete", methods=["POST"])
def delete_note(note_id):
    if not login_required():
        return redirect(url_for("notes"))

    connection = get_db()
    connection.execute(
        "DELETE FROM notes WHERE id = ? AND user_id = ?",
        (note_id, session["user_id"])
    )
    connection.commit()
    connection.close()

    flash("Note deleted.", "success")
    return redirect(url_for("notes"))


@app.route("/theme", methods=["POST"])
def theme():
    if not login_required():
        return redirect(url_for("login"))

    selected_theme = normalize_theme(request.form.get("theme", "midnight"))

    connection = get_db()
    connection.execute(
        "UPDATE users SET theme = ? WHERE id = ?",
        (selected_theme, session["user_id"])
    )
    connection.commit()
    connection.close()

    return redirect(request.referrer or url_for("home"))


# Initialize the database on both `python app.py` and Gunicorn/WSGI startup.
init_db()


if __name__ == "__main__":
    # Local: http://127.0.0.1:5000 (set FLASK_DEBUG=1 for the debugger).
    # Deploy platforms (Render/Railway/Heroku) inject PORT and expect 0.0.0.0.
    port = int(os.environ.get("PORT", "5000"))
    host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
    app.run(host=host, port=port, debug=os.environ.get("FLASK_DEBUG", "0") == "1")
