"""Phase 5 robustness: save receipts with two app copies, Turso hang + /healthz, login limits, backup/photo warnings."""
from datetime import datetime, timedelta
import http.client
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import autobackup
from auth import MAX_FAILURES, MAX_USER_FAILURES, Auth
from planner import UTC, stamp
from storage import TursoReplica, _LibsqlConnection, connect, initialize


class _ScriptConn:
    """sqlite3 stand-in for the libsql connection: errors come out as ValueError, like libsql."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)

    def execute(self, sql, parameters=()):
        try:
            return self.db.execute(sql, parameters)
        except sqlite3.Error as exc:
            raise ValueError(str(exc)) from None

    def executescript(self, script):
        try:
            self.db.executescript(script)
        except sqlite3.Error as exc:
            raise ValueError(str(exc)) from None


class RobustnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)

    def _conn(self):
        conn = _ScriptConn(self.database)
        self.addCleanup(conn.db.close)  # runs before the folder is removed (Windows keeps open files)
        return conn

    def _batch(self, conn, sql, after_flush=lambda: None):
        db = _LibsqlConnection(conn, after_flush)
        db.deferred = True
        db.execute(sql)
        db.flush()

    def test_save_receipt_survives_a_save_from_another_copy(self):
        ours, other = self._conn(), self._conn()
        ours.execute("INSERT INTO write_receipts (token, at) VALUES ('old', datetime('now', '-2 days'))")
        # Between our commit and our sync, the other copy (Render / office PC) saves too.
        self._batch(ours, "INSERT INTO settings (key, value) VALUES ('a', '1')",
                    after_flush=lambda: self._batch(other, "INSERT INTO settings (key, value) VALUES ('b', '2')"))
        values = {row[0] for row in ours.execute("SELECT key FROM settings WHERE key IN ('a','b')")}
        self.assertEqual(values, {"a", "b"})  # both saved, and ours reported success (no error raised)
        tokens = [row[0] for row in ours.execute("SELECT token FROM write_receipts")]
        self.assertEqual(len(tokens), 2)
        self.assertNotIn("old", tokens)  # receipts older than a day are still cleaned up

    def test_save_sent_but_not_confirmed_warns_before_saving_again(self):
        def lost():
            raise ValueError("network")
        with self.assertRaisesRegex(sqlite3.OperationalError, "may have been saved"):
            self._batch(self._conn(), "INSERT INTO settings (key, value) VALUES ('c', '3')", lost)

    def _replica(self, last_sync):
        replica = TursoReplica.__new__(TursoReplica)
        replica.local_path, replica.url = self.database, "libsql://test"
        replica._conn = self._conn()
        replica._lock = threading.RLock()
        replica._last_sync = last_sync
        replica.LOCK_WAIT, replica.HEALTH_WAIT = 0.2, 0.1
        replica.sync = lambda: setattr(replica, "_last_sync", time.monotonic())
        return replica

    def test_hung_turso_call_does_not_freeze_requests_and_fails_health(self):
        replica = self._replica(time.monotonic())
        self.assertIsNone(replica.health_problem())
        held, release = threading.Event(), threading.Event()

        def hung_call():  # e.g. a sync that never returns
            with replica._lock:
                held.set()
                release.wait(5)
        thread = threading.Thread(target=hung_call)
        thread.start()
        held.wait(2)
        try:
            started = time.monotonic()
            with self.assertRaisesRegex(sqlite3.OperationalError, "not answering"):
                with connect(replica):
                    pass
            self.assertLess(time.monotonic() - started, 2)
            self.assertIn("not answering", replica.health_problem())
        finally:
            release.set()
            thread.join()
        self.assertIsNone(replica.health_problem())
        # Background syncs stopped working for minutes: unhealthy, without waiting for the network.
        self.assertIn("no successful sync", self._replica(time.monotonic() - 1000).health_problem())

    def test_healthz_answers_503_when_the_database_fails(self):
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        server.database = self._replica(time.monotonic() - 1000)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def call(method):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            connection.request(method, "/healthz", headers={"Host": f"127.0.0.1:{server.server_port}"})
            status = connection.getresponse().status
            connection.close()
            return status
        try:
            self.assertEqual((call("GET"), call("HEAD")), (503, 503))
            server.database = self.database
            self.assertEqual((call("GET"), call("HEAD")), (200, 200))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_login_limits_per_address_and_per_name_without_global_lockout(self):
        def attempt(auth, address, password, user=""):  # like server.py: a blocked request is not checked
            if not auth.blocked(address, user):
                auth.check(address, password, user)
        users = {"malcom1": "first-secret-1", "malcom2": "second-secret-2"}
        auth = Auth(None, "secret", users)
        self.assertEqual(auth.check("10.0.0.1", "first-secret-1", "malcom1"), "malcom1")  # the office
        # One attacker address hammering: that address is blocked, everyone else still signs in.
        for _ in range(300):
            attempt(auth, "203.0.113.9", "nope", "malcom2")
        self.assertTrue(auth.blocked("203.0.113.9", "malcom1"))
        self.assertFalse(auth.blocked("10.0.0.1", "malcom1"))
        self.assertFalse(auth.blocked("10.0.0.2", "malcom2"))  # one address alone cannot pause a name
        # Many addresses guessing one name: that name is paused for new addresses, not where it signed in before.
        auth = Auth(None, "secret", users)
        auth.check("10.0.0.1", "first-secret-1", "malcom1")
        for number in range(MAX_USER_FAILURES):
            attempt(auth, f"198.51.100.{number}", "nope", "malcom1")
        self.assertTrue(auth.blocked("192.0.2.1", "malcom1"))
        self.assertFalse(auth.blocked("10.0.0.1", "malcom1"))
        self.assertFalse(auth.blocked("192.0.2.1", "malcom2"))
        # Made-up names are only limited per address (nothing stored per name).
        for attempt in range(500):
            auth.check(f"172.16.{attempt // 250}.{attempt % 250}", "nope", f"x{attempt}")
        self.assertFalse(any(key[0] == "user" and key[1].startswith("x") for key in auth._failures))
        # Shared password: no global cap any more (it locked everyone out).
        shared = Auth("correct horse battery", "secret")
        for attempt in range(400):
            shared.check(f"172.17.{attempt // 250}.{attempt % 250}", "nope")
        self.assertFalse(shared.blocked("10.0.0.1"))
        for _ in range(MAX_FAILURES):
            shared.check("10.0.0.9", "nope")
        self.assertTrue(shared.blocked("10.0.0.9"))

    def test_backup_and_photo_copy_warnings_from_the_shared_database(self):
        now = datetime.now(UTC)
        with connect(self.database) as db:
            self.assertIn("No automatic backup", " ".join(autobackup.warnings(db, now)))
        folder = Path(self.temp.name) / "auto"
        made = autobackup.run_once(self.database, folder)
        self.assertIsNotNone(autobackup.record(self.database, folder))
        self.assertIsNone(autobackup.record(self.database, folder))  # nothing newer: no write
        with connect(self.database) as db:
            self.assertEqual(autobackup.warnings(db, now), [])
            # Four days later without a new backup: warning again.
            self.assertIn("No automatic backup", " ".join(autobackup.warnings(db, now + timedelta(days=4))))
        old = time.time() - 5 * 86400
        os.utime(made, (old, old))
        self.assertIsNone(autobackup.record(self.database, folder))  # an older file never moves the time back
        # A photo waiting for the office PC for more than 3 days.
        raw = sqlite3.connect(self.database)
        raw.execute("INSERT INTO stop_photos (order_id, seq, kind, n, taken_at, bytes, data) VALUES (1, 1, 'Loading', 1, ?, 3, ?)",
                    (stamp(now - timedelta(days=4)), b"\xff\xd8\xff"))
        raw.execute("INSERT INTO stop_photos (order_id, seq, kind, n, taken_at, bytes, data) VALUES (1, 2, 'Unloading', 1, ?, 3, ?)",
                    (stamp(now - timedelta(hours=5)), b"\xff\xd8\xff"))
        raw.commit()
        raw.close()
        with connect(self.database) as db:
            messages = autobackup.warnings(db, now)
        self.assertEqual(len(messages), 1)
        self.assertIn("1 document photo(s)", messages[0])


if __name__ == "__main__":
    unittest.main()
