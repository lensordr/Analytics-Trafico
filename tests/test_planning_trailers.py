"""Trailers and overlaps: a confirmation never parks a trailer still in use, impossible clashes are refused (shuttles
only warned), confirmation times, undo restores the trailers, a full Edit keeps the tractor change, the Tractors page."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import orders
from storage import connect, initialize


class PlanningTrailerTests(unittest.TestCase):
    def setUp(self):
        here = patch.object(app.routing, "api_key", return_value="")  # no live HERE calls
        here.start()
        self.addCleanup(here.stop)
        clock = patch.object(orders, "now_utc", return_value=app.parse_time("2031-01-01T00:00"))
        clock.start()
        self.addCleanup(clock.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        self.db_context = connect(self.database)
        self.db = self.db_context.__enter__()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.db_context.__exit__, None, None, None)
        db = self.db
        self.L = {name: app.save_master(db, "locations", {"company": name, "city": city, "postal_code": "08000", "country": "Spain",
                                                         "lat": lat, "lon": lon})
                  for name, city, lat, lon in [("Barbera", "Barbera", 41.51, 2.12), ("Client A", "Zaragoza", 41.65, -0.88),
                                               ("Client B", "Valencia", 39.47, -0.37), ("Client C", "Lleida", 41.61, 0.62),
                                               ("Base", "Manresa", 41.72, 1.82)]}
        self.T = {plate: app.save_master(db, "trailers", {"plate": plate}) for plate in ("R9025BDR", "E0309F", "X1", "X2")}
        self.D = {name: app.save_master(db, "drivers", {"name": name, "carrier": "MT"}) for name in ("Dan", "Ion")}
        self.mkn = app.save_master(db, "trucks", {"plate": "1812MKN", "trailer_id": self.T["R9025BDR"], "driver_id": self.D["Dan"],
                                                  "operation": "National"})
        self.aaa = app.save_master(db, "trucks", {"plate": "2000AAA", "trailer_id": self.T["X2"], "driver_id": self.D["Ion"],
                                                  "operation": "National"})

    def order(self, truck, driver, trailer, load, unload, pickup, arrive, **extra):
        return app.create_order(self.db, {"truck_id": truck, "driver_id": self.D[driver], "trailer_id": self.T[trailer] if trailer else "",
                                          "loading_id": self.L[load], "unloading_id": self.L[unload], "pickup_at": pickup,
                                          "route_mode": "manual", "distance_km": 10, "driving_hours": 0, "loading_hours": 1,
                                          "unloading_hours": 1, "clock": {}, "timing": "manual", "unloading_arrive_at": arrive, **extra})

    def confirm(self, order, seq, at=None, done=True):
        return orders.set_stop_status(self.db, {"order_id": order, "seq": seq, "done": done, **({"done_at": at} if at else {})})

    def number(self, order):
        return app.item(self.db, "orders", order)["number"]

    def trailer(self, plate):
        return app.item(self.db, "trailers", self.T[plate])

    def truck_trailer(self, truck):
        return app.item(self.db, "trucks", truck)["trailer_id"]

    def test_confirmed_loading_never_parks_a_trailer_still_on_a_trip(self):
        a = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-03-04T08:00", "2030-03-04T09:10")
        b = self.order(self.mkn, "Dan", "E0309F", "Barbera", "Client C", "2030-03-04T11:00", "2030-03-04T13:00")
        self.confirm(a, 1, "2030-03-04T08:00")
        # B is loaded while A (with R9025BDR) is not unloaded yet: R9025BDR is not parked at Barbera.
        result = self.confirm(b, 1, "2030-03-04T11:00")
        self.assertIn(f"R9025BDR is still on {self.number(a)}: it was not parked here. Add a Trailer swap if it really stayed "
                      "at Barbera.", result["warning"])
        self.assertIn(f"1812MKN still has {self.number(a)} in transit", result["warning"])  # item 4: earlier stop not confirmed
        self.assertIsNone(self.trailer("R9025BDR")["parked_location_id"])
        self.assertEqual(self.truck_trailer(self.mkn), self.T["E0309F"])
        # Once A is delivered, the same confirmation parks it where the tractor hooks E0309F.
        self.confirm(b, 1, done=False)
        self.confirm(a, 2, "2030-03-04T10:00")
        result = self.confirm(b, 1, "2030-03-04T11:00")
        self.assertEqual(result["warning"], "")
        self.assertEqual(self.trailer("R9025BDR")["parked_location_id"], self.L["Barbera"])

    def test_back_dated_loading_leaves_the_trailers_as_they_are(self):
        newer = self.order(self.mkn, "Dan", "R9025BDR", "Client C", "Client B", "2030-09-04T08:00", "2030-09-04T12:00")
        self.confirm(newer, 1, "2030-09-04T08:00")
        older = self.order(self.mkn, "Dan", "E0309F", "Barbera", "Client A", "2030-09-03T08:00", "2030-09-03T12:00")
        result = self.confirm(older, 1, "2030-09-03T08:00")
        self.assertIn(f"1812MKN already has later confirmed stops ({self.number(newer)})", result["warning"])
        self.assertEqual(self.truck_trailer(self.mkn), self.T["R9025BDR"])  # the newest event wins
        self.assertIsNone(self.trailer("R9025BDR")["parked_location_id"])
        self.assertEqual(app.item(self.db, "orders", older)["status"], "In transit")  # the confirmation itself went through

    def test_impossible_overlaps_are_only_warned(self):
        first = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-04-01T08:00", "2030-04-01T12:00")
        twice = self.order(self.aaa, "Dan", "X2", "Barbera", "Client C", "2030-04-01T09:00", "2030-04-01T11:00")
        self.assertIn(f"Dan drives 1812MKN on {self.number(first)} at that time", orders.overlap_warning(self.db, twice))
        self.db.execute("UPDATE orders SET status='Cancelled' WHERE id=?", (twice,))
        # A local shuttle (same tractor, same trailer, planned in parallel): saved, with the overlap shown.
        shuttle = self.order(self.mkn, "Dan", "R9025BDR", "Barbera", "Client C", "2030-04-01T09:00", "2030-04-01T11:00")
        self.assertEqual(orders.order_overlaps(self.db, shuttle), [self.number(first)])
        self.assertEqual(orders.saved_problems(self.db, shuttle), ([], []))
        # Drag and new ETA: a driver on two tractors only warns.
        other = self.order(self.aaa, "Ion", "X2", "Barbera", "Client C", "2030-04-02T08:00", "2030-04-02T12:00")
        later = self.order(self.mkn, "Dan", "X2", "Barbera", "Client C", "2030-04-03T08:00", "2030-04-03T12:00")
        self.db.execute("UPDATE orders SET driver_id=? WHERE id=?", (self.D["Ion"], later))
        self.assertIn(self.number(other), orders.move_order(self.db, {"order_id": later, "minutes": -24 * 60})["warning"])
        self.assertEqual(app.item(self.db, "orders", later)["pickup_at"][:16], "2030-04-02T08:00")
        self.assertIn("overlaps", orders.update_stop_eta(self.db, {"order_id": other, "seq": 1, "planned_at": "2030-04-02T09:00"},
                                                         refuse=False)["warning"])

    def test_trailer_busy_until_its_swap_and_while_it_waits_for_the_next_tractor(self):
        self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-05-01T08:00", "2030-05-01T20:00",
                   via=[{"kind": "Trailer swap", "location_id": self.L["Barbera"], "pick_trailer_id": self.T["X1"],
                         "arrive_at": "2030-05-01T16:00"}])
        early = self.order(self.aaa, "Ion", "R9025BDR", "Barbera", "Client C", "2030-05-01T09:00", "2030-05-01T11:00")
        self.assertIn("Trailer R9025BDR is also on", orders.saved_problems(self.db, early)[1][0])  # still on 1812MKN before the swap
        after = self.order(self.aaa, "Ion", "R9025BDR", "Barbera", "Client C", "2030-05-01T17:00", "2030-05-01T19:00")
        self.assertEqual(orders.saved_problems(self.db, after)[1], [])  # dropped at 16:00
        relay = self.order(self.aaa, "Ion", "E0309F", "Client A", "Client B", "2030-06-01T08:00", "2030-06-02T18:00",
                           via=[{"kind": "Tractor change", "location_id": self.L["Base"], "arrive_at": "2030-06-01T14:00"}])
        self.confirm(relay, 1, "2030-06-01T08:00")
        self.confirm(relay, 2, "2030-06-01T14:00")  # left loaded at the base, no tractor yet
        for truck, driver in ((self.mkn, "Dan"), (self.aaa, "Ion")):
            waits = self.order(truck, driver, "E0309F", "Base", "Client C", "2030-06-05T08:00", "2030-06-05T12:00")
            self.assertIn(f"Trailer E0309F is still loaded with {self.number(relay)}", orders.saved_problems(self.db, waits)[1][0])
            orders.cancel_order(self.db, waits)
        # The order that picks it up is the exception.
        taker = self.order(self.mkn, "Dan", "E0309F", "Base", "Client B", "2030-06-05T08:00", "2030-06-05T12:00", trailer_pickup="1")
        self.assertEqual(orders.saved_problems(self.db, taker)[1], [])

    def test_two_tractors_exchange_their_trailers(self):
        """The real case: each tractor's trips hold the trailer the other one needs."""
        mine = [self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", f"2030-04-0{day}T08:00", f"2030-04-0{day}T12:00")
                for day in (1, 2)]
        theirs = self.order(self.aaa, "Ion", "X2", "Barbera", "Client C", "2030-04-01T08:00", "2030-04-01T12:00")
        result = orders.change_trailer(self.db, {"order_id": mine[0], "also": [mine[1]], "trailer_id": self.T["X2"]})
        self.assertEqual(result["message"], f"{self.number(mine[0])}, {self.number(mine[1])}: trailer X2.")
        self.assertEqual(result["warning"], f"Trailer X2 is also on {self.number(theirs)} (2000AAA) at that time.")
        result = orders.change_trailer(self.db, {"order_id": theirs, "trailer_id": self.T["R9025BDR"]})
        self.assertEqual(result["warning"], "")
        self.assertEqual([app.item(self.db, "orders", o)["trailer"] for o in (*mine, theirs)], ["X2", "X2", "R9025BDR"])
        # Nothing moved on the ground until a loading is confirmed.
        self.assertEqual((self.truck_trailer(self.mkn), self.truck_trailer(self.aaa)), (self.T["R9025BDR"], self.T["X2"]))
        self.confirm(mine[0], 1, "2030-04-01T08:00")
        with self.assertRaisesRegex(ValueError, "only before the loading is confirmed"):
            orders.change_trailer(self.db, {"order_id": mine[0], "trailer_id": self.T["X1"]})
        # Only trips of this tractor that had the same trailer.
        with self.assertRaisesRegex(ValueError, "changed meanwhile"):
            orders.change_trailer(self.db, {"order_id": theirs, "also": [mine[1]], "trailer_id": self.T["X1"]})

    def test_changing_the_trailer_of_a_trip_with_a_swap(self):
        trip = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-05-01T08:00", "2030-05-01T20:00",
                          via=[{"kind": "Trailer swap", "location_id": self.L["Barbera"], "pick_trailer_id": self.T["X1"],
                                "arrive_at": "2030-05-01T16:00"}])
        with self.assertRaisesRegex(ValueError, "picks up X1 later"):
            orders.change_trailer(self.db, {"order_id": trip, "trailer_id": self.T["X1"]})
        orders.change_trailer(self.db, {"order_id": trip, "trailer_id": self.T["E0309F"]})
        swap = app.order_stop_rows(self.db, trip)[1]
        self.assertEqual((swap["drop_trailer_id"], swap["drop_trailer"], swap["pick_trailer"]), (self.T["E0309F"], "E0309F", "X1"))

    def test_confirming_a_loading_asks_when_the_trailer_is_on_the_road(self):
        away = self.order(self.aaa, "Ion", "X2", "Client A", "Client B", "2030-04-01T08:00", "2030-04-01T18:00")
        trip = self.order(self.mkn, "Dan", "X2", "Barbera", "Client C", "2030-04-01T12:00", "2030-04-01T16:00")
        check = lambda at: orders.set_stop_status(self.db, {"order_id": trip, "seq": 1, "done": True, "done_at": at, "check_trailer": 1})
        self.confirm(away, 1, "2030-04-01T08:00")
        self.assertEqual(check("2030-04-01T12:00"), {"ask": f"Trailer X2 is on the road with 2000AAA ({self.number(away)})."})
        self.assertEqual(app.item(self.db, "orders", trip)["status"], "Planned")
        self.assertEqual(self.confirm(trip, 1, "2030-04-01T12:00")["status"], "In transit")  # confirmed anyway
        self.confirm(trip, 1, done=False)
        self.confirm(away, 2, "2030-04-01T11:00")
        self.assertEqual(check("2030-04-01T12:00")["status"], "In transit")  # delivered before: no question

    def test_office_completes_the_whole_trip(self):
        trip = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-04-01T08:00", "2030-04-02T12:00")
        result = orders.complete_order(self.db, {"order_id": trip, "check_trailer": 1})
        self.assertEqual((result["status"], result["message"]),
                         ("Completed", f"{self.number(trip)} completed: loading 01.04, unloading 02.04."))
        done = [s["done_at"] for s in orders.order_stop_rows(self.db, trip)]
        self.assertEqual([app.parse_time(at) for at in done], [app.parse_time("2030-04-01T08:00"), app.parse_time("2030-04-02T12:00")])
        self.assertEqual(app.item(self.db, "orders", trip)["delivered_at"], done[1])
        with self.assertRaisesRegex(ValueError, "already completed"):
            orders.complete_order(self.db, {"order_id": trip})
        self.confirm(trip, 2, done=False)  # undo works, and only the pending stop is completed again
        self.assertEqual(orders.complete_order(self.db, {"order_id": trip})["message"], f"{self.number(trip)} completed: unloading 02.04.")

    def test_completing_before_the_planned_unloading_uses_now(self):
        trip = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-04-01T08:00", "2030-04-03T12:00")
        with patch.object(orders, "now_utc", return_value=app.parse_time("2030-04-02T10:00")):
            orders.complete_order(self.db, {"order_id": trip})
        self.assertEqual(app.parse_time(app.item(self.db, "orders", trip)["delivered_at"]), app.parse_time("2030-04-02T10:00"))

    def test_completing_asks_about_the_trailer_and_writes_nothing(self):
        away = self.order(self.aaa, "Ion", "X2", "Client A", "Client B", "2030-04-01T08:00", "2030-04-01T18:00")
        trip = self.order(self.mkn, "Dan", "X2", "Barbera", "Client C", "2030-04-01T12:00", "2030-04-01T16:00")
        self.confirm(away, 1, "2030-04-01T08:00")
        self.assertIn("on the road with 2000AAA", orders.complete_order(self.db, {"order_id": trip, "check_trailer": 1})["ask"])
        self.assertEqual(app.item(self.db, "orders", trip)["status"], "Planned")
        self.assertEqual(orders.complete_order(self.db, {"order_id": trip})["status"], "Completed")

    def test_completing_needs_the_tractor_after_a_parking(self):
        trip = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-04-01T08:00", "2030-04-02T12:00")
        orders.park_after_stop(self.db, {"order_id": trip, "seq": 1, "location_id": self.L["Base"]})
        with self.assertRaisesRegex(ValueError, "Choose the tractor that takes the trailer at Manresa"):
            orders.complete_order(self.db, {"order_id": trip})
        self.assertEqual(app.item(self.db, "orders", trip)["status"], "Planned")
        self.db.execute("UPDATE order_stops SET truck_id=?, driver_id=? WHERE order_id=? AND seq=2", (self.aaa, self.D["Ion"], trip))
        self.assertEqual(orders.complete_order(self.db, {"order_id": trip})["status"], "Completed")

    def test_daily_planning_overlap_map(self):
        first = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-04-01T08:00", "2030-04-01T12:00")
        shuttle = self.order(self.mkn, "Dan", "R9025BDR", "Barbera", "Client C", "2030-04-01T09:00", "2030-04-01T11:00")
        alone = self.order(self.aaa, "Ion", "X2", "Barbera", "Client C", "2030-04-01T09:00", "2030-04-01T11:00")
        found = orders.overlap_map(self.db)
        self.assertEqual((found[first], found[shuttle]), ([self.number(shuttle)], [self.number(first)]))
        self.assertNotIn(alone, found)

    def test_confirmation_time_not_in_the_future(self):
        order = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-04-01T08:00", "2030-04-01T12:00")
        with patch.object(orders, "now_utc", return_value=app.parse_time("2030-04-01T12:00")):
            with self.assertRaisesRegex(ValueError, "cannot be in the future"):
                self.confirm(order, 1, "2030-04-01T12:20")
            self.confirm(order, 1, "2030-04-01T12:10")  # within 15 minutes
        # The driver page confirms with the time of now.
        past = self.order(self.aaa, "Ion", "X2", "Client A", "Client B", "2026-12-01T08:00", "2026-12-01T12:00")
        self.assertEqual(self.confirm(past, 1)["status"], "In transit")

    def test_undo_loading_restores_the_trailers(self):
        app.save_master(self.db, "trailers", {"id": self.T["E0309F"], "plate": "E0309F", "parked_location_id": self.L["Barbera"],
                                              "parked_at": "2030-02-01T10:00"})
        parked_at = self.trailer("E0309F")["parked_at"]
        load = self.order(self.mkn, "Dan", "E0309F", "Barbera", "Client C", "2030-02-03T08:00", "2030-02-03T12:00")
        self.confirm(load, 1, "2030-02-03T08:00")
        self.assertEqual((self.truck_trailer(self.mkn), self.trailer("R9025BDR")["parked_location_id"]),
                         (self.T["E0309F"], self.L["Barbera"]))
        self.confirm(load, 1, done=False)
        self.assertEqual(self.truck_trailer(self.mkn), self.T["R9025BDR"])
        self.assertIsNone(self.trailer("R9025BDR")["parked_location_id"])
        self.assertEqual((self.trailer("E0309F")["parked_location_id"], self.trailer("E0309F")["parked_at"]),
                         (self.L["Barbera"], parked_at))

    def test_trailer_taken_from_another_tractor_says_so_and_undo_gives_it_back(self):
        load = self.order(self.mkn, "Dan", "X2", "Barbera", "Client C", "2030-02-03T08:00", "2030-02-03T12:00")
        result = self.confirm(load, 1, "2030-02-03T08:00")
        self.assertIn("X2 was on 2000AAA; 2000AAA now has no trailer.", result["message"])
        self.assertIsNone(self.truck_trailer(self.aaa))
        self.confirm(load, 1, done=False)
        self.assertEqual((self.truck_trailer(self.aaa), self.truck_trailer(self.mkn)), (self.T["X2"], self.T["R9025BDR"]))

    def test_undo_after_tractor_change_undoes_the_pickup(self):
        relay = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-05-03T08:00", "2030-05-04T18:00",
                           via=[{"kind": "Tractor change", "location_id": self.L["Base"], "arrive_at": "2030-05-03T14:00"}])
        self.confirm(relay, 1, "2030-05-03T08:00")
        self.confirm(relay, 2, "2030-05-03T14:00")
        left = (self.trailer("R9025BDR")["parked_location_id"], self.trailer("R9025BDR")["parked_at"])
        orders.assign_tractor(self.db, {"order_id": relay, "seq": 2, "truck_id": self.aaa, "pickup_at": "2030-05-04T08:00"})
        self.confirm(relay, 3, "2030-05-04T17:00")  # the delivery: the parked trailer was picked up
        self.assertEqual(self.truck_trailer(self.aaa), self.T["R9025BDR"])
        self.assertEqual(self.trailer("X2")["parked_location_id"], self.L["Base"])
        self.confirm(relay, 3, done=False)
        self.assertIsNone(app.order_stop_rows(self.db, relay)[1]["picked_up_at"])
        self.assertEqual((self.trailer("R9025BDR")["parked_location_id"], self.trailer("R9025BDR")["parked_at"]), left)
        self.assertEqual(self.truck_trailer(self.aaa), self.T["X2"])
        self.assertIsNone(self.trailer("X2")["parked_location_id"])
        orders.assign_tractor(self.db, {"order_id": relay, "seq": 2, "truck_id": self.aaa, "pickup_at": "2030-05-04T09:00"})

    def test_full_edit_keeps_the_tractor_change_assignment(self):
        data = {"truck_id": self.mkn, "driver_id": self.D["Dan"], "trailer_id": self.T["R9025BDR"], "loading_id": self.L["Client A"],
                "unloading_id": self.L["Client B"], "pickup_at": "2030-08-02T08:00", "route_mode": "manual", "distance_km": 10,
                "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {}, "timing": "manual",
                "unloading_arrive_at": "2030-08-03T18:00",
                "via": [{"kind": "Tractor change", "location_id": self.L["Base"], "arrive_at": "2030-08-02T14:00"}]}
        order = app.create_order(self.db, data)
        orders.assign_tractor(self.db, {"order_id": order, "seq": 2, "truck_id": self.aaa, "pickup_at": "2030-08-03T08:00"})
        before = app.order_stop_rows(self.db, order)[1]
        app.create_order(self.db, {**data, "id": order, "notes": "edited"})
        after = app.order_stop_rows(self.db, order)[1]
        self.assertEqual([after[k] for k in ("truck_id", "driver_id", "pickup_at")],
                         [before[k] for k in ("truck_id", "driver_id", "pickup_at")])
        self.assertEqual(after["truck_id"], self.aaa)

    def test_tractors_page_trailer_and_driver_changes(self):
        trip = self.order(self.mkn, "Dan", "R9025BDR", "Client A", "Client B", "2030-07-01T08:00", "2030-07-01T12:00")
        self.confirm(trip, 1, "2030-07-01T08:00")
        self.confirm(trip, 2, "2030-07-01T12:00")
        truck = lambda truck_id, **extra: {**app.item(self.db, "trucks", truck_id), **extra}
        notes = []
        app.save_master(self.db, "trucks", truck(self.mkn, trailer_id=self.T["E0309F"]), notes)
        self.assertEqual(self.trailer("R9025BDR")["parked_location_id"], self.L["Client B"])  # its last confirmed stop
        self.assertIn("R9025BDR is parked in Valencia", notes[0])
        notes = []
        app.save_master(self.db, "trucks", truck(self.aaa, trailer_id=self.T["X1"]), notes)  # no confirmed stop: no position
        self.assertIsNone(self.trailer("X2")["parked_location_id"])
        self.assertIn("X2 has no position now", notes[0])
        notes = []
        app.save_master(self.db, "trailers", {"id": self.T["X1"], "plate": "X1", "parked_location_id": self.L["Base"]}, notes)
        self.assertIsNone(self.truck_trailer(self.aaa))
        self.assertEqual(notes, ["X1 was on 2000AAA; 2000AAA now has no trailer."])
        # A new driver for 2000AAA who already drives 1812MKN at the same time: saved, with the warning.
        self.order(self.mkn, "Dan", "E0309F", "Client A", "Client B", "2030-07-02T08:00", "2030-07-02T12:00")
        moved = self.order(self.aaa, "Ion", "", "Client A", "Client B", "2030-07-02T08:00", "2030-07-02T12:00")
        notes = []
        app.save_master(self.db, "trucks", truck(self.aaa, driver_id=self.D["Dan"]), notes)
        self.assertEqual(app.item(self.db, "orders", moved)["driver_id"], self.D["Dan"])
        self.assertTrue(any(f"Dan now drives {self.number(moved)}" in note and "1812MKN" in note for note in notes), notes)


if __name__ == "__main__":
    unittest.main()
