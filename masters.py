"""Directory: tractors, trailers, drivers and saved locations (save, archive, restore)."""

import json
import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher

from common import item, text
from names import proper_name
from planner import UTC, number, parse_time, stamp
from storage import reserve_id

LOCATION_KINDS = ("Client", "Unloading only", "Warehouse", "Parking", "Other")
# Companies that can give the truck its next load (Parking / unloading-only sites cannot).
LOADING_KINDS = ("Client", "Warehouse", "Other")
CONTACT_RESULTS = ("Had a load", "No load now", "No answer", "Call back later")

ARCHIVE_REASONS = ("Sold", "Scrapped / end of life", "Lease or rental ended",
                   "Transferred to another company", "Added by mistake", "Other")


def find_by_plate(db, table, plate):
    row = db.execute(f"SELECT * FROM {table} WHERE plate=? COLLATE NOCASE", (plate,)).fetchone()
    return dict(row) if row else None


def archived_message(record, label):
    reason = f" ({record['archive_reason']})" if record.get("archive_reason") else ""
    return f"{label} {record['plate']} is archived{reason}. Restore it from the archive instead of adding it again."


def selected_trailer(db, data, create=False):
    """Resolve the trailer of a form. A typed new plate is created only when saving (create=True)."""
    new_plate = text(data, "new_trailer", False, 30).upper()
    if "trailer_id" in data and not data["trailer_id"] and new_plate:
        trailer = find_by_plate(db, "trailers", new_plate)
        if trailer is None:
            if not create:
                return {"id": None, "plate": new_plate, "active": 1, "archived_at": None}
            new_id = reserve_id(db, "trailers")
            db.execute("INSERT INTO trailers (id, plate) VALUES (?, ?)", (new_id, new_plate))
            trailer = {"id": new_id, "plate": new_plate, "notes": "", "active": 1, "archived_at": None}
    elif "trailer_id" in data:
        trailer = item(db, "trailers", data["trailer_id"]) if data["trailer_id"] else None
    else:
        # Compatibility with previously-open forms: only known registrations work.
        plate = text(data, "trailer", False, 30).upper()
        row = db.execute("SELECT * FROM trailers WHERE plate=? COLLATE NOCASE", (plate,)).fetchone() if plate else None
        if plate and row is None:
            raise ValueError("Select a registered trailer. Add it under Trailers first.")
        trailer = dict(row) if row else None
    if trailer and trailer.get("archived_at"):
        raise ValueError(archived_message(trailer, "Trailer"))
    if trailer and not trailer["active"]:
        raise ValueError("This trailer is inactive. Choose an active trailer or leave it unassigned.")
    return trailer


SERVICE_EVERY = 60000
MAX_KM = 5_000_000


def _today():
    from planner import ZONE
    return datetime.now(UTC).astimezone(ZONE).date().isoformat()


def _ro(data):
    """The workshop account sees the maintenance page in Romanian (it sends lang=ro)."""
    return data.get("lang") == "ro"


def _km(data, key, label):
    raw = data.get(key)
    if raw in (None, ""):
        return None
    try:
        value = round(float(str(raw).replace(" ", "")))
    except ValueError:
        raise ValueError(f"{label}: scrie km ca număr." if _ro(data) else f"{label}: write the km as a number.")
    if not 0 <= value <= MAX_KM:
        raise ValueError((f"{label}: între 0 și {MAX_KM:,} km." if _ro(data) else f"{label}: between 0 and {MAX_KM:,} km.").replace(",", "."))
    return value


def _day(data, key="day"):
    day = text(data, key, False, 10) if data.get(key) else _today()
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        raise ValueError("Alege data citirii." if _ro(data) else "Choose the day of the km reading.")
    return day


def km_values(saved, last, odometer, day, every=None, ro=False):
    """Maintenance of one tractor: km of the last oil change and the km now (read at the end of the month, on `day`).
    The next change is the last one + `service_every_km`. A new reading keeps the previous one, so the km per
    month (and the day of the next change) can be estimated from the two."""
    plate = saved.get("plate", "")
    if last is not None and odometer is not None and odometer < last:
        raise ValueError((f"{plate}: km actuali ({odometer:,}) sunt mai mici decât km la ultimul schimb ({last:,})." if ro else
                          f"{plate}: the km now ({odometer:,}) are lower than the km of the last change ({last:,}).").replace(",", "."))
    values = {"last_service_km": last, "odometer_km": odometer,
              "service_every_km": round(every or saved.get("service_every_km") or SERVICE_EVERY)}
    old, old_on = saved.get("odometer_km"), saved.get("odometer_on")
    if odometer is None:
        values.update(odometer_on=None, prev_odometer_km=None, prev_odometer_on=None)
    elif odometer == old and old_on:
        values.update(odometer_on=old_on, prev_odometer_km=saved.get("prev_odometer_km"), prev_odometer_on=saved.get("prev_odometer_on"))
    elif old is not None and old_on and old_on < day and old <= odometer:
        values.update(odometer_on=day, prev_odometer_km=old, prev_odometer_on=old_on)  # a new month: keep the last one
    else:  # first reading, or a correction of the same day
        values.update(odometer_on=day, prev_odometer_km=saved.get("prev_odometer_km") if old_on == day else None,
                      prev_odometer_on=saved.get("prev_odometer_on") if old_on == day else None)
    values["service_due_km"] = last + values["service_every_km"] if last is not None else None
    return values


def service_values(db, data):
    """Maintenance fields of the tractor form. An older open form may not send them: keep what is saved."""
    saved = item(db, "trucks", data["id"]) if data.get("id") else {}
    if "last_service_km" not in data and "odometer_km" not in data:
        return {}
    every = _km(data, "service_every_km", "Change every") or SERVICE_EVERY
    if every < 1000:
        raise ValueError("Change every: at least 1.000 km.")
    return km_values(saved, _km(data, "last_service_km", "Last change at"), _km(data, "odometer_km", "Km now"),
                     _day(data, "odometer_on"), every)


def _update_km(db, truck_id, values):
    db.execute("UPDATE trucks SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), truck_id))


def save_km_list(db, data):
    """The month-end list: for each tractor the km of the last change and the km now, all read on the same day."""
    day = _day(data)
    rows, ro = data.get("items"), _ro(data)
    if not isinstance(rows, list) or not rows:
        raise ValueError("Nimic de salvat." if ro else "Nothing to save.")
    changed = 0
    for row in rows:
        truck = item(db, "trucks", row.get("id"))
        if not truck.get("own_fleet"):
            continue  # an autonomo's tractor: not on the maintenance list
        row = {**row, "lang": data.get("lang")}
        last = _km(row, "last_service_km", f"{truck['plate']} " + ("ultimul schimb" if ro else "last change"))
        odometer = _km(row, "odometer_km", f"{truck['plate']} " + ("km actuali" if ro else "km now"))
        if last == truck.get("last_service_km") and odometer == truck.get("odometer_km"):
            continue
        _update_km(db, truck["id"], km_values(truck, last, odometer, day, ro=ro))
        changed += 1
    if ro:
        return {"message": f"Km salvați pentru {changed} {'tractor' if changed == 1 else 'tractoare'}." if changed else "Nimic schimbat."}
    return {"message": f"Km saved for {changed} tractor{'s' if changed != 1 else ''}." if changed else "Nothing changed."}


def service_done(db, data):
    """The oil change was done at `km`: it becomes the last change (and the km now, if higher)."""
    truck = item(db, "trucks", data.get("id"))
    ro = _ro(data)
    if not truck.get("own_fleet"):
        raise ValueError("Acest tractor nu e pe lista de mentenanță." if ro else "This tractor is not on the maintenance list (not ours).")
    km = _km(data, "km", "Km la schimb" if ro else "Km at the change")
    if km is None:
        raise ValueError("Scrie km la schimb." if ro else "Write the km at the change.")
    day = _day(data)
    odometer = truck.get("odometer_km")
    values = km_values(truck, km, km if odometer is None or km >= odometer else odometer,
                       day if odometer is None or km >= odometer else truck.get("odometer_on") or day, ro=ro)
    _update_km(db, truck["id"], values)
    if ro:
        return {"message": f"Schimbul la {truck['plate']} salvat la {km:,} km. Următorul la {values['service_due_km']:,} km.".replace(",", ".")}
    return {"message": f"Change of {truck['plate']} saved at {km:,} km. Next one at {values['service_due_km']:,} km.".replace(",", ".")}


def set_truck_order(db, data):
    """The order of the tractor rows on Daily planning, top to bottom (ids)."""
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        raise ValueError("Choose the order of the tractors.")
    try:
        ids = [int(value) for value in ids]
    except (TypeError, ValueError):
        raise ValueError("Choose the order of the tractors.") from None
    known = {row["id"] for row in db.execute("SELECT id FROM trucks")}
    if len(set(ids)) != len(ids) or not set(ids) <= known:
        raise ValueError("A tractor in the list no longer exists. Refresh and try again.")
    for position, truck_id in enumerate(ids, start=1):
        db.execute("UPDATE trucks SET plan_order=? WHERE id=?", (position, truck_id))
    return {"message": "Order of the tractors saved."}


def hitch_trailer(db, data):
    """Parked trailers tab: a tractor takes a parked trailer. The trailer it had stays where the new one was parked."""
    trailer = item(db, "trailers", data.get("trailer_id")) if str(data.get("trailer_id") or "").isdigit() else None
    truck = item(db, "trucks", data.get("truck_id")) if str(data.get("truck_id") or "").isdigit() else None
    if not trailer or trailer.get("archived_at") or not trailer.get("active"):
        raise ValueError("Choose a parked trailer.")
    if not truck or truck.get("archived_at") or not truck.get("active"):
        raise ValueError("Choose an active tractor.")
    if truck.get("trailer_id") == trailer["id"]:
        return {"message": f"{trailer['plate']} is already on {truck['plate']}."}
    place = item(db, "locations", trailer["parked_location_id"]) if trailer.get("parked_location_id") else None
    old = item(db, "trailers", truck["trailer_id"]) if truck.get("trailer_id") else None
    others = [row["plate"] for row in db.execute("SELECT plate FROM trucks WHERE trailer_id=? AND id!=?", (trailer["id"], truck["id"]))]
    now = stamp(datetime.now(UTC).replace(second=0, microsecond=0))
    notes = [f"{trailer['plate']} is now on {truck['plate']}."]
    if others:
        notes.append(f"{', '.join(others)} now {'has' if len(others) == 1 else 'have'} no trailer.")
    if old and place:
        notes.append(f"{old['plate']} stays parked in {place['city']} ({place['company']}).")
    elif old:
        notes.append(f"{old['plate']} has no position now: set where it is under Trailers.")
    db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=? AND id!=?", (trailer["id"], truck["id"]))
    db.execute("UPDATE trucks SET trailer_id=?, trailer=? WHERE id=?", (trailer["id"], trailer["plate"], truck["id"]))
    db.execute("UPDATE trailers SET parked_location_id=NULL, parked_at=NULL WHERE id=?", (trailer["id"],))
    if old and place:
        db.execute("UPDATE trailers SET parked_location_id=?, parked_at=? WHERE id=?", (place["id"], now, old["id"]))
    return {"message": " ".join(notes)}


def park_truck_trailer(db, data):
    """Parked trailers tab: the trailer of a tractor is left at the base (or another place); the tractor goes solo."""
    from nextloads import home_base
    truck = item(db, "trucks", data.get("truck_id")) if str(data.get("truck_id") or "").isdigit() else None
    if not truck or not truck.get("trailer_id"):
        raise ValueError("This tractor has no trailer to park.")
    place = item(db, "locations", data["location_id"]) if str(data.get("location_id") or "").isdigit() else home_base(db)
    if not place:
        raise ValueError("Choose where the trailer is parked.")
    trailer = item(db, "trailers", truck["trailer_id"])
    now = stamp(datetime.now(UTC).replace(second=0, microsecond=0))
    db.execute("UPDATE trailers SET parked_location_id=?, parked_at=? WHERE id=?", (place["id"], now, trailer["id"]))
    db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=?", (trailer["id"],))
    return {"message": f"{trailer['plate']} is parked at {place['company']} ({place['city']}); {truck['plate']} has no trailer now."}


def last_place(db, truck_id):
    """The tractor's last known place: the place of its last confirmed stop (None when it has none)."""
    from orders import bringing_truck, truck_orders  # orders imports this module
    best = None
    for order, stops in truck_orders(db, truck_id, "id IN (SELECT order_id FROM order_stops WHERE status='Done')"):
        for stop in stops:
            if stop["status"] == "Done" and stop["done_at"] and bringing_truck(order, stops, stop) == truck_id:
                if best is None or parse_time(stop["done_at"]) > best[0]:
                    best = (parse_time(stop["done_at"]), stop["location_id"])
    return item(db, "locations", best[1]) if best else None


def _plain(value):
    """Case, accents, punctuation and spaces do not make another name: "Recieder S.L.," = "RECIEDER SL"."""
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower().replace(".", "")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def place_key(company, city):
    """Company + city of a place, without the legal form at the end (S.L., S.L.U., S.A.)."""
    name = re.sub(r"(\s+(s\s?l\s?u|s\s?l\s?l|s\s?l|s\s?a\s?u|s\s?a))+$", "", _plain(company))
    return name, _plain(city)


def tax_id(value):
    value = re.sub(r"[^A-Z0-9]", "", (value or "").upper())
    return value[2:] if value.startswith("ES") and len(value) > 9 else value


def refuse_duplicate_location(db, values, saved):
    """A new place, or an edit that makes it another saved place (same company + city, or the same NIF). Places that
    are already duplicates keep saving: only a clash this save creates is refused."""
    key, nif = place_key(values["company"], values["city"]), tax_id(values["nif"])
    new_key = not saved or key != place_key(saved["company"], saved["city"])
    new_nif = nif and (not saved or nif != tax_id(saved.get("nif")))
    if not new_key and not new_nif:
        return
    for row in db.execute("SELECT id, company, city, nif FROM locations WHERE id!=?", (saved.get("id") or 0,)):
        if new_key and place_key(row["company"], row["city"]) == key:
            raise ValueError(f"{row['company']} ({row['city']}) is already saved. Use that place, or make the name "
                             "different (e.g. add the site or street).")
        if new_nif and tax_id(row["nif"]) == nif:
            raise ValueError(f"NIF {values['nif']} is already on {row['company']} ({row['city']}). Use that company, "
                             "or leave the NIF empty on another site of the same company.")


def refuse_duplicate_driver(db, values, saved):
    """Same DNI/NIE as another active driver (an existing duplicate keeps saving while its document stays the same)."""
    document = tax_id(values["dni_nie"])
    if not document or (saved and document == tax_id(saved.get("dni_nie"))):
        return
    for row in db.execute("SELECT name, dni_nie FROM drivers WHERE active=1 AND id!=?", (saved.get("id") or 0,)):
        if tax_id(row["dni_nie"]) == document:
            raise ValueError(f"DNI/NIE {values['dni_nie']} is already on driver {row['name']}. Edit that driver instead.")


def open_orders_using(db, kind, record_id):
    """Numbers of the planned and in-transit orders that use a driver, tractor or trailer: as the order's own, or at a
    tractor change (next tractor and driver) or trailer swap (trailer picked up or left) of the order."""
    column, stop = {"drivers": ("driver_id", "driver_id=?1"), "trucks": ("truck_id", "truck_id=?1"),
                    "trailers": ("trailer_id", "pick_trailer_id=?1 OR drop_trailer_id=?1")}[kind]
    return [r["number"] for r in db.execute(
        f"SELECT number FROM orders WHERE status IN ('Planned','In transit') AND ({column}=?1 "
        f"OR id IN (SELECT order_id FROM order_stops WHERE {stop})) ORDER BY pickup_at", (record_id,))]


def another_place(new, old):
    """Another town or country, or a company name that is not a spelling fix of the old one ("Ferimt" -> "Ferimet S.L."
    is the same place; "Celsa" -> "Ferimet" is another one)."""
    (name, city), (old_name, old_city) = place_key(new["company"], new["city"]), place_key(old["company"], old["city"])
    return city != old_city or _plain(new["country"]) != _plain(old["country"]) or \
        SequenceMatcher(None, name, old_name).ratio() < 0.6


def location_uses(db, location_id):
    """Open orders (any stop) and active tariffs (loading, unloading or a stop between) at a place."""
    trips = [r["number"] for r in db.execute(
        "SELECT number FROM orders WHERE status IN ('Planned','In transit') AND (loading_id=?1 OR unloading_id=?1 "
        "OR id IN (SELECT order_id FROM order_stops WHERE location_id=?1)) ORDER BY pickup_at", (location_id,))]
    tariffs = []
    for row in db.execute("SELECT t.id, t.from_id, t.to_id, t.via, c.company FROM tariffs t "
                          "LEFT JOIN locations c ON c.id=t.client_id WHERE t.active=1"):
        via = [stop.get("location_id") for stop in json.loads(row["via"] or "[]")]
        if location_id in (row["from_id"], row["to_id"], *via):
            tariffs.append(f"{row['company'] or '?'} #{row['id']}")
    return trips, tariffs


def save_master(db, kind, data, notes=None):
    """`notes`: a list that gets the messages for the office (trailers parked or taken off, overlaps)."""
    notes = [] if notes is None else notes
    if kind == "drivers":
        document = text(data, "dni_nie", False, 30).upper()
        if "dni_nie" not in data and data.get("id"):
            document = item(db, "drivers", data["id"])["dni_nie"]
        values = {"name": text(data, "name"), "phone": text(data, "phone", False, 60),
                  "dni_nie": document,
                  "carrier": text(data, "carrier", False) or "MalcomTrans", "carrier_id": None,
                  "weekend_away": 1 if data.get("weekend_away") else 0,
                  "active": 1 if data.get("active", True) else 0}
        # The firm: a carrier chosen from Carriers (its name is kept as the text), "own" = MalcomTrans (no carrier row),
        # else the text as written (old forms, imports), linked when it names exactly one carrier.
        chosen = str(data.get("carrier_id") or "").strip()
        if chosen.isdigit():
            carrier = db.execute("SELECT id, name FROM carriers WHERE id=?", (int(chosen),)).fetchone()
            if carrier is None:
                raise ValueError("This carrier no longer exists. Refresh and try again.")
            values["carrier"], values["carrier_id"] = carrier["name"], carrier["id"]
        elif chosen != "own":
            from carriers import match_carrier
            values["carrier_id"] = match_carrier(db, values["carrier"])
        refuse_duplicate_driver(db, values, item(db, "drivers", data["id"]) if data.get("id") else {})
    elif kind == "trailers":
        values = {"plate":text(data,"plate",True,30).upper(),
                  "notes":text(data,"notes",False,2000), "active":1 if data.get("active",True) else 0}
        if "parked_location_id" in data:
            # Manual position: where the trailer is parked now (empty = on a tractor / unknown).
            parked = item(db, "locations", data["parked_location_id"]) if data["parked_location_id"] else None
            values["parked_location_id"] = parked["id"] if parked else None
            values["parked_at"] = (stamp(parse_time(data["parked_at"])) if data.get("parked_at")
                                   else stamp(datetime.now(UTC).replace(second=0, microsecond=0))) if parked else None
    elif kind == "locations":
        values = {key: text(data, key, key != "address") for key in ("company", "city", "postal_code", "country", "address")}
        if not data.get("id"):  # a new place: "FERIMET S.L" is saved as "Ferimet S.L."
            values["company"], values["city"] = proper_name(values["company"], True), proper_name(values["city"], False)
        values.update(lat=None, lon=None, geo_label=text(data, "geo_label", False, 400))
        # Profile fields: an older open form may not send them, so keep what is saved.
        saved = item(db, "locations", data["id"]) if data.get("id") else {}
        for key, limit in (("kind", 40), ("contact_name", 200), ("phone", 60), ("email", 200), ("notes", 2000), ("nif", 30),
                           ("alias", 200)):
            values[key] = text(data, key, False, limit) if key in data else saved.get(key, "")
        values["nif"] = values["nif"].upper().replace(" ", "")
        values["transport_company"] = (1 if data.get("transport_company") else 0) if "transport_company" in data \
            else saved.get("transport_company", 0)
        values["kind"] = values["kind"] or "Client"
        if values["kind"] not in LOCATION_KINDS:
            raise ValueError("Choose a company type from the list.")
        if values["email"] and ("@" not in values["email"] or " " in values["email"]):
            raise ValueError("Enter a valid email address, or leave it empty.")
        lat, lon = data.get("lat"), data.get("lon")
        if lat not in (None, "") or lon not in (None, ""):
            values["lat"] = number(data, "lat", None, -90, 90)
            values["lon"] = number(data, "lon", None, -180, 180)
        elif saved and all(values[key] == saved[key] for key in ("address", "postal_code", "city", "country")):
            # Saved from a form without a map (quick add, client requests): the place did not move, keep its coordinates.
            values["lat"], values["lon"] = saved["lat"], saved["lon"]
            values["geo_label"] = values["geo_label"] or saved.get("geo_label") or ""
        refuse_duplicate_location(db, values, saved)
    elif kind == "trucks":
        trailer = selected_trailer(db, data, create=True)
        driver = item(db, "drivers", data["driver_id"]) if data.get("driver_id") else None
        location = item(db, "locations", data["location_id"]) if data.get("location_id") else None
        operation = text(data, "operation")
        if operation not in {"International", "National", "Local"}:
            raise ValueError("Choose International, National or Local.")
        values = {"plate": text(data, "plate", True, 30).upper(),
                  "trailer": trailer["plate"] if trailer else "",
                  "trailer_id": trailer["id"] if trailer else None,
                  "driver_id": driver["id"] if driver else None,
                  "location_id": location["id"] if location else None,
                  "available_from": stamp(parse_time(data["available_from"])) if data.get("available_from") else None,
                  "operation": operation, "active": 1 if data.get("active", True) else 0}
        for key, default, low, high in [("height",4,.5,6),("width",2.55,.5,4),("length",16.5,2,30),("weight",40000,1000,100000)]:
            values[key] = number(data, key, default, low, high)
        values.update(service_values(db, data))
        # A trailer is on one tractor at a time.
        if trailer:
            other = db.execute("SELECT plate FROM trucks WHERE trailer_id=? AND id!=? AND archived_at IS NULL",
                               (trailer["id"], data.get("id") or 0)).fetchone()
            if other:
                raise ValueError(f"Trailer {trailer['plate']} is on tractor {other['plate']}. Take it off there first.")
        # Malcom's own tractor (not an autonomo's): only these are on the Maintenance page and the workshop's list.
        if "own_fleet" in data:
            values["own_fleet"] = 1 if data["own_fleet"] else 0
    else:
        raise ValueError("Unknown resource.")
    if kind in ("trucks", "trailers"):
        label = "Tractor" if kind == "trucks" else "Trailer"
        same = find_by_plate(db, kind, values["plate"])
        if same and str(same["id"]) != str(data.get("id") or ""):
            if same.get("archived_at"):
                raise ValueError(archived_message(same, label))
            raise ValueError(f"{label} {same['plate']} already exists.")
    if kind == "trucks" and values["trailer_id"]:
        # On this tractor: no longer parked.
        db.execute("UPDATE trailers SET parked_location_id=NULL, parked_at=NULL WHERE id=?", (values["trailer_id"],))
    if data.get("id"):
        row = item(db, kind, data["id"])
        if row.get("archived_at"):
            raise ValueError("This item is archived. Restore it before editing.")
        if kind in ("drivers", "trucks", "trailers") and row.get("active") and not values["active"]:
            planned = open_orders_using(db, kind, row["id"])
            if planned:
                label = row.get("plate") or row.get("name")
                raise ValueError(f"{label} still has planned orders: {', '.join(planned)}. "
                                 "Complete, cancel or move them to another vehicle or driver first, then make it inactive.")
        if kind == "locations":
            booked = db.execute("SELECT 1 FROM orders WHERE loading_id=? OR unloading_id=? LIMIT 1", (row["id"],row["id"])).fetchone()
            if booked and any(values[key] != row[key] for key in ("company","city","postal_code","country","address")):
                raise ValueError("This location is used by an order. Add a new location to preserve order history. Coordinates can still be updated.")
            if any(values[key] != row[key] for key in ("company","city","postal_code","country","address")):
                # A stop between loading and unloading, or a tariff: becoming another place would move those trips and
                # prices with it. Spelling, address and postal code fixes of the same place are saved, with a warning.
                stop = db.execute("SELECT 1 FROM order_stops WHERE location_id=? LIMIT 1", (row["id"],)).fetchone()
                trips, tariffs = location_uses(db, row["id"])
                other = another_place(values, row)
                if other and (stop or tariffs):
                    raise ValueError("This location is a stop of an order or on a tariff" +
                                     (f" ({'; '.join(filter(None, [', '.join(trips), ', '.join(tariffs[:10])]))})"
                                      if trips or tariffs else "") +
                                     ": add the other place as a new location. Address and postal code can still be corrected.")
                if trips or tariffs:
                    notes.append(f"{values['company']} changed; it is used by " +
                                 "; ".join(filter(None, [f"open orders {', '.join(trips)}" if trips else "",
                                                         f"tariffs {', '.join(tariffs[:10])}" if tariffs else ""])) + ".")
        db.execute(f"UPDATE {kind} SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), row["id"]))
        if kind == "trucks" and row.get("trailer_id") and row["trailer_id"] != values["trailer_id"]:
            # The trailer taken off by hand stays where the tractor was last seen (its last confirmed stop).
            old = item(db, "trailers", row["trailer_id"])
            place = None if old["parked_location_id"] else last_place(db, row["id"])
            if old["parked_location_id"]:
                pass  # it already has its place
            elif place:
                db.execute("UPDATE trailers SET parked_location_id=?, parked_at=? WHERE id=?",
                           (place["id"], stamp(datetime.now(UTC).replace(second=0, microsecond=0)), old["id"]))
                notes.append(f"{old['plate']} is parked in {place['city']} ({place['company']}), the last confirmed stop of {values['plate']}.")
            else:
                notes.append(f"{old['plate']} has no position now ({values['plate']} has no confirmed stop): set where it is "
                             "under Trailers.")
        if kind == "trailers" and values.get("parked_location_id"):
            # Parked by hand: no longer on a tractor.
            for truck in db.execute("SELECT plate FROM trucks WHERE trailer_id=?", (row["id"],)).fetchall():
                notes.append(f"{values['plate']} was on {truck['plate']}; {truck['plate']} now has no trailer.")
            db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=?", (row["id"],))
        if kind == "trucks" and values["driver_id"] and values["driver_id"] != row.get("driver_id"):
            # The tractor's new driver also drives its trips not started yet: its planned orders and the trailers it
            # still has to pick up at a tractor change (that driver gets a new link).
            driver = item(db, "drivers", values["driver_id"])
            moved = [r["id"] for r in db.execute("SELECT id FROM orders WHERE truck_id=? AND status='Planned' AND driver_id IS NOT ?",
                                                 (row["id"], driver["id"]))]
            # driver_token=NULL: the old driver's link stops working; the new driver gets a new one with the next message.
            db.execute("UPDATE orders SET driver_id=?, driver_name=?, carrier=?, driver_token=NULL WHERE truck_id=? AND status='Planned' "
                       "AND driver_id IS NOT ?", (driver["id"], driver["name"], driver["carrier"], row["id"], driver["id"]))
            db.execute("UPDATE order_stops SET driver_id=?, driver_token=NULL WHERE kind='Tractor change' AND truck_id=? "
                       "AND picked_up_at IS NULL AND driver_id IS NOT ? AND order_id IN "
                       "(SELECT id FROM orders WHERE status IN ('Planned', 'In transit'))", (driver["id"], row["id"], driver["id"]))
            from orders import saved_problems  # orders imports this module
            for order_id in moved:
                refused = saved_problems(db, order_id)[0]
                if refused:
                    trip = item(db, "orders", order_id)["number"]
                    notes.append(f"{driver['name']} now drives {trip}, but " + "; ".join(refused) + ": change one of them.")
        if kind == "trailers":
            db.execute("UPDATE trucks SET trailer=? WHERE trailer_id=?", (values["plate"],row["id"]))
        return row["id"]
    cursor = db.execute(f"INSERT INTO {kind} (" + ",".join(values) + ") VALUES (" + ",".join("?" for _ in values) + ")", tuple(values.values()))
    return cursor.lastrowid


def archive_master(db, kind, data):
    """'Delete' a tractor or trailer by archiving it with a reason; records and history are kept."""
    if kind not in {"trucks", "trailers"}:
        raise ValueError("Only tractors and trailers can be deleted.")
    row = item(db, kind, data.get("id"))
    if row.get("archived_at"):
        raise ValueError(f"{row['plate']} is already archived.")
    reason = text(data, "reason", True, 60)
    if reason not in ARCHIVE_REASONS:
        raise ValueError("Choose a reason from the list.")
    note = text(data, "note", reason == "Other", 500)
    planned = open_orders_using(db, kind, row["id"])
    if planned:
        raise ValueError(f"{row['plate']} still has planned orders: {', '.join(planned)}. "
                         "Complete, cancel or move them to another vehicle first.")
    db.execute(f"UPDATE {kind} SET active=0, archived_at=?, archive_reason=?, archive_note=? WHERE id=?",
               (stamp(datetime.now(UTC)), reason, note, row["id"]))
    if kind == "trailers":
        # A sold trailer can no longer be the default trailer of a tractor.
        db.execute("UPDATE trucks SET trailer='', trailer_id=NULL WHERE trailer_id=?", (row["id"],))
    return {"archived": row["plate"]}


def restore_master(db, kind, data):
    if kind not in {"trucks", "trailers"}:
        raise ValueError("Only tractors and trailers can be restored.")
    row = item(db, kind, data.get("id"))
    if not row.get("archived_at"):
        raise ValueError(f"{row['plate']} is not archived.")
    db.execute(f"UPDATE {kind} SET active=1, archived_at=NULL, archive_reason='', archive_note='' WHERE id=?", (row["id"],))
    return {"restored": row["plate"]}
