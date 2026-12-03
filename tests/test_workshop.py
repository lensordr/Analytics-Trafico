"""Workshop jobs: written by the workshop, confirmed by the office, taken off an autónomo's pay, locked when closed."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import pay
import workshop
from storage import connect, initialize

DAY = "2025-01-10"  # a job day in the past (a job cannot be in the future)


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        here = patch.object(app.routing, "api_key", return_value="")  # no live HERE calls
        here.start()
        self.addCleanup(here.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            self.trailer = app.save_master(db, "trailers", {"plate": "TR-001"})
            self.own_driver = app.save_master(db, "drivers", {"name": "Own Driver", "carrier": "MalcomTrans"})
            self.autonomo = app.save_master(db, "drivers", {"name": "Auto Driver", "carrier": "Test Carrier"})
            place = lambda name, city, lat, lon: app.save_master(db, "locations", {
                "company": name, "city": city, "postal_code": "08001", "country": "Spain", "lat": lat, "lon": lon})
            self.client, self.a = place("Client", "Barcelona", 41.38, 2.17), place("A", "Manresa", 41.72, 1.82)
            self.truck = app.save_master(db, "trucks", {"plate": "AUTO-001", "trailer": "TR-001", "driver_id": self.autonomo,
                                                        "operation": "National", "location_id": self.a,
                                                        "available_from": "2030-01-07T08:00"})
            self.mechanic = workshop.save_mechanic(db, {"name": "Test Mechanic"})["id"]

    def job(self, db, **extra):
        data = {"day": DAY, "vehicle_kind": "truck", "vehicle_id": self.truck, "mechanic_id": self.mechanic,
                "hours": 2.5, "work": "Brake pads changed", **extra}
        return workshop.save_job(db, data, "service")["id"]

    def trip(self, db):
        """A trip of the autónomo in January 2030 at 1,000 € (so that month has a pay to take the charge off)."""
        return app.create_order(db, {
            "truck_id": self.truck, "driver_id": self.autonomo, "trailer": "TR-001", "loading_id": self.a,
            "unloading_id": self.client, "pickup_at": "2030-01-07T08:00", "route_mode": "manual", "timing": "manual",
            "distance_km": 60, "driving_hours": 1, "loading_hours": 1, "unloading_hours": 1, "clock": {},
            "clock_confirmed": False, "unloading_arrive_at": "2030-01-07T15:00", "client_id": self.client,
            "rate_basis": "trip", "rate": 1000})

    def charge(self, db, job, month, rate=40, driver=None):
        return workshop.review_job(db, {"id": job, "charge": "driver", "driver_id": driver or self.autonomo, "rate": rate,
                                        "pay_month": month}, "office")

    def group(self, db, month):
        return next((g for g in pay.month_state(db, {"month": month})["drivers"] if g["driver_id"] == self.autonomo), None)

    def test_the_workshop_writes_jobs_with_checks(self):
        with connect(self.database) as db:
            job = self.job(db)
            row = db.execute("SELECT * FROM workshop_jobs WHERE id=?", (job,)).fetchone()
            self.assertEqual((row["plate"], row["hours"], row["charge"]), ("AUTO-001", 2.5, ""))
            trailer_job = self.job(db, vehicle_kind="trailer", vehicle_id=self.trailer)
            self.assertEqual(db.execute("SELECT plate FROM workshop_jobs WHERE id=?", (trailer_job,)).fetchone()["plate"], "TR-001")
            for bad in ({"hours": 0}, {"hours": 1.1}, {"hours": 25}, {"work": ""}, {"mechanic_id": None},
                        {"vehicle_kind": "boat"}, {"day": "2999-01-01"}):
                with self.assertRaises(ValueError, msg=bad):
                    self.job(db, **bad)
            # The workshop does not see who pays or the amounts.
            seen = workshop.workshop_state(db, office=False)["jobs"][0]
            self.assertNotIn("amount", seen)
            self.assertNotIn("driver_id", seen)

    def test_charged_job_is_taken_off_the_autonomo_pay_and_locked_when_closed(self):
        with connect(self.database) as db:
            self.trip(db)
            before = self.group(db, "2030-01")["pay"]
            job = self.job(db)
            with self.assertRaises(ValueError):  # only autónomos are charged
                self.charge(db, job, "2030-01", driver=self.own_driver)
            self.charge(db, job, "2030-01")
            self.assertEqual(db.execute("SELECT amount FROM workshop_jobs WHERE id=?", (job,)).fetchone()["amount"], 100)
            with self.assertRaises(ValueError):  # confirmed: the workshop can no longer change or delete it
                workshop.save_job(db, {"id": job, "day": DAY, "vehicle_kind": "truck", "vehicle_id": self.truck,
                                       "mechanic_id": self.mechanic, "hours": 1, "work": "x"}, "service")
            with self.assertRaises(ValueError):
                workshop.delete_job(db, {"id": job})
            group = self.group(db, "2030-01")
            self.assertEqual((group["workshop_total"], group["pay"]), (100, round(before - 100, 2)))
            self.assertEqual(self.group(db, "2030-02")["workshop_total"], 0)  # only in its own pay month

            closed = pay.close_month(db, {"month": "2030-01", "driver_id": self.autonomo}, "office")["id"]
            self.assertEqual(db.execute("SELECT settlement_id FROM workshop_jobs WHERE id=?", (job,)).fetchone()["settlement_id"], closed)
            record = next(s for s in pay.month_state(db, {"month": "2030-01"})["settlements"] if s["id"] == closed)
            self.assertEqual((record["workshop_total"], record["workshop"][0]["amount"], record["pay"]),
                             (100, 100, round(before - 100, 2)))
            self.assertIsNone(self.group(db, "2030-01"))  # never taken off twice
            for change in (lambda: workshop.review_job(db, {"id": job, "charge": "ours"}),
                           lambda: workshop.delete_job(db, {"id": job}, office=True),
                           lambda: workshop.save_job(db, {"id": job, "day": DAY, "vehicle_kind": "truck",
                                                          "vehicle_id": self.truck, "mechanic_id": self.mechanic,
                                                          "hours": 1, "work": "x"}, "office", office=True)):
                with self.assertRaises(ValueError):
                    change()
            with self.assertRaises(ValueError):  # a closed month cannot get a new charge
                self.charge(db, self.job(db), "2030-01")
            # Undoing the close frees the job again.
            pay.cancel_settlement(db, {"id": closed}, "office")
            self.assertIsNone(db.execute("SELECT settlement_id FROM workshop_jobs WHERE id=?", (job,)).fetchone()["settlement_id"])
            self.assertEqual(self.group(db, "2030-01")["workshop_total"], 100)

    def test_month_without_trips_only_shows_the_charge_and_cannot_be_closed(self):
        with connect(self.database) as db:
            pay.save_profile(db, {"driver_id": self.autonomo, "pay_type": "autonomo_local"})  # 8% + 1,000 € fixed
            self.charge(db, self.job(db), "2025-01")
            group = self.group(db, "2025-01")
            self.assertEqual((group["lines"], group["deducted"], group["pay"]), ([], 0.0, -100))  # no fixed amount added
            with self.assertRaisesRegex(ValueError, "no trip"):
                pay.close_month(db, {"month": "2025-01", "driver_id": self.autonomo})

    def test_our_cost_is_never_charged_and_office_hour_changes_recalculate(self):
        with connect(self.database) as db:
            ours = self.job(db)
            workshop.review_job(db, {"id": ours, "charge": "ours"}, "office")
            self.assertIsNone(self.group(db, "2025-01"))
            charged = self.job(db)
            self.charge(db, charged, "2025-01")
            workshop.save_job(db, {"id": charged, "day": DAY, "vehicle_kind": "truck", "vehicle_id": self.truck,
                                   "mechanic_id": self.mechanic, "hours": 3, "work": "More work"}, "office", office=True)
            self.assertEqual(db.execute("SELECT amount FROM workshop_jobs WHERE id=?", (charged,)).fetchone()["amount"], 120)
            workshop.review_job(db, {"id": charged, "charge": ""})  # back to "to confirm": nothing charged
            self.assertIsNone(self.group(db, "2025-01"))


if __name__ == "__main__":
    unittest.main()
