"""Trailer swap in one step, said the way the dispatcher thinks: this tractor leaves its trailer, takes one, or both.

The app works out the rest: a loaded trailer that is left keeps its trip open and waits for a tractor (a tractor change on
that trip); taking a waiting trailer puts the tractor on that trip; the tractor's planned trips follow the trailer it has.
Every swap is kept in `swaps` with what it changed, so the last ones can be undone.

A swap for a later day is only planned (`trailer_plans`): the trips from that day on get the trailer, and nothing moves
before. It is made on its day: with the swap itself, or when the first loading with that trailer is confirmed.
"""
import json
from datetime import datetime

from common import item
from nextloads import home_base
from orders import (assign_tractor, missing_leg, now_utc, only_day, order_stop_rows, park_after_stop, park_trailer, refuse_if_invoiced, relay_picked_up,
                    segment_truck, set_stop_status, trailer_at, truck_orders)
from planner import UTC, ZONE, parse_time, stamp
from storage import all_or_nothing

MODES = ("leave", "take", "swap")
KEPT = 200  # swaps kept with their undo


def remove_from_trucks(db, trailer_id):
    db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=?", (trailer_id,))


def recent(db, limit=12):
    return [dict(row) for row in db.execute("SELECT id, at, user, truck_id, text, undone_at FROM swaps ORDER BY id DESC LIMIT ?", (limit,))]


def loaded_trip(db, truck_id, trailer_id):
    """The trip on the road whose load is on this trailer, behind this tractor: (order, stops, last confirmed stop)."""
    for order, stops in truck_orders(db, truck_id, "status='In transit'"):
        done = [s for s in stops if s["status"] == "Done"]
        if done and trailer_at(order, stops, done[-1]["seq"] + 1) == trailer_id and segment_truck(order, stops, done[-1]["seq"]) == truck_id:
            return order, stops, done[-1]
    return None


def waiting_trip(db, trailer_id):
    """The trip whose loaded trailer was left for another tractor: (order, the tractor change)."""
    for row in db.execute("SELECT o.id, s.seq FROM orders o JOIN order_stops s ON s.order_id=o.id WHERE o.status='In transit' "
                          "AND s.kind='Tractor change' AND s.status='Done' AND s.picked_up_at IS NULL").fetchall():
        order = item(db, "orders", row["id"])
        stops = order_stop_rows(db, order["id"])
        if trailer_at(order, stops, row["seq"] + 1) == trailer_id:
            return order, next(s for s in stops if s["seq"] == row["seq"])
    return None


def spot(db, place):
    base = home_base(db)
    return "at the base" if base and base["id"] == place["id"] else f"in {place['city']}"


def city(db, order):
    return item(db, "locations", order["unloading_id"])["city"]


def leave(db, truck, trailer, place):
    """The tractor leaves its trailer at a place, loaded or empty. Returns what happened, in words."""
    trip = loaded_trip(db, truck["id"], trailer["id"])
    if not trip:
        park_trailer(db, trailer["id"], place["id"], stamp(now_utc().replace(second=0, microsecond=0)))
        remove_from_trucks(db, trailer["id"])
        return f"{trailer['plate']} stays {spot(db, place)}"
    order, stops, last = trip
    following = next(s for s in stops if s["seq"] == last["seq"] + 1)
    if following["kind"] == "Tractor change":  # the handover was planned: it happens now, here
        db.execute("UPDATE order_stops SET location_id=?, truck_id=NULL, driver_id=NULL, pickup_at=NULL WHERE id=?",
                   (place["id"], following["id"]))
        set_stop_status(db, {"order_id": order["id"], "seq": following["seq"]})
    else:
        park_after_stop(db, {"order_id": order["id"], "seq": last["seq"], "location_id": place["id"]})
    return f"{trailer['plate']} stays {spot(db, place)}, loaded for {city(db, order)}"


def take(db, truck, trailer):
    """The tractor (without a trailer now) takes a trailer; with a load waiting on it, it takes the trip on too."""
    waiting = waiting_trip(db, trailer["id"])
    if waiting:
        order, stop = waiting
        refuse_if_invoiced(db, order)
        if not truck["driver_id"]:
            raise ValueError(f"{truck['plate']} has no driver: set it first, the load of {trailer['plate']} goes on with it.")
        if stop["truck_id"] != truck["id"]:
            assign_tractor(db, {"order_id": order["id"], "seq": stop["seq"], "truck_id": truck["id"]})
        # Taken now, also when the pickup was planned for a later day.
        db.execute("UPDATE order_stops SET pickup_at=? WHERE id=?", (stop["done_at"], stop["id"]))
        relay_picked_up(db, {"order_id": order["id"], "seq": stop["seq"]})
    remove_from_trucks(db, trailer["id"])
    db.execute("UPDATE trailers SET parked_location_id=NULL, parked_at=NULL WHERE id=?", (trailer["id"],))
    db.execute("UPDATE trucks SET trailer_id=?, trailer=? WHERE id=?", (trailer["id"], trailer["plate"], truck["id"]))
    return f"{truck['plate']} goes on with {trailer['plate']}" + (f", to {city(db, waiting[0])}" if waiting else "")


def today():
    return now_utc().astimezone(ZONE).date().isoformat()


def plans(db):
    """The swaps planned and not made yet, in the order they happen."""
    return [dict(row) for row in db.execute(
        "SELECT p.* FROM trailer_plans p JOIN trucks k ON k.id=p.truck_id LEFT JOIN trailers t ON t.id=p.trailer_id "
        "WHERE k.archived_at IS NULL AND (p.trailer_id IS NULL OR (t.id IS NOT NULL AND t.archived_at IS NULL)) ORDER BY p.day, p.id")]


def hitched(db):
    return {row["id"]: row["trailer_id"] for row in db.execute("SELECT id, trailer_id FROM trucks")}


def exchange(has, truck_id, trailer_id):
    """The tractor takes the trailer (None: only leaves its own); the tractor that had it goes on with the one left."""
    old, other = has.get(truck_id), next((k for k, v in has.items() if trailer_id and v == trailer_id), None)
    if old != trailer_id:
        has[truck_id] = trailer_id
        if other:
            has[other] = old


def expected(has, planned, day):
    """{tractor: trailer} on a day, from the trailers they have now and the swaps planned up to then."""
    has = dict(has)
    for plan in planned:
        if plan["day"] <= day:
            exchange(has, plan["truck_id"], plan["trailer_id"])
    return has


def shifted(before, after):
    """The tractors whose trailer is another one, now or on some later day; before and after: (hitched, plans)."""
    days = {today(), *(plan["day"] for _, planned in (before, after) for plan in planned)}
    return {truck for day in days for truck, trailer in expected(*after, day).items() if expected(*before, day).get(truck) != trailer}


def follow(db, truck_id, before=None):
    """The tractor's trips not loaded yet go with the trailer it has on their day. `before` (hitched, plans): only the
    trips on whose day that trailer changed."""
    now, day0 = (hitched(db), plans(db)), today()
    plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trailers")}
    for row in db.execute("SELECT * FROM orders WHERE truck_id=? AND status='Planned' AND invoice_id IS NULL AND trailer_pickup=0",
                          (truck_id,)).fetchall():
        if any(s["kind"] == "Trailer swap" for s in order_stop_rows(db, row["id"])):
            continue
        day = max(day0, parse_time(row["pickup_at"]).astimezone(ZONE).date().isoformat())
        trailer_id = expected(*now, day).get(truck_id)
        if before is None or expected(*before, day).get(truck_id) != trailer_id:
            db.execute("UPDATE orders SET trailer_id=?, trailer=? WHERE id=?", (trailer_id, plates.get(trailer_id, ""), row["id"]))


def snapshot(db, trucks, trailers, orders):
    grab = lambda table, key, ids: [dict(row) for i in sorted(ids) for row in
                                    db.execute(f"SELECT * FROM {table} WHERE {key}=? ORDER BY id", (i,)).fetchall()]
    return {"trucks": [{k: row[k] for k in ("id", "trailer_id", "trailer", "driver_id")} for row in grab("trucks", "id", trucks)],
            "trailers": [{k: row[k] for k in ("id", "parked_location_id", "parked_at")} for row in grab("trailers", "id", trailers)],
            "orders": grab("orders", "id", orders), "order_stops": grab("order_stops", "order_id", orders)}


def touched(db, trucks, trailers):
    """Every open trip these tractors and trailers are on."""
    found = set()
    for truck_id in trucks:
        found |= {order["id"] for order, _ in truck_orders(db, truck_id, "status IN ('Planned','In transit')")}
    for trailer_id in trailers:
        found |= {row["id"] for row in db.execute("SELECT id FROM orders WHERE trailer_id=? AND status IN ('Planned','In transit')", (trailer_id,))}
    return found


@all_or_nothing
def swap(db, data, user=""):
    mode = data.get("mode")
    if mode not in MODES:
        raise ValueError("Choose what happened: leaves, takes, or both.")
    if not data.get("truck_id"):
        raise ValueError("Choose the tractor.")
    truck = item(db, "trucks", data["truck_id"])
    if truck.get("archived_at") or not truck["active"]:
        raise ValueError(f"{truck['plate']} is not active.")
    old = item(db, "trailers", truck["trailer_id"]) if truck["trailer_id"] else None
    if mode != "take" and not old:
        raise ValueError(f"{truck['plate']} has no trailer to leave.")
    if mode == "take" and old:
        raise ValueError(f"{truck['plate']} still has {old['plate']}. Choose “Leaves and takes”.")
    new = None
    if mode != "leave":
        if not data.get("trailer_id"):
            raise ValueError("Choose the trailer it takes.")
        new = item(db, "trailers", data["trailer_id"])
        if new.get("archived_at") or not new["active"]:
            raise ValueError(f"{new['plate']} is not active.")
        if old and new["id"] == old["id"]:
            raise ValueError(f"{truck['plate']} already has {new['plate']}.")
    row = db.execute("SELECT id FROM trucks WHERE trailer_id=? AND id!=?", (new["id"], truck["id"])).fetchone() if new else None
    other = item(db, "trucks", row["id"]) if row else None
    # Where: only asked when a trailer is left. A trailer taken where it is parked says it by itself.
    place_id = data.get("location_id") or (new or {}).get("parked_location_id")
    if (old or other) and not place_id:
        raise ValueError("Choose where it happens.")
    place = item(db, "locations", place_id) if place_id else None

    trucks = {truck["id"], *([other["id"]] if other else [])}
    trailers = {t["id"] for t in (old, new) if t}
    # A swap planned for today (or forgotten) on this tractor is this one. The later ones stay, on what it has from now.
    was = (hitched(db), plans(db))
    has = dict(was[0])
    exchange(has, truck["id"], new["id"] if new else None)
    due = [p for p in was[1] if p["day"] <= today() and (p["truck_id"] == truck["id"] or has.get(p["truck_id"]) == p["trailer_id"])]
    moved = shifted(was, (has, [p for p in was[1] if p not in due])) - trucks
    trips = touched(db, trucks, trailers) | touched(db, moved, ())
    before = snapshot(db, trucks, trailers, trips)
    before["plans"] = due
    for plan in due:
        db.execute("DELETE FROM trailer_plans WHERE id=?", (plan["id"],))
    said = []
    if old:
        said.append(leave(db, truck, old, place))
    if other:
        leave(db, other, new, place)
        if not old:
            said.append(f"{other['plate']} has no trailer now")
    if new:
        said.append(take(db, item(db, "trucks", truck["id"]), new))
    if other and old:
        said = [said[-1], take(db, item(db, "trucks", other["id"]), old)]
    for truck_id in trucks:
        follow(db, truck_id)
    for truck_id in moved:
        follow(db, truck_id, was)
    after = snapshot(db, trucks, trailers, trips)
    text = ". ".join(said) + "."
    swap_id = db.execute("INSERT INTO swaps (at, user, truck_id, text, before, after) VALUES (?,?,?,?,?,?)",
                         (stamp(datetime.now(UTC)), user, truck["id"], text, json.dumps(before), json.dumps(after))).lastrowid
    db.execute("DELETE FROM swaps WHERE id<=?", (swap_id - KEPT,))
    return {"id": swap_id, "message": text}


@all_or_nothing
def undo(db, data):
    """Put back what a swap changed, unless something else changed it since."""
    row = db.execute("SELECT * FROM swaps WHERE id=?", (int(data.get("id") or 0),)).fetchone()
    if not row or row["undone_at"]:
        raise ValueError("This swap was already undone.")
    before, after = json.loads(row["before"]), json.loads(row["after"])
    ids = {table: {r["id"] for r in before[table]} for table in ("trucks", "trailers", "orders")}
    now = snapshot(db, ids["trucks"], ids["trailers"], ids["orders"])
    # A link sent to a driver since then is not a change of the trip, and it keeps working after the undo.
    links = {row["id"]: row["driver_token"] for row in now["orders"]}
    for state in (now, after):
        for row in state["orders"] + state["order_stops"]:
            row.pop("driver_token", None)
    if json.dumps(now, sort_keys=True) != json.dumps(after, sort_keys=True):
        raise ValueError("Something changed after this swap (a newer swap or a confirmed stop). Undo that first, or make a new swap.")
    for row in before["orders"]:
        row["driver_token"] = links.get(row["id"])
    for order_id in ids["orders"]:
        db.execute("DELETE FROM order_stops WHERE order_id=?", (order_id,))
    for table in ("trucks", "trailers", "orders"):
        for saved in before[table]:
            values = {k: v for k, v in saved.items() if k != "id"}
            db.execute(f"UPDATE {table} SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?", (*values.values(), saved["id"]))
    for saved in before["order_stops"]:
        db.execute("INSERT INTO order_stops (" + ",".join(saved) + ") VALUES (" + ",".join("?" * len(saved)) + ")", tuple(saved.values()))
    for plan in before.get("plans", []):
        if not db.execute("SELECT 1 FROM trailer_plans WHERE truck_id=? AND day=?", (plan["truck_id"], plan["day"])).fetchone():
            add_plan(db, plan)
    db.execute("UPDATE swaps SET undone_at=? WHERE id=?", (stamp(datetime.now(UTC)), row["id"]))
    return {"message": "Swap undone. Everything is as it was before."}


def add_plan(db, plan):
    return db.execute("INSERT INTO trailer_plans (day, truck_id, trailer_id, location_id, user) VALUES (?,?,?,?,?)",
                      tuple(plan[key] for key in ("day", "truck_id", "trailer_id", "location_id", "user"))).lastrowid


def drop_plan(db, plan):
    """Take a planned swap off; the load waiting on its trailer waits for a tractor again."""
    waiting = waiting_trip(db, plan["trailer_id"]) if plan["trailer_id"] else None
    if waiting and waiting[1]["truck_id"] == plan["truck_id"]:
        assign_tractor(db, {"order_id": waiting[0]["id"], "seq": waiting[1]["seq"]})
    db.execute("DELETE FROM trailer_plans WHERE id=?", (plan["id"],))


@all_or_nothing
def plan_hitch(db, data, user=""):
    """The swap of a later day: from that day the tractor has another trailer (or none). Today stays as it is.
    `remove` (id) takes a planned swap off."""
    was = (hitched(db), plans(db))
    if data.get("remove"):
        plan = next((p for p in was[1] if p["id"] == int(data["remove"])), None)
        if not plan:
            raise ValueError("This planned swap is no longer there.")
        drop_plan(db, plan)
        for truck_id in shifted(was, (was[0], plans(db))):
            follow(db, truck_id, was)
        return {"message": "Planned swap removed."}
    day, mode = str(data.get("day") or ""), data.get("mode")
    if not only_day(day) or day <= today():
        raise ValueError("Choose a day after today, or make the swap now.")
    if mode not in MODES:
        raise ValueError("Choose what happens: leaves, takes, or both.")
    if not data.get("truck_id"):
        raise ValueError("Choose the tractor.")
    truck = item(db, "trucks", data["truck_id"])
    if truck.get("archived_at") or not truck["active"]:
        raise ValueError(f"{truck['plate']} is not active.")
    mine = next((p for p in was[1] if p["truck_id"] == truck["id"] and p["day"] == day), None)
    has = expected(was[0], [p for p in was[1] if p is not mine], day)
    old = has.get(truck["id"])
    new = None
    if mode == "leave":
        if not old:
            raise ValueError(f"{truck['plate']} has no trailer to leave that day.")
    else:
        if not data.get("trailer_id"):
            raise ValueError("Choose the trailer it takes.")
        new = item(db, "trailers", data["trailer_id"])
        if new.get("archived_at") or not new["active"]:
            raise ValueError(f"{new['plate']} is not active.")
        if new["id"] == old:
            raise ValueError(f"{truck['plate']} already has {new['plate']} that day.")
    if old and not data.get("location_id"):
        raise ValueError("Choose where it happens.")
    place = item(db, "locations", data["location_id"]) if data.get("location_id") else None
    if mine:
        drop_plan(db, mine)
    waiting = waiting_trip(db, new["id"]) if new else None
    if waiting:  # the load on it goes with this tractor, from that day
        if not truck["driver_id"]:
            raise ValueError(f"{truck['plate']} has no driver: set it first, the load of {new['plate']} goes on with it.")
        assign_tractor(db, {"order_id": waiting[0]["id"], "seq": waiting[1]["seq"], "truck_id": truck["id"], "pickup_at": day})
    plan_id = add_plan(db, {"day": day, "truck_id": truck["id"], "trailer_id": new["id"] if new else None,
                            "location_id": place["id"] if place else None, "user": user})
    for truck_id in shifted(was, (was[0], plans(db))):
        follow(db, truck_id, was)
    what = f"goes on with {new['plate']}" if new else "has no trailer"
    return {"id": plan_id, "replaced": bool(mine), "message": f"From {day[8:]}.{day[5:7]}, {truck['plate']} {what}. Until then nothing changes."}


def confirm(db, data, work=set_stop_status):
    """Confirm a stop (or finish a trip) with `work`, together with the swap planned for that day, if there is one."""
    if not data.get("done", True) or not any(p["day"] <= today() for p in plans(db)):
        return work(db, data)
    return confirm_planned(db, data, work)


@all_or_nothing
def confirm_planned(db, data, work):
    order = item(db, "orders", data.get("order_id"))
    stops = order_stop_rows(db, order["id"])
    first = stops[0]["status"] != "Done" and (work is not set_stop_status or str(data.get("seq")) == "1")
    done_day = str(data.get("done_at") or today())[:10]
    plan = next((p for p in reversed(plans(db)) if p["truck_id"] == order["truck_id"] and p["day"] <= min(done_day, today())), None)
    if first and plan and order["status"] == "Planned" and plan["trailer_id"] and plan["trailer_id"] == order["trailer_id"]:
        truck = item(db, "trucks", order["truck_id"])
        holder = db.execute("SELECT id FROM trucks WHERE trailer_id=?", (plan["trailer_id"],)).fetchone()
        # Only with empty trailers: a load still open on one of them is for the office to look at.
        loaded = (waiting_trip(db, plan["trailer_id"]) or (holder and loaded_trip(db, holder["id"], plan["trailer_id"]))
                  or (truck["trailer_id"] and loaded_trip(db, truck["id"], truck["trailer_id"])))
        base = home_base(db)
        place = plan["location_id"] or (base and base["id"])
        if truck["trailer_id"] != plan["trailer_id"] and not loaded and place:
            swap(db, {"truck_id": truck["id"], "mode": "swap" if truck["trailer_id"] else "take", "trailer_id": plan["trailer_id"],
                      "location_id": place}, plan["user"])
    result = work(db, data)
    has = hitched(db)
    for plan in plans(db):  # made some other way: the tractor already has that trailer
        if plan["day"] <= today() and has.get(plan["truck_id"]) == plan["trailer_id"]:
            db.execute("DELETE FROM trailer_plans WHERE id=?", (plan["id"],))
    return result


@all_or_nothing
def plan_swap(db, data):
    """Plan ahead: once loaded, the tractor brings the trailer to a place (the base), leaves it there loaded and takes
    another one (`trailer_id`, may be chosen on arrival). Nothing moves until the swap is confirmed. `remove` takes it off."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    stops = order_stop_rows(db, order["id"])
    planned = next((s for s in stops if s["kind"] == "Tractor change" and s["status"] != "Done"), None)
    if data.get("remove"):
        if not planned:
            raise ValueError("No swap is planned on this trip.")
        remove_planned(db, order, stops, planned)
        return {"message": "Planned swap removed. The tractor goes straight to the unloading."}
    if not data.get("location_id"):
        raise ValueError("Choose where it leaves the trailer.")
    place = item(db, "locations", data["location_id"])
    trailer = item(db, "trailers", data["trailer_id"]) if data.get("trailer_id") else None
    if trailer and trailer["id"] == trailer_at(order, stops, len(stops)):
        raise ValueError(f"{trailer['plate']} is the trailer it leaves. Choose another one.")
    if planned:  # changed: planned again from the start, so the km are right
        remove_planned(db, order, stops, planned)
        stops = order_stop_rows(db, order["id"])
    loads = [s for s in stops[:-1] if s["kind"] == "Loading"]
    done = [s for s in stops if s["status"] == "Done"]
    last = max([loads[-1], *done[-1:]], key=lambda s: s["seq"])
    if last["seq"] >= stops[-1]["seq"]:
        raise ValueError("This trip is already unloaded.")
    if last["status"] == "Done":  # already loaded and on its way: park_after_stop would park it now
        db.execute("UPDATE order_stops SET status='Planned' WHERE id=?", (last["id"],))
    park_after_stop(db, {"order_id": order["id"], "seq": last["seq"], "location_id": place["id"]})
    if last["status"] == "Done":
        db.execute("UPDATE order_stops SET status='Done' WHERE id=?", (last["id"],))
    db.execute("UPDATE order_stops SET next_trailer_id=? WHERE order_id=? AND seq=?",
               (trailer["id"] if trailer else None, order["id"], last["seq"] + 1))
    return {"message": f"After loading, the trailer stays {spot(db, place)}" + (f" and the tractor takes {trailer['plate']}." if trailer else ".")}


def driver_swap(db, order, stop):
    """The driver confirms the planned swap on their page: the loaded trailer stays there and the tractor goes on with the
    planned one. False when that trailer is no longer there to take: then only the leaving is confirmed, the office chooses."""
    if stop["kind"] != "Tractor change" or not stop.get("next_trailer_id") or order.get("part_first", 1) != 1:
        return False
    truck, trailer = item(db, "trucks", order["truck_id"]), item(db, "trailers", stop["next_trailer_id"])
    taken = db.execute("SELECT 1 FROM trucks WHERE trailer_id=?", (trailer["id"],)).fetchone()
    trip = truck["trailer_id"] and loaded_trip(db, truck["id"], truck["trailer_id"])
    if (taken or not trailer["active"] or trailer.get("archived_at") or trailer["parked_location_id"] not in (None, stop["location_id"])
            or not trip or trip[0]["id"] != order["id"]):
        return False
    swap(db, {"truck_id": truck["id"], "mode": "swap", "trailer_id": trailer["id"], "location_id": stop["location_id"]}, "driver")
    return True


def remove_planned(db, order, stops, planned):
    """Take a planned tractor change off a trip: the next stop is reached straight from the one before."""
    before = next(s for s in stops if s["seq"] == planned["seq"] - 1)
    following = next(s for s in stops if s["seq"] == planned["seq"] + 1)
    here, there = item(db, "locations", before["location_id"]), item(db, "locations", following["location_id"])
    leg = missing_leg(here, there, item(db, "trucks", order["truck_id"])) if planned["location_id"] != before["location_id"] else None
    km, hours = (leg[0], leg[1]) if leg else (following["leg_km"], following["leg_hours"])
    tariff = db.execute("SELECT km FROM tariffs WHERE id=?", (order["tariff_id"],)).fetchone() if order["tariff_id"] else None
    if tariff and tariff["km"] and len(stops) == 3:  # the route's own km, as before the swap was planned
        km = tariff["km"]
    db.execute("DELETE FROM order_stops WHERE id=?", (planned["id"],))
    db.execute("UPDATE order_stops SET leg_km=?, leg_hours=? WHERE id=?", (km, hours, following["id"]))
    for stop in stops:
        if stop["seq"] > planned["seq"]:
            db.execute("UPDATE order_stops SET seq=? WHERE id=?", (stop["seq"] - 1, stop["id"]))
    left = order_stop_rows(db, order["id"])
    route, plan = json.loads(order["route_details"] or "{}"), json.loads(order["plan"] or "{}")
    towns = [item(db, "locations", s["location_id"])["city"] for s in left]
    route["legs"] = [{"from": a, "to": b, "distance_km": s["leg_km"], "driving_hours": s["leg_hours"]}
                     for a, b, s in zip(towns, towns[1:], left[1:])]
    route["distance_km"] = round(sum(s["leg_km"] for s in left[1:]), 1)
    route["driving_hours"] = round(sum(s["leg_hours"] for s in left[1:]), 4)
    if isinstance(plan.get("stops"), list) and len(plan["stops"]) >= planned["seq"]:
        plan["stops"].pop(planned["seq"] - 1)
    db.execute("UPDATE orders SET distance_km=?, driving_hours=?, route_details=?, plan=?, direct_km=NULL WHERE id=?",
               (route["distance_km"], route["driving_hours"], json.dumps(route), json.dumps(plan), order["id"]))


@all_or_nothing
def set_place(db, data):
    """Where a trailer without a known position is: on a tractor (a swap) or parked somewhere."""
    trailer = item(db, "trailers", data.get("trailer_id"))
    if not data.get("location_id"):
        raise ValueError("Choose where the trailer is.")
    place = item(db, "locations", data["location_id"])
    if db.execute("SELECT 1 FROM trucks WHERE trailer_id=?", (trailer["id"],)).fetchone():
        raise ValueError(f"{trailer['plate']} is on a tractor. Use Swap instead.")
    park_trailer(db, trailer["id"], place["id"], stamp(now_utc().replace(second=0, microsecond=0)))
    return {"message": f"{trailer['plate']} is {spot(db, place)}."}
