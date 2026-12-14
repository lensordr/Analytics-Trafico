"""Tariffs with stops between the loading and the unloading (tariffs.via)."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import orders
import pay
from storage import connect, initialize
from tariffs import basis_warning, save_tariff


class TariffViaTests(unittest.TestCase):
    def setUp(self):
        here = patch.object(app.routing, "api_key", return_value="")  # no live HERE calls
        here.start()
        self.addCleanup(here.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            app.save_master(db, "trailers", {"plate": "TR-001"})
            self.driver = app.save_master(db, "drivers", {"name": "Test Driver", "carrier": "Test Carrier"})
            place = lambda name, city, lat, lon: app.save_master(db, "locations", {
                "company": name, "city": city, "postal_code": "08001", "country": "Spain", "lat": lat, "lon": lon})
            self.client = place("Client", "Barcelona", 41.38, 2.17)
            self.a, self.b, self.c = place("A", "Manresa", 41.72, 1.82), place("B", "Vic", 41.93, 2.25), place("C", "Girona", 41.98, 2.82)
            self.truck = app.save_master(db, "trucks", {"plate": "TEST-001", "trailer": "TR-001", "driver_id": self.driver,
                                                        "operation": "National", "location_id": self.a,
                                                        "available_from": "2030-01-07T08:00"})

    def tariff(self, db, via=None, rate=40):
        return save_tariff(db, {"client_id": self.client, "from_id": self.a, "to_id": self.c, "basis": "trip",
                                "rate": rate, "via": via or []})

    def order(self, db, tariff, via=()):
        return app.create_order(db, {
            "truck_id": self.truck, "driver_id": self.driver, "trailer": "TR-001", "loading_id": self.a,
            "unloading_id": self.c, "pickup_at": "2030-01-07T08:00", "route_mode": "manual", "timing": "manual",
            "distance_km": 0, "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {},
            "clock_confirmed": False, "unloading_arrive_at": "2030-01-07T15:00", "client_id": self.client,
            "tariff_id": tariff, "rate_basis": "trip", "rate": 900,
            "via": [{"kind": kind, "location_id": place, "handling_hours": 1, "leg_hours": 1} for kind, place in via]})

    def test_saved_with_its_stops_and_separate_from_the_plain_route(self):
        with connect(self.database) as db:
            plain = self.tariff(db)
            multi = self.tariff(db, [{"kind": "Loading", "location_id": self.b}], rate=55)
            stored = db.execute("SELECT via FROM tariffs WHERE id=?", (multi,)).fetchone()["via"]
            self.assertEqual(json.loads(stored), [{"kind": "Loading", "location_id": self.b}])
            self.assertEqual(db.execute("SELECT via FROM tariffs WHERE id=?", (plain,)).fetchone()["via"], "")
            # The same route with the same stops twice is refused.
            with self.assertRaises(ValueError):
                self.tariff(db, [{"kind": "Loading", "location_id": self.b}])
            with self.assertRaises(ValueError):
                self.tariff(db, [{"kind": "Swap", "location_id": self.b}])
            with self.assertRaises(ValueError):
                self.tariff(db, [{"kind": "Unloading", "location_id": ""}])

    def test_order_keeps_the_tariff_only_with_the_same_stops(self):
        with connect(self.database) as db:
            multi = self.tariff(db, [{"kind": "Loading", "location_id": self.b}])
            same = self.order(db, multi, [("Loading", self.b)])
            self.assertEqual(db.execute("SELECT tariff_id FROM orders WHERE id=?", (same,)).fetchone()["tariff_id"], multi)
            for via in ((), [("Unloading", self.b)], [("Loading", self.b), ("Loading", self.a)]):
                other = self.order(db, multi, via)
                self.assertIsNone(db.execute("SELECT tariff_id FROM orders WHERE id=?", (other,)).fetchone()["tariff_id"], via)

    def test_plain_tariff_still_fits_an_order_with_extra_stops(self):
        with connect(self.database) as db:
            plain = self.tariff(db)
            order = self.order(db, plain, [("Unloading", self.b)])
            self.assertEqual(db.execute("SELECT tariff_id FROM orders WHERE id=?", (order,)).fetchone()["tariff_id"], plain)

    def bare_order(self, db, via=(), tariff=None):
        """An order without a price (and without a tariff unless given)."""
        return app.create_order(db, {
            "truck_id": self.truck, "driver_id": self.driver, "trailer": "TR-001", "loading_id": self.a,
            "unloading_id": self.c, "pickup_at": "2030-01-07T08:00", "route_mode": "manual", "timing": "manual",
            "distance_km": 0, "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {},
            "clock_confirmed": False, "unloading_arrive_at": "2030-01-07T15:00", "client_id": self.client,
            "tariff_id": tariff,
            "via": [{"kind": kind, "location_id": place, "handling_hours": 1, "leg_hours": 1} for kind, place in via]})

    def test_delivered_order_takes_the_tariff_with_its_exact_stops(self):
        with connect(self.database) as db:
            exact = self.tariff(db, [{"kind": "Loading", "location_id": self.b}], rate=550)
            self.tariff(db, rate=400)  # plain A -> C, newer
            order = self.bare_order(db, [("Loading", self.b)])
            db.execute("UPDATE orders SET status='Completed' WHERE id=?", (order,))
            orders.edit_order_data(db, {"id": order, "client_id": self.client})
            row = app.item(db, "orders", order)
            self.assertEqual((row["tariff_id"], row["rate_basis"], row["rate"]), (exact, "trip", 550))

    def test_two_price_bases_on_a_route_apply_none_and_warn(self):
        with connect(self.database) as db:
            first = self.tariff(db, rate=400)
            self.assertEqual(basis_warning(db, first), "")
            second = save_tariff(db, {"client_id": self.client, "from_id": self.a, "to_id": self.c, "basis": "loading_t",
                                      "rate": 20})
            self.assertIn("different price bases", basis_warning(db, second))
            order = self.bare_order(db)
            db.execute("UPDATE orders SET status='Completed' WHERE id=?", (order,))
            orders.edit_order_data(db, {"id": order, "client_id": self.client})
            row = app.item(db, "orders", order)
            self.assertEqual((row["tariff_id"], row["rate"]), (None, None))

    def pay_amount(self, db, order):
        state = pay.month_state(db, {"month": "2030-01"})
        return next(l for g in state["drivers"] for l in g["lines"] if l["order_id"] == order)["amount"]

    def test_pay_without_price_uses_the_order_tariff_or_the_one_priced_by_the_pickup_day(self):
        with connect(self.database) as db:
            exact = self.tariff(db, [{"kind": "Loading", "location_id": self.b}], rate=550)
            plain = self.tariff(db, rate=400)  # newer than the exact one
            via_order, bare = self.bare_order(db, [("Loading", self.b)]), self.bare_order(db)
            self.assertEqual((self.pay_amount(db, via_order), self.pay_amount(db, bare)), (550, 400))
            # A tariff priced after the pickup day does not reach back to the trip.
            save_tariff(db, {"id": plain, "client_id": self.client, "from_id": self.a, "to_id": self.c, "basis": "trip",
                             "rate": 999, "price_date": "2030-02-01"})
            self.assertIsNone(self.pay_amount(db, bare))
            # The order's own tariff is used as it is, even inactive and with a newer active one.
            linked = self.bare_order(db, [("Loading", self.b)], tariff=exact)
            save_tariff(db, {"id": exact, "client_id": self.client, "from_id": self.a, "to_id": self.c, "basis": "trip",
                             "rate": 550, "via": [{"kind": "Loading", "location_id": self.b}], "active": False})
            save_tariff(db, {"client_id": self.client, "from_id": self.a, "to_id": self.c, "basis": "trip", "rate": 800,
                             "via": [{"kind": "Loading", "location_id": self.b}], "price_date": "2029-01-01"})
            self.assertEqual(self.pay_amount(db, linked), 550)


if __name__ == "__main__":
    unittest.main()
