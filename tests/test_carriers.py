"""Company data of the carriers (carriers table), linked to the drivers by the carrier name only."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from carriers import carrier_rows, delete_carrier, save_carrier
from storage import connect, initialize


class CarrierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            self.driver = app.save_master(db, "drivers", {"name": "Test Driver", "carrier": "Test Carrier"})

    def test_saved_cleaned_and_unique(self):
        with connect(self.database) as db:
            first = save_carrier(db, {"name": "Test Carrier", "kind": "Empresa", "nif": "b-1234 5678",
                                      "iban": "es00 0000", "email": "office@example.com"})
            row = carrier_rows(db)[0]
            self.assertEqual((row["nif"], row["iban"], row["kind"]), ("B12345678", "ES000000", "Empresa"))
            with self.assertRaises(ValueError):  # same name, other letters case
                save_carrier(db, {"name": "test carrier"})
            with self.assertRaises(ValueError):  # same NIF on another carrier
                save_carrier(db, {"name": "Other Carrier", "nif": "B12345678"})
            with self.assertRaises(ValueError):
                save_carrier(db, {"name": "Other Carrier", "kind": "Something"})
            with self.assertRaises(ValueError):
                save_carrier(db, {"name": "Other Carrier", "email": "not-an-email"})
            self.assertEqual(save_carrier(db, {"id": first, "name": "Test Carrier", "nif": "B12345678"}), first)

    def test_removing_company_data_keeps_the_drivers(self):
        with connect(self.database) as db:
            carrier = save_carrier(db, {"name": "Test Carrier", "nif": "B12345678"})
            delete_carrier(db, {"id": carrier})
            self.assertEqual(carrier_rows(db), [])
            self.assertEqual(db.execute("SELECT carrier FROM drivers WHERE id=?", (self.driver,)).fetchone()["carrier"],
                             "Test Carrier")


class CarrierLinkTests(unittest.TestCase):
    """The driver's firm is a carrier row (drivers.carrier_id): a typo in the text cannot move its trips to MalcomTrans."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)

    def test_same_firm_whatever_the_writing(self):
        from carriers import carrier_key
        self.assertEqual(carrier_key("LUSAX STAR S.L"), carrier_key("Lusax Star, S.L."))
        self.assertEqual(carrier_key(" Autonomo  Pérez "), carrier_key("Autónomo Perez"))
        self.assertEqual(carrier_key("GROUPTRANS S. COOP."), carrier_key("Grouptrans"))
        self.assertNotEqual(carrier_key("Cozba"), carrier_key("Cozba Trans"))

    def test_startup_links_drivers_by_their_text_and_keeps_it(self):
        with connect(self.database) as db:
            lusax = save_carrier(db, {"name": "LUSAX STAR, S.L"})
            perez = save_carrier(db, {"name": "Autónomo Pérez"})
            save_carrier(db, {"name": "Twin SL"})
            # Saved before the same-firm check: same firm key as Twin SL, ambiguous, never guessed.
            db.execute("INSERT INTO carriers (name) VALUES ('Twin SA')")
            # Drivers written before the link (as old data): no carrier_id.
            for name, firm in (("A", "LUSAX STAR S.L"), ("B", "autonomo  perez"), ("C", "MalcomTrans"),
                               ("D", "Unknown Firm"), ("E", "Twin")):
                db.execute("INSERT INTO drivers (name, carrier) VALUES (?, ?)", (name, firm))
        initialize(self.database)
        with connect(self.database) as db:
            got = {r["name"]: (r["carrier"], r["carrier_id"]) for r in db.execute("SELECT name, carrier, carrier_id FROM drivers")}
        self.assertEqual(got, {"A": ("LUSAX STAR S.L", lusax), "B": ("autonomo  perez", perez), "C": ("MalcomTrans", None),
                               "D": ("Unknown Firm", None), "E": ("Twin", None)})

    def test_driver_form_picks_the_carrier(self):
        with connect(self.database) as db:
            perez = save_carrier(db, {"name": "Autónomo Pérez"})
            picked = app.save_master(db, "drivers", {"name": "P", "carrier_id": str(perez), "carrier": "whatever"})
            own = app.save_master(db, "drivers", {"name": "O", "carrier_id": "own", "carrier": "MalcomTrans"})
            typed = app.save_master(db, "drivers", {"name": "T", "carrier": "Autonomo Perez"})  # old form / import
            kept = app.save_master(db, "drivers", {"name": "K", "carrier_id": "keep", "carrier": "Not Saved Yet"})
            row = lambda i: tuple(db.execute("SELECT carrier, carrier_id FROM drivers WHERE id=?", (i,)).fetchone()[k]
                                  for k in ("carrier", "carrier_id"))
            self.assertEqual(row(picked), ("Autónomo Pérez", perez))
            self.assertEqual(row(own), ("MalcomTrans", None))
            self.assertEqual(row(typed), ("Autonomo Perez", perez))
            self.assertEqual(row(kept), ("Not Saved Yet", None))
            with self.assertRaises(ValueError):
                app.save_master(db, "drivers", {"name": "X", "carrier_id": "999"})
            # Renaming the carrier renames its drivers' text; removing it unlinks them (text kept).
            save_carrier(db, {"id": perez, "name": "Pérez Transportes"})
            self.assertEqual(row(picked), ("Pérez Transportes", perez))
            with self.assertRaises(ValueError):  # the same firm written another way is not a second carrier
                save_carrier(db, {"name": "PEREZ TRANSPORTES S.L."})
            delete_carrier(db, {"id": perez})
            self.assertEqual(row(picked), ("Pérez Transportes", None))

    def test_pay_and_issuer_follow_the_linked_carrier(self):
        import billing
        import pay
        from carriers import firm_names
        with connect(self.database) as db:
            perez = save_carrier(db, {"name": "Autónomo Pérez"})
            driver = app.save_master(db, "drivers", {"name": "P", "carrier_id": str(perez)})
            own = app.save_master(db, "drivers", {"name": "O", "carrier_id": "own", "carrier": "MalcomTrans"})
            db.execute("UPDATE drivers SET carrier='Autonomo Peres' WHERE id=?", (driver,))  # a typo in the text
            self.assertEqual(firm_names(db)[driver], "Autónomo Pérez")
            profiles = pay.profiles(db)
            self.assertNotEqual(profiles[driver]["pay_type"], "employee")
            self.assertEqual(profiles[own]["pay_type"], "employee")
        issuers = [{"id": 1, "own": 1, "carrier": "MalcomTrans"}, {"id": 2, "own": 0, "carrier": "LUSAX STAR, S.L"}]
        self.assertEqual(billing._issuer_for("Lusax Star S.L", issuers)["id"], 2)
        self.assertEqual(billing._issuer_for("Other", issuers)["id"], 1)
        self.assertEqual(billing._issuer_for("", issuers)["id"], 1)


if __name__ == "__main__":
    unittest.main()
