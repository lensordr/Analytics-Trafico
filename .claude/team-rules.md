# Team rules (every MalcomTrans team agent)

The manager (the main Claude session) gives you a task; you report back to the manager, not to the user.

- The app: Python stdlib server (`server.py`, `app.py`), Turso database (local SQLite file in tests), deployed on Render
  automatically on push. UI: `static/js/*.js` (no build step). Tests: `.venv/Scripts/python.exe -m unittest discover -s tests -q`.
- **Never** touch the live database, Turso, Render, Witruck or any external service. Use the SQLite copy the manager
  gives you, or a database you create in a test. Never read `.env`; never print tokens or links (driver/client/DeCA links are secrets).
- **Never** commit, push, or delete backups. Never write inside `data/` or `backups/`.
- Clients never see prices. No real IBANs in code or tests.
- Database rows from `storage.connect` are a custom Row class: use `row["col"]` or `row[0]`; `tuple(row)` does not give the values.
- Audit tasks are read-only: change no file. Fix tasks: smallest change that solves it, add or update a test, run the full suite.
- Report: findings ranked by risk (money lost first, then wrong planning, then the rest). For each: file:line or the data
  rows (ids), what goes wrong with a concrete example, how sure you are (confirmed by running / reading only), suggested fix.
  Say plainly what you could not check.
