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
