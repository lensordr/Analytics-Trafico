"""Who can do a route: the tractors that did a loading → unloading before (Witruck history before the app's first
order, the app's orders after), ranked by trips on the exact route."""
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import market
from planner import UTC
from storage import connect, initialize

NOW = datetime(2030, 1, 20, 12, tzinfo=UTC)


class RouteTrucksTests(unittest.TestCase):
    def setUp(self):
        here = patch.object(app.routing, "api_key", return_value="")  # no live HERE calls
        here.start()
        self.addCleanup(here.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            place = lambda name, city, pc, lat, lon: app.save_master(db, "locations", {
                "company": name, "city": city, "postal_code": pc, "country": "Spain", "lat": lat, "lon": lon})
            self.a = place("Alfa Metales", "Manresa", "08240", 41.72, 1.82)
            self.b = place("Beta Acero", "Castellbisbal", "08755", 41.47, 1.98)
            self.c = place("Gamma Hierros", "Sabadell", "08201", 41.55, 2.10)
            self.d1 = app.save_master(db, "drivers", {"name": "Uno Driver", "carrier": "MalcomTrans"})
            self.d2 = app.save_master(db, "drivers", {"name": "Dos Driver", "carrier": "MalcomTrans"})
            self.t1 = app.save_master(db, "trucks", {"plate": "1111AAA", "driver_id": self.d1, "operation": "National",
                                                     "location_id": self.a, "available_from": "2030-01-01T08:00"})
            self.t2 = app.save_master(db, "trucks", {"plate": "2222BBB", "driver_id": self.d2, "operation": "National",
                                                     "location_id": self.a, "available_from": "2030-01-01T08:00"})

    def order(self, db, truck, driver, start, end, day):
        return app.create_order(db, {
            "truck_id": truck, "driver_id": driver, "trailer": "", "loading_id": start, "unloading_id": end,
            "pickup_at": f"2030-01-{day}T08:00", "route_mode": "manual", "timing": "manual", "distance_km": 60,
            "driving_hours": 1, "loading_hours": 1, "unloading_hours": 1, "clock": {}, "clock_confirmed": False,
            "unloading_arrive_at": f"2030-01-{day}T15:00"})

    def test_exact_route_first_then_same_loading_or_unloading(self):
        with connect(self.database) as db:
            self.order(db, self.t2, self.d2, self.a, self.b, "07")
            self.order(db, self.t2, self.d2, self.a, self.b, "08")
            self.order(db, self.t1, self.d1, self.a, self.b, "09")
            self.order(db, self.t1, self.d1, self.a, self.c, "10")  # same loading only
            self.order(db, self.t1, self.d1, self.c, self.b, "11")  # same unloading only
            # Witruck history: before the app's first order it counts; on or after, the app's orders already have it.
            for no, day in ((1, "2030-01-03"), (2, "2030-01-08")):
                db.execute("INSERT INTO market_trips (route_no, day, plate, driver, own, from_company, from_pc, from_city, "
                           "to_company, to_pc, to_city) VALUES (?,?,?,?,1,'Alfa Metales','08240','Manresa','Beta Acero',"
                           "'08755','Castellbisbal')", (no, day, "1.1111AAA R9999ZZZ", "Uno"))
            found = market.route_trucks(db, {"from_id": self.a, "to_id": self.b}, now=NOW)
            rows = {r["truck_id"]: r for r in found["trucks"]}
            self.assertEqual([r["truck_id"] for r in found["trucks"]], [self.t1, self.t2])  # tie on the route: more trips from the loading or to the unloading first
            self.assertEqual((rows[self.t2]["route"], rows[self.t2]["last"], rows[self.t2]["driver_id"]), (2, "2030-01-08", self.d2))
            self.assertEqual((rows[self.t1]["route"], rows[self.t1]["loading"], rows[self.t1]["unloading"]), (2, 1, 1))
            self.assertEqual(found["route_trips"], 4)
            with self.assertRaisesRegex(ValueError, "Choose the loading"):
                market.route_trucks(db, {"from_id": self.a}, now=NOW)


if __name__ == "__main__":
    unittest.main()
