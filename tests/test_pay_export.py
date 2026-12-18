"""Driver pay: a trip without a price takes its route's tariff; each autónomo firm gets an Excel of its month."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import billing
import orders
import pay
import xlsx
from storage import connect, initialize


class PayExportTests(unittest.TestCase):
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
            self.driver = app.save_master(db, "drivers", {"name": "Auto Driver", "carrier": "Firma Uno SL"})
            self.other = app.save_master(db, "drivers", {"name": "Other Driver", "carrier": "Firma Dos"})
            place = lambda name, city, lat, lon: app.save_master(db, "locations", {
                "company": name, "city": city, "postal_code": "08001", "country": "Spain", "lat": lat, "lon": lon})
            self.client, self.a = place("Client", "Barcelona", 41.38, 2.17), place("A", "Manresa", 41.72, 1.82)
            self.truck = app.save_master(db, "trucks", {"plate": "AUTO-001 (NICK)", "trailer": "TR-001", "driver_id": self.driver,
                                                        "operation": "National", "location_id": self.a,
                                                        "available_from": "2030-01-07T08:00"})
            pay.save_profile(db, {"driver_id": self.driver, "pay_type": "autonomo_local", "pct": 8, "monthly_fixed": 1000})

    def trip(self, db, day="07", **price):
        return app.create_order(db, {
            "truck_id": self.truck, "driver_id": self.driver, "trailer": "TR-001", "loading_id": self.a,
            "unloading_id": self.client, "pickup_at": f"2030-01-{day}T08:00", "route_mode": "manual", "timing": "manual",
            "distance_km": 60, "driving_hours": 1, "loading_hours": 1, "unloading_hours": 1, "clock": {},
            "clock_confirmed": False, "unloading_arrive_at": f"2030-01-{day}T15:00", "client_id": self.client, **price})

    def lines(self, db):
        group = next(g for g in pay.month_state(db, {"month": "2030-01"})["drivers"] if g["driver_id"] == self.driver)
        return group, {l["order_id"]: l for l in group["lines"]}

    def test_trip_without_price_takes_the_route_tariff(self):
        with connect(self.database) as db:
            priced = self.trip(db, rate_basis="trip", rate=1000)
            bare = self.trip(db, day="08")
            group, lines = self.lines(db)
            self.assertIsNone(lines[bare]["amount"])
            self.assertEqual(group["missing"], [lines[bare]["number"]])
            db.execute("INSERT INTO tariffs (client_id, from_id, to_id, basis, rate, price_date) VALUES (?,?,?,?,?,?)",
                       (self.client, self.a, self.client, "trip", 600, "2029-12-01"))
            group, lines = self.lines(db)
            self.assertEqual((lines[bare]["amount"], lines[bare]["from_tariff"]), (600, True))
            self.assertEqual((lines[priced]["amount"], lines[priced]["from_tariff"]), (1000, False))  # its own price wins
            self.assertEqual(group["missing"], [])
            self.assertEqual(group["carrier"], "Firma Uno SL")

    def test_excel_of_a_firm_has_its_drivers_and_the_total_to_invoice(self):
        with connect(self.database) as db:
            self.trip(db, rate_basis="trip", rate=2000)
            name, body = pay.export_xlsx(db, {"month": "2030-01", "carrier": "firma  uno sl"})
            self.assertTrue(name.endswith(".xlsx"))
            rows = list(xlsx.read_workbook(body).values())[0]
            text = [str(cell) for row in rows for cell in row if cell is not None]
            self.assertIn("Viajes de enero 2030 · Firma Uno SL", text)
            self.assertTrue(any(cell.startswith("Conductor: Auto Driver") for cell in text))
            self.assertIn("AUTO-001", text)  # registration without the nickname
            self.assertNotIn("Other Driver", " ".join(text))
            total = next(row for row in rows if "Total a facturar" in row)
            self.assertEqual(total[-1], 2000 - 160 - 1000)  # less 8 % and the fixed trailer
            # Closed month: still in the Excel, from the closed record.
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
            rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Uno SL"})[1]).values())[0]
            self.assertTrue(any(str(c).startswith("Mes cerrado") for row in rows for c in row if c))
            self.assertEqual(next(row for row in rows if "Total a facturar" in row)[-1], 840)
            with self.assertRaisesRegex(ValueError, "no trips"):
                pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Dos"})

    def test_excel_of_one_company_driver(self):
        with connect(self.database) as db:
            mate = app.save_master(db, "drivers", {"name": "Mate Driver", "carrier": "MalcomTrans"})
            db.execute("UPDATE drivers SET carrier='MalcomTrans' WHERE id=?", (self.driver,))
            db.execute("UPDATE trucks SET plate='AUTO-001' WHERE id=?", (self.truck,))
            pay.save_profile(db, {"driver_id": self.driver, "pay_type": "employee", "pct": 16, "monthly_fixed": 0})
            pay.save_profile(db, {"driver_id": mate, "pay_type": "employee", "pct": 16, "monthly_fixed": 0})
            self.trip(db, rate_basis="trip", rate=1000)
            name, body = pay.export_xlsx(db, {"month": "2030-01", "carrier": "MalcomTrans", "driver_id": str(self.driver)})
            self.assertEqual(name, "Viajes-2030-01-Auto-Driver-MalcomTrans.xlsx")
            rows = list(xlsx.read_workbook(body).values())[0]
            text = " ".join(str(cell) for row in rows for cell in row if cell is not None)
            self.assertIn("Viajes de enero 2030 · Auto Driver · MalcomTrans", text)
            self.assertNotIn("Facturar a", text)
            self.assertEqual(next(row for row in rows if "16 % de la suma" in row)[-1], 160)
            self.assertEqual(next(row for row in rows if "Total a pagar" in row)[-1], 160)
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})  # closed: still there, with the pay
            rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "MalcomTrans",
                                                                "driver_id": str(self.driver)})[1]).values())[0]
            self.assertEqual(next(row for row in rows if "Total a pagar" in row)[-1], 160)
            with self.assertRaisesRegex(ValueError, "no trips"):  # the other driver had no trip
                pay.export_xlsx(db, {"month": "2030-01", "carrier": "MalcomTrans", "driver_id": str(mate)})


    def test_excel_shows_the_weight_typed_in_the_app(self):
        with connect(self.database) as db:
            order = self.trip(db, rate_basis="loading_t", rate=20)
            db.execute("UPDATE orders SET bill_weight_kg=25340 WHERE id=?", (order,))
            rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Uno SL"})[1]).values())[0]
            head = next(row for row in rows if "Tn" in row)
            line = next(row for row in rows if "AUTO-001" in row)
            self.assertEqual(line[head.index("Tn")], 25.34)
            self.assertEqual(line[head.index("€/t")], 20)
            self.assertEqual(line[head.index("Total")], 506.8)  # 25.34 t × 20 €/t
            self.assertEqual(line[head.index("Total −8 %")], 466.26)  # less 8 % on the trip
            self.assertIn("sin facturar aún", line[head.index("Nota")])

    def test_trailer_shown_for_every_pay_type(self):
        with connect(self.database) as db:
            self.trip(db, rate_basis="trip", rate=500)
            _, lines = self.lines(db)
            self.assertEqual(next(iter(lines.values()))["trailer"], "TR-001")  # the Driver pay screen
            for kind in ("autonomo_local", "employee", "autonomo_int"):
                pay.save_profile(db, {"driver_id": self.driver, "pay_type": kind, "pct": 16 if kind == "employee" else 8,
                                      "monthly_fixed": 0})
                rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Uno SL"})[1]).values())[0]
                head = next(row for row in rows if "Remolque" in row)
                line = next(row for row in rows if "AUTO-001" in row)
                self.assertEqual(line[head.index("Remolque")], "TR-001", kind)

    def test_closed_month_excel_keeps_the_weight(self):
        with connect(self.database) as db:
            order = self.trip(db, rate_basis="loading_t", rate=20)
            db.execute("UPDATE orders SET bill_weight_kg=25340 WHERE id=?", (order,))
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
            closed = pay.month_state(db, {"month": "2030-01"})["settlements"][0]["lines"][0]
            self.assertEqual((closed["weight_kg"], closed["basis"], closed["estimated"], closed["from_tariff"]),
                             (25340, "loading_t", False, False))
            rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Uno SL"})[1]).values())[0]
            head = next(row for row in rows if "Tn" in row)
            line = next(row for row in rows if "AUTO-001" in row)
            self.assertEqual((line[head.index("Tn")], line[head.index("Total −8 %")]), (25.34, 466.26))

    def test_fixed_monthly_amount_only_in_a_month_where_a_trip_starts(self):
        with connect(self.database) as db:
            app.create_order(db, {
                "truck_id": self.truck, "driver_id": self.driver, "trailer": "TR-001", "loading_id": self.a,
                "unloading_id": self.client, "pickup_at": "2030-01-31T12:00", "route_mode": "manual", "timing": "manual",
                "distance_km": 60, "driving_hours": 1, "loading_hours": 1, "unloading_hours": 1, "clock": {},
                "clock_confirmed": False, "unloading_arrive_at": "2030-02-01T12:00", "client_id": self.client,
                "rate_basis": "trip", "rate": 2000})
            january, _ = self.lines(db)
            self.assertEqual((january["fixed_applied"], january["pay"]), (1000, round(january["counted"] * 0.92 - 1000, 2)))
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
            february = next(g for g in pay.month_state(db, {"month": "2030-02"})["drivers"] if g["driver_id"] == self.driver)
            self.assertGreater(february["counted"], 0)  # the rest of the trip, run over from January
            self.assertEqual((february["fixed_applied"], february["pay"]), (0, round(february["counted"] * 0.92, 2)))
            self.assertEqual(round(january["counted"] + february["counted"], 2), 2000)

class LocalAutonomoPayTests(unittest.TestCase):
    """Autónomo local: the 8 % comes off every trip, the indexación and the penalizaciones invoiced in the month."""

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
            app.save_master(db, "trailers", {"plate": "TR-001"})
            self.driver = app.save_master(db, "drivers", {"name": "Auto Driver", "carrier": "Firma Uno SL"})
            place = lambda name, city, lat, lon: app.save_master(db, "locations", {
                "company": name, "city": city, "postal_code": "08001", "country": "Spain", "lat": lat, "lon": lon})
            self.client, self.a = place("Client", "Barcelona", 41.38, 2.17), place("A", "Manresa", 41.72, 1.82)
            db.execute("UPDATE locations SET nif='B123', address='Calle 1' WHERE id=?", (self.client,))
            own = billing.issuers(db)[0]
            billing.save_issuer(db, {**own, "name": "Malcom", "nif": "B9", "address": "Calle 1", "city": "Castellgalí"})
            self.truck = app.save_master(db, "trucks", {"plate": "AUTO-001 (NICK)", "trailer": "TR-001", "driver_id": self.driver,
                                                        "operation": "National", "location_id": self.a,
                                                        "available_from": "2030-01-02T08:00"})
            pay.save_profile(db, {"driver_id": self.driver, "pay_type": "autonomo_local", "pct": 8, "monthly_fixed": 1000})

    def trip(self, db, day, rate, notes=""):
        order = app.create_order(db, {
            "truck_id": self.truck, "driver_id": self.driver, "trailer": "TR-001", "loading_id": self.a,
            "unloading_id": self.client, "pickup_at": f"2030-01-{day}T08:00", "route_mode": "manual", "timing": "manual",
            "distance_km": 0, "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {},
            "clock_confirmed": False, "unloading_arrive_at": f"2030-01-{day}T15:00", "client_id": self.client,
            "rate_basis": "trip", "rate": rate, "notes": notes})
        for seq in (1, 2):
            app.set_stop_status(db, {"order_id": order, "seq": seq, "done_at": f"2030-01-{day}T{'08' if seq == 1 else '15'}:00"})
        return order

    def group(self, db, month="2030-01"):
        return next((g for g in pay.month_state(db, {"month": month})["drivers"] if g["driver_id"] == self.driver), None)

    def excel(self, db, month="2030-01"):
        return list(xlsx.read_workbook(pay.export_xlsx(db, {"month": month, "carrier": "Firma Uno SL"})[1]).values())[0]

    def test_the_percent_comes_off_each_trip_rounded_on_its_own(self):
        with connect(self.database) as db:
            self.trip(db, "07", 100.05)
            self.trip(db, "08", 100.05)
            group = self.group(db)
            self.assertEqual([l["net"] for l in group["lines"]], [92.05, 92.05])  # 100.05 × 0.92 = 92.046
            self.assertEqual(group["pay"], round(92.05 * 2 - 1000, 2))  # not 200.10 × 0.92 = 184.09
            rows = self.excel(db)
            self.assertEqual(next(row for row in rows if "Total a facturar" in row)[-1], round(184.10 - 1000, 2))
            total = next(row for row in rows if "TOTAL FACTURADO" in row)
            self.assertEqual(total[-2:], [200.1, 184.1])
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
            record = pay.month_state(db, {"month": "2030-01"})["settlements"][0]
            self.assertEqual((record["pay"], record["lines"][0]["net"]), (round(184.10 - 1000, 2), 92.05))
            self.assertEqual(next(row for row in self.excel(db) if "Total a facturar" in row)[-1], round(184.10 - 1000, 2))

    def test_autonomo_internacional_gets_every_trip_less_16_percent(self):
        with connect(self.database) as db:
            pay.save_profile(db, {"driver_id": self.driver, "pay_type": "autonomo_int", "pct": 16, "monthly_fixed": 1000})
            first = self.trip(db, "07", 2116.8)
            self.trip(db, "08", 2200)
            billing.create_invoice(db, {"order_ids": [first], "vat_type": "es10", "index_pct": 10, "index_ids": [first],
                                        "issue_date": "2030-01-31"})
            group = self.group(db)
            self.assertEqual(([l["net"] for l in group["lines"]], [r["net"] for r in group["index"]], group["pay"]),
                             ([1778.11, 1848], [177.81], 3803.92))  # the indexación of 211.68 € less 16 % too
            for closed in (False, True):
                if closed:
                    pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
                rows = self.excel(db)
                self.assertTrue(any("Total −16 %" in row for row in rows))
                self.assertTrue(any("Autónomo internacional" in str(row[0]) for row in rows if row))
                self.assertFalse(any("− Remolque (fijo mes)" in row for row in rows))
                self.assertEqual(next(row for row in rows if "Total a facturar" in row)[-1], 3803.92)
            self.assertEqual(pay.month_state(db, {"month": "2030-01"})["settlements"][0]["pay"], 3803.92)
            self.assertIsNone(self.group(db, "2030-02"))  # the closed indexación is not paid twice

    def test_a_company_driver_gets_no_indexacion(self):
        with connect(self.database) as db:
            pay.save_profile(db, {"driver_id": self.driver, "pay_type": "employee", "pct": 16})
            first = self.trip(db, "07", 1000)
            billing.create_invoice(db, {"order_ids": [first], "vat_type": "es10", "index_pct": 10, "index_ids": [first],
                                        "issue_date": "2030-01-31"})
            group = self.group(db)
            self.assertEqual((group["index"], group["counted"], group["pay"]), ([], 1000, 160))

    def test_indexacion_of_an_invoice_is_paid_less_the_percent(self):
        with connect(self.database) as db:
            first, second = self.trip(db, "07", 1000), self.trip(db, "08", 500)
            made = billing.create_invoice(db, {"order_ids": [first, second], "vat_type": "es10", "index_pct": 10,
                                               "index_ids": [first], "issue_date": "2030-01-31"})
            group = self.group(db)
            self.assertEqual([(r["invoice"], r["pct"], r["base"], r["amount"], r["net"]) for r in group["index"]],
                             [(made["number"], 10, 1000, 100, 92)])  # only the indexed trip
            self.assertEqual(group["pay"], 920 + 460 + 92 - 1000)
            rows = self.excel(db)
            index = next(row for row in rows if row and str(row[0]).startswith("Indexación 10 % · factura"))
            self.assertEqual(index[10:13], [100, 92, "10 %"])
            self.assertEqual(next(row for row in rows if "Total a facturar" in row)[-1], 472)
            # Next month (January still open, its trips still pending): the January indexación is not in it.
            self.assertEqual(self.group(db, "2030-02")["index"], [])

    def test_invoiced_penalizaciones_are_paid_less_the_percent_pending_ones_are_listed(self):
        with connect(self.database) as db:
            billing.set_client_billing(db, {"client_id": self.client, "penalty_eur": "138.72"})
            first = self.trip(db, "07", 1000, notes="5 penalizaciones")
            self.trip(db, "08", 1000, notes="2 penalizaciones")
            made = billing.create_penalty_invoice(db, {"client_id": self.client, "order_ids": [first], "vat_type": "es10",
                                                       "issue_date": "2030-01-31"})
            group = self.group(db)
            self.assertEqual([(r["label"], r["count"], r["price"], r["amount"], r["net"], r["invoices"]) for r in group["penalties"]],
                             [("penalizaciones enero", 5, 138.72, 693.6, 638.11, [made["number"]])])
            self.assertEqual(group["pending_penalties"], 2)  # not invoiced yet: not paid
            self.assertEqual(group["pay"], round(920 * 2 + 638.11 - 1000, 2))
            rows = self.excel(db)
            self.assertTrue(any("penalizaciones enero" in row for row in rows))
            self.assertTrue(any(str(row[0]).startswith("2 penalizaciones pendientes") for row in rows if row))

    def test_closed_extras_are_never_paid_twice_and_cancelling_frees_them(self):
        with connect(self.database) as db:
            billing.set_client_billing(db, {"client_id": self.client, "penalty_eur": "100"})
            first = self.trip(db, "07", 1000, notes="3 penalizaciones")
            invoice = billing.create_invoice(db, {"order_ids": [first], "vat_type": "es10", "index_pct": 10,
                                                  "index_ids": [first], "issue_date": "2030-01-31"})
            penalty = billing.create_penalty_invoice(db, {"client_id": self.client, "order_ids": [first], "vat_type": "es10",
                                                          "issue_date": "2030-01-31"})
            expected = round(920 + 92 + 276 - 1000, 2)
            self.assertEqual(self.group(db)["pay"], expected)
            closed = pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
            extras = __import__("json").loads(db.execute("SELECT extras FROM pay_settlements WHERE id=?", (closed["id"],)).fetchone()[0])
            self.assertEqual(([r["invoice_id"] for r in extras["index"]], extras["penalties"][0]["order_ids"]),
                             ([invoice["id"]], [first]))
            # The same invoices dated (or made again) in February: already paid, not counted again.
            db.execute("UPDATE invoices SET issue_date='2030-02-03' WHERE id IN (?,?)", (invoice["id"], penalty["id"]))
            self.assertIsNone(self.group(db, "2030-02"))
            db.execute("UPDATE invoices SET issue_date='2030-01-31' WHERE id IN (?,?)", (invoice["id"], penalty["id"]))
            pay.cancel_settlement(db, {"id": closed["id"]})
            self.assertEqual(self.group(db)["pay"], expected)  # pending again

    def test_extras_invoiced_into_a_closed_month_carry_to_the_next_open_month_once(self):
        with connect(self.database) as db:
            billing.set_client_billing(db, {"client_id": self.client, "penalty_eur": "100"})
            first = self.trip(db, "07", 1000, notes="3 penalizaciones")
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})  # closed before the invoices exist
            invoice = billing.create_invoice(db, {"order_ids": [first], "vat_type": "es10", "index_pct": 10,
                                                  "index_ids": [first], "issue_date": "2030-01-31"})
            billing.create_penalty_invoice(db, {"client_id": self.client, "order_ids": [first], "vat_type": "es10",
                                                "issue_date": "2030-01-31"})
            february = self.group(db, "2030-02")
            self.assertEqual(([r["invoice_id"] for r in february["index"]], [r["count"] for r in february["penalties"]]),
                             ([invoice["id"]], [3]))
            self.assertEqual(february["pay"], 92 + 276)  # no trip started in February: no fixed amount
            pay.close_month(db, {"month": "2030-02", "driver_id": self.driver})
            march = self.group(db, "2030-03")
            self.assertTrue(march is None or (march["index"], march["penalties"]) == ([], []))  # not twice

    def test_a_month_closed_before_keeps_its_lines_and_totals(self):
        with connect(self.database) as db:
            lines = [{"number": "T1", "oc": "", "plate": "AUTO-001", "from": "A", "to": "B", "start": "2030-01-07T07:00:00Z",
                      "end": "2030-01-07T14:00:00Z", "km": 60, "amount": 100.05, "pct": 100, "counted": 100.05,
                      "weight_kg": None, "estimated": False, "from_tariff": False, "basis": "trip"}]
            db.execute("INSERT INTO pay_settlements (driver_id, month, pay_type, pct, monthly_fixed, counted, deducted, pay, "
                       "lines, status, closed_at) VALUES (?, '2030-01', 'autonomo_local', 8, 1000, 100.05, 1008, -907.95, ?, "
                       "'Closed', '2030-02-01T10:00:00Z')", (self.driver, __import__("json").dumps(lines)))
            before = tuple(db.execute("SELECT * FROM pay_settlements").fetchone())
        initialize(self.database)  # the migration adds the extras column, empty
        with connect(self.database) as db:
            row = db.execute("SELECT * FROM pay_settlements").fetchone()
            self.assertEqual(tuple(row)[:len(before)], before)
            self.assertIsNone(row["extras"])
            record = pay.month_state(db, {"month": "2030-01"})["settlements"][0]
            self.assertEqual((record["pay"], record["lines"], record["extras"]), (-907.95, lines, None))
            rows = self.excel(db)
            self.assertTrue(any("Importe viaje" in row for row in rows))  # printed as it was closed
            self.assertEqual(next(row for row in rows if "Total a facturar" in row)[-1], -907.95)


if __name__ == "__main__":
    unittest.main()
