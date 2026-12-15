"""Planning guards: invoiced orders are frozen, cancelling only while Planned, confirmed times never move into the future."""
from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import billing
import orders
from storage import connect, initialize


class PlanningGuardTests(unittest.TestCase):
    def setUp(self):
        here = patch.object(app.routing, "api_key", return_value="")
        here.start()
        self.addCleanup(here.stop)
        # The trips are in 2030: confirmations up to then are not "in the future" for these tests.
        clock = patch.object(orders, "now_utc", return_value=app.parse_time("2031-01-01T00:00"))
        clock.start()
        self.addCleanup(clock.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name)/"test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            app.save_master(db,"trailers",{"plate":"TR-001"})
            self.driver = app.save_master(db,"drivers",{"name":"Test Driver","carrier":"Test Carrier"})
            self.a = app.save_master(db,"locations",{"company":"Warehouse A","city":"Madrid","postal_code":"28001","country":"Spain","lat":40.42,"lon":-3.68})
            self.b = app.save_master(db,"locations",{"company":"Warehouse B","city":"Paris","postal_code":"75001","country":"France","lat":48.86,"lon":2.34})
            self.truck = app.save_master(db,"trucks",{"plate":"TEST-001","trailer":"TR-001","driver_id":self.driver,"operation":"International","location_id":self.a,"available_from":"2020-01-06T08:00"})

    def tearDown(self):
        self.temp.cleanup()

    def payload(self, pickup="2030-01-07T08:00", unload="2030-01-08T15:00", **extra):
        return {"truck_id":self.truck,"driver_id":self.driver,"trailer":"TR-001","loading_id":self.a,"unloading_id":self.b,
                "pickup_at":pickup,"route_mode":"manual","distance_km":0,"driving_hours":0,"loading_hours":1,"unloading_hours":1,
                "clock":{},"clock_confirmed":False,"timing":"manual","unloading_arrive_at":unload,**extra}

    def completed(self, db, pickup="2030-01-07T08:00", unload="2030-01-08T15:00"):
        order = app.create_order(db,self.payload(pickup,unload))
        orders.set_stop_status(db,{"order_id":order,"seq":1,"done_at":pickup})
        orders.set_stop_status(db,{"order_id":order,"seq":2,"done_at":unload})
        return order

    def invoice(self, db, order):
        issuer = billing.issuers(db)[0]["id"]
        db.execute("INSERT INTO invoices (issuer_id, series, year, seq, number, issue_date, month, base, iva_pct, iva, irpf_pct, "
                   "irpf, total, lines, issuer_data, client_data, created_at) VALUES (?, 'V', '2030', 581, 'V-581-2030', "
                   "'2030-02-01', '2030-01', 100, 21, 21, 0, 0, 121, '[]', '{}', '{}', '2030-02-01T00:00:00Z')", (issuer,))
        invoice = db.execute("SELECT id FROM invoices WHERE number='V-581-2030'").fetchone()[0]
        db.execute("UPDATE orders SET invoice_id=? WHERE id=?", (invoice, order))

    def test_observations_on_an_invoiced_trip(self):
        with connect(self.database) as db:
            order = self.completed(db)
            self.invoice(db, order)
            before, version = app.item(db,"orders",order), orders.current_order_version(db,order)
            orders.save_observations(db,{"id":order,"seen":"","observations":"Client claims 2 penalizaciones"},"ana")
            after = app.item(db,"orders",order)
            self.assertEqual((after["observations"],after["observations_by"]),("Client claims 2 penalizaciones","ana"))
            self.assertEqual({k for k in after if after[k] != before[k]},{"observations","observations_at","observations_by"})
            self.assertEqual(orders.current_order_version(db,order),version)  # an open order form stays valid
            self.assertEqual(billing.penalty_groups(db),[])  # a remark is never billed
            with self.assertRaises(orders.Changed):  # written from a card opened before
                orders.save_observations(db,{"id":order,"seen":"","observations":"other"},"ion")
            orders.save_observations(db,{"id":order,"seen":after["observations_at"],"observations":""},"ana")
            self.assertEqual(app.item(db,"orders",order)["observations"],"")

    def test_invoiced_order_is_frozen(self):
        with connect(self.database) as db:
            order = self.completed(db)
            self.invoice(db, order)
            number = app.item(db,"orders",order)["number"]
            refused = f"{number} is on invoice V-581-2030: cancel the invoice first"
            with self.assertRaisesRegex(ValueError, refused):
                orders.set_stop_status(db,{"order_id":order,"seq":2,"done":False})
            with self.assertRaisesRegex(ValueError, refused):
                app.create_order(db,self.payload(id=order))
            with self.assertRaisesRegex(ValueError, refused):
                orders.cancel_order(db,order)
            for move in ({"minutes":60},{"minutes":-60,"end":True}):
                with self.assertRaisesRegex(ValueError, refused):
                    orders.move_order(db,{"order_id":order,**move})
            with self.assertRaisesRegex(ValueError, refused):
                orders.assign_tractor(db,{"order_id":order,"seq":1,"truck_id":self.truck})
            row = app.item(db,"orders",order)
            self.assertEqual((row["status"],row["pickup_at"][:16]),("Completed","2030-01-07T08:00"))
            self.assertEqual([s["status"] for s in app.order_stop_rows(db,order)],["Done","Done"])

    def test_delivered_trip_gets_client_price_and_notes_but_keeps_its_stops(self):
        with connect(self.database) as db:
            planned = app.create_order(db,self.payload("2030-02-07T08:00","2030-02-08T15:00"))
            with self.assertRaisesRegex(ValueError, "use Edit"):
                orders.edit_order_data(db,{"id":planned})
            order = self.completed(db)
            before = [dict(r) for r in db.execute("SELECT * FROM order_stops WHERE order_id=? ORDER BY seq",(order,))]
            client = app.save_master(db,"locations",{"company":"New Client","city":"Lyon","postal_code":"69001","country":"France","lat":45.76,"lon":4.84})
            db.execute("INSERT INTO tariffs (client_id, from_id, to_id, basis, rate, price_date) VALUES (?,?,?,?,?,?)",
                       (client,self.a,self.b,"trip",900,"2029-12-01"))
            orders.edit_order_data(db,{"id":order,"client_id":client,"reference":"R-1","notes":"late"})
            row = app.item(db,"orders",order)
            self.assertEqual((row["client_id"],row["rate_basis"],row["rate"],row["reference"],row["notes"],row["status"]),
                             (client,"trip",900,"R-1","late","Completed"))
            self.assertIsNotNone(row["tariff_id"])
            orders.edit_order_data(db,{"id":order,"client_id":client,"price_eur":"750"})  # a typed total wins
            self.assertEqual(app.item(db,"orders",order)["price_eur"],750)
            self.assertEqual([dict(r) for r in db.execute("SELECT * FROM order_stops WHERE order_id=? ORDER BY seq",(order,))],before)
            self.invoice(db, order)
            with self.assertRaisesRegex(ValueError, "cancel the invoice first"):
                orders.edit_order_data(db,{"id":order,"client_id":client})

    def test_cancel_only_while_planned(self):
        with connect(self.database) as db:
            order = app.create_order(db,self.payload())
            orders.set_stop_status(db,{"order_id":order,"seq":1,"done_at":"2030-01-07T08:00"})
            number = app.item(db,"orders",order)["number"]
            with self.assertRaisesRegex(ValueError, f"{number} has already started: undo its stops first, or let it finish."):
                orders.cancel_order(db,order)
            self.assertEqual(app.item(db,"orders",order)["status"],"In transit")
            # Undo the loading: Planned again, and then it can be cancelled.
            orders.set_stop_status(db,{"order_id":order,"seq":1,"done":False})
            orders.cancel_order(db,order)
            self.assertEqual(app.item(db,"orders",order)["status"],"Cancelled")
            with self.assertRaisesRegex(ValueError, "already cancelled"):
                orders.cancel_order(db,order)

    def test_completed_order_not_moved_into_the_future(self):
        now = datetime.now()
        pickup, unload = (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"), (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        with connect(self.database) as db:
            order = self.completed(db, pickup, unload)
            before = [s["done_at"] for s in app.order_stop_rows(db,order)]
            with self.assertRaisesRegex(ValueError, "cannot be moved into the future"):
                orders.move_order(db,{"order_id":order,"minutes":3*24*60})
            with self.assertRaisesRegex(ValueError, "cannot be moved into the future"):
                orders.move_order(db,{"order_id":order,"minutes":3*24*60,"end":True})
            self.assertEqual([s["done_at"] for s in app.order_stop_rows(db,order)],before)
            # Moving it within the past still works.
            self.assertIn("moved", orders.move_order(db,{"order_id":order,"minutes":-60})["message"])


if __name__ == "__main__":
    unittest.main()
