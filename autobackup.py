"""Automatic daily backup on your computer: backups/auto/MalcomTrans-<date-time>.sqlite3, last 30 kept.

Runs only in the copy on your computer: the online server (Render) loses its files at every restart.
A backup is made at start-up when the newest one is older than a day, then checked every hour.
"""
from datetime import datetime, timedelta
from pathlib import Path
import threading
import time

from planner import UTC, parse_time, stamp
from storage import backup_to, connect

KEEP = 30
CHECK_EVERY = 3600
MAX_AGE = 23 * 3600
# The dispatcher sees a warning when the newest backup, or a photo still waiting for the office PC, is older than
# this: a normal weekend with the PC off stays below it, a longer gap means the PC copy is not running.
WARN_DAYS = 3
RECORD_KEY = "last_backup_at"  # in the shared settings table, so the online copy (Render) sees it too


def files(folder):
    return sorted(Path(folder).glob("MalcomTrans-*.sqlite3"))


def latest(folder):
    found = files(folder)
    return found[-1] if found else None


def run_once(database, folder, now=None):
    """Make today's backup if the newest one is older than a day; keep the last KEEP. Returns the new file or None."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    newest = latest(folder)
    now = now or time.time()
    if newest and now - newest.stat().st_mtime < MAX_AGE:
        return None
    # Date and time in the name: never overwrites an older copy (which may still be open elsewhere).
    stem = f"MalcomTrans-{datetime.fromtimestamp(now):%Y-%m-%d-%H%M%S}"
    target, extra = folder / f"{stem}.sqlite3", 1
    while target.exists():
        target, extra = folder / f"{stem}-{extra}.sqlite3", extra + 1
    partial = target.with_suffix(".partial")
    backup_to(database, partial)
    partial.rename(target)  # a half-written copy never looks like a backup
    for old in files(folder)[:-KEEP]:
        old.unlink()
    return target


def record(database, folder):
    """Write the newest backup's time into the shared database, when it is newer than the one recorded."""
    newest = latest(folder)
    if not newest:
        return None
    at = stamp(datetime.fromtimestamp(newest.stat().st_mtime, UTC))
    with connect(database) as db:
        row = db.execute("SELECT value FROM settings WHERE key=?", (RECORD_KEY,)).fetchone()
        if row and row["value"] and parse_time(row["value"]) >= parse_time(at):
            return None
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (RECORD_KEY, at))
    return at


def warnings(db, now=None):
    """Messages for the dispatcher when the office PC has not made a backup or copied the photos for WARN_DAYS."""
    now = now or datetime.now(UTC)
    before = now - timedelta(days=WARN_DAYS)
    found = []
    row = db.execute("SELECT value FROM settings WHERE key=?", (RECORD_KEY,)).fetchone()
    last = parse_time(row["value"]) if row and row["value"] else None
    if last is None or last < before:
        found.append(f"No automatic backup for more than {WARN_DAYS} days" +
                     (f" (last one: {last.date().isoformat()})" if last else "") +
                     ". Start MalcomTrans on the office PC: it makes the daily backup.")
    waiting = db.execute("SELECT count(*) AS n FROM stop_photos WHERE downloaded_at IS NULL AND data IS NOT NULL "
                         "AND taken_at<?", (stamp(before),)).fetchone()["n"]
    if waiting:
        found.append(f"{waiting} document photo(s) sent more than {WARN_DAYS} days ago are not copied to the office PC yet. "
                     "Check that the photo copy (sync_photos) runs on the office PC.")
    return found


def start(database, folder):
    def loop():
        while True:
            try:
                made = run_once(database, folder)
                if made:
                    print(f"Automatic backup: {made}", flush=True)
                record(database, folder)
            except Exception as error:  # a failed backup must never stop the app
                print(f"Automatic backup failed: {error}", flush=True)
            time.sleep(CHECK_EVERY)
    threading.Thread(target=loop, name="auto-backup", daemon=True).start()
