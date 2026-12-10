"""Excel Maestro at /maestro/: signed-in dispatchers only, Turso token never sent to the browser."""
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import maestro
import server as server_module
from auth import Auth
from storage import initialize

ENV = {"MAESTRO_TURSO_URL": "libsql://maestro-test.turso.io", "MAESTRO_TURSO_TOKEN": "secret-maestro-token"}


class FakeResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class MaestroTest(unittest.TestCase):
    def test_check_allows_only_execute_and_close(self):
        ok = {"requests": [{"type": "execute", "stmt": {"sql": "SELECT 1", "args": []}}, {"type": "close"}]}
        self.assertEqual(maestro.check(ok), ok)
        for bad in ({}, {"requests": []}, {"requests": [{"type": "batch"}]}, {"requests": [{"type": "execute", "stmt": {"sql": 5}}]},
                    {"requests": [{"type": "close"}] * (maestro.MAX_STATEMENTS + 1)}):
            with self.assertRaises(ValueError):
                maestro.check(bad)

    def test_config_has_no_database_secrets(self):
        with mock.patch.dict(os.environ, ENV):
            text = maestro.config_js("malcom1", "csrf-x")
        self.assertNotIn("secret-maestro-token", text)
        self.assertNotIn("turso", text)
        self.assertIn('"user": "malcom1"', text)

    def test_routes_login_roles_and_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "t.sqlite3"
            initialize(database)
            users = {"malcom1": "first-secret-1", "service": "workshop-secret-1"}
            srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
            srv.database = database
            srv.auth = Auth(None, "fixed-secret", users, ["service"])
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            port = srv.server_port

            def call(method, path, body=None, headers=None):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.request(method, path, body=body, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
                r = c.getresponse()
                data = r.read()
                c.close()
                return r.status, dict(r.getheaders()), data

            try:
                with mock.patch.dict(os.environ, ENV):
                    self.assertEqual(call("GET", "/maestro/")[0], 303)  # not signed in -> login
                    self.assertEqual(call("POST", "/maestro/api/pipeline", b"{}")[0], 401)
                    form = {"Content-Type": "application/x-www-form-urlencoded"}
                    sess = {}
                    for name, pw in users.items():
                        _, h, _ = call("POST", "/login", f"user={name}&password={pw}".encode(), form)
                        sess[name] = {"Cookie": h["Set-Cookie"].split(";")[0]}
                    status, headers, body = call("GET", "/maestro/", headers=sess["malcom1"])
                    self.assertEqual(status, 200)
                    self.assertIn("fonts.googleapis.com", headers["Content-Security-Policy"])
                    status, _, body = call("GET", "/maestro/config.js", headers=sess["malcom1"])
                    self.assertEqual(status, 200)
                    self.assertNotIn(b"secret-maestro-token", body)
                    self.assertIn(b'"user": "malcom1"', body)
                    self.assertEqual(call("GET", "/maestro/app.js", headers=sess["malcom1"])[0], 200)
                    self.assertEqual(call("GET", "/maestro/config.json", headers=sess["malcom1"])[0], 404)
                    self.assertEqual(call("GET", "/maestro/../server.py", headers=sess["malcom1"])[0], 404)
                    # the workshop account has no Maestro
                    self.assertEqual(call("GET", "/maestro/", headers=sess["service"])[0], 403)
                    pipe = json.dumps({"requests": [{"type": "execute", "stmt": {"sql": "SELECT 1"}}, {"type": "close"}]}).encode()
                    csrf = {"X-CSRF-Token": server_module.TOKEN, "Content-Type": "application/json"}
                    self.assertEqual(call("POST", "/maestro/api/pipeline", pipe, {**sess["service"], **csrf})[0], 403)
                    self.assertEqual(call("POST", "/maestro/api/pipeline", pipe, sess["malcom1"])[0], 403)  # no CSRF token
                    sent = {}

                    def fake_urlopen(request, timeout):
                        sent.update(url=request.full_url, auth=request.get_header("Authorization"), body=json.loads(request.data))
                        return FakeResponse(b'{"results":[]}')
                    before = server_module.CHANGES["n"]
                    with mock.patch("maestro.urllib.request.urlopen", fake_urlopen):
                        status, _, body = call("POST", "/maestro/api/pipeline", pipe, {**sess["malcom1"], **csrf})
                    self.assertEqual((status, body), (200, b'{"results":[]}'))
                    self.assertEqual(sent["url"], "https://maestro-test.turso.io/v2/pipeline")
                    self.assertEqual(sent["auth"], "Bearer secret-maestro-token")
                    # Maestro saves do not make the dispatch pages reload their data
                    self.assertEqual(server_module.CHANGES["n"], before)
                with mock.patch.dict(os.environ, {"MAESTRO_TURSO_URL": "", "MAESTRO_TURSO_TOKEN": ""}):
                    self.assertEqual(call("GET", "/maestro/", headers=sess["malcom1"])[0], 503)
            finally:
                srv.shutdown()


if __name__ == "__main__":
    unittest.main()
