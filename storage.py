"""Database access: plain local SQLite, or a Turso embedded replica (local copy synced with the cloud)."""
from contextlib import contextmanager
from functools import wraps
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time

from planner import parse_time

# Saves committed by this server process: a cached copy of the data made before a save is out of date.
WRITES = {"n": 0}


class TursoReplica:
    """One shared libsql connection to a local replica file that syncs with Turso.

    Writes are delegated to the Turso primary; reads are served from the local file.
    A lock serialises requests, which is fine for a single-dispatcher app.
    """

    SYNC_INTERVAL = 30  # seconds between background pulls when only reading
    STALE_AFTER = 300  # a read waits for a pull only if the background pulls stopped for this long
    # libsql has no network timeout: a hung Turso call keeps the lock. Other requests wait at most
    # LOCK_WAIT seconds, then fail with a message instead of piling up forever; /healthz then answers 503.
    LOCK_WAIT = 60
    HEALTH_WAIT = 5  # /healthz waits this long for the lock
    HEALTH_STALE = 180  # no successful sync for this long (6 background rounds): unhealthy

    def __init__(self, local_path, url, token):
        import libsql  # only needed when Turso is configured

        self.local_path = Path(local_path)
        self.local_path.parent.mkdir(parents=True, exist_ok=True)
        self.url = url
        self._conn = libsql.connect(str(self.local_path), sync_url=url, auth_token=token)
        self._lock = threading.RLock()
        self._last_sync = 0.0
        # Once per connection: every statement sent to Turso costs a network round trip.
        self._conn.execute("PRAGMA foreign_keys = ON")
        self.sync()
        # Pull other copies' changes in the background: a page load never waits for the network.
        threading.Thread(target=self._background_sync, daemon=True, name="turso-sync").start()

    def _background_sync(self):
        while True:
            time.sleep(self.SYNC_INTERVAL)
            if time.monotonic() - self._last_sync < self.SYNC_INTERVAL:
                continue  # a save just synced
            try:
                self.sync()
            except Exception as error:  # network hiccup: try again next round
                print(f"Turso background sync failed: {error}", flush=True)

    @contextmanager
    def _locked(self, wait=None):
        if not self._lock.acquire(timeout=self.LOCK_WAIT if wait is None else wait):
            raise sqlite3.OperationalError("The cloud database (Turso) is not answering. Try again in a minute.")
        try:
            yield
        finally:
            self._lock.release()

    def sync(self):
        with self._locked():
            self._conn.sync()
            self._last_sync = time.monotonic()

    def health_problem(self):
        """None when the database answers; else the reason. Cheap: no sync, one local query."""
        if time.monotonic() - self._last_sync > self.HEALTH_STALE:
            return "no successful sync with Turso for %d s" % (time.monotonic() - self._last_sync)
        try:
            with self._locked(self.HEALTH_WAIT):
                self._conn.execute("SELECT 1").fetchone()
        except Exception as error:
            return str(error)
        return None

    @contextmanager
    def session(self, fresh=False):
        with self._locked():
            # Saves check conflicts against the latest data (another copy may have written meanwhile).
            if fresh or time.monotonic() - self._last_sync > self.STALE_AFTER:
                self.sync()
            db = _LibsqlConnection(self._conn, self.sync)
            try:
                yield db
                db.flush()  # a batch commits itself and syncs
                if db.direct:
                    self._conn.commit()
            except Exception:
                db.pending = []
                try:
                    self._conn.rollback()
                except ValueError:
                    pass  # nothing open (e.g. a batch already rolled itself back)
                raise
            if db.direct:
                self.sync()
            if db.wrote:
                WRITES["n"] += 1

    def __str__(self):
        return f"Turso ({self.url}) via local replica {self.local_path.name}"


class Row(dict):
    """sqlite3.Row-like: access by column name, by index, and dict(row)."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _translate(exc):
    message = str(exc)
    if "constraint failed" in message.lower():
        return sqlite3.IntegrityError(message)
    return sqlite3.OperationalError(message)


class _LibsqlCursor:
    def __init__(self, cursor):
        self._cursor = cursor
        self.lastrowid = cursor.lastrowid
        self.rowcount = cursor.rowcount

    def _row(self, values):
        if values is None:
            return None
        # Turso may store keyword-like column names in upper case (e.g. `plan` -> `PLAN`);
        # SQL names are case-insensitive and every column in this app is lower case.
        return Row(zip((column[0].lower() for column in self._cursor.description), values))

    def fetchone(self):
        return self._row(self._cursor.fetchone())

    def fetchall(self):
        return [self._row(values) for values in self._cursor.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


def _literal(value):
    """SQL literal for a parameter, used only to batch already-validated writes to Turso."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("Invalid number.")
        return repr(value)
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    text = str(value)
    if "\x00" in text:
        raise ValueError("Text cannot contain NUL characters.")
    return "'" + text.replace("'", "''") + "'"


def _render(sql, parameters):
    """Replace ? placeholders (outside quoted text) with literals."""
    values, out, quote = iter(parameters), [], None
    for char in sql:
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "?":
            try:
                char = _literal(next(values))
            except StopIteration:
                raise ValueError("Too few SQL parameters.") from None
            except TypeError:
                raise ValueError("Invalid SQL parameter.") from None
        out.append(char)
    if next(values, _render) is not _render:
        raise ValueError("Too many SQL parameters.")
    return "".join(out)


class _QueuedCursor:
    lastrowid = None
    rowcount = -1

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def __iter__(self):
        return iter(())


class _LibsqlConnection:
    """Exposes the subset of sqlite3.Connection the app uses, with Row results."""

    _READ_ONLY = ("SELECT", "PRAGMA", "WITH", "EXPLAIN")

    def __init__(self, conn, after_flush=lambda: None):
        self._conn = conn
        self.after_flush = after_flush
        self.wrote = False
        self.direct = False  # writes sent one by one (outside a batch); they need commit + sync
        self.deferred = False
        self.pending = []
        self.reserved = {}

    def execute(self, sql, parameters=()):
        if not sql.lstrip().upper().startswith(self._READ_ONLY):
            self.wrote = True
            if self.deferred:
                self.pending.append(_render(sql, tuple(parameters)))
                return _QueuedCursor()
        elif self.pending:
            # Reading back queued writes: send them first (flush also refreshes the replica).
            self.flush()
        if not self.deferred and not sql.lstrip().upper().startswith(self._READ_ONLY):
            self.direct = True
        try:
            return _LibsqlCursor(self._conn.execute(sql, tuple(parameters)))
        except ValueError as exc:
            raise _translate(exc) from None

    def executescript(self, script):
        self.wrote = True
        try:
            self._conn.executescript(script)
        except ValueError as exc:
            raise _translate(exc) from None

    def flush(self):
        """Send queued writes to Turso as one atomic batch: one round trip instead of one per statement.

        Turso does not report errors from a script, so the batch ends by writing a unique receipt;
        after syncing, a missing receipt means the batch was rolled back."""
        if not self.pending:
            return
        token = secrets.token_hex(12)
        script = ("PRAGMA foreign_keys = ON;\nBEGIN IMMEDIATE;\n" + ";\n".join(self.pending) +
                  # Only old receipts are removed: another copy saving right after us must not delete ours
                  # (our save would then look failed, and saving again could create a duplicate order).
                  ";\nDELETE FROM write_receipts WHERE at < datetime('now', '-1 day');\n"
                  f"INSERT INTO write_receipts (token, at) VALUES ('{token}', datetime('now'));\nCOMMIT;")
        self.pending, self.deferred = [], False
        try:
            self._conn.executescript(script)
        except ValueError as exc:
            try:
                self._conn.execute("ROLLBACK")
            except ValueError:
                pass
            raise _translate(exc) from None
        try:
            self.after_flush()
        except Exception as exc:
            # The batch was sent; only reading back the result failed: saving again could duplicate it.
            raise sqlite3.OperationalError("The cloud database did not confirm the save. It may have been saved: "
                                           "refresh and check before saving again.") from exc
        if self._conn.execute("SELECT 1 FROM write_receipts WHERE token=?", (token,)).fetchone() is None:
            raise sqlite3.OperationalError("The change was not saved in the cloud database (nothing was changed). "
                                           "Refresh and try again; the data may have changed meanwhile.")


def health_problem(target):
    """None when the database answers a cheap query, else the reason (for /healthz)."""
    if isinstance(target, TursoReplica):
        return target.health_problem()
    try:
        with connect(target) as db:
            db.execute("SELECT 1").fetchone()
    except Exception as error:
        return str(error)
    return None


def begin_write(db):
    """Start the writing part of a request.

    SQLite: take the write lock now. Turso: reads keep using the fast local replica, and the
    writes are queued and sent at the end of the request as one atomic batch. Code after this
    call must not read back its own writes, and new rows need ids from `reserve_id`."""
    if isinstance(db, _LibsqlConnection):
        if db.direct and not db.deferred:
            # Earlier one-by-one writes hold an open transaction; the batch needs its own.
            db._conn.commit()
            db.after_flush()
            db.direct = False
        db.deferred = True
    elif not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


class _Rehearsal:
    """A copy of the data in memory where a change that reads its own writes is made first; its writes are kept."""

    # Not needed to move trailers and trips: photos and files, logs.
    SKIP = {"stop_photos", "expense_files", "write_receipts", "link_opens", "market_trips", "sqlite_sequence", "sqlite_stat1"}
    in_transaction = True  # begin_write has nothing to do here

    def __init__(self, conn):
        self.writes = []
        self._copy = sqlite3.connect(":memory:", isolation_level=None)
        self._copy.row_factory = lambda cursor, values: Row(zip((column[0].lower() for column in cursor.description), values))
        for name, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall():
            if name in self.SKIP or name.startswith(("sqlite_", "_", "libsql_")):
                continue
            self._copy.execute(sql)
            data = conn.execute(f'SELECT * FROM "{name}"').fetchall()
            if data:
                self._copy.executemany(f'INSERT INTO "{name}" VALUES ({",".join("?" * len(data[0]))})', [tuple(row) for row in data])
        for name, seq in conn.execute("SELECT name, seq FROM sqlite_sequence").fetchall():
            if name not in self.SKIP:
                self._copy.execute("DELETE FROM sqlite_sequence WHERE name=?", (name,))
                self._copy.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?,?)", (name, seq))
        self._copy.execute("PRAGMA foreign_keys = ON")

    def execute(self, sql, parameters=()):
        cursor = self._copy.execute(sql, tuple(parameters))
        head = sql.split(None, 3)
        if not sql.lstrip().upper().startswith(_LibsqlConnection._READ_ONLY):
            self.writes.append(_render(sql, tuple(parameters)))
            if head[0].upper() == "INSERT" and head[2] in ("order_stops", "swaps", "trailer_plans"):
                # The later writes name this row by its id: it must be the same one there (else the whole batch is refused).
                self.writes.append(f"UPDATE {head[2]} SET id={int(cursor.lastrowid)} WHERE id=last_insert_rowid()")
        return cursor

    def close(self):
        self._copy.close()


def all_or_nothing(work):
    """For a change work(db, ...) that reads back its own writes. SQLite: one transaction already. Turso: it is made on a
    copy in memory first and its writes go out as one atomic batch, so it is never saved by halves."""
    @wraps(work)
    def run(db, *args, **kwargs):
        if not isinstance(db, _LibsqlConnection):
            return work(db, *args, **kwargs)
        db.flush()
        rehearsal = _Rehearsal(db._conn)
        try:
            result = work(rehearsal, *args, **kwargs)
        finally:
            rehearsal.close()
        if rehearsal.writes:
            begin_write(db)
            db.wrote = True
            db.pending.extend(rehearsal.writes)
        return result
    return run


def reserve_id(db, table):
    """Next row id for an INSERT with an explicit id (works while Turso writes are queued)."""
    if table not in {"orders", "trailers"}:
        raise ValueError("Invalid table.")
    row = db.execute(f"""SELECT max(coalesce((SELECT seq FROM sqlite_sequence WHERE name=?), 0),
                                   coalesce((SELECT max(id) FROM {table}), 0)) + 1""", (table,)).fetchone()
    value = row[0]
    if isinstance(db, _LibsqlConnection):
        value = max(value, db.reserved.get(table, 0) + 1)
        db.reserved[table] = value
    return value


@contextmanager
def connect(target, fresh=False):
    if isinstance(target, TursoReplica):
        with target.session(fresh) as db:
            yield db
        return
    db = sqlite3.connect(target, timeout=15)
    # Same rows as on Turso: lower-case keys, even in a copy of a Turso backup (column `PLAN`).
    db.row_factory = lambda cursor, values: Row(zip((column[0].lower() for column in cursor.description), values))
    db.execute("PRAGMA foreign_keys = ON")
    try:
        yield db
        db.commit()
        if db.total_changes:
            WRITES["n"] += 1
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def backup_to(target, destination):
    """Write a consistent standalone SQLite copy of the database to `destination`."""
    source_path = target.local_path if isinstance(target, TursoReplica) else target
    if isinstance(target, TursoReplica):
        target.sync()
    source = sqlite3.connect(source_path, timeout=15)
    copy = sqlite3.connect(destination)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()


TRANSPORT_NAME = re.compile(r"transport|trans\s|logist|camion|trucking|cargo|grupaje|operador", re.I)


def initialize(target):
    if not isinstance(target, TursoReplica):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    with connect(target) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS drivers (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '', carrier TEXT NOT NULL DEFAULT 'MalcomTrans',
            active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS locations (
            id INTEGER PRIMARY KEY, company TEXT NOT NULL, city TEXT NOT NULL,
            postal_code TEXT NOT NULL, country TEXT NOT NULL, address TEXT NOT NULL DEFAULT '',
            lat REAL, lon REAL, geo_label TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS trailers (
            id INTEGER PRIMARY KEY, plate TEXT NOT NULL UNIQUE COLLATE NOCASE,
            notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS trucks (
            id INTEGER PRIMARY KEY, plate TEXT NOT NULL UNIQUE COLLATE NOCASE,
            trailer TEXT NOT NULL DEFAULT '', driver_id INTEGER REFERENCES drivers(id),
            operation TEXT NOT NULL DEFAULT 'International', active INTEGER NOT NULL DEFAULT 1,
            location_id INTEGER REFERENCES locations(id), available_from TEXT,
            height REAL NOT NULL DEFAULT 4, width REAL NOT NULL DEFAULT 2.55,
            length REAL NOT NULL DEFAULT 16.5, weight REAL NOT NULL DEFAULT 40000);
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT UNIQUE,
            truck_id INTEGER NOT NULL REFERENCES trucks(id),
            driver_id INTEGER NOT NULL REFERENCES drivers(id),
            plate TEXT NOT NULL, trailer TEXT NOT NULL DEFAULT '', driver_name TEXT NOT NULL,
            carrier TEXT NOT NULL, operation TEXT NOT NULL,
            loading_id INTEGER NOT NULL REFERENCES locations(id),
            unloading_id INTEGER NOT NULL REFERENCES locations(id),
            pickup_at TEXT NOT NULL, arrival_at TEXT NOT NULL,
            unloading_at TEXT NOT NULL, available_at TEXT NOT NULL,
            distance_km REAL NOT NULL, driving_hours REAL NOT NULL,
            loading_hours REAL NOT NULL, unloading_hours REAL NOT NULL,
            route_source TEXT NOT NULL, route_details TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'Planned',
            clock_input TEXT NOT NULL, plan TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS orders_truck ON orders(truck_id, pickup_at);
        CREATE INDEX IF NOT EXISTS orders_driver ON orders(driver_id, pickup_at);
        """)
        # Existing workspaces predate the driver's identity-document field.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(drivers)")}
        if "dni_nie" not in columns:
            db.execute("ALTER TABLE drivers ADD COLUMN dni_nie TEXT NOT NULL DEFAULT ''")
        if "weekend_away" not in columns:  # 1 = stays on the road at weekends (no return to the base)
            db.execute("ALTER TABLE drivers ADD COLUMN weekend_away INTEGER NOT NULL DEFAULT 0")
        if "carrier_id" not in {c.lower() for c in columns}:  # the driver's firm: a row of carriers (NULL = MalcomTrans / not linked)
            db.execute("ALTER TABLE drivers ADD COLUMN carrier_id INTEGER")
        for table in ("trucks", "orders"):
            columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            if "trailer_id" not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN trailer_id INTEGER REFERENCES trailers(id)")
        # Archive instead of delete: sold/scrapped equipment keeps its trip history.
        for table in ("trucks", "trailers"):
            columns = {row["name"].lower() for row in db.execute(f"PRAGMA table_info({table})")}
            if "archived_at" not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN archived_at TEXT")
            if "archive_reason" not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN archive_reason TEXT NOT NULL DEFAULT ''")
            if "archive_note" not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN archive_note TEXT NOT NULL DEFAULT ''")
        # Import existing registrations once without rewriting historical snapshots.
        db.execute("""INSERT OR IGNORE INTO trailers (plate)
            SELECT DISTINCT upper(trim(trailer)) FROM trucks WHERE trailer_id IS NULL AND trim(trailer)!=''
            UNION SELECT DISTINCT upper(trim(trailer)) FROM orders WHERE trailer_id IS NULL AND trim(trailer)!=''""")
        for table in ("trucks", "orders"):
            db.execute(f"""UPDATE {table} SET trailer_id=(
                SELECT id FROM trailers WHERE plate=trim({table}.trailer) COLLATE NOCASE)
                WHERE trailer_id IS NULL AND trim(trailer)!=''""")
        db.execute("CREATE INDEX IF NOT EXISTS orders_trailer ON orders(trailer_id, pickup_at)")
        # Proof that a batch of writes reached Turso (see _LibsqlConnection.flush); keeps one row.
        db.execute("CREATE TABLE IF NOT EXISTS write_receipts (token TEXT PRIMARY KEY, at TEXT NOT NULL)")
        # Journeys are ordered stops (loading, extra loading/unloading, trailer swap, unloading),
        # each confirmed on its own. The order row keeps the first/last stop for summaries.
        db.executescript("""
        CREATE TABLE IF NOT EXISTS order_stops (
            id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
            seq INTEGER NOT NULL, kind TEXT NOT NULL,
            location_id INTEGER NOT NULL REFERENCES locations(id),
            planned_at TEXT NOT NULL, planned_end_at TEXT NOT NULL,
            handling_hours REAL NOT NULL DEFAULT 1,
            leg_km REAL NOT NULL DEFAULT 0, leg_hours REAL NOT NULL DEFAULT 0,
            drop_trailer_id INTEGER REFERENCES trailers(id), drop_trailer TEXT NOT NULL DEFAULT '',
            pick_trailer_id INTEGER REFERENCES trailers(id), pick_trailer TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Planned', done_at TEXT,
            UNIQUE(order_id, seq));
        CREATE INDEX IF NOT EXISTS order_stops_planned ON order_stops(planned_at);
        """)
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(orders)")}
        if "delivered_at" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN delivered_at TEXT")
        if "trailer_pickup" not in columns:  # 1 = the first stop picks up a loaded trailer that is parked (no loading there)
            db.execute("ALTER TABLE orders ADD COLUMN trailer_pickup INTEGER NOT NULL DEFAULT 0")
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(trailers)")}
        if "parked_location_id" not in columns:
            db.execute("ALTER TABLE trailers ADD COLUMN parked_location_id INTEGER REFERENCES locations(id)")
        if "parked_at" not in columns:
            db.execute("ALTER TABLE trailers ADD COLUMN parked_at TEXT")
        # Company profile and contact details: used to find who to call near a free truck.
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(locations)")}
        for column, default in (("kind", "'Client'"), ("contact_name", "''"), ("phone", "''"),
                                ("email", "''"), ("notes", "''")):
            if column not in columns:
                db.execute(f"ALTER TABLE locations ADD COLUMN {column} TEXT NOT NULL DEFAULT {default}")
        # Log of calls/emails to a company: "had a load", "no answer"... newest first in the UI.
        db.execute("""CREATE TABLE IF NOT EXISTS location_contacts (
            id INTEGER PRIMARY KEY, location_id INTEGER NOT NULL REFERENCES locations(id),
            at TEXT NOT NULL, result TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""")
        db.execute("CREATE INDEX IF NOT EXISTS location_contacts_location ON location_contacts(location_id, at)")
        # ITV (vehicle inspection) register, kept exactly as the official document: its plates are
        # the full registrations and do not need to match the tractors/trailers used for dispatch.
        db.execute("""CREATE TABLE IF NOT EXISTS itv_vehicles (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, plate TEXT NOT NULL,
            expires_on TEXT, expiry_text TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '')""")
        # Materials loaded at clients (own codes), chosen on loading stops; stops keep a text snapshot.
        db.execute("""CREATE TABLE IF NOT EXISTS materials (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL DEFAULT '', name TEXT NOT NULL,
            ler_code TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1)""")
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(order_stops)")}
        if "material_id" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN material_id INTEGER REFERENCES materials(id)")
        if "material" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN material TEXT NOT NULL DEFAULT ''")
        if "weight_kg" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN weight_kg REAL")
        # Tractor change: the tractor and driver that take the trailer from this stop on (empty = not chosen yet),
        # and that driver's own secret link.
        if "truck_id" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN truck_id INTEGER REFERENCES trucks(id)")
        if "driver_id" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN driver_id INTEGER REFERENCES drivers(id)")
        if "driver_token" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN driver_token TEXT")
        # Documento de Control (DeCA): shipper's NIF, the document id and its own fields per order.
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(locations)")}
        if "nif" not in columns:
            db.execute("ALTER TABLE locations ADD COLUMN nif TEXT NOT NULL DEFAULT ''")
            # Imported companies carry "CIF X" in their notes: copy it into the new field once.
            for row in db.execute("SELECT id, notes FROM locations").fetchall():
                found = re.search(r"\bCIF\s+([A-Z0-9][A-Z0-9 .\-]{5,20}?)(?:\.\s|\.?$)", row["notes"] or "")
                if found:
                    nif = re.sub(r"[^A-Z0-9]", "", found.group(1).upper())
                    db.execute("UPDATE locations SET nif=? WHERE id=?", (nif, row["id"]))
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(orders)")}
        for column, kind in (("deca_id", "TEXT"), ("deca_shipper_id", "INTEGER REFERENCES locations(id)"),
                             ("deca_notes", "TEXT NOT NULL DEFAULT ''"), ("deca_created_at", "TEXT")):
            if column not in columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {column} {kind}")
        # Client tariffs: price of a route (from one saved location to another) for the client who pays.
        db.execute("""CREATE TABLE IF NOT EXISTS tariffs (
            id INTEGER PRIMARY KEY, client_id INTEGER NOT NULL REFERENCES locations(id),
            from_id INTEGER NOT NULL REFERENCES locations(id), to_id INTEGER NOT NULL REFERENCES locations(id),
            basis TEXT NOT NULL, rate REAL NOT NULL, km REAL NOT NULL DEFAULT 0, price_date TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1, source_id TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS tariffs_route ON tariffs(from_id, to_id)")
        # Reference codes of a route (optional): `reference` for the loading, `unload_reference` for the unloading.
        # Copied to the order and shown to the driver before "loaded" / "unloaded".
        for table in ("tariffs", "orders"):
            columns = {row["name"].lower() for row in db.execute(f"PRAGMA table_info({table})")}
            for column in ("reference", "unload_reference"):
                if column not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        # Stops of a tariff between the loading and the unloading (optional), as JSON:
        # [{"kind": "Loading" | "Unloading", "location_id": 12}, ...]; '' = a plain A → B route.
        if "via" not in {row["name"].lower() for row in db.execute("PRAGMA table_info(tariffs)")}:
            db.execute("ALTER TABLE tariffs ADD COLUMN via TEXT NOT NULL DEFAULT ''")
        # Document photos (CMR / albarán) sent by the driver after each loading and unloading (photos.py).
        # order_stops.docs: '' = still to send, 'sent', 'later' (driver will send it), 'n/a' (stops done before this).
        db.execute("""CREATE TABLE IF NOT EXISTS stop_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id), seq INTEGER NOT NULL,
            kind TEXT NOT NULL, n INTEGER NOT NULL, taken_at TEXT NOT NULL, bytes INTEGER NOT NULL DEFAULT 0,
            data BLOB, downloaded_at TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS stop_photos_order ON stop_photos(order_id, seq)")
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(order_stops)")}
        if "docs" not in columns:
            db.execute("ALTER TABLE order_stops ADD COLUMN docs TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE order_stops SET docs='n/a' WHERE status='Done'")
        # Billing: who issues (MalcomTrans, and the autónomos it invoices for), the invoices, and per order the
        # data typed on the Billing page (weight, km, material, rate, total) and its invoice.
        db.execute("""CREATE TABLE IF NOT EXISTS billing_issuers (
            id INTEGER PRIMARY KEY, carrier TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
            nif TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '', postal_code TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT '', country TEXT NOT NULL DEFAULT 'España', iban TEXT NOT NULL DEFAULT '',
            series TEXT NOT NULL UNIQUE, iva_pct REAL NOT NULL DEFAULT 21, irpf_pct REAL NOT NULL DEFAULT 0,
            own INTEGER NOT NULL DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT, issuer_id INTEGER NOT NULL REFERENCES billing_issuers(id),
            series TEXT NOT NULL, year TEXT NOT NULL, seq INTEGER NOT NULL, number TEXT NOT NULL, issue_date TEXT NOT NULL,
            month TEXT NOT NULL, client_id INTEGER REFERENCES locations(id), client TEXT NOT NULL DEFAULT '',
            truck_id INTEGER REFERENCES trucks(id), plate TEXT NOT NULL DEFAULT '',
            base REAL NOT NULL, iva_pct REAL NOT NULL, iva REAL NOT NULL, irpf_pct REAL NOT NULL, irpf REAL NOT NULL,
            total REAL NOT NULL, notes TEXT NOT NULL DEFAULT '', lines TEXT NOT NULL, issuer_data TEXT NOT NULL,
            client_data TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Issued', created_at TEXT NOT NULL,
            created_by TEXT NOT NULL DEFAULT '', cancelled_at TEXT, cancelled_by TEXT NOT NULL DEFAULT '',
            UNIQUE (issuer_id, year, seq))""")
        # Invoice layout: the issuer's footer (contact line, registry) and the payment date; the IVA % a client was
        # last invoiced with (e.g. 0% for a Dutch client) is offered again on its next invoice.
        added = set()
        for table, column, kind in (("billing_issuers", "contact", "TEXT NOT NULL DEFAULT ''"),
                                    ("billing_issuers", "registry", "TEXT NOT NULL DEFAULT ''"),
                                    ("invoices", "due_date", "TEXT"), ("invoices", "period", "TEXT"),
                                    ("invoices", "index_pct", "REAL NOT NULL DEFAULT 0"),
                                    ("invoices", "index_amount", "REAL NOT NULL DEFAULT 0"),
                                    ("locations", "invoice_by_loading", "INTEGER NOT NULL DEFAULT 0"),
                                    ("locations", "vat_type", "TEXT"), ("invoices", "vat_type", "TEXT"),
                                    # The issuer's bank accounts; the one a client was last told to pay into.
                                    ("billing_issuers", "accounts", "TEXT NOT NULL DEFAULT '[]'"),
                                    ("locations", "bank_iban", "TEXT"),
                                    ("invoices", "vat_note", "TEXT NOT NULL DEFAULT ''"),
                                    # A parked trailer: when the next tractor takes it (planned) and when it did.
                                    ("order_stops", "pickup_at", "TEXT"), ("order_stops", "picked_up_at", "TEXT"),
                                    # 1 = the office chose only the day: the hour was set by the app and is not shown.
                                    ("orders", "day_only", "INTEGER NOT NULL DEFAULT 0"),
                                    ("order_stops", "day_only", "INTEGER NOT NULL DEFAULT 0"),
                                    # What a confirmation changed on the tractors and trailers (JSON), so its undo puts
                                    # back the trailer situation from before it.
                                    ("order_stops", "undo_state", "TEXT"), ("order_stops", "next_trailer_id", "INTEGER"),
                                    ("locations", "index_pct", "REAL"),
                                    # Other names the office searches a place by (e.g. "Celsa" for the Castellbisbal site).
                                    ("locations", "alias", "TEXT NOT NULL DEFAULT ''"),
                                    ("locations", "vat_pct", "REAL"),
                                    # Where an issuer's numbering continues (e.g. 581 in 2026 after V-580-2026).
                                    ("billing_issuers", "next_seq", "INTEGER"), ("billing_issuers", "next_seq_year", "TEXT"),
                                    # A cancelled invoice to correct: the next invoice of its issuer takes its number.
                                    ("invoices", "reuse_number", "INTEGER NOT NULL DEFAULT 0"),
                                    # Witruck's loading order (OC) of a route: the client is invoiced per OC.
                                    ("orders", "load_order", "TEXT"),
                                    # Km the client is invoiced: Witruck's OC distance; the loading → unloading km
                                    # without the detours by the base (calculated once).
                                    ("orders", "oc_km", "REAL"), ("orders", "direct_km", "REAL"),
                                    # Penalizaciones, invoiced apart: the client's price per penalización, the count
                                    # typed in Billing (else read from the notes) and the invoice that billed them.
                                    # An invoice to an autónomo (gastos: taller, multas, AdBlue, peajes…): its carrier.
                                    ("invoices", "carrier_id", "INTEGER"),
                                    ("locations", "penalty_eur", "REAL"), ("orders", "bill_penalties", "INTEGER"),
                                    ("orders", "penalty_invoice_id", "INTEGER"),
                                    # Office remarks about a trip (problems, claims), also after its invoice: internal only.
                                    ("orders", "observations", "TEXT NOT NULL DEFAULT ''"),
                                    ("orders", "observations_at", "TEXT"), ("orders", "observations_by", "TEXT"),
                                    # Collecting the invoice (never printed): the status set by hand ('' = by the date),
                                    # the payment date agreed later and when it was charged.
                                    ("invoices", "pay_status", "TEXT NOT NULL DEFAULT ''"), ("invoices", "collect_due", "TEXT"),
                                    ("invoices", "charged_on", "TEXT"), ("invoices", "pay_by", "TEXT"),
                                    # A factura rectificativa: the invoice it corrects and why (both printed on it).
                                    ("invoices", "rectifies_id", "INTEGER"),
                                    ("invoices", "rectify_reason", "TEXT NOT NULL DEFAULT ''")):
            if column not in {row["name"].lower() for row in db.execute(f"PRAGMA table_info({table})")}:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                added.add(column)
        if "contact" in added:
            # MalcomTrans's own data, as on its invoice template (kept where already filled in).
            db.execute("""UPDATE billing_issuers SET contact='655208089 · administracion@malcomtrans.com · www.malcomtrans.com',
                registry='Inscrita en el Registro Mercantil de Barcelona, en el tomo 45.298, folio 192, hoja B-483323.',
                name=CASE WHEN name IN ('', 'MalcomTrans') THEN 'MALCOM TRANS SLU' ELSE name END,
                nif=CASE WHEN nif='' THEN 'ESB66750092' ELSE nif END,
                address=CASE WHEN address='' THEN 'CALLE LLEVANT 25 CD 553' ELSE address END,
                postal_code=CASE WHEN postal_code='' THEN '08297' ELSE postal_code END,
                city=CASE WHEN city='' THEN 'CASTELLGALÍ (BARCELONA)' ELSE city END WHERE own=1""")
        # Daily planning: the order of the cards of a tractor on a day, as the dispatcher dragged them (times unchanged).
        # Routes of a client (loading → unloading) invoiced without indexación; every other route gets it.
        # Gastos: the invoices we have to pay, with their PDF or photos (expenses.py). downloaded_at: copied to the office PC.
        db.execute("""CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, supplier TEXT NOT NULL, number TEXT NOT NULL DEFAULT '',
            issue_date TEXT NOT NULL, due_date TEXT, category TEXT NOT NULL DEFAULT 'other',
            truck_id INTEGER REFERENCES trucks(id), base REAL, iva_pct REAL, iva REAL, irpf REAL, total REAL NOT NULL,
            notes TEXT NOT NULL DEFAULT '', pay_status TEXT NOT NULL DEFAULT '', paid_on TEXT, pay_by TEXT,
            created_at TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS expense_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT, expense_id INTEGER NOT NULL REFERENCES expenses(id), name TEXT NOT NULL,
            kind TEXT NOT NULL, bytes INTEGER NOT NULL DEFAULT 0, data BLOB NOT NULL, created_at TEXT NOT NULL,
            downloaded_at TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS expense_files_expense ON expense_files(expense_id)")
        # Who each invoice to pay is for: its cost without IVA split over tractors and trailers (neither = the company),
        # and the days it covers (an insurance: shared over them in Result per truck, fleet.py).
        db.execute("""CREATE TABLE IF NOT EXISTS expense_parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, expense_id INTEGER NOT NULL REFERENCES expenses(id),
            truck_id INTEGER REFERENCES trucks(id), trailer_id INTEGER REFERENCES trailers(id), amount REAL NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS expense_parts_expense ON expense_parts(expense_id)")
        expense_columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(expenses)")}
        for column in ("period_from", "period_to"):
            if column not in expense_columns:
                db.execute(f"ALTER TABLE expenses ADD COLUMN {column} TEXT")
        # The company's Seguridad Social of a driver: € a month, from a month on.
        db.execute("""CREATE TABLE IF NOT EXISTS staff_costs (
            driver_id INTEGER NOT NULL REFERENCES drivers(id), month_from TEXT NOT NULL, amount REAL NOT NULL,
            PRIMARY KEY (driver_id, month_from))""")
        # Fuel cards (fuel.py): the fills of the Eurowag and Petromiralles files (amount NULL: not in euros, to type)
        # and those typed by hand (with their truck_id),
        # and the tractor of each card, or of a plate as the files write it, from a day on (truck NULL = the company).
        db.execute("""CREATE TABLE IF NOT EXISTS fuel_fills (
            id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, day TEXT NOT NULL, time TEXT, plate TEXT, card TEXT,
            station TEXT, country TEXT, product TEXT NOT NULL, litres REAL NOT NULL, file_amount REAL NOT NULL, amount REAL,
            file_name TEXT, imported_at TEXT NOT NULL, imported_by TEXT,
            truck_id INTEGER REFERENCES trucks(id))""")
        db.execute("CREATE INDEX IF NOT EXISTS fuel_fills_day ON fuel_fills(day)")
        db.execute("""CREATE TABLE IF NOT EXISTS fuel_cards (
            code TEXT NOT NULL, day_from TEXT NOT NULL, truck_id INTEGER REFERENCES trucks(id), PRIMARY KEY (code, day_from))""")
        db.execute("""CREATE TABLE IF NOT EXISTS route_index (
            client_id INTEGER NOT NULL, from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, indexed INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (client_id, from_id, to_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS card_order (
            day TEXT NOT NULL, truck_id INTEGER NOT NULL, order_id INTEGER NOT NULL, first_seq INTEGER NOT NULL,
            pos INTEGER NOT NULL, PRIMARY KEY (day, truck_id, order_id, first_seq))""")
        # Driver pay: each driver's pay type, the % of every trip counted in a month, and the closed months.
        db.execute("""CREATE TABLE IF NOT EXISTS pay_profiles (
            driver_id INTEGER PRIMARY KEY REFERENCES drivers(id), pay_type TEXT NOT NULL, pct REAL NOT NULL,
            monthly_fixed REAL NOT NULL DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS pay_settlements (
            id INTEGER PRIMARY KEY AUTOINCREMENT, driver_id INTEGER NOT NULL REFERENCES drivers(id), month TEXT NOT NULL,
            pay_type TEXT NOT NULL, pct REAL NOT NULL, monthly_fixed REAL NOT NULL, counted REAL NOT NULL,
            deducted REAL NOT NULL, pay REAL NOT NULL, lines TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Closed',
            closed_at TEXT NOT NULL, closed_by TEXT NOT NULL DEFAULT '', cancelled_at TEXT, cancelled_by TEXT NOT NULL DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS pay_allocations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id), first_seq INTEGER NOT NULL,
            month TEXT NOT NULL, pct REAL NOT NULL, settlement_id INTEGER REFERENCES pay_settlements(id))""")
        db.execute("CREATE INDEX IF NOT EXISTS pay_allocations_trip ON pay_allocations(order_id, first_seq)")
        # The price of a trip driven by several tractors, split by the office (billing.save_split) instead of by km:
        # what each part (its first stop) gets, in € or € per tonne. Only the proportion between the parts is used.
        db.execute("""CREATE TABLE IF NOT EXISTS part_splits (
            order_id INTEGER NOT NULL REFERENCES orders(id), first_seq INTEGER NOT NULL, value REAL NOT NULL,
            PRIMARY KEY (order_id, first_seq))""")
        # Company data of the carriers (autónomos, transport companies): keyed by the name written on the drivers.
        db.execute("""CREATE TABLE IF NOT EXISTS carriers (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, kind TEXT NOT NULL DEFAULT '',
            legal_name TEXT NOT NULL DEFAULT '', nif TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '', contact_name TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
            postal_code TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '', province TEXT NOT NULL DEFAULT '',
            country TEXT NOT NULL DEFAULT '', iban TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '')""")
        # Workshop: the mechanics and the hours they work on each tractor or trailer (see workshop.py). A job charged
        # to an autónomo is taken off that driver's pay; the closed pay record keeps a copy (pay_settlements.workshop).
        db.execute("""CREATE TABLE IF NOT EXISTS workshop_mechanics (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE, active INTEGER NOT NULL DEFAULT 1)""")
        db.execute("""CREATE TABLE IF NOT EXISTS workshop_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, vehicle_kind TEXT NOT NULL,
            truck_id INTEGER REFERENCES trucks(id), trailer_id INTEGER REFERENCES trailers(id), plate TEXT NOT NULL,
            mechanic_id INTEGER NOT NULL REFERENCES workshop_mechanics(id), hours REAL NOT NULL, work TEXT NOT NULL,
            charge TEXT NOT NULL DEFAULT '', driver_id INTEGER REFERENCES drivers(id), rate REAL, amount REAL, pay_month TEXT,
            settlement_id INTEGER REFERENCES pay_settlements(id), reviewed_at TEXT, reviewed_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
            updated_by TEXT NOT NULL DEFAULT '')""")
        db.execute("CREATE INDEX IF NOT EXISTS workshop_jobs_pay ON workshop_jobs(pay_month, driver_id)")
        settlement_columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(pay_settlements)")}
        # extras (JSON): the indexación and penalizaciones rows an autónomo local was paid in the record (empty in the
        # records closed before they were paid).
        for column, kind in (("workshop", "TEXT NOT NULL DEFAULT '[]'"), ("workshop_total", "REAL NOT NULL DEFAULT 0"),
                             ("extras", "TEXT")):
            if column not in settlement_columns:
                db.execute(f"ALTER TABLE pay_settlements ADD COLUMN {column} {kind}")
        # A driver's month is Closed once (two closes at the same time would pay it twice). Old data with a duplicate
        # keeps working without the index (the office cancels one of them in Driver pay; the index comes next start).
        if not db.execute("SELECT 1 FROM pay_settlements WHERE status='Closed' GROUP BY driver_id, month "
                          "HAVING COUNT(*)>1 LIMIT 1").fetchone():
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS pay_settlements_closed ON pay_settlements(driver_id, month) "
                       "WHERE status='Closed'")
        # Drivers not linked to their carrier yet: linked when their text names one carrier (case, accents, spaces,
        # punctuation, S.L. ignored). The text is kept; no match = stays as before (Data to complete lists them).
        from carriers import link_drivers
        link_drivers(db)
        order_columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(orders)")}
        for column, kind in (("bill_weight_kg", "REAL"), ("bill_km", "REAL"), ("bill_material", "TEXT"),
                             ("bill_rate", "REAL"), ("bill_amount", "REAL"), ("invoice_id", "INTEGER REFERENCES invoices(id)"),
                             # What the invoice prints instead of the order's data (JSON), and indexación on this trip
                             # (empty = as the client's route had it last time).
                             ("bill_edits", "TEXT"), ("bill_indexed", "INTEGER")):
            if column not in order_columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {column} {kind}")
        if "driver_done_at" not in columns:
            # The time of the real confirmation (driver link or office), kept when the dispatcher later moves the
            # trip on Daily planning: the client sees only this one.
            db.execute("ALTER TABLE order_stops ADD COLUMN driver_done_at TEXT")
            db.execute("UPDATE order_stops SET driver_done_at=done_at WHERE status='Done'")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS tariffs_source ON tariffs(source_id)")
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(locations)")}
        if "transport_company" not in columns:
            # Clients that are transport companies giving loads (they pay less): ranked after direct clients.
            db.execute("ALTER TABLE locations ADD COLUMN transport_company INTEGER NOT NULL DEFAULT 0")
            for row in db.execute("SELECT DISTINCT l.id, l.company FROM locations l JOIN tariffs t ON t.client_id=l.id").fetchall():
                if TRANSPORT_NAME.search(row["company"] or ""):
                    db.execute("UPDATE locations SET transport_company=1 WHERE id=?", (row["id"],))
        # Who pays for the order and its price (a copy of the tariff's basis and rate, or a manual total).
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(orders)")}
        for column, kind in (("client_id", "INTEGER REFERENCES locations(id)"), ("tariff_id", "INTEGER REFERENCES tariffs(id)"),
                             ("rate_basis", "TEXT NOT NULL DEFAULT ''"), ("rate", "REAL"), ("price_eur", "REAL")):
            if column not in columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {column} {kind}")
        db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')")
        # Secret link for the driver page (/s/<token>), created when the WhatsApp message is prepared.
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(orders)")}
        if "driver_token" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN driver_token TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS orders_driver_token ON orders(driver_token)")
        # Delays reported by drivers from their link ("~2 h late", "tomorrow morning"): alerts for the office.
        # Trailer swaps made in one step, with what each one changed (swap.py: undo).
        db.execute("CREATE TABLE IF NOT EXISTS swaps (id INTEGER PRIMARY KEY, at TEXT NOT NULL, user TEXT NOT NULL DEFAULT '', "
                   "truck_id INTEGER NOT NULL, text TEXT NOT NULL, before TEXT NOT NULL, after TEXT NOT NULL, undone_at TEXT)")
        # Swaps planned for a later day: from that day the tractor has this trailer (none: it only leaves its own).
        db.execute("CREATE TABLE IF NOT EXISTS trailer_plans (id INTEGER PRIMARY KEY, day TEXT NOT NULL, truck_id INTEGER NOT NULL, "
                   "trailer_id INTEGER, location_id INTEGER, user TEXT NOT NULL DEFAULT '')")
        db.execute("CREATE TABLE IF NOT EXISTS eta_reports (order_id INTEGER NOT NULL, seq INTEGER NOT NULL, "
                   "reported_at TEXT NOT NULL, delay TEXT NOT NULL, new_at TEXT NOT NULL, PRIMARY KEY (order_id, seq, reported_at))")
        # Client order form: a secret link per client (/c/<token>) and the transport requests sent from it.
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(locations)")}
        if "client_token" not in columns:
            db.execute("ALTER TABLE locations ADD COLUMN client_token TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS locations_client_token ON locations(client_token)")
        db.execute("""CREATE TABLE IF NOT EXISTS load_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES locations(id),
            created_at TEXT NOT NULL, lang TEXT NOT NULL DEFAULT 'es', tariff_id INTEGER,
            from_id INTEGER, to_id INTEGER, from_text TEXT NOT NULL DEFAULT '', to_text TEXT NOT NULL DEFAULT '',
            load_date TEXT NOT NULL, load_time TEXT NOT NULL DEFAULT '', unload_by TEXT NOT NULL DEFAULT '',
            trucks INTEGER NOT NULL DEFAULT 1, weight TEXT NOT NULL DEFAULT '', material TEXT NOT NULL DEFAULT '',
            reference TEXT NOT NULL DEFAULT '', contact TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'New', reason TEXT NOT NULL DEFAULT '', order_ids TEXT NOT NULL DEFAULT '[]',
            handled_at TEXT, handled_by TEXT NOT NULL DEFAULT '')""")
        db.execute("CREATE INDEX IF NOT EXISTS load_requests_client ON load_requests(client_id, created_at)")
        # A new route typed by the client: company, address, postal code, town and country of each new place (JSON).
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(load_requests)")}
        for column in ("from_place", "to_place"):
            if column not in columns:
                db.execute(f"ALTER TABLE load_requests ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        # Maintenance (oil change every 60,000 km): km of the last change, the km read at the end of the month
        # (and the reading before it, for the km per month). The next change is the last one + service_every_km.
        columns = {row["name"].lower() for row in db.execute("PRAGMA table_info(trucks)")}
        for column, kind in (("service_due_km", "REAL"), ("odometer_km", "REAL"), ("odometer_on", "TEXT"),
                             ("monthly_km", "REAL"), ("service_every_km", "REAL NOT NULL DEFAULT 60000"),
                             ("last_service_km", "REAL"), ("prev_odometer_km", "REAL"), ("prev_odometer_on", "TEXT"),
                             ("own_fleet", "INTEGER NOT NULL DEFAULT 0"),  # 1 = Malcom's own tractor: on the Maintenance page
                             ("plan_order", "INTEGER")):  # the row of the tractor on Daily planning (set by dragging)
            if column not in columns:
                db.execute(f"ALTER TABLE trucks ADD COLUMN {column} {kind}")
                if column == "last_service_km":  # the first version saved the next change: the last one is 60,000 km before
                    db.execute("UPDATE trucks SET last_service_km=service_due_km-service_every_km WHERE service_due_km IS NOT NULL")
        # Witruck history (imported CSV exports): every trip of the last months, own trucks and partners.
        db.execute("""CREATE TABLE IF NOT EXISTS market_trips (
            route_no INTEGER PRIMARY KEY, day TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '',
            client TEXT NOT NULL DEFAULT '', client_nif TEXT NOT NULL DEFAULT '', plate TEXT NOT NULL DEFAULT '',
            trailer TEXT NOT NULL DEFAULT '', driver TEXT NOT NULL DEFAULT '', own INTEGER NOT NULL DEFAULT 0,
            carrier TEXT NOT NULL DEFAULT '', material TEXT NOT NULL DEFAULT '', km REAL, weight_t REAL,
            price_unit REAL, price_basis TEXT NOT NULL DEFAULT '', revenue REAL, cost REAL,
            from_company TEXT NOT NULL DEFAULT '', from_address TEXT NOT NULL DEFAULT '', from_pc TEXT NOT NULL DEFAULT '',
            from_city TEXT NOT NULL DEFAULT '', from_country TEXT NOT NULL DEFAULT '',
            to_company TEXT NOT NULL DEFAULT '', to_address TEXT NOT NULL DEFAULT '', to_pc TEXT NOT NULL DEFAULT '',
            to_city TEXT NOT NULL DEFAULT '', to_country TEXT NOT NULL DEFAULT '', imported_at TEXT NOT NULL DEFAULT '')""")
        db.execute("CREATE INDEX IF NOT EXISTS market_trips_day ON market_trips(day)")
        # When each driver link was opened (first and last time): shows the dispatcher who read the trip.
        db.execute("CREATE TABLE IF NOT EXISTS link_opens (token TEXT PRIMARY KEY, first_at TEXT NOT NULL, "
                   "last_at TEXT NOT NULL, views INTEGER NOT NULL DEFAULT 1)")
        # Existing two-stop orders become a loading stop and an unloading stop (once).
        db.execute("""INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at,
                handling_hours, status, done_at)
            SELECT id, 1, 'Loading', loading_id, pickup_at, pickup_at, loading_hours,
                CASE WHEN status='Completed' THEN 'Done' ELSE 'Planned' END,
                CASE WHEN status='Completed' THEN pickup_at END
            FROM orders WHERE NOT EXISTS (SELECT 1 FROM order_stops s WHERE s.order_id=orders.id)""")
        db.execute("""INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at,
                handling_hours, leg_km, leg_hours, status, done_at)
            SELECT id, 2, 'Unloading', unloading_id, unloading_at, available_at, unloading_hours,
                distance_km, driving_hours,
                CASE WHEN status='Completed' THEN 'Done' ELSE 'Planned' END,
                CASE WHEN status='Completed' THEN unloading_at END
            FROM orders WHERE (SELECT count(*) FROM order_stops s WHERE s.order_id=orders.id)=1""")
        db.execute("UPDATE orders SET delivered_at=unloading_at WHERE status='Completed' AND delivered_at IS NULL")
        # Delivered orders free the truck from the confirmed delivery (orders confirmed before this rule).
        # Driving-rules orders are only moved earlier: later clocks were carried from their planned end.
        for order in db.execute("SELECT id, available_at, delivered_at, plan FROM orders "
                                "WHERE status='Completed' AND delivered_at IS NOT NULL").fetchall():
            delivered, available = parse_time(order["delivered_at"]), parse_time(order["available_at"])
            rules = bool(json.loads(order["plan"] or "{}").get("end_state"))
            if delivered != available and (not rules or delivered < available):
                db.execute("UPDATE orders SET available_at=? WHERE id=?", (order["delivered_at"], order["id"]))


# Written beside the order form (driver links, DeCA, billing, photos): a change there does not make an open form stale.
VERSION_SKIP = {"driver_token", "deca_id", "deca_shipper_id", "deca_notes", "deca_created_at", "invoice_id",
                "penalty_invoice_id", "bill_penalties", "direct_km", "docs", "undo_state",
                "observations", "observations_at", "observations_by"}


def order_version(order, stops):
    """A fingerprint of an order and its stops as loaded (raw rows, lower-case keys): the order form sends it back, and
    the save is refused when someone else changed the order meanwhile. Every write changes it, whichever module made it."""
    def clean(row):
        return {key: value for key, value in row.items() if key not in VERSION_SKIP}
    body = json.dumps([clean(order), [clean(stop) for stop in stops]], sort_keys=True, default=str)
    return hashlib.sha1(body.encode()).hexdigest()[:16]


def current_order_version(db, order_id):
    order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if order is None:
        return None
    stops = [{key.lower(): stop[key] for key in stop.keys()}
             for stop in db.execute("SELECT * FROM order_stops WHERE order_id=? ORDER BY seq", (order_id,))]
    return order_version({key.lower(): order[key] for key in order.keys()}, stops)


def rows(db, table):
    if table not in {"drivers", "trucks", "trailers", "locations", "orders", "itv_vehicles", "materials", "tariffs"}:
        raise ValueError("Unknown table")
    # Lower-case keys also cover backups restored from Turso, whose schema may say `PLAN`.
    result = [{key.lower(): row[key] for key in row.keys()}
              for row in db.execute(f"SELECT * FROM {table} ORDER BY id DESC")]
    if table == "orders":
        stops = {}
        for stop in db.execute("SELECT * FROM order_stops ORDER BY order_id, seq"):
            stops.setdefault(stop["order_id"], []).append({key.lower(): stop[key] for key in stop.keys()})
        for row in result:
            row["version"] = order_version(row, stops.get(row["id"], []))
            for field in ("plan", "clock_input", "route_details"):
                row[field] = json.loads(row[field])
            row["stops"] = stops.get(row["id"], [])
    if table == "locations":
        contacts = {}
        for contact in db.execute("SELECT * FROM location_contacts ORDER BY at DESC, id DESC"):
            contacts.setdefault(contact["location_id"], []).append({key.lower(): contact[key] for key in contact.keys()})
        for row in result:
            row["contacts"] = contacts.get(row["id"], [])
    return result
