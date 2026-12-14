"""Carriers (autónomos and transport companies that drive for us): their company data.

A driver is linked to its carrier row by drivers.carrier_id; drivers.carrier keeps the name as text (set to the
carrier's name when linked) for display and for old drivers not linked yet. MalcomTrans itself is not a carrier row:
its drivers have no carrier_id and "MalcomTrans" as text. Pay, issuer and workshop charges read the driver's firm
from firm_names(): the linked carrier's name, else the text.
"""
import re
import unicodedata

from common import identity, text

KINDS = ("Autónomo", "Empresa")
FIELDS = (("legal_name", 200), ("nif", 30), ("email", 200), ("phone", 60), ("contact_name", 200), ("address", 300),
          ("postal_code", 20), ("city", 100), ("province", 100), ("country", 60), ("iban", 42), ("notes", 2000))
LEGAL_SUFFIXES = {"sl", "slu", "sll", "sa", "sau", "srl", "sccl", "scoop", "coop", "s"}


def carrier_key(name):
    """A firm name to compare: no case, accents, punctuation or spaces, no legal form at the end
    ("LUSAX STAR S.L" = "Lusax Star, S.L." = "lusax star")."""
    plain = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().casefold().replace(".", "")
    words = re.sub(r"[^a-z0-9]+", " ", plain).split()
    core = list(words)
    while len(core) > 1 and core[-1] in LEGAL_SUFFIXES:
        core.pop()
    return "".join(core)


def match_carrier(db, name):
    """The id of the one carrier whose name is the same firm as `name` (carrier_key), else None."""
    key = carrier_key(name)
    found = [row["id"] for row in db.execute("SELECT id, name FROM carriers") if key and carrier_key(row["name"]) == key]
    return found[0] if len(found) == 1 else None


def link_drivers(db):
    """Link every driver without carrier_id to the carrier its text names (one match only). The text is not changed.
    Returns [(driver_id, carrier_id)] of the drivers linked now."""
    linked = []
    for driver in db.execute("SELECT id, carrier FROM drivers WHERE carrier_id IS NULL").fetchall():
        carrier_id = match_carrier(db, driver["carrier"])
        if carrier_id:
            db.execute("UPDATE drivers SET carrier_id=? WHERE id=? AND carrier_id IS NULL", (carrier_id, driver["id"]))
            linked.append((driver["id"], carrier_id))
    return linked


def firm_names(db):
    """{driver_id: firm}: the name of the linked carrier, else the text written on the driver (trimmed)."""
    names = {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM carriers")}
    return {row["id"]: names.get(row["carrier_id"]) or (row["carrier"] or "").strip()
            for row in db.execute("SELECT id, carrier, carrier_id FROM drivers")}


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
    same_name = next((row for row in db.execute("SELECT id, name FROM carriers WHERE id!=?", (current["id"] if current else 0,))
                      if carrier_key(row["name"]) == carrier_key(name)), None)
    if same_name:
        raise ValueError(f"{name} already has its company data ({same_name['name']}). Edit that one.")
    if values["nif"]:
        same_nif = db.execute("SELECT name FROM carriers WHERE nif=? AND id!=?",
                              (values["nif"], current["id"] if current else 0)).fetchone()
        if same_nif:
            raise ValueError(f"NIF/CIF {values['nif']} is already saved for {same_nif['name']}.")
    if current:
        db.execute("UPDATE carriers SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?",
                   (*values.values(), current["id"]))
        # Renamed: its drivers show the new name.
        db.execute("UPDATE drivers SET carrier=? WHERE carrier_id=?", (name, current["id"]))
        link_drivers(db)
        return current["id"]
    carrier_id = db.execute("INSERT INTO carriers (" + ",".join(values) + ") VALUES (" + ",".join("?" for _ in values) + ")",
                            tuple(values.values())).lastrowid
    link_drivers(db)  # drivers already written with this name
    return carrier_id


def delete_carrier(db, data):
    """Remove only the saved company data (drivers keep their carrier name, no longer linked)."""
    carrier = _carrier(db, data.get("id"))
    db.execute("UPDATE drivers SET carrier_id=NULL WHERE carrier_id=?", (carrier["id"],))
    db.execute("DELETE FROM carriers WHERE id=?", (carrier["id"],))
    return {"message": f"Company data of {carrier['name']} removed. Its drivers are not changed."}
