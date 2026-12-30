from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import billing
import driverlinks
import orders
import swap
from storage import connect, initialize


class SwapTests(unittest.TestCase):
    def setUp(self):
        for target, name, value in ((app.routing, "api_key", ""), (orders, "now_utc", app.parse_time("2031-01-01T00:00"))):
            p = patch.object(target, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.sqlite3"
        initialize(self.path)
        with connect(self.path) as db:
            place = lambda name: app.save_master(db, "locations", {"company": name, "city": name, "postal_code": "1", "country": "Spain", "lat": 41, "lon": 2})
            self.a, self.b, self.base = place("Reus"), place("Vic"), place("Base")
            self.r = [app.save_master(db, "trailers", {"plate": f"R-{i}"}) for i in range(4)]
            self.d = [app.save_master(db, "drivers", {"name": f"D{i}", "carrier": "MT"}) for i in range(3)]
            self.k = [app.save_master(db, "trucks", {"plate": f"K-{i}", "trailer_id": self.r[i] if i < 2 else "", "driver_id": self.d[i],
                                                     "operation": "Local"}) for i in range(3)]

    def order(self, db, n, day, loaded=False):
        truck = app.item(db, "trucks", self.k[n])
        oid = app.create_order(db, {"truck_id": truck["id"], "driver_id": self.d[n], "trailer_id": truck["trailer_id"] or "", "loading_id": self.a,
                                    "unloading_id": self.b, "pickup_at": day, "timing": "manual", "route_mode": "manual", "distance_km": 80})
        if loaded:
            orders.set_stop_status(db, {"order_id": oid, "seq": 1, "done_at": day})
        return oid

    def has(self, db, n):
        return app.item(db, "trucks", self.k[n])["trailer_id"]

    def parked(self, db, n):
        return app.item(db, "trailers", self.r[n])["parked_location_id"]

    def test_empty_trailer_left_and_planned_trips_follow(self):
        with connect(self.path) as db:
            swap.set_place(db, {"trailer_id": self.r[2], "location_id": self.base})
            trip = self.order(db, 0, "2030-01-07")
            result = swap.swap(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[2]})
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.parked(db, 0), self.parked(db, 2)), (self.r[2], self.base, None))
            self.assertEqual(app.item(db, "orders", trip)["trailer"], "R-2")
            swap.undo(db, result)
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.parked(db, 0), self.parked(db, 2)), (self.r[0], None, self.base))
            self.assertEqual(app.item(db, "orders", trip)["trailer"], "R-0")
            with self.assertRaisesRegex(ValueError, "already undone"):
                swap.undo(db, result)

    def test_loaded_trailer_waits_and_another_tractor_delivers(self):
        with connect(self.path) as db:
            trip = self.order(db, 0, "2030-01-07", loaded=True)
            self.assertIn("loaded for Vic", swap.swap(db, {"truck_id": self.k[0], "mode": "leave", "location_id": self.base})["message"])
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.parked(db, 0)), (None, self.base))
            self.assertEqual([s["kind"] for s in app.order_stop_rows(db, trip)], ["Loading", "Tractor change", "Unloading"])
            result = swap.swap(db, {"truck_id": self.k[2], "mode": "take", "trailer_id": self.r[0]})
            self.assertIn("to Vic", result["message"])
        with connect(self.path) as db:
            stops = app.order_stop_rows(db, trip)
            self.assertEqual((self.has(db, 2), self.parked(db, 0), stops[1]["truck_id"]), (self.r[0], None, self.k[2]))
            self.assertTrue(stops[1]["picked_up_at"])
            orders.set_stop_status(db, {"order_id": trip, "seq": 3, "done_at": "2030-01-08"})
            self.assertEqual(app.item(db, "orders", trip)["status"], "Completed")
            with self.assertRaisesRegex(ValueError, "Something changed"):
                swap.undo(db, result)

    def test_two_loaded_tractors_exchange_trailers(self):
        with connect(self.path) as db:
            one, two = self.order(db, 0, "2030-01-07", True), self.order(db, 1, "2030-01-07", True)
            result = swap.swap(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[1], "location_id": self.base})
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.has(db, 1), self.parked(db, 0), self.parked(db, 1)), (self.r[1], self.r[0], None, None))
            self.assertEqual(app.order_stop_rows(db, one)[1]["truck_id"], self.k[1])
            self.assertEqual(app.order_stop_rows(db, two)[1]["truck_id"], self.k[0])
            swap.undo(db, result)
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.has(db, 1)), (self.r[0], self.r[1]))
            self.assertEqual(len(app.order_stop_rows(db, one)), 2)

    def test_swap_planned_before_loading_happens_at_the_base(self):
        with connect(self.path) as db:
            swap.set_place(db, {"trailer_id": self.r[2], "location_id": self.base})
            trip, after = self.order(db, 0, "2030-01-07"), self.order(db, 0, "2030-01-08")
            km = app.item(db, "orders", trip)["distance_km"]
            plan = {"order_id": trip, "location_id": self.base, "trailer_id": self.r[2]}
            swap.plan_swap(db, plan)
            swap.plan_swap(db, {"order_id": trip, "remove": 1})
        with connect(self.path) as db:
            self.assertEqual([(s["seq"], s["kind"]) for s in app.order_stop_rows(db, trip)], [(1, "Loading"), (2, "Unloading")])
            self.assertGreater(km, 0)
            swap.plan_swap(db, plan)
            orders.set_stop_status(db, {"order_id": trip, "seq": 1, "done_at": "2030-01-07"})
            swap.plan_swap(db, plan)  # changed on the way: still planned, nothing moved
        with connect(self.path) as db:
            stops = app.order_stop_rows(db, trip)
            self.assertEqual([(s["kind"], s["status"]) for s in stops], [("Loading", "Done"), ("Tractor change", "Planned"), ("Unloading", "Planned")])
            self.assertEqual((stops[1]["next_trailer_id"], self.has(db, 0), self.parked(db, 2)), (self.r[2], self.r[0], self.base))
            swap.swap(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[2]})
        with connect(self.path) as db:
            self.assertEqual(len(app.order_stop_rows(db, trip)), 3)
            self.assertEqual((self.has(db, 0), self.parked(db, 0)), (self.r[2], self.base))
            self.assertEqual(app.item(db, "orders", after)["trailer"], "R-2")

    def test_driver_confirms_the_planned_swap(self):
        with connect(self.path) as db:
            for n in (2, 3):
                swap.set_place(db, {"trailer_id": self.r[n], "location_id": self.base})
            trips = [self.order(db, n, "2030-01-07", loaded=True) for n in (0, 1)]
            for n, trip in enumerate(trips):
                swap.plan_swap(db, {"order_id": trip, "location_id": self.base, "trailer_id": self.r[2]})
            row = lambda trip: (app.item(db, "orders", trip), app.order_stop_rows(db, trip)[1])
            self.assertTrue(swap.driver_swap(db, *row(trips[0])))
            self.assertEqual((self.has(db, 0), self.parked(db, 0)), (self.r[2], self.base))
            self.assertFalse(swap.driver_swap(db, *row(trips[1])))  # already behind the first tractor: never taken off it
            self.assertEqual((self.has(db, 0), self.has(db, 1)), (self.r[2], self.r[1]))
            token = driverlinks.driver_link(db, {"order_id": trips[0]})["token"]
            swap.undo(db, {"id": swap.recent(db)[0]["id"]})
            self.assertEqual(app.item(db, "orders", trips[0])["driver_token"], token)

    def test_the_invoice_keeps_the_km_of_the_route(self):
        km = lambda db, trip: billing._lines(db, "o.id=?", (trip,))[0]["km"]
        with connect(self.path) as db:
            far = app.save_master(db, "locations", {"company": "Far", "city": "Far", "postal_code": "1", "country": "Spain", "lat": 42, "lon": 2})
            planned, now = self.order(db, 0, "2030-01-07"), self.order(db, 1, "2030-01-07", loaded=True)
            swap.plan_swap(db, {"order_id": planned, "location_id": far})
            swap.swap(db, {"truck_id": self.k[1], "mode": "leave", "location_id": far})
            for trip in (planned, now):
                self.assertGreater(app.item(db, "orders", trip)["distance_km"], 200)  # ours: through the base
                self.assertEqual(km(db, trip), 80)  # the client's: as without the swap
            swap.plan_swap(db, {"order_id": planned, "remove": 1})
            self.assertIsNone(app.item(db, "orders", planned)["direct_km"])

    def planned(self, day):
        p = patch.object(swap, "now_utc", return_value=app.parse_time(day + "T07:00"))
        p.start()
        self.addCleanup(p.stop)

    def trailers(self, db, *trips):
        return [app.item(db, "orders", trip)["trailer"] for trip in trips]

    def test_a_swap_for_tomorrow_leaves_today_alone(self):
        self.planned("2030-01-07")
        with connect(self.path) as db:
            swap.set_place(db, {"trailer_id": self.r[2], "location_id": self.base})
            days = [self.order(db, 0, day) for day in ("2030-01-07", "2030-01-08", "2030-01-09")]
        with connect(self.path) as db:
            plan = swap.plan_hitch(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[2], "location_id": self.base, "day": "2030-01-08"})
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.parked(db, 2)), (self.r[0], self.base))  # nothing moved
            self.assertEqual(self.trailers(db, *days), ["R-0", "R-2", "R-2"])
        with connect(self.path) as db:  # a swap made today changes only today: tomorrow has its own
            now = swap.swap(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[3], "location_id": self.base})
        with connect(self.path) as db:
            self.assertEqual(self.trailers(db, *days), ["R-3", "R-2", "R-2"])
            swap.undo(db, now)
        with connect(self.path) as db:
            self.assertEqual(self.trailers(db, *days), ["R-0", "R-2", "R-2"])
            swap.plan_hitch(db, {"remove": plan["id"]})
        with connect(self.path) as db:
            self.assertEqual(self.trailers(db, *days), ["R-0"] * 3)
            self.assertEqual(swap.plans(db), [])

    def test_two_tractors_change_trailers_tomorrow(self):
        self.planned("2030-01-07")
        with connect(self.path) as db:
            trips = [self.order(db, n, day) for n in (0, 1) for day in ("2030-01-07", "2030-01-08")]
        with connect(self.path) as db:
            swap.plan_hitch(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[1], "location_id": self.base, "day": "2030-01-08"})
        with connect(self.path) as db:
            self.assertEqual(self.trailers(db, *trips), ["R-0", "R-1", "R-1", "R-0"])
            for data, words in (({"day": "2030-01-07"}, "after today"), ({"trailer_id": self.r[0]}, "already has"), ({"location_id": None}, "where")):
                with self.assertRaisesRegex(ValueError, words):
                    swap.plan_hitch(db, {"truck_id": self.k[0], "mode": "swap", "trailer_id": self.r[2], "location_id": self.base, "day": "2030-01-08", **data})

    def test_the_planned_swap_is_made_on_its_day(self):
        self.planned("2030-01-07")
        with connect(self.path) as db:
            for n in (2, 3):
                swap.set_place(db, {"trailer_id": self.r[n], "location_id": self.base})
            trips = [self.order(db, n, "2030-01-08") for n in (0, 1)]
        for n in (0, 1):
            with connect(self.path) as db:
                swap.plan_hitch(db, {"truck_id": self.k[n], "mode": "swap", "trailer_id": self.r[n + 2], "location_id": self.base, "day": "2030-01-08"})
        self.planned("2030-01-08")
        with connect(self.path) as db:  # with the first loading: the old trailer stays at the base, not where it loads
            swap.confirm(db, {"order_id": trips[0], "seq": 1, "done_at": "2030-01-08"})
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 0), self.parked(db, 0), self.parked(db, 2)), (self.r[2], self.base, None))
            made = swap.swap(db, {"truck_id": self.k[1], "mode": "swap", "trailer_id": self.r[3], "location_id": self.base})  # with the swap itself
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 1), swap.plans(db)), (self.r[3], []))
            swap.undo(db, made)
        with connect(self.path) as db:
            self.assertEqual((self.has(db, 1), [p["truck_id"] for p in swap.plans(db)]), (self.r[1], [self.k[1]]))

    def test_a_waiting_load_is_planned_for_tomorrow(self):
        self.planned("2030-01-07")
        with connect(self.path) as db:
            trip = self.order(db, 0, "2030-01-07", loaded=True)
        with connect(self.path) as db:
            swap.swap(db, {"truck_id": self.k[0], "mode": "leave", "location_id": self.base})
        with connect(self.path) as db:
            plan = swap.plan_hitch(db, {"truck_id": self.k[2], "mode": "take", "trailer_id": self.r[0], "day": "2030-01-08"})
        with connect(self.path) as db:
            self.assertEqual((app.order_stop_rows(db, trip)[1]["truck_id"], self.has(db, 2)), (self.k[2], None))
            swap.plan_hitch(db, {"remove": plan["id"]})
        with connect(self.path) as db:
            self.assertIsNone(app.order_stop_rows(db, trip)[1]["truck_id"])

    def test_refusals_say_what_to_do(self):
        with connect(self.path) as db:
            for data, words in (({"mode": "leave", "truck_id": self.k[2]}, "no trailer to leave"), ({"mode": "take", "truck_id": self.k[0], "trailer_id": self.r[2]}, "still has"),
                                ({"mode": "leave", "truck_id": self.k[0]}, "where"), ({"mode": "swap", "truck_id": self.k[0]}, "Choose the trailer")):
                with self.assertRaisesRegex(ValueError, words):
                    swap.swap(db, data)


if __name__ == "__main__":
    unittest.main()
