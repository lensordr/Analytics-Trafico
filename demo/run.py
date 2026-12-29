"""Test version on this computer: a copy of the data, with the clock on Tuesday 5 January 2027.

    python demo/run.py [--port 5050] [--source <copy.sqlite3>]    first run (or --fresh) makes the test data
Never connects to the real database: every setting that could is removed before the app starts.
"""
import argparse
import datetime as real
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for key in list(os.environ):
    if key.startswith(("TURSO", "APP_", "HERE", "PUBLIC_", "RENDER", "SERVICE_")) or key == "PORT":
        del os.environ[key]

DATA = ROOT / "data"
LIVE, SEED, CLOCK = DATA / "test.sqlite3", DATA / "seed.sqlite3", DATA / "clock.json"
START = real.datetime(2027, 1, 5, 8, 0, tzinfo=real.timezone.utc)  # 09:00 in Madrid
shift = {"by": real.timedelta(0)}


class Clock(real.datetime):
    @classmethod
    def now(cls, tz=None):
        return super().now(tz) + shift["by"]


class Today(real.date):
    @classmethod
    def today(cls):
        return Clock.now().date()


import app  # noqa: E402
import orders  # noqa: E402
import server  # noqa: E402
import storage  # noqa: E402
import swap  # noqa: E402

for module in list(sys.modules.values()):
    if getattr(module, "__file__", None) and Path(module.__file__).resolve().parent == ROOT:
        if getattr(module, "datetime", None) is real.datetime:
            module.datetime = Clock
        if getattr(module, "date", None) is real.date:
            module.date = Today


def set_clock():
    shift["by"] = START - real.datetime.now(real.timezone.utc)
    CLOCK.write_text(json.dumps(shift["by"].total_seconds()))


def seed(source):
    """The copy: old trips closed, secret links removed, and two working days of January to play with."""
    LIVE.unlink(missing_ok=True)
    with sqlite3.connect(source) as a, sqlite3.connect(LIVE) as b:
        a.backup(b)
    a.close(), b.close()
    storage.initialize(LIVE)
    set_clock()
    with storage.connect(LIVE) as db:
        db.execute("UPDATE settings SET value='' WHERE key='public_url'")
        db.execute("UPDATE drivers SET phone=''")  # “Send to driver” cannot reach anyone from here
        db.execute("UPDATE orders SET driver_token=NULL")
        db.execute("UPDATE order_stops SET driver_token=NULL")
        db.execute("UPDATE order_stops SET status='Done', done_at=COALESCE(done_at, planned_at) WHERE order_id IN "
                   "(SELECT id FROM orders WHERE status IN ('Planned','In transit'))")
        db.execute("UPDATE orders SET status='Completed', delivered_at=COALESCE(delivered_at, unloading_at) WHERE status IN ('Planned','In transit')")
        base = db.execute("SELECT id FROM locations WHERE company LIKE '%Base%' AND kind='Parking'").fetchone()[0]
        trucks = [dict(t) for t in db.execute("SELECT * FROM trucks WHERE active=1 AND archived_at IS NULL AND driver_id IS NOT NULL ORDER BY plan_order")]

        def past(truck, n):
            return [dict(o) for o in db.execute(
                "SELECT * FROM orders o WHERE truck_id=? AND status='Completed' AND client_id IS NOT NULL AND rate>0 AND distance_km BETWEEN 20 AND 420 "
                "AND NOT EXISTS (SELECT 1 FROM order_stops s WHERE s.order_id=o.id AND s.seq>2) GROUP BY loading_id, unloading_id "
                "ORDER BY MAX(pickup_at) DESC LIMIT ?", (truck["id"], n))]

        def trip(truck, old, day, status):
            material = db.execute("SELECT material_id FROM order_stops WHERE order_id=? AND seq=1", (old["id"],)).fetchone()[0]
            now = app.item(db, "trucks", truck["id"])
            oid = orders.create_order(db, {
                "truck_id": truck["id"], "driver_id": now["driver_id"], "trailer_id": now["trailer_id"] or "", "loading_id": old["loading_id"],
                "unloading_id": old["unloading_id"], "client_id": old["client_id"], "rate_basis": old["rate_basis"], "rate": old["rate"],
                "tariff_id": old["tariff_id"] or "", "material_id": material or "", "loading_weight_kg": 24000, "pickup_at": day,
                "timing": "manual", "route_mode": "manual", "distance_km": old["distance_km"]})
            for seq in range(1, {"plan": 0, "road": 1, "done": 2}[status] + 1):
                orders.set_stop_status(db, {"order_id": oid, "seq": seq, "done_at": day if day < "2027-01-05" else None})
            return oid

        usable = [t for t in trucks if t["trailer_id"] and past(t, 3)]
        for n, truck in enumerate(usable):
            old = past(truck, 3)
            pick = lambda i: old[i % len(old)]
            if n % 6 != 5:
                trip(truck, pick(0), "2027-01-04", "road" if n in (1, 4) else "done")
            if n in (1, 4):
                continue  # yesterday's trip still open
            if n % 6 in (0, 2):
                trip(truck, pick(1), "2027-01-05", "road")
                trip(truck, pick(2), "2027-01-05", "plan")
            elif n % 6 == 3:
                trip(truck, pick(1), "2027-01-05", "plan")
            elif n % 6 == 4 and n > 4:
                trip(truck, pick(1), "2027-01-05", "road")
                swap.swap(db, {"truck_id": truck["id"], "mode": "leave", "location_id": base})
    print("Test data ready.", flush=True)


def serve(port):
    get, post = server.Handler.do_GET, server.Handler.do_POST

    def page(self):
        tag = f'<head><script src="/demo/clock.js" data-offset="{int(shift["by"].total_seconds() * 1000)}"></script>'
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8").replace("<head>", tag, 1)
        return self.send_body(200, html.encode(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})

    def do_get(self):
        if self.path.startswith("/demo/clock.js"):
            return self.send_body(200, (ROOT / "demo" / "clock.js").read_bytes(), "text/javascript; charset=utf-8", {"Cache-Control": "no-store"})
        if self.path in ("/sw.js", "/manifest.webmanifest"):  # nothing of the test version stays in the browser
            return self.send_body(404, {"error": "Not in the test version"})
        return page(self) if self.path.split("?")[0] == "/" else get(self)

    def do_post(self):
        if self.path != "/demo/reset":
            return post(self)
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.headers.get("X-CSRF-Token") != server.TOKEN:
            return self.send_body(403, {"error": "Reload the page."})
        with lock:
            seed(SEED)
            link_address()
            server.CHANGES["n"] += 1
        return self.send_body(200, {"ok": True})

    def link_address():
        # The drivers' links open this test version, on this computer only.
        with storage.connect(LIVE) as db:
            db.execute("INSERT INTO settings (key, value) VALUES ('public_url', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (f"http://localhost:{port}",))

    link_address()
    lock = threading.Lock()
    server.Handler.do_GET, server.Handler.do_POST = do_get, do_post
    server.autobackup.warnings = lambda db: []
    with server.Server(("127.0.0.1", port), server.Handler) as web:
        web.database = LIVE
        web.auth = app.Auth(None, None, {}, [])
        web.public_hosts = set()
        print(f"Open http://localhost:{port}", flush=True)
        web.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    DATA.mkdir(exist_ok=True)
    if args.source:
        with sqlite3.connect(args.source) as one, sqlite3.connect(SEED) as two:
            one.backup(two)
        one.close(), two.close()
    if args.source or args.fresh or not LIVE.exists():
        seed(SEED)
    else:
        shift["by"] = real.timedelta(seconds=json.loads(CLOCK.read_text()))
    serve(args.port)
