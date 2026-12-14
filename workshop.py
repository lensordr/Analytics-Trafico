"""Workshop jobs: the hours the mechanics work on a tractor or a trailer, and what they did.

The workshop account (role "service") writes the jobs: day, vehicle, mechanic, hours, work done. The office then
decides who pays each job:
  ours    our own cost (our tractors, the trailers, anything we do not charge)
  driver  charged to an autónomo: hours × the workshop rate, taken off that driver's pay of a month (Billing › Pay)
Nothing is charged before the office confirms it. A charged job is locked once the driver's month is closed in Pay;
undoing that close frees it again. The mechanics' hours per month (to pay them) count every job, charged or not.
"""
import re
from datetime import date, datetime

from carriers import firm_names
from common import identity, item, text
from planner import UTC, number, stamp

CHARGES = ("", "ours", "driver")
RATE_KEY = "workshop_rate"


def _ro(data):
    return data.get("lang") == "ro"


def _job(db, value):
    row = db.execute("SELECT * FROM workshop_jobs WHERE id=?", (identity(value),)).fetchone()
    if row is None:
        raise ValueError("This job no longer exists. Refresh and try again.")
    return {key.lower(): row[key] for key in row.keys()}


def _month(value, label="Pay month"):
    value = str(value or "").strip()[:7]
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise ValueError(f"{label}: choose a month.")
    return value


def rate(db):
    row = db.execute("SELECT value FROM settings WHERE key=?", (RATE_KEY,)).fetchone()
    try:
        return float(row["value"]) if row and row["value"] else None
    except ValueError:
        return None


def save_rate(db, data):
    value = number(data, "rate", None, 0.01, 1000)
    db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (RATE_KEY, f"{value:g}"))
    return {"message": f"Workshop rate: {value:g} € per hour (used for the jobs you confirm from now on)."}


# ---------------------------------------------------------------- mechanics (kept by the office)
def save_mechanic(db, data):
    name = text(data, "name", True, 100)
    current = db.execute("SELECT * FROM workshop_mechanics WHERE id=?", (identity(data["id"]),)).fetchone() if data.get("id") else None
    same = db.execute("SELECT id FROM workshop_mechanics WHERE name=? COLLATE NOCASE AND id!=?",
                      (name, current["id"] if current else 0)).fetchone()
    if same:
        raise ValueError(f"{name} is already on the list.")
    active = 1 if data.get("active", True) else 0
    if current:
        db.execute("UPDATE workshop_mechanics SET name=?, active=? WHERE id=?", (name, active, current["id"]))
        return {"id": current["id"], "message": f"{name} saved."}
    cursor = db.execute("INSERT INTO workshop_mechanics (name, active) VALUES (?, ?)", (name, active))
    return {"id": cursor.lastrowid, "message": f"{name} added."}


# ---------------------------------------------------------------- jobs (written by the workshop or the office)
def _vehicle(db, data, ro):
    kind = data.get("vehicle_kind")
    if kind == "truck":
        truck = item(db, "trucks", data.get("vehicle_id"))
        return {"vehicle_kind": "truck", "truck_id": truck["id"], "trailer_id": None, "plate": truck["plate"]}
    if kind == "trailer":
        trailer = item(db, "trailers", data.get("vehicle_id"))
        return {"vehicle_kind": "trailer", "truck_id": None, "trailer_id": trailer["id"], "plate": trailer["plate"]}
    raise ValueError("Alege camionul sau remorca." if ro else "Choose the tractor or the trailer.")


def save_job(db, data, user="", office=False):
    """Create or change a job. The workshop can change its jobs only while the office has not confirmed them."""
    ro = _ro(data)
    current = _job(db, data["id"]) if data.get("id") else None
    if current and current["settlement_id"]:
        raise ValueError("Lucrarea e deja scăzută într-o plată închisă." if ro else
                         "This job is in a closed pay month: undo that close in Billing › Pay first.")
    if current and current["charge"] and not office:
        raise ValueError("Biroul a confirmat deja lucrarea: cere biroului s-o modifice." if ro else
                         "The office already confirmed this job.")
    try:
        day = date.fromisoformat(str(data.get("day") or "")[:10])
    except ValueError:
        raise ValueError("Alege data." if ro else "Choose the day.") from None
    if (day - datetime.now(UTC).date()).days > 1:
        raise ValueError("Data nu poate fi în viitor." if ro else "The day cannot be in the future.")
    mechanic = db.execute("SELECT * FROM workshop_mechanics WHERE id=?", (identity(data.get("mechanic_id")),)).fetchone() \
        if data.get("mechanic_id") not in (None, "", 0, "0") else None
    if mechanic is None:
        raise ValueError("Alege mecanicul." if ro else "Choose the mechanic.")
    try:
        hours = float(str(data.get("hours", "")).replace(",", "."))
    except ValueError:
        hours = 0
    if not 0.25 <= hours <= 24 or abs(hours * 4 - round(hours * 4)) > 1e-9:
        raise ValueError("Orele: între 0,25 și 24 (sferturi de oră)." if ro else "Hours: from 0.25 to 24, in quarter hours.")
    work = str(data.get("work") or "").strip()
    if not work or len(work) > 2000:
        raise ValueError("Scrie ce s-a reparat sau schimbat (maxim 2000 de caractere)." if ro else
                         "Write what was repaired or changed (maximum 2000 characters).")
    values = {**_vehicle(db, data, ro), "day": day.isoformat(), "mechanic_id": mechanic["id"], "hours": round(hours, 2),
              "work": work, "updated_at": stamp(datetime.now(UTC)), "updated_by": user}
    if current:
        if current["charge"] == "driver":
            values["amount"] = round(values["hours"] * current["rate"], 2)  # the office changed the hours
        db.execute("UPDATE workshop_jobs SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?",
                   (*values.values(), current["id"]))
        return {"id": current["id"], "message": "Lucrare salvată." if ro else "Job saved."}
    values.update(created_at=values["updated_at"], created_by=user)
    cursor = db.execute("INSERT INTO workshop_jobs (" + ",".join(values) + ") VALUES (" + ",".join("?" for _ in values) + ")",
                        tuple(values.values()))
    return {"id": cursor.lastrowid, "message": "Lucrare salvată." if ro else "Job saved."}


def delete_job(db, data, office=False):
    ro = _ro(data)
    job = _job(db, data.get("id"))
    if job["settlement_id"]:
        raise ValueError("Lucrarea e deja scăzută într-o plată închisă." if ro else
                         "This job is in a closed pay month: undo that close in Billing › Pay first.")
    if job["charge"] and not office:
        raise ValueError("Biroul a confirmat deja lucrarea: cere biroului s-o șteargă." if ro else
                         "The office already confirmed this job.")
    db.execute("DELETE FROM workshop_jobs WHERE id=?", (job["id"],))
    return {"message": "Lucrare ștearsă." if ro else "Job deleted."}


def review_job(db, data, user=""):
    """The office decides who pays: ours, charged to an autónomo (hours × rate, in a pay month), or back to pending."""
    job = _job(db, data.get("id"))
    if job["settlement_id"]:
        raise ValueError("This job is in a closed pay month: undo that close in Billing › Pay first.")
    charge = data.get("charge") or ""
    if charge not in CHARGES:
        raise ValueError("Choose who pays.")
    now = stamp(datetime.now(UTC))
    if charge == "":
        db.execute("UPDATE workshop_jobs SET charge='', driver_id=NULL, rate=NULL, amount=NULL, pay_month=NULL, "
                   "reviewed_at=NULL, reviewed_by='' WHERE id=?", (job["id"],))
        return {"message": f"{job['plate']}: back to waiting for the office."}
    if charge == "ours":
        db.execute("UPDATE workshop_jobs SET charge='ours', driver_id=NULL, rate=NULL, amount=NULL, pay_month=NULL, "
                   "reviewed_at=?, reviewed_by=? WHERE id=?", (now, user, job["id"]))
        return {"message": f"{job['plate']} · {job['day']}: our cost, not charged."}
    driver = item(db, "drivers", data.get("driver_id"))
    if (firm_names(db).get(driver["id"]) or "MalcomTrans").strip().lower() in ("", "malcomtrans", "malcom trans"):
        raise ValueError(f"{driver['name']} is a MalcomTrans driver: only autónomos are charged.")
    hourly = number(data, "rate", None, 0.01, 1000)
    month = _month(data.get("pay_month"))
    closed = db.execute("SELECT 1 FROM pay_settlements WHERE driver_id=? AND month=? AND status='Closed'",
                        (driver["id"], month)).fetchone()
    if closed:
        raise ValueError(f"{driver['name']}'s pay of {month} is already closed: choose a later month "
                         "(or undo that close in Billing › Pay).")
    amount = round(job["hours"] * hourly, 2)
    db.execute("UPDATE workshop_jobs SET charge='driver', driver_id=?, rate=?, amount=?, pay_month=?, reviewed_at=?, "
               "reviewed_by=? WHERE id=?", (driver["id"], hourly, amount, month, now, user, job["id"]))
    return {"message": f"{job['plate']} · {job['day']}: {amount:.2f} € taken off {driver['name']}'s pay of {month}."}


# ---------------------------------------------------------------- what the pages and Pay read
def _rows(db, sql, params=()):
    return [{key.lower(): row[key] for key in row.keys()} for row in db.execute(sql, params)]


def vehicles(db):
    """Every tractor and trailer in use (also the autónomos' tractors): the plates the workshop chooses from."""
    drivers = {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM drivers")}
    trucks = [{"kind": "truck", "id": t["id"], "plate": t["plate"], "own": bool(t["own_fleet"]),
               "driver_id": t["driver_id"], "driver": drivers.get(t["driver_id"], "")}
              for t in _rows(db, "SELECT id, plate, own_fleet, driver_id FROM trucks WHERE archived_at IS NULL ORDER BY plate")]
    trailers = [{"kind": "trailer", "id": t["id"], "plate": t["plate"]}
                for t in _rows(db, "SELECT id, plate FROM trailers WHERE archived_at IS NULL AND active=1 ORDER BY plate")]
    return trucks + trailers


def workshop_state(db, office):
    """Jobs of the last 13 months plus any not yet settled; the workshop does not see who pays or the amounts."""
    since = date.today().replace(day=1)
    since = since.replace(year=since.year - 1).isoformat()
    jobs = _rows(db, "SELECT * FROM workshop_jobs WHERE day>=? OR settlement_id IS NULL ORDER BY day DESC, id DESC", (since,))
    mechanics = _rows(db, "SELECT id, name, active FROM workshop_mechanics ORDER BY name COLLATE NOCASE")
    if not office:
        hidden = ("driver_id", "rate", "amount", "pay_month", "settlement_id", "reviewed_by")
        jobs = [{key: value for key, value in job.items() if key not in hidden} for job in jobs]
        mechanics = [m for m in mechanics if m["active"]]
    return {"jobs": jobs, "mechanics": mechanics, "vehicles": vehicles(db), **({"rate": rate(db)} if office else {})}


def pay_jobs(db, month):
    """Confirmed charges of a pay month not yet in a closed record: {driver_id: [job, ...]}."""
    result = {}
    for job in _rows(db, "SELECT id, day, plate, hours, rate, amount, work, driver_id FROM workshop_jobs "
                         "WHERE charge='driver' AND pay_month=? AND settlement_id IS NULL ORDER BY day, id", (month,)):
        result.setdefault(job["driver_id"], []).append(job)
    return result
