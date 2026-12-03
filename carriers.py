"""Carriers (autónomos and transport companies that drive for us): their company data.

A carrier is the name written on the drivers (drivers.carrier). This table only adds the company data to that
name; drivers, orders, billing, DeCA and pay keep working from the driver's carrier text exactly as before.
"""
import re

from common import identity, text

KINDS = ("Autónomo", "Empresa")
FIELDS = (("legal_name", 200), ("nif", 30), ("email", 200), ("phone", 60), ("contact_name", 200), ("address", 300),
          ("postal_code", 20), ("city", 100), ("province", 100), ("country", 60), ("iban", 42), ("notes", 2000))


def _carrier(db, value):
    row = db.execute("SELECT * FROM carriers WHERE id=?", (identity(value),)).fetchone()
    if row is None:
        raise ValueError("These company data no longer exist. Refresh and try again.")
    return {key.lower(): row[key] for key in row.keys()}


def carrier_rows(db):
    return [{key.lower(): row[key] for key in row.keys()} for row in db.execute("SELECT * FROM carriers ORDER BY name COLLATE NOCASE")]


def save_carrier(db, data):
    """Create or update the company data of a carrier name (the name itself is the link to the drivers)."""
    name = text(data, "name", True, 200)
    kind = str(data.get("kind") or "").strip()
    if kind and kind not in KINDS:
        raise ValueError("Choose autónomo or empresa.")
    values = {"name": name, "kind": kind}
    for key, limit in FIELDS:
        values[key] = text(data, key, False, limit)
    values["nif"] = values["nif"].upper().replace(" ", "").replace("-", "")
    values["iban"] = values["iban"].upper().replace(" ", "")
    if values["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", values["email"]):
        raise ValueError("Email: check the address.")
    current = _carrier(db, data["id"]) if data.get("id") else None
    same_name = db.execute("SELECT id FROM carriers WHERE name=? COLLATE NOCASE AND id!=?",
                           (name, current["id"] if current else 0)).fetchone()
    if same_name:
        raise ValueError(f"{name} already has its company data. Edit that one.")
    if values["nif"]:
        same_nif = db.execute("SELECT name FROM carriers WHERE nif=? AND id!=?",
                              (values["nif"], current["id"] if current else 0)).fetchone()
        if same_nif:
            raise ValueError(f"NIF/CIF {values['nif']} is already saved for {same_nif['name']}.")
    if current:
        db.execute("UPDATE carriers SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?",
                   (*values.values(), current["id"]))
        return current["id"]
    return db.execute("INSERT INTO carriers (" + ",".join(values) + ") VALUES (" + ",".join("?" for _ in values) + ")",
                      tuple(values.values())).lastrowid


def delete_carrier(db, data):
    """Remove only the saved company data (drivers keep their carrier name)."""
    carrier = _carrier(db, data.get("id"))
    db.execute("DELETE FROM carriers WHERE id=?", (carrier["id"],))
    return {"message": f"Company data of {carrier['name']} removed. Its drivers are not changed."}
