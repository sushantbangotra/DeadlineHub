# DeadlineHub

A personal productivity web app built with Flask: track deadlines, manage notes,
view an interactive calendar, and sign in with a password or a 6-digit PIN.

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Flask](https://img.shields.io/badge/flask-3.1-000?logo=flask)
![Tests](https://img.shields.io/badge/tests-passing-brightgreen)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

## Features
- Secure authentication: password + PIN login, PIN-based password recovery,
  brute-force lockout on **both** password and PIN sign-in
- Deadline tracking with priorities, categories, completion stats and smart reminders
- Interactive calendar (mini + full modal view)
- Notes with formatting, pinning and auto-save (Ctrl+S)
- Search, filter and sort; keyboard shortcuts; toast notifications
- Two matching themes — **Royal Purple** (dark) and **Royal Bloom** (light) —
  with per-theme code-drawn SVG logos (no image files) and theme-aware favicon
- Fully responsive, mobile-friendly layout

## Screenshots

> TODO: add 2–3 captures here (dashboard in Royal Purple + Royal Bloom, calendar modal).

## Run locally

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 in your browser.

On first run the app generates `.secret_key` (session signing) and uses the
SQLite database at `database/deadlines.db` (created automatically if missing).

## Run the tests

```bash
python tests/test_app.py     # 49 checks, no server needed
# or
pytest tests/test_app.py
```

Tests run against Flask's test client and cover registration, login (password +
PIN), CSRF protection, deadline CRUD, notes (incl. XSS sanitization), themes,
static assets, brute-force lockouts and password recovery. CI runs them on every
push via GitHub Actions (`.github/workflows/tests.yml`).

## Deploy

The repo is deploy-ready (gunicorn + Procfile):

- **Render / Railway / Heroku:** create a web service from the repo — the
  `Procfile` binds gunicorn to the injected `$PORT` automatically.
- Set the `SECRET_KEY` environment variable in the dashboard (a random value is
  generated and stored in `.secret_key` if you don't).

## Configuration (environment variables)

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Session signing key. If unset, a strong random key is generated and stored in `.secret_key`. Set this in production. |
| `PORT` | When set (by the deploy platform), the dev entrypoint binds `0.0.0.0` on that port. |
| `FLASK_DEBUG` | Set to `1` to enable the Flask debugger (development only). |

## Project structure

```
DeadlineHub/
├── app.py                  # Flask app: routes, auth, CSRF, sanitization
├── requirements.txt        # flask + gunicorn (pinned)
├── Procfile                # gunicorn launch for deploy platforms
├── tests/test_app.py       # end-to-end test suite (49 checks)
├── database/               # SQLite storage (auto-created, gitignored)
├── static/                 # style.css, script.js, per-theme SVG logos
└── templates/              # Jinja2 pages
```

## Security notes
- Passwords and PINs are hashed (Werkzeug).
- All forms are CSRF-protected; state-changing routes only accept POST.
- Wrong-password and wrong-PIN attempts lock sign-in for 10 minutes
  (8 password / 5 PIN attempts). Unknown emails get timing-equalized responses.
- Every database query is scoped to the logged-in user and parameterized.
- Note HTML is sanitized server-side against a whitelist of formatting tags.
- Keep `.secret_key` and `database/` out of version control (see `.gitignore`).

## License

[MIT](LICENSE)
