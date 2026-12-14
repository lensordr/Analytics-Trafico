"""Client tariffs (price per route) and the price of an order.

A tariff says what a client pays for a route from one saved location to another:
  loading_t   € per tonne of the weight loaded   (the real weight; MIN_BILLED_KG as an estimate while it is unknown)
  unloading_t € per tonne of the weight unloaded (the same)
  trip        fixed € per trip
  hour        € per hour (the total is entered on the order)
Orders keep a copy of the basis and rate, so later tariff changes never alter past orders.
"""
import json
from datetime import date

from common import identity, item, text
from planner import number

BASES = ("loading_t", "unloading_t", "trip", "hour")
MIN_BILLED_KG = 24000  # usual load: the estimate of a per-tonne price while the weight is not known yet


def chosen(db, table, value):
    return item(db, table, value) if value not in (None, "", 0, "0") else None


def price_date(data):
    value = str(data.get("price_date") or "").strip()[:10]
    if not value:
        return date.today().isoformat()
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError("Price date: use the format YYYY-MM-DD.")


def save_tariff(db, data):
    client = item(db, "locations", data.get("client_id"))
    origin = item(db, "locations", data.get("from_id"))
    destination = item(db, "locations", data.get("to_id"))
    basis = data.get("basis")
    if basis not in BASES:
        raise ValueError("Choose how the price is calculated.")
    via = tariff_via(db, data.get("via"))
    values = {"client_id": client["id"], "from_id": origin["id"], "to_id": destination["id"], "via": via, "basis": basis,
              "rate": number(data, "rate", None, 0, 100000), "km": number(data, "km", 0, 0, 15000),
              "price_date": price_date(data), "notes": text(data, "notes", False, 1000),
              "reference": text(data, "reference", False, 80),
              "unload_reference": text(data, "unload_reference", False, 80),
              "active": 1 if data.get("active", True) else 0}
    if values["active"]:
        same = db.execute("SELECT id FROM tariffs WHERE client_id=? AND from_id=? AND to_id=? AND via=? AND basis=? AND active=1 AND id!=?",
                          (client["id"], origin["id"], destination["id"], via, basis,
                           identity(data["id"]) if data.get("id") else 0)).fetchone()
        if same:
            raise ValueError(f"{client['company']} already has an active tariff for this route. Edit that one, "
                             "or untick Active on one of them.")
    if data.get("id"):
        tariff = item(db, "tariffs", data["id"])
        db.execute("UPDATE tariffs SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), tariff["id"]))
        return tariff["id"]
    return db.execute("INSERT INTO tariffs (" + ",".join(values) + ") VALUES (" + ",".join("?" for _ in values) + ")",
                      tuple(values.values())).lastrowid


def basis_warning(db, tariff_id):
    """A warning (not a refusal) when the client has another active tariff of this route with another basis:
    orders then get no tariff price automatically and the office chooses."""
    tariff = item(db, "tariffs", tariff_id)
    if not tariff["active"]:
        return ""
    other = db.execute("SELECT basis FROM tariffs WHERE client_id=? AND from_id=? AND to_id=? AND via=? AND active=1 "
                       "AND basis!=? AND id!=? LIMIT 1", (tariff["client_id"], tariff["from_id"], tariff["to_id"],
                                                         tariff["via"], tariff["basis"], tariff["id"])).fetchone()
    return ("This route now has active tariffs with different price bases: new orders get no price automatically, "
            "choose it on the order." if other else "")


VIA_KINDS = ("Loading", "Unloading")
MAX_VIA = 8


def tariff_via(db, value):
    """The stops between loading and unloading, stored as JSON ('' for a plain A → B route)."""
    if value in (None, "", []):
        return ""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError("Invalid stops on the route.")
    if not isinstance(value, list) or len(value) > MAX_VIA:
        raise ValueError(f"Add at most {MAX_VIA} stops between loading and unloading.")
    stops = []
    for index, stop in enumerate(value, start=2):
        if not isinstance(stop, dict) or stop.get("kind") not in VIA_KINDS:
            raise ValueError(f"Stop {index}: choose loading or unloading.")
        if stop.get("location_id") in (None, "", 0, "0"):
            raise ValueError(f"Stop {index}: choose the location.")
        stops.append({"kind": stop["kind"], "location_id": item(db, "locations", stop["location_id"])["id"]})
    return json.dumps(stops, separators=(",", ":")) if stops else ""


def via_of(tariff):
    """[(kind, location_id), ...] of a tariff's middle stops."""
    try:
        return [(stop["kind"], stop["location_id"]) for stop in json.loads(tariff.get("via") or "[]")]
    except (ValueError, TypeError, KeyError):
        return []


def route_matches(tariff, stops):
    """Does the order's route fit the tariff? A tariff with middle stops needs exactly those loadings/unloadings
    in the same order; a plain tariff only looks at the first loading and the last unloading."""
    if (tariff["from_id"], tariff["to_id"]) != (stops[0]["location"]["id"], stops[-1]["location"]["id"]):
        return False
    via = via_of(tariff)
    return not via or via == [(stop["kind"], stop["location"]["id"]) for stop in stops[1:-1] if stop["kind"] in VIA_KINDS]


def matching_tariff(db, client_id, stops, day=None):
    """The client's active tariff for this route, or None when the choice is not clear.
    A tariff whose stops equal the order's exactly wins over a plain from → to one; when the best ones have more
    than one basis (e.g. per trip and per tonne) none is chosen (the office picks). `day`: only tariffs priced by then."""
    if not client_id or not stops:
        return None
    middle = [(stop["kind"], stop["location"]["id"]) for stop in stops[1:-1] if stop["kind"] in VIA_KINDS]
    found = [t for t in db.execute(
        "SELECT * FROM tariffs WHERE client_id=? AND from_id=? AND to_id=? AND active=1"
        + (" AND price_date<=?" if day else "") + " ORDER BY price_date DESC, id DESC",
        (int(client_id), stops[0]["location"]["id"], stops[-1]["location"]["id"], *((day,) if day else ())))
        if route_matches(t, stops)]
    exact = [t for t in found if via_of(t) == middle]
    best = exact or [t for t in found if not via_of(t)]
    return best[0] if best and len({t["basis"] for t in best}) == 1 else None


def delete_tariff(db, data):
    tariff = item(db, "tariffs", data.get("id"))
    used = db.execute("SELECT count(*) FROM orders WHERE tariff_id=?", (tariff["id"],)).fetchone()[0]
    # Orders keep their own copy of the basis and rate.
    db.execute("UPDATE orders SET tariff_id=NULL WHERE tariff_id=?", (tariff["id"],))
    db.execute("DELETE FROM tariffs WHERE id=?", (tariff["id"],))
    return {"message": "Tariff removed" + (f" (the {used} orders that used it keep their price)." if used else ".")}


def order_price(db, data, stops):
    """Client and price fields of an order (all optional): client, tariff used, basis, rate, manual total."""
    client = chosen(db, "locations", data.get("client_id"))
    tariff = chosen(db, "tariffs", data.get("tariff_id"))
    basis = data.get("rate_basis") or ""
    if basis and basis not in BASES:
        raise ValueError("Choose how the price is calculated.")
    rate = number(data, "rate", None, 0, 100000) if basis and data.get("rate") not in (None, "") else None
    total = number(data, "price_eur", None, 0, 1000000) if data.get("price_eur") not in (None, "") else None
    if tariff:
        if client and tariff["client_id"] != client["id"]:
            raise ValueError("The chosen tariff belongs to another client.")
        client = client or item(db, "locations", tariff["client_id"])
        if not route_matches(tariff, stops):
            tariff = None  # the route changed after the tariff was chosen: keep the rate, drop the link
    # The reference codes (loading, unloading): as typed on the order; without the field, the tariff's.
    ref = lambda key: (text(data, key, False, 80) if key in data else (tariff or {}).get(key, "")) or ""
    return {"client_id": client["id"] if client else None, "tariff_id": tariff["id"] if tariff else None,
            "rate_basis": basis if rate is not None else "", "rate": rate, "price_eur": total,
            "reference": ref("reference"), "unload_reference": ref("unload_reference")}


def order_amount(order, stops):
    """Price of an order in €, or None when it cannot be calculated (no rate, or a price per hour)."""
    # A price of 0 is never a price (an imported tariff at 0 means "check it").
    if order.get("price_eur") is not None and order["price_eur"] > 0:
        return order["price_eur"]
    basis, rate = order.get("rate_basis"), order.get("rate")
    if rate is None or rate <= 0 or not basis:
        return None
    if basis == "trip":
        return round(rate, 2)
    loaded = sum(stop["weight_kg"] or 0 for stop in stops if stop["kind"] == "Loading")
    if basis == "loading_t":
        return round((loaded or MIN_BILLED_KG) / 1000 * rate, 2)
    if basis == "unloading_t":
        unloads = [stop for stop in stops if stop["kind"] == "Unloading"]
        unloaded = sum(stop["weight_kg"] or 0 for stop in unloads[:-1])
        # Final unloading without a weight = everything still on the truck.
        unloaded += unloads[-1]["weight_kg"] if unloads and unloads[-1]["weight_kg"] else max(loaded - unloaded, 0)
        return round((unloaded or MIN_BILLED_KG) / 1000 * rate, 2)
    return None
