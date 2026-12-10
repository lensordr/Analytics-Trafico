"""Excel Maestro (Trabajadores, Flota, Amazon, Autónomos) inside the online app, at /maestro/.

The Maestro pages are the same files as the desktop version (OneDrive MalcomTrans/app, copied to static/maestro
by scripts/sync_maestro.py). Its data lives in a SEPARATE Turso database; the browser never sees that token:
the page posts its SQL pipeline to /maestro/api/pipeline and the server forwards it to Turso.

Environment (Render or .env): MAESTRO_TURSO_URL (libsql://...) and MAESTRO_TURSO_TOKEN.
Without them /maestro/ shows "not configured" and nothing else changes.
"""
import json
import os
import re
import urllib.error
import urllib.request

FILES = re.compile(r"/maestro/(app\.js|styles\.css|manifest\.webmanifest)")
MAX_STATEMENTS = 1000
# The Maestro page loads the Inter font (Google Fonts) and SheetJS (cdnjs) for the Excel export/import,
# and its HTML uses style="" attributes.
CSP = ("default-src 'self'; script-src 'self' https://cdnjs.cloudflare.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def settings():
    url = os.environ.get("MAESTRO_TURSO_URL", "").strip()
    token = os.environ.get("MAESTRO_TURSO_TOKEN", "").strip()
    if not url or not token:
        return None
    return url.replace("libsql://", "https://", 1).rstrip("/"), token


def config_js(user, csrf):
    """The page's configuration: no database URL or token, only where to post and who is signed in."""
    conf = {"proxy": "/maestro/api/pipeline", "csrf": csrf, "user": user or "", "refreshSeconds": 60, "home": "/"}
    return "window.MT_CONFIG = " + json.dumps(conf, ensure_ascii=False) + ";\n"


def check(body):
    """Only plain SQL statements ('execute') and the final 'close' are forwarded."""
    if not isinstance(body, dict) or not isinstance(body.get("requests"), list):
        raise ValueError("Expected {requests: [...]}.")
    reqs = body["requests"]
    if not 0 < len(reqs) <= MAX_STATEMENTS:
        raise ValueError("Too many statements.")
    for req in reqs:
        if not isinstance(req, dict) or req.get("type") not in ("execute", "close"):
            raise ValueError("Only execute statements are allowed.")
        if req["type"] == "execute":
            stmt = req.get("stmt")
            if not isinstance(stmt, dict) or not isinstance(stmt.get("sql"), str) or not isinstance(stmt.get("args", []), list):
                raise ValueError("Invalid statement.")
    return {"requests": reqs}


def pipeline(body):
    """Forward to Turso; returns (status, bytes)."""
    conf = settings()
    if not conf:
        return 503, json.dumps({"error": "Maestro: MAESTRO_TURSO_URL / MAESTRO_TURSO_TOKEN not configured."}).encode()
    url, token = conf
    data = json.dumps(check(body)).encode()
    request = urllib.request.Request(url + "/v2/pipeline", data=data, method="POST",
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()[:2000]
    except (urllib.error.URLError, TimeoutError) as error:
        return 502, json.dumps({"error": f"Turso: {error}"}).encode()
