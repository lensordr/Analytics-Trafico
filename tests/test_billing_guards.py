"""Billing guards: a price of 0 is never a price, only delivered trips are invoiced, cents rounded half up."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import billing
from storage import connect, initialize


class BillingGuardTests(unittest.TestCase):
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
            self.a = app.save_master(db, "locations", {"company": "Warehouse A", "city": "Madrid", "postal_code": "28001",
                                                       "country": "Spain", "lat": 40.42, "lon": -3.68})
            self.b = app.save_master(db, "locations", {"company": "Warehouse B", "city": "Paris", "postal_code": "75001",
                                                       "country": "France", "lat": 48.86, "lon": 2.34})
            self.truck = app.save_master(db, "trucks", {"plate": "TEST-001", "trailer": "TR-001", "driver_id": self.driver,
                                                        "operation": "International", "location_id": self.a,
                                                        "available_from": "2030-01-07T08:00"})
            db.execute("UPDATE locations SET nif='B123', address='Calle 1' WHERE id=?", (self.a,))
            own = billing.issuers(db)[0]
            billing.save_issuer(db, {**own, "name": "Malcom", "nif": "B9", "address": "Calle 1", "city": "Castellgalí",
                                     "iban": "ES00"})

    def order(self, db, day="07", done=2, **extra):
        """An order for client A; `done` = how many of its two stops are confirmed (2 = delivered)."""
        payload = {"truck_id": self.truck, "driver_id": self.driver, "trailer": "TR-001", "loading_id": self.a,
                   "unloading_id": self.b, "pickup_at": f"2030-01-{day}T08:00", "route_mode": "manual", "timing": "manual",
                   "distance_km": 0, "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {},
                   "clock_confirmed": False, "unloading_arrive_at": f"2030-01-{day}T15:00", "client_id": self.a,
                   "rate_basis": "trip", "rate": 900, **extra}
        order = app.create_order(db, payload)
        for seq in range(1, done + 1):
            app.set_stop_status(db, {"order_id": order, "seq": seq,
                                     "done_at": f"2030-01-{day}T{'08' if seq == 1 else '15'}:00"})
        return order

    def line(self, db, order):
        return next(l for l in billing._lines(db, "o.id=?", (order,)))

    def test_rate_zero_is_missing_price_and_cannot_be_invoiced(self):
        with connect(self.database) as db:
            order = self.order(db)
            db.execute("UPDATE orders SET rate=0, price_eur=NULL WHERE id=?", (order,))  # e.g. an imported tariff at 0
            line = self.line(db, order)
            self.assertIsNone(line["amount"])
            self.assertIn("price", line["missing"])
            with self.assertRaisesRegex(ValueError, "price"):
                billing.create_invoice(db, {"order_ids": [order]})
            with self.assertRaisesRegex(ValueError, "more than 0"):
                billing.save_line(db, {"order_id": order, "rate": 0})
            # A typed total of 0 already in the database is not a price either.
            db.execute("UPDATE orders SET bill_amount=0 WHERE id=?", (order,))
            self.assertIn("price", self.line(db, order)["missing"])
            from tariffs import order_amount
            self.assertIsNone(order_amount({"rate_basis": "trip", "rate": 0, "price_eur": None}, []))
            self.assertIsNone(order_amount({"rate_basis": "trip", "rate": None, "price_eur": 0}, []))

    def test_amount_manual_zero_refused_and_clearing_allowed(self):
        with connect(self.database) as db:
            order = self.order(db)
            with self.assertRaisesRegex(ValueError, "more than 0"):
                billing.save_line(db, {"order_id": order, "amount": 0})
            with self.assertRaisesRegex(ValueError, "more than 0"):
                billing.save_line(db, {"order_id": order, "amount": "0"})
            self.assertEqual(billing.save_line(db, {"order_id": order, "amount": 450})["line"]["amount"], 450)
            saved = billing.save_line(db, {"order_id": order, "amount": ""})  # cleared: back to the rate
            self.assertEqual(saved["line"]["amount"], 900)
            self.assertIsNone(saved["line"]["amount_manual"])

    def test_only_delivered_orders_are_invoiced(self):
        with connect(self.database) as db:
            planned = self.order(db, "07", done=0)
            transit = self.order(db, "08", done=1)
            cancelled = self.order(db, "09", done=2)
            delivered = self.order(db, "10", done=2)
            db.execute("UPDATE orders SET status='Cancelled' WHERE id=?", (cancelled,))
            numbers = {r["id"]: r["number"] for r in db.execute("SELECT id, number FROM orders")}
            for order in (planned, transit, cancelled):
                with self.assertRaisesRegex(ValueError, f"{numbers[order]} is not delivered yet"):
                    billing.create_invoice(db, {"order_ids": [order]})
                with self.assertRaisesRegex(ValueError, "not delivered yet"):
                    billing.create_invoice(db, {"order_ids": [delivered, order]})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM invoices").fetchone()[0], 0)
            made = billing.create_invoice(db, {"order_ids": [delivered]})
            self.assertEqual(db.execute("SELECT total FROM invoices WHERE id=?", (made["id"],)).fetchone()[0], 1089.0)

    def test_cents_rounded_half_up(self):
        line = {"amount_manual": None, "rate": 13, "basis": "loading_t", "weight_kg": 20005, "price_eur": None}
        self.assertEqual(billing.line_amount(line), 260.07)  # 20.005 t × 13 €/t = 260.065
        self.assertEqual(billing.line_amount({**line, "basis": "trip", "rate": 0}), None)
        with connect(self.database) as db:
            order = self.order(db, rate_basis="loading_t", rate=13)
            billing.save_line(db, {"order_id": order, "weight_kg": 20005})
            made = billing.create_invoice(db, {"order_ids": [order], "iva_pct": 0})
            self.assertEqual(db.execute("SELECT base FROM invoices WHERE id=?", (made["id"],)).fetchone()[0], 260.07)


    def test_analytics_money_is_the_invoice_base_shared_over_its_trips(self):
        with connect(self.database) as db:
            first = self.order(db, "07", rate=900)
            second = self.order(db, "08", rate=300)
            waiting = self.order(db, "09", rate=500)
            made = billing.create_invoice(db, {"order_ids": [first, second], "iva_pct": 21, "index_pct": 10,
                                               "index_ids": [first, second]})
            base = db.execute("SELECT base FROM invoices WHERE id=?", (made["id"],)).fetchone()[0]
            self.assertEqual(base, 1320.0)  # 1,200 + 10 % indexación, IVA left out
            billed = billing.invoiced_amounts(db)
            self.assertEqual((billed[first], billed[second]), (990.0, 330.0))
            self.assertNotIn(waiting, billed)  # delivered, not invoiced: no money in Analytics
            billing.cancel_invoice(db, {"id": made["id"]})
            self.assertEqual(billing.invoiced_amounts(db), {})

    def test_penalizaciones_from_notes_go_on_their_own_invoice(self):
        with connect(self.database) as db:
            first = self.order(db, "07", notes="Esperó 5 h · 4 penalizaciones")
            second = self.order(db, "08", notes="6 penalizaciones")
            self.order(db, "09", notes="Normal")
            groups = billing.billing_state(db)["penalties"]
            self.assertEqual([(len(g["lines"]), g["count"], g["price"]) for g in groups], [(2, 10, None)])
            with self.assertRaisesRegex(ValueError, "price per penalización"):
                billing.create_penalty_invoice(db, {"client_id": self.a, "order_ids": [first, second], "vat_type": "es21"})
            billing.set_client_billing(db, {"client_id": self.a, "penalty_eur": "138.72"})
            billing.save_penalties(db, {"order_id": second, "count": "5"})  # corrected in Billing
            group = billing.penalty_groups(db)[0]
            self.assertEqual((group["count"], group["base"]), (9, 1248.48))
            trip = billing.create_invoice(db, {"order_ids": [first, second], "vat_type": "es21"})  # trips: own invoice
            made = billing.create_penalty_invoice(db, {"client_id": self.a, "order_ids": [first, second], "vat_type": "es21",
                                                       "irpf_pct": 0})
            inv = db.execute("SELECT * FROM invoices WHERE id=?", (made["id"],)).fetchone()
            self.assertEqual((inv["base"], inv["total"], inv["index_amount"]), (1248.48, 1510.66, 0))
            printed = __import__("json").loads(inv["lines"])
            self.assertEqual([(l["penalties"], l["amount"]) for l in printed], [(4, 554.88), (5, 693.6)])
            self.assertEqual(billing._quantity(printed[0]), ("4", 138.72))
            self.assertIsNotNone(billing.invoice_pdf(db, made["id"])[1])
            self.assertEqual(billing.penalty_groups(db), [])
            self.assertEqual(app.item(db, "orders", first)["invoice_id"], trip["id"])  # trip invoice untouched
            with self.assertRaisesRegex(ValueError, "already invoiced"):
                billing.save_penalties(db, {"order_id": first, "count": "1"})
            billing.cancel_invoice(db, {"id": made["id"]})
            self.assertEqual(billing.penalty_groups(db)[0]["count"], 9)

    def test_manual_invoice_has_typed_lines_and_no_trip(self):
        with connect(self.database) as db:
            db.execute("UPDATE locations SET index_pct=3 WHERE id=?", (self.a,))
            order = self.order(db)
            line = {"day": "2030-01-20", "from_id": self.a, "to_id": self.b, "tractor": "TEST-001 (NICK)", "trailer": "TR-9",
                    "basis": "trip", "rate": "500", "reference": "R1"}
            for bad in ({"rate": "0"}, {"day": ""}, {"from_id": None, "to_id": None}, {"basis": "loading_t", "weight_kg": ""}):
                with self.assertRaises(ValueError, msg=bad):
                    billing.create_manual_invoice(db, {"client_id": self.a, "vat_type": "es21",
                                                       "lines": [{**line, **bad}]})
            result = billing.create_manual_invoice(db, {"client_id": self.a, "issue_date": "2030-02-01", "vat_type": "es21",
                                                        "irpf_pct": 0, "lines": [line, {**line, "day": "2030-01-05",
                                                        "basis": "loading_t", "weight_kg": "24500", "rate": "20"}]})
            inv = db.execute("SELECT * FROM invoices WHERE id=?", (result["id"],)).fetchone()
            self.assertEqual((inv["base"], inv["iva"], inv["total"], inv["index_amount"], inv["period"]),
                             (990, 207.9, 1197.9, 0, "2030-01-1"))
            printed = __import__("json").loads(inv["lines"])
            self.assertEqual([l["day"] for l in printed], ["2030-01-05", "2030-01-20"])
            self.assertEqual((printed[1]["vehicles"], printed[1]["from"]), ("TEST-001 / TR-9", "Warehouse A (Madrid)"))
            self.assertIsNone(app.item(db, "orders", order)["invoice_id"])  # trips stay Pending
            self.assertEqual(app.item(db, "locations", self.a)["index_pct"], 3)  # remembered indexación kept
            self.assertIsNotNone(billing.invoice_pdf(db, result["id"])[1])
            billing.cancel_invoice(db, {"id": result["id"]})
            self.assertIsNone(db.execute("SELECT id FROM invoices WHERE id=?", (result["id"],)).fetchone())
            # Client only, no route: the concept is enough.
            only = billing.create_manual_invoice(db, {"client_id": self.a, "issue_date": "2030-02-01", "vat_type": "es21",
                                                      "lines": [{"day": "2030-01-21", "basis": "trip", "rate": "300",
                                                                 "material": "Transporte de chatarra"}]})
            inv = db.execute("SELECT * FROM invoices WHERE id=?", (only["id"],)).fetchone()
            printed = __import__("json").loads(inv["lines"])
            self.assertEqual((printed[0]["from"], printed[0]["to"], inv["base"]), ("", "", 300))
            self.assertIn("B123", inv["client_data"])  # the client's NIF on the invoice
            self.assertIsNotNone(billing.invoice_pdf(db, only["id"])[1])

    def test_autonomo_gastos_invoice_goes_to_the_carrier(self):
        with connect(self.database) as db:
            db.execute("INSERT INTO carriers (name, kind, legal_name, nif) VALUES ('Auto Test', 'Autónomo', 'Juan Test', 'X1234567L')")
            carrier = db.execute("SELECT id FROM carriers WHERE name='Auto Test'").fetchone()[0]
            line = {"day": "2030-01-10", "concept": "AdBlue", "qty": "200", "rate": "0.9", "tractor": "TEST-001 (NICK)"}
            with self.assertRaises(ValueError):  # no address yet
                billing.create_carrier_invoice(db, {"carrier_id": carrier, "vat_type": "es21", "lines": [line]})
            db.execute("UPDATE carriers SET address='Calle 3', city='Manresa', postal_code='08240' WHERE id=?", (carrier,))
            for bad in ({"concept": ""}, {"rate": "0"}, {"qty": "0"}, {"day": ""}):
                with self.assertRaises(ValueError, msg=bad):
                    billing.create_carrier_invoice(db, {"carrier_id": carrier, "vat_type": "es21", "lines": [{**line, **bad}]})
            with self.assertRaises(ValueError):  # a client IVA type is not offered to an autónomo
                billing.create_carrier_invoice(db, {"carrier_id": carrier, "vat_type": "eu0", "lines": [line]})
            result = billing.create_carrier_invoice(db, {"carrier_id": carrier, "issue_date": "2030-02-01", "vat_type": "es21",
                                                         "irpf_pct": 0, "lines": [line, {"day": "2030-01-12", "concept": "Taller", "rate": "100"}]})
            inv = db.execute("SELECT * FROM invoices WHERE id=?", (result["id"],)).fetchone()
            self.assertEqual((inv["base"], inv["iva"], inv["total"], inv["client_id"], inv["carrier_id"], inv["client"]),
                             (280, 58.8, 338.8, None, carrier, "Juan Test"))
            self.assertIn("X1234567L", inv["client_data"])
            self.assertEqual(billing._quantity(__import__("json").loads(inv["lines"])[0]), ("200", 0.9))
            self.assertIsNotNone(billing.invoice_pdf(db, result["id"])[1])
            free = billing.create_carrier_invoice(db, {"carrier_id": carrier, "issue_date": "2030-02-02", "vat_type": "none0",
                                                       "lines": [{"day": "2030-01-15", "concept": "Multa", "rate": "200"}]})
            row = db.execute("SELECT iva, total FROM invoices WHERE id=?", (free["id"],)).fetchone()
            self.assertEqual((row["iva"], row["total"]), (0, 200))
            self.assertTrue(any(i.get("carrier_id") == carrier for i in billing.billing_state(db)["invoices"]))

    def test_trip_moves_to_another_client_block_only_before_its_invoice(self):
        with connect(self.database) as db:
            other = app.save_master(db, "locations", {"company": "Client Two", "city": "Madrid", "postal_code": "28002",
                                                      "country": "Spain", "lat": 40.43, "lon": -3.69})
            db.execute("UPDATE locations SET nif='B456', address='Calle 2' WHERE id=?", (other,))
            order = self.order(db)
            billing.move_client(db, {"order_ids": [order], "client_id": other})
            self.assertEqual(self.line(db, order)["client_id"], other)
            groups = billing.billing_state(db)["pending"]
            self.assertEqual([g["client_id"] for g in groups if any(order in l["order_ids"] for l in g["lines"])], [other])
            with self.assertRaisesRegex(ValueError, "not delivered"):
                billing.move_client(db, {"order_ids": [self.order(db, day="08", done=1)], "client_id": self.a})
            billing.create_invoice(db, {"order_ids": [order]})
            with self.assertRaisesRegex(ValueError, "already on an invoice"):
                billing.move_client(db, {"order_ids": [order], "client_id": self.a})
            self.assertEqual(self.line(db, order)["client_id"], other)

if __name__ == "__main__":
    unittest.main()
