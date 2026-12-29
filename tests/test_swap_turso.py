"""The swap flows on the Turso write mode: the same tests as on SQLite, and nothing is ever saved by halves."""
from contextlib import contextmanager
import sqlite3
import unittest
from unittest.mock import patch

import libsql

import test_swap
import storage
import swap
from storage import _LibsqlConnection


class Conn:
    """The driver used for Turso, on a local file; counts the batches sent."""
    scripts = 0

    def __init__(self, path):
        self.db = libsql.connect(str(path))

    def __getattr__(self, name):
        return getattr(self.db, name)

    def executescript(self, script):
        Conn.scripts += 1
        self.db.executescript(script)


@contextmanager
def cloud(path):
    conn = Conn(path)
    conn.execute("PRAGMA foreign_keys = ON")
    db = _LibsqlConnection(conn)
    try:
        yield db
        db.flush()
        if db.direct:
            conn.commit()
    finally:
        conn.db.close()


class SwapOnTursoTests(test_swap.SwapTests):
    def setUp(self):
        super().setUp()
        p = patch.object(test_swap, "connect", cloud)
        p.start()
        self.addCleanup(p.stop)

    def dump(self):
        with storage.connect(self.path) as db:
            return [[dict(r) for r in db.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("orders", "order_stops", "trucks", "trailers", "swaps")]

    def test_one_batch_or_nothing(self):
        with cloud(self.path) as db:
            trip = self.order(db, 0, "2030-01-07", loaded=True)
            swap.set_place(db, {"trailer_id": self.r[2], "location_id": self.base})
        before, Conn.scripts = self.dump(), 0
        data = {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[2], "location_id": self.base}
        with self.assertRaises(sqlite3.Error):
            with cloud(self.path) as db:
                swap.swap(db, data)
                db.pending.append("INSERT INTO no_such_table VALUES (1)")  # the last write fails
        self.assertEqual(self.dump(), before)
        with self.assertRaises(sqlite3.Error):
            with cloud(self.path) as db:
                swap.swap(db, data)
                with sqlite3.connect(self.path) as other:  # another copy saves a stop meanwhile
                    other.execute("INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at, handling_hours) "
                                  "VALUES (?,9,'Unloading',?,'x','x',0)", (trip, self.b))
                other.close()
        self.assertEqual(self.dump()[2:], before[2:])
        Conn.scripts = 0
        with cloud(self.path) as db:
            swap.swap(db, data)
        self.assertEqual(Conn.scripts, 1)
        with storage.connect(self.path) as db:
            self.assertEqual(self.has(db, 0), self.r[2])


if __name__ == "__main__":
    unittest.main()
