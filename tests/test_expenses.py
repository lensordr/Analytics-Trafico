"""Invoices to pay (gastos): status by date, duplicates, files and their copy to the office PC."""
import base64
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import billing
import expenses
import sync_photos
from storage import connect, initialize

PDF = b"%PDF-1.4 test"


def url(body, kind="application/pdf"):
    return f"data:{kind};base64,{base64.b64encode(body).decode()}"


class ExpenseTests(unittest.TestCase):
    def setUp(self):
        today = patch.object(billing, "today_iso", return_value="2030-03-10")
        today.start()
        self.addCleanup(today.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.database = self.folder / "test.sqlite3"
        initialize(self.database)

    def add(self, db, **extra):
        return expenses.save(db, {"supplier": "Gasóleos Test S.L.", "number": "F-12/30", "issue_date": "2030-03-01",
                                  "due_date": "2030-03-20", "category": "fuel", "base": "100", "iva_pct": "21", "iva": "21",
                                  "total": "121", **extra}, "ana")["id"]

    def get(self, db, expense):
        return next(e for e in expenses.state(db)["expenses"] if e["id"] == expense)

    def test_status_follows_the_date_and_paid_keeps_its_day(self):
        with connect(self.database) as db:
            expense = self.add(db)
            self.assertEqual(self.get(db, expense)["pay_state"], "Pending")
            expenses.set_status(db, {"id": expense, "due": "2030-03-09"})
            self.assertEqual(self.get(db, expense)["pay_state"], "Expired")
            expenses.set_status(db, {"id": expense, "state": "Paid"}, "ana")
            paid = self.get(db, expense)
            self.assertEqual((paid["pay_state"], paid["paid_on"], paid["pay_by"]), ("Paid", "2030-03-10", "ana"))
            expenses.set_status(db, {"id": expense, "paid_on": "2030-03-08"})
            self.assertEqual(self.get(db, expense)["paid_on"], "2030-03-08")
            self.add(db, id=expense, notes="checked")  # editing the data keeps it paid
            self.assertEqual((self.get(db, expense)["pay_state"], self.get(db, expense)["notes"]), ("Paid", "checked"))
            expenses.set_status(db, {"id": expense, "state": "Pending"})
            self.assertEqual((self.get(db, expense)["pay_state"], self.get(db, expense)["paid_on"]), ("Pending", None))
            for bad in ({"state": "Charged"}, {"due": "2030-02-01"}, {"paid_on": "2030-03-08"}, {}):
                with self.assertRaises(ValueError):
                    expenses.set_status(db, {"id": expense, **bad})

    def test_the_same_invoice_twice_is_refused(self):
        with connect(self.database) as db:
            self.add(db)
            with self.assertRaisesRegex(ValueError, "already saved"):
                self.add(db, supplier="GASOLEOS TEST SL", number="f 12 30")
            other = self.add(db, supplier="gasoleos test", number="F-13/30")
            self.assertEqual(self.get(db, other)["supplier"], "Gasóleos Test S.L.")  # one spelling per supplier
            self.add(db, duplicate_ok=True)
            self.add(db, supplier="Other supplier")
            for bad in ({"supplier": " "}, {"total": ""}, {"total": "0"}, {"issue_date": ""}, {"due_date": "2030-02-01"},
                        {"category": "x"}):
                with self.assertRaises(ValueError):
                    self.add(db, **{"number": "new", **bad})

    def test_files_open_and_are_copied_once(self):
        with connect(self.database) as db:
            expense = self.add(db)
            expenses.add_file(db, {"id": expense, "name": "factura.pdf", "file": url(PDF)})
            expenses.add_file(db, {"id": expense, "name": "foto", "file": url(b"\xff\xd8\xff..", "image/jpeg")})
            for bad in (url(b"<html>"), "", url(PDF + b"0" * expenses.MAX_FILE)):
                with self.assertRaises(ValueError):
                    expenses.add_file(db, {"id": expense, "name": "x", "file": bad})
            files = self.get(db, expense)["files"]
            self.assertEqual([f["kind"] for f in files], ["pdf", "jpg"])
            self.assertEqual(expenses.read_file(db, files[0]["id"])[1:], ("application/pdf", PDF))
        log = []
        self.assertEqual(sync_photos.sync_expenses(self.database, self.folder, log.append), 2)
        self.assertEqual(sync_photos.sync_expenses(self.database, self.folder, log.append), 0)
        month = self.folder / "Facturi de plata" / "2030-03 Martie"
        self.assertEqual((month / "2030-03-01 Gasóleos Test S.L · F-12 30.pdf").read_bytes(), PDF)
        with connect(self.database) as db:
            self.assertEqual(expenses.read_file(db, files[0]["id"])[2], PDF)  # still online after the copy
            expenses.delete(db, {"id": expense})
            self.assertEqual(db.execute("SELECT count(*) AS n FROM expense_files").fetchone()["n"], 0)


if __name__ == "__main__":
    unittest.main()
