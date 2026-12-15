"""Gastos: the invoices we have to pay (Billing › Payments › To pay).

They arrive by email or WhatsApp: the office types the supplier, number, dates and amounts and attaches the PDF or a
photo. Pending until the payment date, then Expired by itself; Paid by hand, with the day it was paid. The files stay
in the database, so they always open from the app; sync_photos.py also copies them to OneDrive on the office PC.
"""
import base64
import binascii
import re
from datetime import date, datetime

import billing
from carriers import carrier_key
from common import identity, item, text
from planner import UTC, number, stamp

CATEGORIES = {"fuel": "Fuel", "adblue": "AdBlue", "workshop": "Workshop & parts", "tolls": "Tolls", "insurance": "Insurance",
              "leasing": "Leasing & rent", "carriers": "Autónomos & carriers", "fines": "Fines", "other": "Other"}
STATES = ("Pending", "Paid", "Expired")
MAX_FILE = 3_000_000  # one PDF or photo
MAX_FILES = 5
MAX_REQUEST = 4_300_000  # the same file in base64, inside JSON
MIME = {"pdf": "application/pdf", "jpg": "image/jpeg"}


def status(row):
    """Same rule as the invoices to collect: the payment date (else 30 days after the invoice) decides, unless the
    office chose another status."""
    return billing.collection({"issue_date": row["issue_date"], "due_date": row["due_date"], "pay_status": row["pay_status"]})


def _row(db, value):
    row = db.execute("SELECT * FROM expenses WHERE id=?", (identity(value),)).fetchone()
    if row is None:
        raise ValueError("This invoice no longer exists. Refresh and try again.")
    return {key.lower(): row[key] for key in row.keys()}


def _day(value, label, required=False):
    value = str(value or "")[:10]
    if not value and not required:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f"{label}: use the format YYYY-MM-DD.") from None


def _title(row):
    return f"{row['supplier']} {row['number']}".strip()


def cost(row):
    """What the invoice costs us, without IVA (the IRPF kept is still paid, to Hacienda)."""
    return round((row["total"] or 0) + (row["irpf"] or 0) - (row["iva"] or 0), 2)


def parts(db):
    """{expense id: [{truck_id, trailer_id, amount}]}: how each invoice is split (neither id = the company)."""
    found = {}
    for row in db.execute("SELECT expense_id, truck_id, trailer_id, amount FROM expense_parts ORDER BY id"):
        found.setdefault(row["expense_id"], []).append({"truck_id": row["truck_id"], "trailer_id": row["trailer_id"],
                                                        "amount": row["amount"]})
    return found


def _read_parts(db, raw, total):
    """The split typed on the form: every plate once, adding up to the cost exactly. Empty = not split yet."""
    if not isinstance(raw, list) or len(raw) > 100:
        raise ValueError("The split of the invoice is not valid.")
    result, seen = [], set()
    for line in raw:
        kind, _, value = str((line if isinstance(line, dict) else {}).get("who") or "").partition("-")
        if kind not in ("truck", "trailer", "company"):
            raise ValueError("Choose the tractor, the trailer or Company on every line of the split.")
        vehicle = item(db, kind + "s", value)["id"] if kind != "company" else None
        if (kind, vehicle) in seen:
            raise ValueError("The same plate is twice in the split.")
        seen.add((kind, vehicle))
        result.append({"truck_id": vehicle if kind == "truck" else None, "trailer_id": vehicle if kind == "trailer" else None,
                       "amount": billing._money(number(line, "amount", None, -1_000_000, 1_000_000))})
    gap = round(total - sum(p["amount"] for p in result), 2)
    if result and gap:
        raise ValueError(f"The split does not match the invoice: {billing._eur(gap)} of {billing._eur(total)} without IVA "
                         + ("left to split." if (gap > 0) == (total > 0) else "too much."))
    return result


def state(db):
    """Every invoice still to pay and the last 1000 (no file contents)."""
    files, split = {}, parts(db)
    for row in db.execute("SELECT id, expense_id, name, kind FROM expense_files ORDER BY id"):
        files.setdefault(row["expense_id"], []).append({"id": row["id"], "name": row["name"], "kind": row["kind"]})
    found = []
    for row in db.execute("SELECT e.*, t.plate FROM expenses e LEFT JOIN trucks t ON t.id=e.truck_id WHERE e.pay_status<>'Paid' "
                          "OR e.id IN (SELECT id FROM expenses ORDER BY issue_date DESC, id DESC LIMIT 1000) "
                          "ORDER BY e.issue_date DESC, e.id DESC"):
        expense = {key.lower(): row[key] for key in row.keys()}
        found.append({**expense, **status(expense), "files": files.get(expense["id"], []),
                      "cost": cost(expense), "parts": split.get(expense["id"], [])})
    return {"expenses": found, "expense_categories": CATEGORIES}


def _code(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _duplicate(db, values, own_id):
    """The same invoice typed before (it came by email and by WhatsApp): same supplier and number, or without a number
    the same supplier, date and total."""
    supplier, code = carrier_key(values["supplier"]), _code(values["number"])
    for row in db.execute("SELECT id, supplier, number, issue_date, total FROM expenses WHERE id<>?", (own_id or 0,)):
        if carrier_key(row["supplier"]) != supplier:
            continue
        other = _code(row["number"])
        if code == other if code and other else (row["issue_date"], row["total"]) == (values["issue_date"], values["total"]):
            return row
    return None


def save(db, data, user=""):
    """Add an invoice to pay, or change the data of one (its status and files are kept)."""
    current = _row(db, data["id"]) if data.get("id") else None
    supplier = " ".join(text(data, "supplier", True, 200).split())
    if not carrier_key(supplier):
        raise ValueError("Type the supplier's name.")
    if not current:  # the same supplier is always written the same way
        supplier = next((row["supplier"] for row in db.execute("SELECT supplier FROM expenses ORDER BY id DESC").fetchall()
                         if carrier_key(row["supplier"]) == carrier_key(supplier)), supplier)

    def amount(key):
        return None if data.get(key) in (None, "") else billing._money(number(data, key, None, -1_000_000, 1_000_000))

    values = {"supplier": supplier, "number": " ".join(text(data, "number", False, 60).split()),
              "issue_date": _day(data.get("issue_date"), "Invoice date", True),
              "due_date": _day(data.get("due_date"), "Payment date"), "category": data.get("category") or "other",
              "truck_id": item(db, "trucks", data["truck_id"])["id"] if data.get("truck_id") else None,
              "base": amount("base"),
              "iva_pct": None if data.get("iva_pct") in (None, "") else number(data, "iva_pct", None, 0, 30),
              "iva": amount("iva"), "irpf": amount("irpf"), "total": amount("total"), "notes": text(data, "notes", False, 1000)}
    for key in ("period_from", "period_to"):
        if key in data or not current:
            values[key] = _day(data.get(key), "Period")
    period = [values.get(key, current and current[key]) for key in ("period_from", "period_to")]
    if bool(period[0]) != bool(period[1]):
        raise ValueError("Enter both days of the period, from and to (or none).")
    if period[0] and not 0 <= (date.fromisoformat(period[1]) - date.fromisoformat(period[0])).days <= 1830:
        raise ValueError("The period must end after it starts (at most 5 years).")
    if values["category"] not in CATEGORIES:
        raise ValueError("Choose the category.")
    if not values["total"]:
        raise ValueError("Enter the total to pay (negative for an abono).")
    if values["due_date"] and values["due_date"] < values["issue_date"]:
        raise ValueError("The payment date cannot be before the invoice date.")
    split = None
    if "parts" in data:
        split = _read_parts(db, data["parts"], cost(values))
        values["truck_id"] = None  # the split says it now
    elif current and cost(values) != cost(current) and parts(db).get(current["id"]):
        raise ValueError("This invoice is split over several plates: reload the page to change its amounts.")
    if not data.get("duplicate_ok"):
        same = _duplicate(db, values, current and current["id"])
        if same:
            raise ValueError(f"This invoice is already saved: {_title(same)} of {billing._day(same['issue_date'])}, "
                             f"{billing._eur(same['total'])}. Refresh to see it.")
    if current:
        if values["due_date"] != current["due_date"] and current["pay_status"] != "Paid":
            values["pay_status"] = ""  # a new date: the status follows it again
        db.execute("UPDATE expenses SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?",
                   (*values.values(), current["id"]))
        _save_parts(db, current["id"], split)
        return {"id": current["id"], "message": f"{_title(values)} saved."}
    values.update(created_at=stamp(datetime.now(UTC)), created_by=user)
    cursor = db.execute("INSERT INTO expenses (" + ",".join(values) + ") VALUES (" + ",".join("?" * len(values)) + ")",
                        tuple(values.values()))
    _save_parts(db, cursor.lastrowid, split)
    return {"id": cursor.lastrowid, "message": f"{_title(values)} added."}


def _save_parts(db, expense_id, split):
    if split is None:
        return
    db.execute("DELETE FROM expense_parts WHERE expense_id=?", (expense_id,))
    for part in split:
        db.execute("INSERT INTO expense_parts (expense_id, truck_id, trailer_id, amount) VALUES (?,?,?,?)",
                   (expense_id, part["truck_id"], part["trailer_id"], part["amount"]))


def set_status(db, data, user=""):
    """From the list: the status, the payment date or the day it was paid."""
    expense, values = _row(db, data.get("id")), {}
    if "due" in data:
        values["due_date"] = _day(data["due"], "Payment date")
        if values["due_date"] and values["due_date"] < expense["issue_date"]:
            raise ValueError("The payment date cannot be before the invoice date.")
        if expense["pay_status"] != "Paid":
            values["pay_status"] = ""
    if "state" in data:
        if data["state"] not in STATES:
            raise ValueError("Choose Pending, Paid or Expired.")
        automatic = status({**expense, **values, "pay_status": ""})["pay_state"]
        values["pay_status"] = "" if data["state"] == automatic else data["state"]
        values["paid_on"] = (expense["paid_on"] or billing.today_iso()) if data["state"] == "Paid" else None
    if "paid_on" in data:
        if {**expense, **values}["pay_status"] != "Paid":
            raise ValueError("Set it as Paid first.")
        values["paid_on"] = _day(data["paid_on"], "Paid on", True)
    if not values:
        raise ValueError("Nothing to change.")
    values["pay_by"] = user
    db.execute("UPDATE expenses SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), expense["id"]))
    return {"message": f"{_title(expense)}: {status({**expense, **values})['pay_state']}."}


def delete(db, data):
    expense = _row(db, data.get("id"))
    db.execute("DELETE FROM expense_files WHERE expense_id=?", (expense["id"],))
    db.execute("DELETE FROM expense_parts WHERE expense_id=?", (expense["id"],))
    db.execute("DELETE FROM expenses WHERE id=?", (expense["id"],))
    return {"message": f"{_title(expense)} deleted."}


def add_file(db, data):
    """A PDF, or a photo the page has already made a small JPEG (data URL)."""
    expense = _row(db, data.get("id"))
    found = re.fullmatch(r"data:[a-z/]*;base64,([A-Za-z0-9+/=]+)", str(data.get("file") or ""))
    try:
        body = base64.b64decode(found.group(1), validate=True) if found else b""
    except (binascii.Error, ValueError):
        body = b""
    # What the file really is, not what its name says: only these two are ever served back.
    kind = "pdf" if body.startswith(b"%PDF-") else "jpg" if body.startswith(b"\xff\xd8\xff") else None
    if not kind:
        raise ValueError("Attach a PDF or a photo.")
    if len(body) > MAX_FILE:
        raise ValueError("The file is too big (maximum 3 MB).")
    if db.execute("SELECT count(*) AS n FROM expense_files WHERE expense_id=?", (expense["id"],)).fetchone()["n"] >= MAX_FILES:
        raise ValueError(f"At most {MAX_FILES} files on one invoice.")
    name = " ".join(str(data.get("name") or "").split())[:120] or "file"
    db.execute("INSERT INTO expense_files (expense_id, name, kind, bytes, data, created_at) VALUES (?,?,?,?,?,?)",
               (expense["id"], name, kind, len(body), body, stamp(datetime.now(UTC))))
    return {"message": f"{name} attached."}


def delete_file(db, data):
    db.execute("DELETE FROM expense_files WHERE id=?", (identity(data.get("id")),))
    return {"message": "File removed."}


def read_file(db, value):
    """(file name, type, content) to open in the browser."""
    row = db.execute("SELECT id, expense_id, kind, data FROM expense_files WHERE id=?", (identity(value),)).fetchone()
    if row is None:
        raise ValueError("This file no longer exists.")
    return f"gasto-{row['expense_id']}-{row['id']}.{row['kind']}", MIME[row["kind"]], bytes(row["data"])
