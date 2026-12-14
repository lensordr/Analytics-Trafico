"""Driver pay: a trip without a price takes its route's tariff; each autónomo firm gets an Excel of its month."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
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


    def test_excel_shows_the_weight_typed_in_the_app(self):
        with connect(self.database) as db:
            order = self.trip(db, rate_basis="loading_t", rate=20)
            db.execute("UPDATE orders SET bill_weight_kg=25340 WHERE id=?", (order,))
            rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Uno SL"})[1]).values())[0]
            head = next(row for row in rows if "Peso kg" in row)
            line = next(row for row in rows if "AUTO-001" in row)
            self.assertEqual(line[head.index("Peso kg")], 25340)
            self.assertEqual(line[head.index("Importe viaje")], 506.8)  # 25.34 t × 20 €/t

    def test_closed_month_excel_keeps_the_weight(self):
        with connect(self.database) as db:
            order = self.trip(db, rate_basis="loading_t", rate=20)
            db.execute("UPDATE orders SET bill_weight_kg=25340 WHERE id=?", (order,))
            pay.close_month(db, {"month": "2030-01", "driver_id": self.driver})
            closed = pay.month_state(db, {"month": "2030-01"})["settlements"][0]["lines"][0]
            self.assertEqual((closed["weight_kg"], closed["basis"], closed["estimated"], closed["from_tariff"]),
                             (25340, "loading_t", False, False))
            rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Firma Uno SL"})[1]).values())[0]
            head = next(row for row in rows if "Peso kg" in row)
            line = next(row for row in rows if "AUTO-001" in row)
            self.assertEqual(line[head.index("Peso kg")], 25340)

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

if __name__ == "__main__":
    unittest.main()
