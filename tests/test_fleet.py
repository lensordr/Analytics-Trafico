"""Result per truck: every cent of the invoices and of the costs is on exactly one tractor or in a named rest."""
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import billing
import expenses
import fleet
import orders
import pay
from storage import connect, initialize
import xlsx


class SplitTests(unittest.TestCase):
    def test_parts_always_add_up(self):
        for total in (0, 1, 100, 10001, -10001, 7):
            for weights in ([1, 1, 1], [0, 0], [49.1, 1341.9], [3, 0, 5.5, 1]):
                self.assertEqual(sum(fleet.split(total, weights)), total)
        self.assertEqual(fleet.split(100, [0, 5]), [0, 100])
        self.assertEqual(fleet.split(30000, [1, 1, 1]), [10000] * 3)

    def test_an_insurance_is_shared_by_days_and_the_months_add_up(self):
        start, end = date(2030, 1, 15), date(2031, 1, 14)
        months = [f"20{30 + (m > 11)}-{m % 12 + 1:02d}" for m in range(13)]
        shares = [fleet.period_share(365000, start, end, month) for month in months]
        self.assertEqual(sum(shares), 365000)
        self.assertEqual((shares[0], shares[1], shares[12]), (17000, 28000, 14000))
        self.assertEqual(sum(fleet.period_share(100001, start, end, month) for month in months), 100001)


class FleetTests(unittest.TestCase):
    def setUp(self):
        for target, name, value in ((app.routing, "api_key", ""), (orders, "now_utc", app.parse_time("2031-01-01T00:00"))):
            p = patch.object(target, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            self.trailer = app.save_master(db, "trailers", {"plate": "TR-001"})
            app.save_master(db, "trailers", {"plate": "TR-002"})
            self.drivers = [app.save_master(db, "drivers", {"name": n, "carrier": "MalcomTrans"}) for n in ("Ana", "Ion")]
            self.a, self.b = (app.save_master(db, "locations", {"company": c, "city": city, "postal_code": "28001", "country": "Spain",
                                                                "lat": 40.4, "lon": -3.7}) for c, city in (("A", "Madrid"), ("B", "Lleida")))
            self.trucks = [app.save_master(db, "trucks", {"plate": p, "trailer": t, "driver_id": d, "operation": "National",
                                                          "location_id": self.a, "available_from": "2030-01-07T08:00"})
                           for p, t, d in (("1111AAA", "TR-001", self.drivers[0]), ("2222BBB (ION)", "TR-002", self.drivers[1]))]
            db.execute("UPDATE trucks SET own_fleet=1")
            db.execute("UPDATE locations SET nif='B123', address='Calle 1'")
            billing.save_issuer(db, {**billing.issuers(db)[0], "name": "Malcom", "nif": "B9", "address": "Calle 1", "city": "C", "iban": ""})

    def trip(self, db, day, truck=0, rate=900):
        order = app.create_order(db, {
            "truck_id": self.trucks[truck], "driver_id": self.drivers[truck], "trailer": f"TR-00{truck + 1}", "loading_id": self.a,
            "unloading_id": self.b, "pickup_at": f"2030-01-{day}T08:00", "route_mode": "manual", "timing": "manual", "distance_km": 0,
            "driving_hours": 0, "loading_hours": 1, "unloading_hours": 1, "clock": {}, "clock_confirmed": False,
            "unloading_arrive_at": f"2030-01-{day}T15:00", "client_id": self.a, "rate_basis": "trip", "rate": rate})
        for seq, hour in ((1, "08"), (2, "15")):
            app.set_stop_status(db, {"order_id": order, "seq": seq, "done_at": f"2030-01-{day}T{hour}:00"})
        return order

    def month(self, db):
        result = fleet.month_result(db, {"month": "2030-01"})
        self.assertEqual((result["check"]["income_gap"], result["check"]["cost_gap"]), (0, 0))
        return result, {t["plate"][:4]: t for t in result["trucks"]}

    def expense(self, db, total, parts, **extra):
        return expenses.save(db, {"supplier": "Taller", "number": str(total), "issue_date": "2030-01-10", "category": "workshop",
                                  "total": total, "parts": parts, **extra})["id"]

    def test_income_by_km_with_a_tractor_change_and_a_rectification(self):
        with connect(self.database) as db:
            first, second = self.trip(db, "08"), self.trip(db, "10", rate=1000)
            # The second trip: 100 km with the first tractor, 300 km with the other one.
            db.execute("UPDATE order_stops SET seq=3, leg_km=300 WHERE order_id=? AND seq=2", (second,))
            db.execute("INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at, handling_hours, leg_km, "
                       "leg_hours, status, done_at, truck_id, driver_id) SELECT order_id, 2, 'Tractor change', location_id, planned_at, "
                       "planned_end_at, 0.5, 100, 1, 'Done', done_at, ?, ? FROM order_stops WHERE order_id=? AND seq=1",
                       (self.trucks[1], self.drivers[1], second))
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["to_invoice"], trucks["2222"]["to_invoice"]), (1150, 750))
            made = billing.create_invoice(db, {"order_ids": [first, second], "issue_date": "2030-02-01", "vat_type": "es21"})
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["income"], trucks["2222"]["income"], trucks["1111"]["to_invoice"]), (1150, 750, 0))
            billing.create_rectification(db, {"invoice_id": made["id"], "kind": "minus", "reason": "x", "issue_date": "2030-02-02",
                                              "lines": [{"concept": "x", "amount": 190}]})
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["income"], trucks["2222"]["income"]), (1035, 675))

    def relay(self, db, rate=1000, basis="trip"):
        """A trip of 100 km with the first tractor and 300 km with the second one."""
        order = self.trip(db, "10", rate=rate)
        db.execute("UPDATE orders SET rate_basis=? WHERE id=?", (basis, order))
        db.execute("UPDATE order_stops SET seq=3, leg_km=300 WHERE order_id=? AND seq=2", (order,))
        db.execute("INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at, handling_hours, leg_km, "
                   "leg_hours, status, done_at, truck_id, driver_id) SELECT order_id, 2, 'Tractor change', location_id, planned_at, "
                   "planned_end_at, 0.5, 100, 1, 'Done', done_at, ?, ? FROM order_stops WHERE order_id=? AND seq=1",
                   (self.trucks[1], self.drivers[1], order))
        return order

    def paid(self, db):
        return {g["driver_id"]: g["lines"][0] for g in pay.month_state(db, {"month": "2030-01"})["drivers"]}

    def test_the_office_splits_the_price_between_the_drivers(self):
        with connect(self.database) as db:
            order, (ana, ion) = self.relay(db), self.drivers
            split = lambda first, second: billing.save_split(db, {"order_id": order, "values": [
                {"order_id": order, "first": 1, "value": first}, {"order_id": order, "first": 2, "value": second}]})
            line = billing.billing_state(db)["pending"][0]["lines"][0]
            self.assertEqual(([p["value"] for p in line["split"]["parts"]], line["split"]["by_hand"]), ([250, 750], False))
            for wrong in ((700, 200), (-1, 1001)):
                with self.assertRaises(ValueError):
                    split(*wrong)
            split(850.5, 149.5)
            lines = self.paid(db)
            self.assertEqual((lines[ana]["amount"], lines[ion]["amount"], lines[ana]["by_hand"]), (850.5, 149.5, True))
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["to_invoice"], trucks["2222"]["to_invoice"]), (850.5, 149.5))
            # The client still pays 1000 and the invoice says nothing of the split, which can still change after it.
            made = billing.create_invoice(db, {"order_ids": [order], "issue_date": "2030-02-01", "vat_type": "es21"})
            invoice = dict(db.execute("SELECT base, lines FROM invoices WHERE id=?", (made["id"],)).fetchone())
            self.assertEqual((invoice["base"], "split" in invoice["lines"]), (1000, False))
            split(0, 1000)
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["income"], trucks["2222"]["income"]), (0, 1000))
            self.assertEqual(dict(db.execute("SELECT base, lines FROM invoices WHERE id=?", (made["id"],)).fetchone()), invoice)
            split(600, 400)
            pay.close_month(db, {"month": "2030-01", "driver_id": ana})
            with self.assertRaisesRegex(ValueError, "closed pay"):
                split(500, 500)
            with self.assertRaisesRegex(ValueError, "closed pay"):
                billing.save_split(db, {"order_id": order, "reset": True})

    def test_a_split_per_tonne_follows_the_weight_and_goes_back_to_km(self):
        with connect(self.database) as db:
            order, (ana, ion) = self.relay(db, rate=30, basis="loading_t"), self.drivers
            billing.save_split(db, {"order_id": order, "values": [{"order_id": order, "first": 1, "value": 26},
                                                                  {"order_id": order, "first": 2, "value": 4}]})
            line = billing.save_line(db, {"order_id": order, "weight_kg": 25000})["line"]
            self.assertEqual((line["split"]["unit"], [p["value"] for p in line["split"]["parts"]]), ("€/t", [26, 4]))
            lines = self.paid(db)
            self.assertEqual((lines[ana]["amount"], lines[ion]["amount"]), (650, 100))
            # The firm's Excel shows the driver's own €/t (open and closed month), not the client's 30.
            db.execute("UPDATE drivers SET carrier='Uno SL', carrier_id=NULL WHERE id=?", (ana,))
            pay.save_profile(db, {"driver_id": ana, "pay_type": "autonomo_int", "pct": 16})
            for closed in (False, True):
                if closed:
                    pay.close_month(db, {"month": "2030-01", "driver_id": ana})
                rows = list(xlsx.read_workbook(pay.export_xlsx(db, {"month": "2030-01", "carrier": "Uno SL"})[1]).values())[0]
                head = next(row for row in rows if "€/t" in row)
                row = next(row for row in rows if "1111AAA" in row)
                self.assertEqual([row[head.index(h)] for h in ("Tn", "€/t", "€/t −16 %", "Total", "Total −16 %", "Nota")],
                                 [25, 26, 21.84, 650, 546, "sin facturar aún · viaje compartido"])
            pay.cancel_settlement(db, {"id": db.execute("SELECT id FROM pay_settlements WHERE status='Closed'").fetchone()[0]})
            billing.save_split(db, {"order_id": order, "reset": True})
            lines = self.paid(db)
            self.assertEqual((lines[ana]["amount"], lines[ion]["amount"], lines[ion]["by_hand"]), (187.5, 562.5, False))

    def test_the_indexacion_follows_the_split(self):
        with connect(self.database) as db:
            order = self.relay(db)
            for driver in self.drivers:
                db.execute("UPDATE drivers SET carrier='Uno SL', carrier_id=NULL WHERE id=?", (driver,))
                pay.save_profile(db, {"driver_id": driver, "pay_type": "autonomo_int", "pct": 16})
            billing.save_split(db, {"order_id": order, "values": [{"order_id": order, "first": 1, "value": 900},
                                                                  {"order_id": order, "first": 2, "value": 100}]})
            billing.create_invoice(db, {"order_ids": [order], "issue_date": "2030-01-31", "vat_type": "es21", "index_pct": 10,
                                        "index_ids": [order]})
            groups = {g["driver_id"]: g for g in pay.month_state(db, {"month": "2030-01"})["drivers"]}
            self.assertEqual([[(r["base"], r["amount"], r["net"]) for r in groups[d]["index"]] for d in self.drivers],
                             [[(900, 90, 75.6)], [(100, 10, 8.4)]])
            self.assertEqual([groups[d]["pay"] for d in self.drivers], [831.6, 92.4])
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["income"], trucks["2222"]["income"]), (990, 110))
            self.assertEqual([trucks[p]["costs"]["carrier_pay"] for p in ("1111", "2222")], [831.6, 92.4])

    def test_a_split_of_an_oc_with_two_routes(self):
        with connect(self.database) as db:
            first, second = self.trip(db, "08", rate=1000), self.trip(db, "09", truck=1)
            db.execute("UPDATE orders SET load_order='77' WHERE id IN (?,?)", (first, second))
            db.execute("UPDATE orders SET rate=NULL, rate_basis='' WHERE id=?", (second,))
            db.execute("UPDATE order_stops SET leg_km=100 WHERE seq=2 AND order_id IN (?,?)", (first, second))
            line = billing.billing_state(db)["pending"][0]["lines"][0]
            self.assertEqual([p["value"] for p in line["split"]["parts"]], [500, 500])
            billing.save_split(db, {"order_id": second, "values": [{"order_id": first, "first": 1, "value": 900},
                                                                   {"order_id": second, "first": 1, "value": 100}]})
            lines = self.paid(db)
            self.assertEqual([lines[d]["amount"] for d in self.drivers], [900, 100])
            billing.create_invoice(db, {"order_ids": [first, second], "issue_date": "2030-02-01", "vat_type": "es21"})
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["income"], trucks["2222"]["income"]), (900, 100))

    def test_manual_invoice_by_plate_and_the_rest_is_named(self):
        with connect(self.database) as db:
            line = {"day": "2030-01-05", "material": "Transporte", "basis": "trip", "rate": 100}
            billing.create_manual_invoice(db, {"client_id": self.a, "issue_date": "2030-01-31", "vat_type": "es21", "lines": [
                {**line, "tractor": "2222-BBB"}, {**line, "tractor": "9999ZZZ", "rate": 50}]})
            result, trucks = self.month(db)
            self.assertEqual((trucks["2222"]["income"], result["other"]["income"]["amount"]), (100, 50))

    def test_costs_by_plate_trailer_days_and_what_is_not_split(self):
        with connect(self.database) as db:
            truck = [f"truck-{t}" for t in self.trucks]
            self.trip(db, "08")
            self.expense(db, 363, [{"who": truck[0], "amount": 150}, {"who": truck[1], "amount": 150}], iva=63, base=300)
            self.expense(db, 40, [{"who": "company", "amount": 40}])
            self.expense(db, 70, [])
            self.expense(db, 31, [{"who": f"trailer-{self.trailer}", "amount": 31}])
            with patch.object(fleet, "datetime", wraps=fleet.datetime) as clock:
                clock.now.return_value = app.parse_time("2030-02-10T00:00")
                clock.combine, clock.min = fleet.datetime.combine, __import__("datetime").datetime.min
                result, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"]["workshop"], trucks["2222"]["costs"]["workshop"]), (150, 150))
            # The trailer: its trip on the 8th and 7 days after it, then nobody's.
            self.assertEqual((trucks["1111"]["costs"]["trailer"], result["other"]["idle"]["amount"]), (8, 23))
            self.assertEqual((result["other"]["company"]["amount"], result["other"]["unsplit"]["amount"]), (40, 70))
            for parts in ([{"who": truck[0], "amount": 99}], [{"who": truck[0], "amount": 50}] * 2, [{"who": "", "amount": 100}]):
                with self.assertRaises(ValueError):
                    self.expense(db, 100, parts)
            with self.assertRaisesRegex(ValueError, "both days"):
                self.expense(db, 100, [], period_from="2030-01-01")

    def test_a_trailers_repair_goes_by_km_and_its_insurance_by_days(self):
        with connect(self.database) as db:
            orders_ = [self.trip(db, "08"), self.trip(db, "10", truck=1)]
            db.execute("UPDATE orders SET trailer_id=?, trailer='TR-001'", (self.trailer,))
            for order, km in zip(orders_, (100, 300)):
                db.execute("UPDATE order_stops SET leg_km=? WHERE order_id=? AND seq=2", (km, order))
            part = [{"who": f"trailer-{self.trailer}", "amount": 40}]
            self.expense(db, 40, part)
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"]["trailer"], trucks["2222"]["costs"]["trailer"]), (10, 30))
            db.execute("UPDATE expenses SET category='insurance'")
            _, trucks = self.month(db)
            self.assertNotEqual((trucks["1111"]["costs"].get("trailer"), trucks["2222"]["costs"].get("trailer")), (10, 30))

    def test_a_trip_not_delivered_moves_no_trailer_costs(self):
        with connect(self.database) as db:
            self.trip(db, "08")
            other = self.trip(db, "10", truck=1)
            db.execute("UPDATE orders SET trailer_id=?, trailer='TR-001'", (self.trailer,))
            self.expense(db, 31, [{"who": f"trailer-{self.trailer}", "amount": 31}], category="insurance")
            with patch.object(fleet, "datetime", wraps=fleet.datetime) as clock:
                clock.now.return_value = app.parse_time("2030-02-10T00:00")
                clock.combine, clock.min = fleet.datetime.combine, __import__("datetime").datetime.min
                self.assertEqual(self.month(db)[1]["2222"]["costs"]["trailer"], 8)  # the 10th and 7 days after it
                app.set_stop_status(db, {"order_id": other, "seq": 2, "done": False})
                result, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"]["trailer"], result["other"]["idle"]["amount"]), (8, 23))
            self.assertFalse((trucks.get("2222") or {"costs": {}})["costs"].get("trailer"))

    def test_the_trend_has_the_same_numbers_as_each_month(self):
        with connect(self.database) as db:
            self.trip(db, "08")
            months = fleet.trend(db, {"month": "2030-03"})["months"]
            self.assertEqual([m["month"] for m in months], ["2030-01", "2030-02", "2030-03"])
            truck = self.month(db)[1]["1111"]
            self.assertEqual((months[0]["trucks"][0]["income"], months[0]["trucks"][0]["cost"]), (900, truck["cost"]))

    def test_driver_and_social_security_from_their_month(self):
        with connect(self.database) as db:
            self.trip(db, "08")
            fleet.save_social(db, {"driver_id": self.drivers[0], "month": "2029-06", "amount": 500})
            fleet.save_social(db, {"driver_id": self.drivers[0], "month": "2030-01", "amount": 600})
            fleet.save_social(db, {"driver_id": self.drivers[0], "month": "2030-02", "amount": 700})
            result, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"]["driver"], trucks["1111"]["costs"]["social"]), (144, 600))
            # Not closed in Driver pay: January's trip must not be a cost of February again.
            later = fleet.month_result(db, {"month": "2030-02"})
            self.assertEqual([t["costs"] for t in later["trucks"]], [{"social": 700}])
            self.assertEqual(result["staff"], [{"driver_id": self.drivers[0], "name": "Ana", "amount": 600}])

    def test_an_autonomos_invoice_is_not_counted_twice(self):
        with connect(self.database) as db:
            db.execute("INSERT INTO pay_profiles (driver_id, pay_type, pct, monthly_fixed) VALUES (?,'autonomo_local',8,100)",
                       (self.drivers[0],))
            self.trip(db, "08")
            self.expense(db, 728, [], category="carriers")
            result, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["cost"], trucks["1111"]["result_all"]), (728, 172))
            self.assertEqual((result["other"]["carriers"]["amount"], result["check"]["costs"]), (728, 728))


if __name__ == "__main__":
    unittest.main()
