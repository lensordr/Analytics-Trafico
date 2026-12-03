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


if __name__ == "__main__":
    unittest.main()
