"""Master data guards: no new duplicates, vehicles and drivers in use stay active, places on stops/tariffs keep being
the same place, coordinates kept without a map, and two dispatchers on the same order."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import orders
from common import Changed
from storage import connect, initialize, rows


class MasterGuardTests(unittest.TestCase):
    def setUp(self):
        here = patch.object(app.routing, "api_key", return_value="")
        here.start()
        self.addCleanup(here.stop)
        clock = patch.object(orders, "now_utc", return_value=app.parse_time("2031-01-01T00:00"))
        clock.start()
        self.addCleanup(clock.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            self.trailer = app.save_master(db, "trailers", {"plate": "TR-001"})
            self.driver = app.save_master(db, "drivers", {"name": "Test Driver", "carrier": "Test Carrier"})
            self.a = app.save_master(db, "locations", {"company": "Warehouse A", "city": "Madrid", "postal_code": "28001",
                                                       "country": "Spain", "lat": 40.42, "lon": -3.68})
            self.b = app.save_master(db, "locations", {"company": "Warehouse B", "city": "Paris", "postal_code": "75001",
                                                       "country": "France", "lat": 48.86, "lon": 2.34})
            self.base = app.save_master(db, "locations", {"company": "Base", "city": "Zaragoza", "postal_code": "50001",
                                                          "country": "Spain", "lat": 41.65, "lon": -0.88})
            self.truck = app.save_master(db, "trucks", {"plate": "TEST-001", "trailer_id": self.trailer, "driver_id": self.driver,
                                                        "operation": "International", "location_id": self.a,
                                                        "available_from": "2030-01-07T08:00"})

    def payload(self, **extra):
        return {"truck_id": self.truck, "driver_id": self.driver, "trailer_id": self.trailer, "loading_id": self.a,
                "unloading_id": self.b, "pickup_at": "2030-01-07T08:00", "route_mode": "manual", "distance_km": 0,
                "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {}, "clock_confirmed": False,
                "timing": "manual", "unloading_arrive_at": "2030-01-08T15:00", **extra}

    def relay(self, db):
        """A tractor change at the base: RELAY-2 and its driver take the trailer from there."""
        driver = app.save_master(db, "drivers", {"name": "Relay Driver", "carrier": "Malcom Trans"})
        truck = app.save_master(db, "trucks", {"plate": "RELAY-2", "trailer": "", "driver_id": driver, "operation": "International"})
        order = app.create_order(db, self.payload(via=[{"kind": "Tractor change", "location_id": self.base, "handling_hours": 0.5,
                                                        "arrive_at": "2030-01-07T14:00", "truck_id": truck}]))
        return order, truck, driver

    def place(self, db, location_id, **changes):
        saved = app.item(db, "locations", location_id)
        return app.save_master(db, "locations", {key: saved[key] for key in ("id", "company", "city", "postal_code",
                                                                             "country", "address")} | changes)

    def test_new_duplicate_place_or_nif_refused_existing_duplicates_still_save(self):
        with connect(self.database) as db:
            with self.assertRaisesRegex(ValueError, "Warehouse A \\(Madrid\\) is already saved"):
                app.save_master(db, "locations", {"company": "WAREHOUSE  a s.l.", "city": "madrid", "postal_code": "28002",
                                                  "country": "Spain"})
            # Renaming another place into the same company + city: refused too.
            with self.assertRaisesRegex(ValueError, "already saved"):
                self.place(db, self.b, company="Warehouse A", city="Madrid")
            app.save_master(db, "locations", {"id": self.a, "company": "Warehouse A", "city": "Madrid", "postal_code": "28001",
                                              "country": "Spain", "nif": "B12345678"})
            with self.assertRaisesRegex(ValueError, "NIF ESB12345678 is already on Warehouse A"):
                app.save_master(db, "locations", {"company": "Other", "city": "Lyon", "postal_code": "1", "country": "France",
                                                  "nif": "ES B12345678"})
            # Two places that already are duplicates (made before this rule) keep saving.
            db.execute("INSERT INTO locations (company, city, postal_code, country, nif) "
                       "VALUES ('Warehouse A', 'Madrid', '28001', 'Spain', 'B12345678')")
            old = db.execute("SELECT max(id) FROM locations").fetchone()[0]
            self.place(db, old, address="Calle 1", nif="B12345678")
            self.place(db, self.a, address="Calle 2")
            self.assertEqual(app.item(db, "locations", old)["address"], "Calle 1")

    def test_duplicate_driver_document_refused(self):
        with connect(self.database) as db:
            app.save_master(db, "drivers", {"id": self.driver, "name": "Test Driver", "dni_nie": "X1234567L"})
            with self.assertRaisesRegex(ValueError, "already on driver Test Driver"):
                app.save_master(db, "drivers", {"name": "Copy", "dni_nie": "x-1234567-l"})
            other = app.save_master(db, "drivers", {"name": "Other", "dni_nie": "Y7654321M"})
            with self.assertRaisesRegex(ValueError, "already on driver"):
                app.save_master(db, "drivers", {"id": other, "name": "Other", "dni_nie": "X1234567L"})
            # An existing duplicate keeps saving while its document stays the same; an inactive driver does not count.
            db.execute("UPDATE drivers SET dni_nie='X1234567L' WHERE id=?", (other,))
            app.save_master(db, "drivers", {"id": other, "name": "Other Renamed", "dni_nie": "X1234567L"})
            db.execute("UPDATE drivers SET active=0 WHERE id=?", (self.driver,))
            app.save_master(db, "drivers", {"name": "New", "dni_nie": "Y7654321M"})

    def test_archive_refused_for_a_tractor_or_trailer_of_a_planned_relay_or_swap(self):
        with connect(self.database) as db:
            order, truck, _ = self.relay(db)
            number = app.item(db, "orders", order)["number"]
            with self.assertRaisesRegex(ValueError, f"RELAY-2 still has planned orders: {number}"):
                app.archive_master(db, "trucks", {"id": truck, "reason": "Sold"})
            swap = app.save_master(db, "trailers", {"plate": "TR-DROP"})
            db.execute("UPDATE order_stops SET kind='Trailer swap', drop_trailer_id=? WHERE order_id=? AND seq=2", (swap, order))
            with self.assertRaisesRegex(ValueError, "TR-DROP still has planned orders"):
                app.archive_master(db, "trailers", {"id": swap, "reason": "Sold"})
            app.cancel_order(db, order)
            app.archive_master(db, "trucks", {"id": truck, "reason": "Sold"})

    def test_deactivating_a_driver_tractor_or_trailer_with_planned_orders_refused(self):
        with connect(self.database) as db:
            order, truck, driver = self.relay(db)
            number = app.item(db, "orders", order)["number"]
            with self.assertRaisesRegex(ValueError, f"Relay Driver still has planned orders: {number}"):
                app.save_master(db, "drivers", {"id": driver, "name": "Relay Driver", "active": False})
            with self.assertRaisesRegex(ValueError, f"RELAY-2 still has planned orders: {number}"):
                app.save_master(db, "trucks", {"id": truck, "plate": "RELAY-2", "operation": "Local", "active": False})
            with self.assertRaisesRegex(ValueError, "TR-001 still has planned orders"):
                app.save_master(db, "trailers", {"id": self.trailer, "plate": "TR-001", "active": False})
            # Already inactive (before this rule): it still saves.
            db.execute("UPDATE drivers SET active=0 WHERE id=?", (driver,))
            app.save_master(db, "drivers", {"id": driver, "name": "Relay Driver B", "active": False})
            app.cancel_order(db, order)
            app.save_master(db, "trucks", {"id": truck, "plate": "RELAY-2", "operation": "Local", "active": False})

    def test_place_on_a_stop_or_tariff_is_not_renamed_into_another_place(self):
        with connect(self.database) as db:
            order, *_ = self.relay(db)
            number = app.item(db, "orders", order)["number"]
            with self.assertRaisesRegex(ValueError, f"stop of an order or on a tariff \\({number}\\)"):
                self.place(db, self.base, company="Other Base")
            notes = []
            app.save_master(db, "locations", {"id": self.base, "company": "BASE", "city": "Zaragoza", "postal_code": "50002",
                                              "country": "Spain", "address": "Calle 3"}, notes)  # same place: saved
            self.assertIn(number, notes[0])
            client = app.save_master(db, "locations", {"company": "Client", "city": "Vic", "postal_code": "08500", "country": "Spain"})
            spot = app.save_master(db, "locations", {"company": "Spot", "city": "Reus", "postal_code": "43201", "country": "Spain"})
            app.save_tariff(db, {"client_id": client, "from_id": spot, "to_id": self.b, "basis": "trip", "rate": 100})
            with self.assertRaisesRegex(ValueError, "on a tariff \\(Client #"):
                self.place(db, spot, city="Tarragona")
            with self.assertRaisesRegex(ValueError, "add the other place as a new location"):
                self.place(db, spot, company="Ferimet")
            self.place(db, spot, company="SPOTT S.L.")  # a spelling fix of the same place: saved
            self.assertEqual(app.item(db, "locations", spot)["company"], "SPOTT S.L.")
            unused = app.save_master(db, "locations", {"company": "Free", "city": "Lleida", "postal_code": "25001", "country": "Spain"})
            self.place(db, unused, company="Free Two", city="Huesca")

    def test_coordinates_kept_when_saved_without_a_map(self):
        with connect(self.database) as db:
            db.execute("UPDATE locations SET geo_label='Calle Mayor, Madrid' WHERE id=?", (self.a,))
            self.place(db, self.a, kind="Warehouse")  # no lat/lon in the form
            saved = app.item(db, "locations", self.a)
            self.assertEqual((saved["lat"], saved["lon"], saved["geo_label"]), (40.42, -3.68, "Calle Mayor, Madrid"))
            self.place(db, self.a, lat="", lon="")  # empty fields: kept too
            self.assertEqual(app.item(db, "locations", self.a)["lat"], 40.42)
            unused = app.save_master(db, "locations", {"company": "Free", "city": "Lleida", "postal_code": "25001",
                                                       "country": "Spain", "lat": 41.6, "lon": 0.6})
            self.place(db, unused, address="Otra calle 5")  # the address changed: the old point is no longer right
            self.assertIsNone(app.item(db, "locations", unused)["lat"])

    def test_order_saved_over_someone_elses_change_refused(self):
        with connect(self.database) as db:
            order = app.create_order(db, self.payload())
            loaded = next(o for o in rows(db, "orders") if o["id"] == order)["version"]
            # Unchanged: the edit saves (and gives a new version).
            app.create_order(db, self.payload(id=order, version=loaded, notes="first"))
            newer = next(o for o in rows(db, "orders") if o["id"] == order)["version"]
            self.assertNotEqual(newer, loaded)
            # The second dispatcher still has the old version: refused, nothing overwritten.
            with self.assertRaisesRegex(Changed, "changed meanwhile by someone else"):
                app.create_order(db, self.payload(id=order, version=loaded, notes="second"))
            self.assertEqual(app.item(db, "orders", order)["notes"], "first")
            # A driver link made meanwhile is not a change of the order.
            db.execute("UPDATE orders SET driver_token='tok-test-1' WHERE id=?", (order,))
            app.create_order(db, self.payload(id=order, version=newer, notes="third"))
            # An older open page without a version saves as before.
            app.create_order(db, self.payload(id=order, notes="fourth"))
            # The "Edit data" form of a trip under way is checked the same way.
            app.set_stop_status(db, {"order_id": order, "seq": 1, "done_at": "2030-01-07T09:00"})
            stale = next(o for o in rows(db, "orders") if o["id"] == order)["version"]
            app.edit_order_data(db, {"id": order, "version": stale, "notes": "data"})
            with self.assertRaises(Changed):
                app.edit_order_data(db, {"id": order, "version": stale, "notes": "late"})


if __name__ == "__main__":
    unittest.main()
