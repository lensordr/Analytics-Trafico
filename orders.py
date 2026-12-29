"""Loading orders: journey stops, timing, conflicts, stop confirmations and ETAs."""

import json
import re
from datetime import date, datetime, time, timedelta

import routing
from common import Changed, identity, item, text
from masters import selected_trailer
from materials import material_label
from tariffs import matching_tariff, order_price
from planner import WORK_KINDS, Clock, UTC, ZONE, closed_label, number, parse_time, route_plan, stamp, week_key, working_start
from storage import begin_write, current_order_version, reserve_id, rows

STOP_KINDS = ("Loading", "Unloading", "Trailer swap", "Tractor change")
QUICK_STOPS = ("Trailer swap", "Tractor change")  # 0.5 h by default: hooking or unhooking a trailer
DEFAULT_HANDLING_HOURS = 2  # loading/unloading time when the form does not say otherwise
MAX_EXTRA_STOPS = 6


TIMINGS = ("manual", "rules")


def refuse_if_invoiced(db, order):
    """An order on an invoice keeps its times, stops, vehicles and price: the invoice (and the pay) were made from them."""
    if order.get("invoice_id"):
        row = db.execute("SELECT number FROM invoices WHERE id=?", (order["invoice_id"],)).fetchone()
        raise ValueError(f"{order['number']} is on invoice {row['number'] if row else order['invoice_id']}: "
                         "cancel the invoice first.")


def refuse_if_pay_closed(db, order_ids):
    """A trip in a driver's closed pay month keeps its money (price, weight, drivers): the pay was recorded from it."""
    ids = [int(i) for i in order_ids if i]
    if not ids:
        return
    row = db.execute("SELECT o.number, d.name, s.month FROM pay_allocations a "
                     "JOIN pay_settlements s ON s.id=a.settlement_id AND s.status='Closed' "
                     "JOIN orders o ON o.id=a.order_id LEFT JOIN drivers d ON d.id=s.driver_id "
                     f"WHERE a.order_id IN ({','.join('?' * len(ids))}) ORDER BY s.month, a.id LIMIT 1", ids).fetchone()
    if row:
        raise ValueError(f"{row['number']} is in the closed pay of {row['name'] or '?'} for {row['month']}: "
                         "cancel that pay close first (Driver pay).")


def refuse_if_changed(db, data):
    """Two dispatchers on the same order: the form sends the version it loaded; a save over someone else's change is
    refused (an older open page without the version saves as before)."""
    if data.get("id") and data.get("version") and current_order_version(db, data["id"]) != data["version"]:
        number = item(db, "orders", data["id"])["number"]
        raise Changed(f"{number} was changed meanwhile by someone else — reload it (close the form and open the order again).")


def cancel_order(db, order_id):
    """Cancel an order: only while it is Planned (no stop confirmed) and not on an invoice."""
    order = item(db, "orders", order_id)
    refuse_if_invoiced(db, order)
    if order["status"] == "Cancelled":
        raise ValueError(f"{order['number']} is already cancelled.")
    if order["status"] == "Completed":
        raise ValueError("Completed orders cannot be cancelled.")
    if order["status"] != "Planned":
        raise ValueError(f"{order['number']} has already started: undo its stops first, or let it finish.")
    later = [o for o in rows(db, "orders") if o["status"] != "Cancelled" and o["id"] != order["id"]
             and o["driver_id"] == order["driver_id"] and parse_time(o["pickup_at"]) >= parse_time(order["available_at"])
             and uses_rules(o["plan"])]
    if later:
        raise ValueError("Cancel this driver's later orders first; their clocks depend on this order.")
    begin_write(db)
    db.execute("UPDATE orders SET status='Cancelled' WHERE id=?", (order["id"],))
    return order


def edit_order_data(db, data):
    """Client, price, references and notes of a trip already under way or delivered (not on an invoice).
    The stops, times, vehicles and confirmations stay as they are: only the full Edit (planned orders) changes those."""
    order = item(db, "orders", data.get("id"))
    refuse_if_changed(db, data)
    if order["status"] == "Cancelled":
        raise ValueError(f"{order['number']} is cancelled.")
    if order["status"] == "Planned":
        raise ValueError(f"{order['number']} is still planned: use Edit.")
    refuse_if_invoiced(db, order)
    refuse_if_pay_closed(db, [order["id"]])
    stops = [{"kind": row["kind"], "location": {"id": row["location_id"]}} for row in order_stop_rows(db, order["id"])]
    client = data.get("client_id") or None
    # The order's tariff stays only when it is the chosen client's; else the client's active tariff of this route
    # (exact stops before a plain from → to; none when several price bases fit: the office chooses).
    tariff = item(db, "tariffs", order["tariff_id"]) if order["tariff_id"] else None
    if tariff and (not client or tariff["client_id"] != int(client)):
        tariff = None
    if client and not tariff:
        tariff = matching_tariff(db, client, stops)
    values = order_price(db, {**data, "client_id": client, "tariff_id": tariff["id"] if tariff else None}, stops)
    if values["rate"] is None and values["price_eur"] is None and tariff and (tariff["rate"] or 0) > 0:
        values.update(rate_basis=tariff["basis"], rate=tariff["rate"])  # no price typed: the tariff's
    values["notes"] = text(data, "notes", False, 5000)
    db.execute("UPDATE orders SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), order["id"]))
    return {"message": f"{order['number']} saved."}


def save_observations(db, data, user=""):
    """Office remarks about a trip, at any time: also invoiced or in a closed pay month. Kept apart from the dispatch
    notes (DeCA, WhatsApp, penalizaciones): nothing of the trip, its invoice or its pay changes."""
    begin_write(db)
    order = item(db, "orders", data.get("id"))
    value = text(data, "observations", False, 5000)
    if (data.get("seen") or "") != (order["observations_at"] or ""):
        raise Changed(f"{order['number']}: someone else changed the observations meanwhile. Copy your text, close the card and open it again.")
    if value != order["observations"]:
        db.execute("UPDATE orders SET observations=?, observations_at=?, observations_by=? WHERE id=?",
                   (value, datetime.now(UTC).isoformat(), user, order["id"]))
    return {"message": f"{order['number']}: observations saved."}


def order_timing(data):
    """`manual`: the dispatcher enters each arrival time (as told by the driver), no driving clock.
    `rules`: times are calculated from driving hours with the EU driving-rules clock."""
    timing = data.get("timing") or "rules"
    if timing not in TIMINGS:
        raise ValueError("Unknown timing mode.")
    return timing


def uses_rules(plan):
    """Orders planned with the driving-rules clock; later rules orders of the driver depend on them."""
    if isinstance(plan, str):
        plan = json.loads(plan or "{}")
    return bool((plan or {}).get("end_state"))


def manual_leg(source, km_key, hours_key, label, manual_times=False):
    km = number(source, km_key, 0, 0, 15000)
    hours = number(source, hours_key, 0, 0, 240)
    if km > 0 and hours <= 0 and not manual_times:
        raise ValueError(f"{label}: enter driving hours as well as kilometres. Use driving time, without rest breaks.")
    return km, hours


def only_day(value):
    """The office gave a day without an hour ("2030-01-07"): the app sets the hour."""
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value or "")))


def at_hour(day, hour):
    """That local day ("2030-01-07" or a date) at `hour` (a number, or the local hour of another moment)."""
    clock = time(hour) if isinstance(hour, int) else hour.astimezone(ZONE).time().replace(tzinfo=None, fold=0)
    return parse_time(datetime.combine(date.fromisoformat(str(day)), clock).isoformat())


def local_day(moment):
    return moment.astimezone(ZONE).date()


DAY_START, DAY_LAST = 8, 18  # hours the app gives: the first trip of a day, and the last one it spreads over the day


def auto_pickup(db, truck_id, day, order_id=0):
    """The hour of a loading of which only the day is known: 08:00, or after the tractor's other trips of that day, in
    the order they were made. Always on the chosen day. An order edited on its same day and tractor keeps its place."""
    try:
        start, last = at_hour(day, DAY_START), at_hour(day, DAY_LAST)
    except ValueError:
        raise ValueError("Choose a valid loading day.") from None
    wanted = date.fromisoformat(str(day))
    if order_id:
        saved = item(db, "orders", order_id)
        if saved["truck_id"] == truck_id and local_day(parse_time(saved["pickup_at"])) == wanted:
            return parse_time(saved["pickup_at"])
    at, newest = start, None
    for _, parts in all_segments(db, order_id).values():
        for part in parts:
            if part[0] != truck_id:
                continue
            if local_day(part[2]) == wanted:
                newest = max(newest or part[2], part[2])
                # A trip unloaded on another day leaves the rest of this one for the next loading.
                at = max(at, part[3] if local_day(part[3]) == wanted else part[2] + timedelta(hours=1))
            elif part[2] < start and local_day(part[3]) == wanted:
                at = max(at, part[3])
    at = min(at, last)
    if newest and at <= newest:
        at = newest + timedelta(minutes=5)
    at = at.replace(second=0, microsecond=0)
    at += timedelta(minutes=-at.minute % 5)
    return min(at, at_hour(day, 23))


def manual_plan(pickup, stops):
    """Plan from the arrivals entered by the dispatcher (an hour, only a day, or nothing); no rests are added or
    checked. An hour that does not fit after the previous stop moves after it, it never refuses the order."""
    times, timeline, previous_end = [], [], None
    for index, stop in enumerate(stops):
        arrival = pickup if index == 0 else stop["arrive_at"]
        if previous_end and arrival < previous_end:
            stop["moved"] = None if stop.get("estimated") else arrival
            arrival = previous_end
        if previous_end and arrival > previous_end:
            timeline.append({"kind": "On the road (estimated, with breaks and rests)" if stop.get("estimated") else "On the road (time from driver)",
                             "start": stamp(previous_end), "end": stamp(arrival),
                             "minutes": round((arrival - previous_end).total_seconds() / 60)})
        # Arriving after 18:30 (or on Sunday): the loading/unloading is the next working morning.
        # A day chosen by the office is kept.
        start = working_start(arrival) if index and stop["kind"] in WORK_KINDS and not stop.get("arrive_day") else arrival
        if start > arrival:
            timeline.append({"kind": closed_label(start), "start": stamp(arrival), "end": stamp(start),
                             "minutes": round((start - arrival).total_seconds() / 60)})
        end = start + timedelta(hours=stop["handling_hours"])
        if end > start:
            timeline.append({"kind": stop["kind"], "start": stamp(start), "end": stamp(end),
                             "minutes": round(stop["handling_hours"] * 60)})
        times.append({"arrival_at": stamp(arrival), "start_at": stamp(start), "end_at": stamp(end),
                      "next_day": start > arrival, "estimated": bool(stop.get("estimated")),
                      "day_chosen": bool(stop.get("arrive_day")), "day_only": bool(stop.get("day_only"))})
        previous_end = end
    return {"timing": "manual", "departure_at": times[0]["end_at"], "arrival_at": times[-1]["arrival_at"],
            "unloading_at": times[-1]["start_at"], "available_at": times[-1]["end_at"],
            "elapsed_hours": round((previous_end - pickup).total_seconds() / 3600, 2), "rest_hours": 0,
            "timeline": timeline, "end_state": None, "stops": times}


def weight(data, key, label):
    """Optional weight in kg (empty = not entered)."""
    raw = data.get(key)
    if raw in (None, ""):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = -1
    if not 0 < value <= 60000:
        raise ValueError(f"{label}: weight must be between 1 and 60000 kg.")
    return value


def chosen_material(db, value):
    """Optional material loaded at a loading stop (empty = not specified)."""
    return item(db, "materials", value) if value not in (None, "", 0, "0") else None


def journey_stops(db, data, create=False):
    """Ordered stops: the loading point, optional extra stops (`via`), then the unloading point."""
    manual_times = order_timing(data) == "manual"
    via = data.get("via") or []
    if not isinstance(via, list) or len(via) > MAX_EXTRA_STOPS:
        raise ValueError(f"Add at most {MAX_EXTRA_STOPS} extra stops.")
    stops = [{"kind": "Loading", "location": item(db, "locations", data.get("loading_id")),
              "handling_hours": number(data, "loading_hours", DEFAULT_HANDLING_HOURS, 0, 6),
              "material": chosen_material(db, data.get("material_id")),
              "weight_kg": weight(data, "loading_weight_kg", "Loading")}]
    saved_changes = {row["seq"]: row for row in db.execute(
        "SELECT seq, truck_id, driver_id, pickup_at FROM order_stops WHERE order_id=? AND kind='Tractor change'",
        (data["id"],))} if data.get("id") else {}
    for index, extra in enumerate(via, start=2):
        if not isinstance(extra, dict):
            raise ValueError("Invalid extra stop.")
        kind = extra.get("kind")
        if kind not in STOP_KINDS:
            raise ValueError(f"Stop {index}: choose loading, unloading or trailer swap.")
        stop = {"kind": kind, "location": item(db, "locations", extra.get("location_id")),
                "handling_hours": number(extra, "handling_hours", 0.5 if kind in QUICK_STOPS else DEFAULT_HANDLING_HOURS, 0, 6),
                "leg": manual_leg(extra, "leg_km", "leg_hours", f"Stop {index}", manual_times)}
        if manual_times:
            stop.update(optional_arrival(extra, "arrive_at"))
        if kind == "Loading":
            stop["material"] = chosen_material(db, extra.get("material_id"))
        if kind in ("Loading", "Unloading"):
            stop["weight_kg"] = weight(extra, "weight_kg", f"Stop {index}")
        if kind == "Trailer swap":
            picked = selected_trailer(db, {"trailer_id": extra.get("pick_trailer_id") or "",
                                           "new_trailer": extra.get("new_pick_trailer") or ""}, create)
            if picked is None:
                raise ValueError(f"Stop {index}: choose the trailer that is picked up at the swap.")
            stop["pick"] = picked
        if kind == "Tractor change":
            # The same trailer (and its load) goes on with another tractor; it can be chosen later.
            # A full Edit keeps the saved tractor, driver and pickup time of this stop when the form does not send them.
            saved = saved_changes.get(index)
            truck_id = extra.get("truck_id") if "truck_id" in extra or not saved else saved["truck_id"]
            truck = item(db, "trucks", truck_id) if truck_id else None
            driver_id = extra.get("driver_id") if "driver_id" in extra or not saved else saved["driver_id"]
            driver_id = driver_id or (truck["driver_id"] if truck else None)
            stop["truck"], stop["driver"] = truck, item(db, "drivers", driver_id) if driver_id else None
            if saved and truck and saved["truck_id"] == truck["id"]:
                stop["pickup_at"] = saved["pickup_at"]
        stops.append(stop)
    stops.append({"kind": "Unloading", "location": item(db, "locations", data.get("unloading_id")),
                  "handling_hours": number(data, "unloading_hours", DEFAULT_HANDLING_HOURS, 0, 6),
                  "weight_kg": weight(data, "unloading_weight_kg", "Final unloading"),
                  "leg": manual_leg(data, "distance_km", "driving_hours", "Unloading leg", manual_times)})
    if manual_times:
        stops[-1].update(optional_arrival(data, "unloading_arrive_at"))
    return stops


def optional_arrival(source, key):
    """Manual times: an hour, only a day, or nothing. The hour is then estimated from the driving time
    (see estimate_arrivals) and not shown (`day_only`)."""
    value = source.get(key)
    if only_day(value):
        return {"arrive_at": None, "arrive_day": value, "day_only": True}
    return {"arrive_at": parse_time(value), "day_only": False} if value else {"arrive_at": None, "day_only": True}


def estimate_arrivals(pickup, stops):
    """Fill the empty arrival times: a rested single driver, the driving time of each leg with breaks and rests,
    and the closing time of loading/unloading places. Times the dispatcher entered are kept."""
    clock = Clock(pickup)
    stops[0]["start_at"] = pickup
    clock.run(stops[0]["kind"], round(stops[0]["handling_hours"] * 60))
    for index, stop in enumerate(stops[1:], start=2):
        if stop.get("arrive_at"):
            if stop["arrive_at"] >= clock.t:
                clock.advance_idle(stop["arrive_at"])
            else:
                clock = Clock(stop["arrive_at"])
        else:
            ready = clock.t
            clock.run("Driving", round((stop["leg_hours"] or stop["leg_km"] / EMPTY_SPEED or 0.25) * 60))
            if stop.get("arrive_day") and date.fromisoformat(stop["arrive_day"]) < local_day(stops[index - 2]["start_at"]):
                stop["wrong_day"], stop["arrive_day"] = stop["arrive_day"], None  # before the previous stop: calculated
            if stop.get("arrive_day"):
                day = stop["arrive_day"]
                at = max(ready, min(max(clock.t, at_hour(day, DAY_START)), at_hour(day, DAY_LAST)))
                if at >= clock.t:
                    clock.advance_idle(at)
                else:
                    clock = Clock(at)
            stop["arrive_at"], stop["estimated"] = clock.t, True
        stop["start_at"] = clock.t
        if stop["kind"] in WORK_KINDS and not stop.get("arrive_day"):
            opens = working_start(clock.t)
            if opens > clock.t:
                clock.advance_idle(opens)
        clock.run(stop["kind"], round(stop["handling_hours"] * 60))
        if stop["kind"] == "Tractor change":
            clock = Clock(clock.t)  # the next tractor has its own driver


def build_plan(db, data, create=False):
    if not data.get("truck_id"):
        raise ValueError("Choose the tractor for this order.")
    truck = item(db, "trucks", data.get("truck_id"))
    if not (data.get("driver_id") or truck["driver_id"]):
        raise ValueError(f"Choose the driver for this order ({truck['plate']} has no default driver).")
    driver = item(db, "drivers", data.get("driver_id") or truck["driver_id"])
    for key, label in (("loading_id", "loading point"), ("unloading_id", "final unloading point")):
        if not data.get(key):
            raise ValueError(f"Choose the {label}.")
    if not truck["active"] or not driver["active"]:
        raise ValueError("The selected truck and driver must be active.")
    by_day = only_day(data.get("pickup_at"))
    pickup = auto_pickup(db, truck["id"], data["pickup_at"], int(data.get("id") or 0)) if by_day else parse_time(data.get("pickup_at"))
    trailer = selected_trailer(db, data, create)
    stops = journey_stops(db, data, create)
    stops[0]["day_only"] = by_day and order_timing(data) == "manual"
    changes = [stop for stop in stops if stop["kind"] == "Tractor change"]
    if changes and order_timing(data) != "manual":
        raise ValueError("An order with a tractor change uses arrival times you enter (Arrival times: I enter them), "
                         "because each tractor has its own driver and driving clock.")
    previous = truck
    for stop in changes:
        if stop["truck"] and stop["truck"]["id"] == previous["id"]:
            raise ValueError(f"Tractor change in {stop['location']['city']}: choose a different tractor.")
        previous = stop["truck"] or {"id": None}
    # Follow the trailer through the journey: a swap drops the current one and picks another.
    current = trailer
    for stop in stops:
        if stop["kind"] == "Trailer swap":
            if current and stop["pick"]["id"] and current["id"] == stop["pick"]["id"]:
                raise ValueError("A trailer swap must pick up a different trailer.")
            stop["drop"], current = current, stop["pick"]
        stop["trailer"] = current
    mode = data.get("route_mode", "manual")
    legs, notices = [], []
    if mode == "here":
        moment = pickup + timedelta(hours=stops[0]["handling_hours"])
        for previous, stop in zip(stops, stops[1:]):
            route_truck = {**truck, "trailer": previous["trailer"]["plate"] if previous["trailer"] else ""}
            leg = routing.truck_route(previous["location"], stop["location"], route_truck, stamp(moment))
            legs.append((leg["distance_km"], leg["driving_hours"]))
            notices += [f'{previous["location"]["city"]} → {stop["location"]["city"]}: {text}' if leg.get("critical") else text
                        for text in leg["notices"]]
            moment += timedelta(hours=leg["driving_hours"] + stop["handling_hours"])
        source = "HERE truck"
    elif mode == "manual":
        for previous, stop in zip(stops, stops[1:]):
            km, hours = stop["leg"]
            # A leg left empty between two different places is not 0 km: fill it so the km totals stay right.
            if km <= 0:
                route_truck = {**truck, "trailer": previous["trailer"]["plate"] if previous["trailer"] else ""}
                filled = missing_leg(previous["location"], stop["location"], route_truck)
                if filled:
                    # With manual times the hours stay as typed: arrival times come from the dispatcher, not a guess.
                    km = filled[0]
                    if hours <= 0 and order_timing(data) != "manual":
                        hours = filled[1]
                    notices.append(f'{previous["location"]["city"]} → {stop["location"]["city"]}: no km entered, '
                                   f'{filled[2]} used ({km:g} km).')
            legs.append((km, hours))
        source = "Manual"
    else:
        raise ValueError("Unknown route mode.")
    for stop, (km, hours) in zip(stops[1:], legs):
        stop["leg_km"], stop["leg_hours"] = km, hours
    stops[0]["leg_km"] = stops[0]["leg_hours"] = 0
    route = {"distance_km": round(sum(km for km, _ in legs), 1), "driving_hours": round(sum(h for _, h in legs), 4),
             "source": source, "notices": notices,
             "legs": [{"from": a["location"]["city"], "to": b["location"]["city"], "distance_km": b["leg_km"],
                       "driving_hours": b["leg_hours"]} for a, b in zip(stops, stops[1:])]}
    if mode == "here":
        route["profile"] = {key: truck[key] for key in ("height", "width", "length", "weight")}
    route["empty"] = empty_leg(db, truck, pickup, stops[0]["location"], int(data.get("id") or 0), by_day)
    if order_timing(data) == "manual":
        estimate_arrivals(pickup, stops)
        plan = manual_plan(pickup, stops)
        route["notices"] += day_notices(stops, plan)
        return truck, driver, trailer, stops, pickup, {}, route, plan
    clock_data = data.get("clock", {})
    if not isinstance(clock_data, dict):
        raise ValueError("Invalid driving clock.")
    plan = route_plan(pickup, [{"kind": s["kind"], "handling_hours": s["handling_hours"], "leg_hours": s["leg_hours"]}
                               for s in stops], clock_data)
    # Do not silently reset a driver's clock between neighbouring jobs.
    previous_orders = db.execute("SELECT * FROM orders WHERE driver_id=? AND status!='Cancelled' AND id!=?", (driver["id"], data.get("id",0))).fetchall()
    preceding = [dict(order) for order in previous_orders if parse_time(order["available_at"]) <= pickup]
    prior = max(preceding, key=lambda order: parse_time(order["available_at"])) if preceding else None
    # A previous order with manual times has no clock to carry forward.
    if prior and uses_rules(prior["plan"]):
        expected = Clock(parse_time(prior["available_at"]), state=json.loads(prior["plan"])["end_state"])
        expected.advance_idle(pickup)
        provided = Clock(pickup, clock_data)
        if provided.day < expected.day or provided.block < expected.block or provided.duty < expected.duty:
            raise ValueError("This driver's earlier order leaves a higher driving/duty clock. Use Carry forward in the driving clock panel, or enter the remaining hours accurately.")
        for key in [week_key(pickup), week_key(pickup-timedelta(days=7))]:
            if provided.weeks.get(key,0) < expected.weeks.get(key,0):
                raise ValueError("Weekly driving hours cannot be lower than this driver's previous planned order. Use Carry forward.")
        if provided.weekly_due > expected.weekly_due + timedelta(minutes=1):
            raise ValueError("Weekly rest is due earlier based on the previous order. Use Carry forward.")
    route["notices"] += day_notices(stops, plan)
    return truck, driver, trailer, stops, pickup, clock_data, route, plan


def day_notices(stops, plan):
    """Plain warnings for the dispatcher: a stop moved to the next day (closed after 18:30 / Sunday), Saturday."""
    notes = []
    for stop, times in zip(stops, plan["stops"]):
        start = parse_time(times["start_at"]).astimezone(ZONE)
        what = f"{stop['kind'].lower()} in {stop['location']['city']}"
        if stop.get("moved"):
            notes.append(f"{what[0].upper() + what[1:]}: {stop['moved'].astimezone(ZONE):%a %d.%m %H:%M} is before the previous "
                         f"stop finishes → planned {start:%a %d.%m} at {start:%H:%M}.")
        if stop.get("wrong_day"):
            notes.append(f"{what[0].upper() + what[1:]}: the day chosen was before the previous stop → planned {start:%a %d.%m}.")
        if times.get("next_day") and stop.get("day_only"):
            notes.append(f"{what[0].upper() + what[1:]}: does not fit on the same day → planned {start:%a %d.%m}.")
        elif times.get("next_day"):
            notes.append(f"{what[0].upper() + what[1:]}: arrives {parse_time(times['arrival_at']).astimezone(ZONE):%a %d.%m %H:%M}, "
                         f"after closing (18:30) or on Sunday → planned {start:%a %d.%m} at {start:%H:%M}.")
        if stop["kind"] in WORK_KINDS and start.weekday() == 5:
            notes.append(f"{what[0].upper() + what[1:]} is on Saturday {start:%d.%m}: few places work on Saturday, check with the company.")
    return notes


ROAD_FACTOR, EMPTY_SPEED = 1.25, 65  # road km ≈ air km × 1.25, at ~65 km/h, when HERE is not available


def empty_leg(db, truck, pickup, destination, exclude=0, by_day=False):
    """Km without load: from where the tractor is before this order (end of its previous part, else its reported
    location) to the first stop. HERE truck route when configured, otherwise an estimate from the straight line."""
    best = None
    for order_id, (number, parts) in all_segments(db, exclude).items():
        for index, (truck_id, _, start, end, _, last) in enumerate(parts):
            # Only the day is known: the trip before is the last one that starts before this one.
            before = start < pickup if by_day else end <= pickup + timedelta(minutes=1)
            end = start if by_day else end
            if truck_id == truck["id"] and before and (best is None or end > best[0]):
                # all_segments knows only the tractor-change stops: the last part ends at the order's final stop.
                best = (end, order_id, last if index < len(parts) - 1 else None, number)
    if best:
        row = db.execute("SELECT location_id FROM order_stops WHERE order_id=? AND (seq=? OR ? IS NULL) "
                         "ORDER BY seq DESC LIMIT 1", (best[1], best[2], best[2])).fetchone()
        origin, after = (item(db, "locations", row["location_id"]) if row else None), best[3]
    else:
        origin, after = (item(db, "locations", truck["location_id"]) if truck.get("location_id") else None), ""
    if not origin:
        return None
    result = {"from_id": origin["id"], "from": origin["city"], "from_company": origin["company"], "after": after}
    if origin["id"] == destination["id"]:
        return {**result, "km": 0, "hours": 0, "source": "same place"}
    air = routing.air_distance(origin, destination)
    if air is None:
        return {**result, "km": None, "hours": None, "source": "no coordinates"}
    if routing.configured():
        try:
            leg = routing.truck_route(origin, destination, truck, "any")
            return {**result, "km": leg["distance_km"], "hours": leg["driving_hours"], "source": "HERE truck"}
        except ValueError:
            pass
    km = round(air * ROAD_FACTOR, 1)
    return {**result, "km": km, "hours": round(km / EMPTY_SPEED, 2), "source": "estimate"}


def missing_leg(origin, destination, truck):
    """Km and hours of a leg the dispatcher left empty: HERE truck route when configured, otherwise the straight line
    × 1.25. None when both stops are the same place (or within 1 km) or a place has no coordinates."""
    if origin["id"] == destination["id"]:
        return None
    air = routing.air_distance(origin, destination)
    if air is None or air < 1:
        return None
    if routing.configured():
        try:
            leg = routing.truck_route(origin, destination, truck, "any")
            return leg["distance_km"], leg["driving_hours"], "HERE truck route"
        except ValueError:
            pass
    km = round(air * ROAD_FACTOR, 1)
    return km, round(km / EMPTY_SPEED, 2), "straight-line estimate"


FOREVER = datetime.max.replace(tzinfo=UTC)  # a loaded trailer waiting for its next tractor: busy until picked up


def swap_spans(trailer_id, plate, start, end, swaps):
    """The trailers one order keeps busy: [(trailer_id, plate, start, end)]. The starting trailer is busy from the pickup
    until it is dropped at the first swap (`swaps`: [(at, pick_trailer_id, pick_plate)] in order), the trailer picked up
    there until the next swap, and the last one until the order ends."""
    current, since, result = (trailer_id, plate or ""), start, []
    for at, pick_id, pick_plate in swaps:
        result.append((*current, since, at))
        current, since = (pick_id, pick_plate or ""), at
    result.append((*current, since, end))
    return [span for span in result if span[0] or span[1]]


def confirmed_times(db):
    """Completed orders count with their confirmed times: {order_id: (loaded_at, delivered_at)}."""
    return {row["id"]: (row["loaded"], row["delivered_at"]) for row in db.execute(
        "SELECT o.id, o.delivered_at, s.done_at AS loaded FROM orders o JOIN order_stops s ON s.order_id=o.id AND s.seq=1 "
        "WHERE o.status='Completed' AND s.done_at IS NOT NULL")}


def order_window(order, confirmed):
    """pickup_at → available_at; a completed order from its confirmed loading to its confirmed delivery."""
    start, end = parse_time(order["pickup_at"]), parse_time(order["available_at"])
    if order["id"] in confirmed:
        loaded, delivered = confirmed[order["id"]]
        start, end = parse_time(loaded), parse_time(delivered) if delivered else end
    return start, max(start, end)


def trailer_spans(db):
    """The trailers each order keeps busy, per order: [(trailer_id, plate, start, end, waiting)].
    The starting trailer is busy from the pickup until a trailer swap drops it; the trailer picked up there from the swap.
    A loaded trailer left at a confirmed tractor change and not picked up yet (`waiting`) stays busy until it is picked up."""
    swaps = {}
    for row in db.execute("SELECT order_id, planned_at, done_at, pick_trailer_id, pick_trailer "
                          "FROM order_stops WHERE kind='Trailer swap' ORDER BY order_id, seq"):
        swaps.setdefault(row["order_id"], []).append((parse_time(row["done_at"] or row["planned_at"]), row["pick_trailer_id"],
                                                       row["pick_trailer"]))
    waiting = {}
    for row in db.execute("SELECT order_id, done_at FROM order_stops WHERE kind='Tractor change' AND status='Done' "
                          "AND picked_up_at IS NULL AND done_at IS NOT NULL"):
        waiting.setdefault(row["order_id"], []).append(parse_time(row["done_at"]))
    confirmed = confirmed_times(db)
    spans = {}
    for order in db.execute("SELECT id, status, trailer_id, trailer, pickup_at, available_at FROM orders WHERE status!='Cancelled'"):
        start, end = order_window(order, confirmed)
        result = [(*span, False) for span in swap_spans(order["trailer_id"], order["trailer"], start, end, swaps.get(order["id"], []))]
        if order["status"] != "Completed":
            for left in waiting.get(order["id"], []):
                held = next((span for span in result if span[2] <= left <= span[3]), None)
                if held:
                    result.append((held[0], held[1], left, FOREVER, True))
        spans[order["id"]] = result
    return spans


def same_trailer(one, other):
    """Two spans name the same trailer (by id, else by plate)."""
    return bool((one[0] and one[0] == other[0]) or (one[1] and other[1] and one[1].casefold() == other[1].casefold()))


def by_day_orders(db):
    """Orders of which the office chose only the day. On the same tractor they follow the other trips: their hours were
    set by the app, so they never count as overlapping."""
    return {row["id"] for row in db.execute("SELECT id FROM orders WHERE day_only=1 AND status!='Cancelled'")}


def tractors_of(parts):
    return {part[0] for part in parts}


def plan_problems(db, segments, spans, exclude=0, pickup=False, day_only=False):
    """Clashes of an order's tractor parts `segments` [(truck_id, driver_id, start, end)] and trailer `spans` with the
    other orders: (drivers, trailers). `drivers`: the same driver on another tractor at the same time (refused only
    with the driving-rules clock). `trailers` only warns, the office plans trailers freely and the real one is checked when the loading is confirmed: the same
    trailer with another tractor, or the same tractor with two trailers. A loaded trailer waiting at a tractor change
    counts until it is picked up, except for the order that picks it up (`pickup`). Parallel local shuttles (same
    tractor, same trailer) are in neither list."""
    plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trucks")}
    names = {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM drivers")}
    trailer_plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trailers")}
    theirs_all = trailer_spans(db)
    during = lambda items, lo, hi: [s for s in items if s[2] < hi and s[3] > lo and not (len(s) > 4 and s[4])]
    tractors = lambda parts, lo, hi: {p[0] for p in parts if p[0] and p[2] < hi and p[3] > lo}
    plate_of = lambda span: trailer_plates.get(span[0]) or span[1] or "?"
    refused, other_trailer, used = [], [], {}
    by_day = by_day_orders(db)
    for order_id, (number, parts) in all_segments(db, exclude).items():
        if (day_only or order_id in by_day) and tractors_of(parts) == tractors_of(segments):
            continue
        for truck, driver, start, end in segments:
            for other in parts:
                lo, hi = max(start, other[2]), min(end, other[3])
                if lo >= hi:
                    continue
                if truck and truck == other[0]:
                    mine, theirs = during(spans, lo, hi), during(theirs_all.get(order_id, []), lo, hi)
                    if mine and theirs and not any(same_trailer(m, t) for m in mine for t in theirs):
                        other_trailer.append(f"{plates.get(truck, '?')} has trailer {plate_of(theirs[0])} on {number} at that time.")
                elif driver and driver == other[1]:
                    refused.append(f"{names.get(driver, '?')} drives {plates.get(other[0], 'another tractor')} on {number} at that time")
        for own in spans:
            for span in theirs_all.get(order_id, []):
                lo, hi = max(own[2], span[2]), min(own[3], span[3])
                if lo >= hi or not same_trailer(own, span):
                    continue
                if span[4]:
                    if not pickup:
                        used.setdefault((plate_of(span), "is still loaded with", "waiting for its next tractor"), []).append(number)
                    continue
                others = tractors(parts, lo, hi) - tractors(segments, lo, hi)
                if others:
                    who = ", ".join(sorted(plates.get(value, "?") for value in others))
                    used.setdefault((plate_of(span), "is also on", who), []).append(number)
    trailers = [f"Trailer {plate} {what} {', '.join(dict.fromkeys(numbers))} ({who})" + ("." if "loaded" in what else " at that time.")
                for (plate, what, who), numbers in used.items()]
    return list(dict.fromkeys(refused)), [*trailers, *dict.fromkeys(other_trailer)]


def refuse_clashes(refused, number=""):
    if refused:
        raise ValueError(f"{number + ': ' if number else ''}{'; '.join(refused)}. That is not possible: "
                         "change the times, the tractor or the driver.")


def saved_problems(db, order_id):
    """(refused, trailers) of a saved order as it is now, against the other orders (see `plan_problems`)."""
    order = item(db, "orders", order_id)
    stops = order_stop_rows(db, order_id)
    start, end = order_window(order, confirmed_times(db))
    mine = swap_spans(order["trailer_id"], order["trailer"], start, end,
                      [(parse_time(s["done_at"] or s["planned_at"]), s["pick_trailer_id"], s["pick_trailer"])
                       for s in stops if s["kind"] == "Trailer swap"])
    return plan_problems(db, stored_segments({**order, "pickup_at": stamp(start), "available_at": stamp(end)}, stops),
                         mine, order_id, pickup=bool(order.get("trailer_pickup")), day_only=bool(order["day_only"]))


def overlap_warning(db, order_id):
    """What the office reads after saving an order: the drivers and trailers planned twice, then the other orders at
    the same time."""
    drivers, trailers = saved_problems(db, order_id)
    notes = [*(note + "." for note in drivers), *trailers]
    rest = [number for number in order_overlaps(db, order_id) if not any(number in note for note in notes)]
    return " ".join([*notes, *([f"Same tractor, driver or trailer at the same time as {', '.join(rest)}."] if rest else [])])


def refuse_moved_clashes(db, order, stops, start, end):
    """An order with the driving-rules clock moved: a driver on two tractors refuses it, before anything is written.
    The others only warn."""
    if not uses_rules(order["plan"]):
        return
    moved = {**order, "pickup_at": stamp(start), "available_at": stamp(end)}
    refuse_clashes(plan_problems(db, stored_segments(moved, stops), [], order["id"])[0], order["number"])


def trailer_on_the_road(db, order, at):
    """The trip in transit that has this order's trailer at `at` with another tractor, or loaded and waiting for one."""
    for row in db.execute("SELECT * FROM orders WHERE status='In transit' AND id!=?", (order["id"],)).fetchall():
        other = dict(row)
        stops = order_stop_rows(db, other["id"])
        pending = next((s for s in stops if s["status"] != "Done"), None)
        if not pending or not stops[0]["done_at"] or parse_time(stops[0]["done_at"]) > at \
                or trailer_at(other, stops, pending["seq"]) != order["trailer_id"]:
            continue
        before = next((s for s in stops if s["seq"] == pending["seq"] - 1), None)
        if before and before["kind"] == "Tractor change" and not before.get("picked_up_at"):
            if order.get("trailer_pickup"):
                continue
            return f"is still loaded with {other['number']}, waiting in {item(db, 'locations', before['location_id'])['city']}"
        truck = segment_truck(other, stops, pending["seq"] - 1)
        if truck != order["truck_id"]:
            return f"is on the road with {item(db, 'trucks', truck)['plate'] if truck else 'another tractor'} ({other['number']})"
    return None


def change_trailer(db, data):
    """Another trailer for a planned trip, in one step. `also`: the tractor's other planned trips the office ticked,
    each with the same trailer as this one had. Times, stops, tractor and driver stay."""
    order = item(db, "orders", data.get("order_id"))
    if data.get("version"):
        refuse_if_changed(db, {"id": order["id"], "version": data["version"]})
    chosen = [order]
    for value in data.get("also") or []:
        other = item(db, "orders", value)
        if other["id"] != order["id"]:
            chosen.append(other)
    swaps = {}
    for one in chosen:
        if one["status"] != "Planned":
            raise ValueError(f"{one['number']} is {one['status'].lower()}: the trailer can be changed only before the loading is confirmed.")
        if one["truck_id"] != order["truck_id"] or one["trailer_id"] != order["trailer_id"]:
            raise Changed(f"{one['number']} was changed meanwhile. Close this window and try again.")
        refuse_if_invoiced(db, one)
        swaps[one["id"]] = next((s for s in order_stop_rows(db, one["id"]) if s["kind"] == "Trailer swap"), None)
    begin_write(db)
    trailer = selected_trailer(db, {"trailer_id": data.get("trailer_id") or "", "new_trailer": data.get("new_trailer") or ""}, True)
    trailer_id, plate = (trailer["id"], trailer["plate"]) if trailer else (None, "")
    if trailer_id == order["trailer_id"]:
        raise ValueError(f"{order['number']} already has {'trailer ' + plate if plate else 'no trailer'}.")
    for one in chosen:
        swap = swaps[one["id"]]
        if swap and trailer_id and swap["pick_trailer_id"] == trailer_id:
            raise ValueError(f"{one['number']} picks up {plate} later, at its trailer swap. Choose another trailer.")
    for one in chosen:
        # A trip that was to collect a loaded parked trailer no longer does with another one.
        db.execute("UPDATE orders SET trailer_id=?, trailer=?, trailer_pickup=0 WHERE id=?", (trailer_id, plate, one["id"]))
        if swaps[one["id"]]:
            db.execute("UPDATE order_stops SET drop_trailer_id=?, drop_trailer=? WHERE id=?", (trailer_id, plate, swaps[one["id"]]["id"]))
    numbers = ", ".join(one["number"] for one in chosen)
    warnings = [note for one in chosen for note in saved_problems(db, one["id"])[1]]
    return {"message": f"{numbers}: {'trailer ' + plate if plate else 'no trailer'}.", "warning": " ".join(dict.fromkeys(warnings))}


def overlap_map(db):
    """Daily planning ⚠: {order_id: [numbers of the other orders using the same tractor, driver or trailer at the same
    time]} for every active order (shuttles included). Two trips both delivered are history: no ⚠."""
    lanes, tractors, by_day = {}, {}, by_day_orders(db)
    for order_id, (number, parts) in all_segments(db).items():
        tractors[order_id] = tractors_of(parts)
        for truck, driver, start, end, *_ in parts:
            for key in (("truck", truck), ("driver", driver)):
                if key[1]:
                    lanes.setdefault(key, []).append((start, end, order_id, number))
    rows = list(db.execute("SELECT id, number, status FROM orders WHERE status!='Cancelled'"))
    numbers = {row["id"]: row["number"] for row in rows}
    done = {row["id"] for row in rows if row["status"] == "Completed"}
    for order_id, spans in trailer_spans(db).items():
        for tid, plate, start, end, _ in spans:
            key = ("trailer", tid) if tid else ("plate", plate.casefold())
            lanes.setdefault(key, []).append((start, end, order_id, numbers.get(order_id, "")))
    found = {}
    for items in lanes.values():
        items.sort(key=lambda x: x[0])
        for index, (start, end, order_id, number) in enumerate(items):
            for other in items[index + 1:]:
                if other[0] >= end:
                    break
                if (order_id in by_day or other[2] in by_day) and tractors.get(order_id) == tractors.get(other[2]):
                    continue
                if other[2] != order_id and other[1] > start and not (order_id in done and other[2] in done):
                    found.setdefault(order_id, set()).add(other[3])
                    found.setdefault(other[2], set()).add(number)
    return {order_id: sorted(values) for order_id, values in found.items()}


def tractor_segments(order, stops):
    """Which tractor and driver have the order when: [(truck_id, driver_id, start, end, first_seq, last_seq)].
    A tractor change ends the previous tractor's part when the trailer is left (confirmed, else planned end of the
    stop) and starts the next tractor's part when it takes the trailer. Without a change: one part, the whole order."""
    truck, driver, start, first, parts = order["truck_id"], order["driver_id"], parse_time(order["pickup_at"]), 1, []
    for stop in stops:
        if stop["kind"] == "Tractor change":
            parts.append((truck, driver, start, parse_time(stop["done_at"] or stop["planned_end_at"]), first, stop["seq"]))
            truck, driver = stop.get("truck_id"), stop.get("driver_id")
            start = parse_time(stop.get("picked_up_at") or stop.get("pickup_at") or stop["done_at"] or stop["planned_at"])
            first = stop["seq"]
    last = max((stop["seq"] for stop in stops), default=1)
    parts.append((truck, driver, start, parse_time(order["available_at"]), first, last))
    return parts


def all_segments(db, exclude=0):
    """Tractor parts of every active order (except `exclude`): {order_id: (number, parts)}."""
    changes = {}
    for row in db.execute("SELECT * FROM order_stops WHERE kind='Tractor change' ORDER BY order_id, seq"):
        changes.setdefault(row["order_id"], []).append({key.lower(): row[key] for key in row.keys()})
    result = {}
    confirmed = confirmed_times(db)  # a completed order: its confirmed loading → delivery
    for row in db.execute("SELECT id, number, truck_id, driver_id, pickup_at, available_at FROM orders "
                          "WHERE status!='Cancelled' AND id!=?", (exclude,)):
        start, end = order_window(row, confirmed)
        order = {**dict(row), "pickup_at": stamp(start), "available_at": stamp(end)}
        result[row["id"]] = (row["number"], tractor_segments(order, changes.get(row["id"], [])))
    return result


def conflicts(db, truck, driver, trailer, start, end, exclude=0, trailer_id=None, trailer_ids=(), segments=None, day_only=False):
    """Orders that already use the tractor, driver or trailer at that time. `segments` are this order's tractor parts
    [(truck_id, driver_id, start, end)] when it has a tractor change; the trailer is checked over the whole order."""
    found = []
    mine = segments or [(truck, driver, start, end)]
    wanted = {value for value in (trailer_id, *trailer_ids) if value}
    plate = (trailer or "").casefold()
    spans = trailer_spans(db)
    by_day = by_day_orders(db)
    for order_id, (number, parts) in all_segments(db, exclude).items():
        if (day_only or order_id in by_day) and tractors_of(parts) == tractors_of(mine):
            continue
        same = any(((t and t == other[0]) or (d and d == other[1])) and a < other[3] and b > other[2]
                   for t, d, a, b in mine for other in parts)
        same = same or any((tid in wanted or (plate and text_plate.casefold() == plate)) and start < b and end > a
                           for tid, text_plate, a, b, _ in spans.get(order_id, []))
        if same:
            found.append(number)
    return found


def plan_segments(truck, driver, stops, plan):
    """Tractor parts of an order being saved (stops with their planned times)."""
    planned = [{"kind": stop["kind"], "seq": seq, "planned_at": times["start_at"], "planned_end_at": times["end_at"],
                "done_at": None, "truck_id": (stop.get("truck") or {}).get("id"),
                "driver_id": (stop.get("driver") or {}).get("id"), "pickup_at": stop.get("pickup_at")}
               for seq, (stop, times) in enumerate(zip(stops, plan["stops"]), start=1)]
    order = {"truck_id": truck["id"], "driver_id": driver["id"], "pickup_at": plan["stops"][0]["start_at"],
             "available_at": plan["available_at"]}
    return [part[:4] for part in tractor_segments(order, planned)]


def stored_segments(order, stops):
    return [part[:4] for part in tractor_segments(order, stops)]


def save_stops(db, order_id, stops, plan, tokens=None):
    """`tokens`: the next drivers' links by stop number, kept when an order is edited."""
    db.execute("DELETE FROM order_stops WHERE order_id=?", (order_id,))
    for seq, (stop, times) in enumerate(zip(stops, plan["stops"]), start=1):
        drop, pick, material = stop.get("drop"), stop.get("pick"), stop.get("material")
        db.execute("""INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at,
                handling_hours, leg_km, leg_hours, drop_trailer_id, drop_trailer, pick_trailer_id, pick_trailer,
                material_id, material, weight_kg, truck_id, driver_id, driver_token, pickup_at, day_only)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (order_id, seq, stop["kind"], stop["location"]["id"], times["start_at"], times["end_at"],
             stop["handling_hours"], stop["leg_km"], stop["leg_hours"],
             drop["id"] if drop else None, drop["plate"] if drop else "",
             pick["id"] if pick else None, pick["plate"] if pick else "",
             material["id"] if material else None, material_label(material) if material else "",
             stop.get("weight_kg"), (stop.get("truck") or {}).get("id"), (stop.get("driver") or {}).get("id"),
             (tokens or {}).get(seq) if stop["kind"] == "Tractor change" else None,
             stop.get("pickup_at") if stop["kind"] == "Tractor change" else None,
             1 if plan.get("timing") == "manual" and stop.get("day_only") else 0))


def repeat_pickup(db, order_id):
    """The same trip again with the same tractor: it can load again after this order is unloaded and the tractor has
    driven back empty to the loading point (rounded up to 5 minutes)."""
    order = item(db, "orders", order_id)
    leg = missing_leg(item(db, "locations", order["unloading_id"]), item(db, "locations", order["loading_id"]),
                      item(db, "trucks", order["truck_id"]))
    at = parse_time(order["available_at"]) + timedelta(hours=leg[1] if leg else 0)
    at = at.replace(second=0, microsecond=0)
    at += timedelta(minutes=-at.minute % 5)
    return stamp(at)


FIRST_ORDER_NUMBER = 16011  # Witruck's loading orders (Ordenes de carga) went up to 16010; the app's own orders continue it.


def next_order_number(db):
    """The number of a new order made in the app: 16011, 16012… (orders imported from Witruck keep their WT- number)."""
    last = db.execute("SELECT max(CAST(number AS INTEGER)) FROM orders WHERE number GLOB '[0-9]*' "
                      "AND number NOT GLOB '*[^0-9]*'").fetchone()[0]
    return str(max(FIRST_ORDER_NUMBER, (last or 0) + 1))


def create_order(db, data):
    # All reads and checks first, then every write at the end: on Turso the writes go out as one batch.
    if data.get("id"):
        refuse_if_changed(db, data)
        refuse_if_invoiced(db, item(db, "orders", data["id"]))
        refuse_if_pay_closed(db, [data["id"]])
    begin_write(db)
    truck, driver, trailer_item, stops, pickup, initial, route, plan = build_plan(db, data)
    # Trailer plates typed as text are created with this order; give them ids now.
    new_trailers = {}
    for candidate in [trailer_item, *(stop.get("pick") for stop in stops)]:
        if candidate and candidate["id"] is None:
            candidate["id"] = new_trailers.setdefault(candidate["plate"], reserve_id(db, "trailers"))
    if uses_rules(plan) and not data.get("clock_confirmed"):
        raise ValueError("Confirm the driving clock and repositioning before saving the order.")
    trailer = trailer_item["plate"] if trailer_item else ""
    trailer_id = trailer_item["id"] if trailer_item else None
    segments = plan_segments(truck, driver, stops, plan)
    collision = conflicts(db, truck["id"], driver["id"], "", pickup, parse_time(plan["available_at"]), data.get("id",0),
                          segments=segments)
    # A trailer planned twice never blocks the order: the office is warned after saving (overlap_warning).
    if uses_rules(plan):
        refuse_clashes(plan_problems(db, segments, [], data.get("id", 0))[0])
    # Manual times (freestyle planning by day): the next load may be planned before the previous one is unloaded;
    # the office sees a warning. Driving-rules orders stay strictly one after the other.
    if collision and uses_rules(plan):
        busy = [row for row in db.execute("SELECT number, pickup_at, available_at FROM orders WHERE status!='Cancelled'")
                if row["number"] in collision]
        detail = "; ".join(f"{row['number']} until {parse_time(row['available_at']).astimezone(ZONE):%d.%m %H:%M}"
                           for row in busy)
        raise ValueError(f"Truck or driver is already assigned: {detail}. "
                         "Plan the new loading after that time (or change the ETA of that order first).")
    price = order_price(db, data, stops)
    lh, uh = stops[0]["handling_hours"], stops[-1]["handling_hours"]
    loading, unloading = stops[0]["location"], stops[-1]["location"]
    # Completed later orders are history: their clock no longer changes, so they never block an edit.
    later_driver_orders = db.execute("SELECT * FROM orders WHERE driver_id=? AND status NOT IN ('Cancelled','Completed') AND id!=?", (driver["id"],data.get("id",0))).fetchall()
    if any(parse_time(row["pickup_at"]) >= parse_time(plan["available_at"]) and uses_rules(row["plan"]) for row in later_driver_orders):
        raise ValueError("This driver already has a later order. Add jobs chronologically, or cancel and recreate later orders so their driving clocks stay consistent.")
    values = {"truck_id":truck["id"],"driver_id":driver["id"],"plate":truck["plate"],
              "trailer":trailer,"trailer_id":trailer_id,"driver_name":driver["name"],"carrier":driver["carrier"],
              "operation":truck["operation"],"loading_id":loading["id"],"unloading_id":unloading["id"],
              "pickup_at":stamp(pickup),"arrival_at":plan["arrival_at"],"unloading_at":plan["unloading_at"],
              "available_at":plan["available_at"],"distance_km":route["distance_km"],"driving_hours":route["driving_hours"],
              "loading_hours":lh,"unloading_hours":uh,"route_source":route["source"],
              "route_details":json.dumps(route),"notes":text(data,"notes",False,5000),
              "clock_input":json.dumps(initial),"plan":json.dumps(plan),
              "day_only":1 if stops[0].get("day_only") else 0,
              "trailer_pickup":1 if data.get("trailer_pickup") in (True,1,"1","true","on") else 0,**price}
    if data.get("id"):
        existing = item(db,"orders",data["id"])
        if existing["status"] != "Planned":
            raise ValueError("Only planned orders can be edited. Once a stop is confirmed, undo the confirmation first.")
        later = db.execute("SELECT * FROM orders WHERE driver_id=? AND id!=? AND status NOT IN ('Cancelled','Completed')", (existing["driver_id"],existing["id"])).fetchall()
        if any(parse_time(row["pickup_at"]) >= parse_time(existing["available_at"]) and uses_rules(row["plan"]) for row in later):
            raise ValueError("Later orders depend on this driver's clock. Cancel those orders before editing this one.")
        order_id = existing["id"]
        # Another route, or no trailer change any more: the client's km are worked out again.
        client_route = lambda rows, place: [place(s) for s in rows if s["kind"] in ("Loading", "Unloading")]
        if (client_route(order_stop_rows(db, order_id), lambda s: s["location_id"]) != client_route(stops, lambda s: s["location"]["id"])
                or not any(s["kind"] in ("Tractor change", "Trailer swap") for s in stops)):
            values["direct_km"] = None
        if existing["driver_id"] != driver["id"]:
            values["driver_token"] = None  # another driver: the old link stops working, the new driver gets a new one
    else:
        order_id = reserve_id(db, "orders")
    # The next drivers' links survive an edit, each only while that tractor change keeps its driver.
    tokens = {row["seq"]: row["driver_token"] for row in db.execute(
        "SELECT seq, driver_id, driver_token FROM order_stops WHERE order_id=? AND driver_token IS NOT NULL", (order_id,))
        if row["seq"] <= len(stops) and stops[row["seq"] - 1]["kind"] == "Tractor change"
        and (stops[row["seq"] - 1].get("driver") or {}).get("id") == row["driver_id"]} if data.get("id") else {}
    # Writes only from here on.
    for plate, trailer_new_id in new_trailers.items():
        db.execute("INSERT INTO trailers (id, plate) VALUES (?, ?)", (trailer_new_id, plate))
    if data.get("id"):
        db.execute("UPDATE orders SET " + ",".join(f"{key}=?" for key in values)+" WHERE id=?",(*values.values(),order_id))
    else:
        values = {"id": order_id, "number": next_order_number(db), **values}
        db.execute("INSERT INTO orders ("+",".join(values)+") VALUES ("+",".join("?" for _ in values)+")",tuple(values.values()))
    save_stops(db, order_id, stops, plan, tokens)
    remember_driver(db, truck["id"], driver["id"], stamp(pickup), order_id)
    for stop in order_stop_rows(db, order_id):
        if stop["kind"] == "Tractor change":
            remember_driver(db, stop["truck_id"], stop["driver_id"], stop["pickup_at"] or stop["planned_at"], order_id)
    return order_id


def remember_driver(db, truck_id, driver_id, start, order_id):
    """The tractor's driver (Tractors, Daily planning) is the one of its latest assignment: an order, or the part of an
    order it takes at a tractor change. An older trip entered later does not change it."""
    if not truck_id or not driver_id:
        return
    later = db.execute("SELECT 1 FROM orders WHERE truck_id=? AND id!=? AND status!='Cancelled' AND pickup_at>? LIMIT 1",
                       (truck_id, order_id, start)).fetchone() or \
        db.execute("SELECT 1 FROM order_stops s JOIN orders o ON o.id=s.order_id WHERE s.kind='Tractor change' AND s.truck_id=? "
                   "AND o.id!=? AND o.status!='Cancelled' AND COALESCE(s.pickup_at, s.planned_at)>? LIMIT 1",
                   (truck_id, order_id, start)).fetchone()
    if not later:
        db.execute("UPDATE trucks SET driver_id=? WHERE id=?", (driver_id, truck_id))


def order_stop_rows(db, order_id):
    return [dict(row) for row in db.execute("SELECT * FROM order_stops WHERE order_id=? ORDER BY seq", (order_id,))]


def park_trailer(db, trailer_id, location_id, at):
    if trailer_id:
        db.execute("UPDATE trailers SET parked_location_id=?, parked_at=? WHERE id=?", (location_id, at, trailer_id))


def truck_orders(db, truck_id, where="1=1", params=()):
    """Orders this tractor drives (its own, or a part taken at a tractor change), with their stops."""
    found = [dict(row) for row in db.execute(
        f"SELECT * FROM orders WHERE status!='Cancelled' AND {where} AND (truck_id=? OR id IN "
        "(SELECT order_id FROM order_stops WHERE kind='Tractor change' AND truck_id=?))", (*params, truck_id, truck_id))]
    stops = {}
    if found:
        for row in db.execute(f"SELECT * FROM order_stops WHERE order_id IN ({','.join('?' * len(found))}) ORDER BY order_id, seq",
                              [o["id"] for o in found]):
            stops.setdefault(row["order_id"], []).append(dict(row))
    return [(o, stops.get(o["id"], [])) for o in found]


def bringing_truck(order, stops, stop):
    """The tractor that is there at a stop: at a tractor change, the one that brings the trailer."""
    return segment_truck(order, stops, stop["seq"] - 1 if stop["kind"] == "Tractor change" else stop["seq"])


def newer_confirmations(db, truck_id, at, order_id=0):
    """Other orders on which this tractor already has a stop confirmed after `at` (a back-dated confirmation)."""
    if not truck_id:
        return []
    found = []
    for order, stops in truck_orders(db, truck_id, "id!=? AND id IN (SELECT order_id FROM order_stops WHERE status='Done' "
                                     "AND substr(done_at, 1, 10)>=?)", (order_id or 0, stamp(at - timedelta(days=1))[:10])):
        if any(s["status"] == "Done" and s["done_at"] and parse_time(s["done_at"]) > at and bringing_truck(order, stops, s) == truck_id
               for s in stops):
            found.append(order["number"])
    return found


def carried_by(db, truck_id, trailer_id, order_id=0):
    """Another order in transit on which this tractor still has this trailer (loaded, not delivered yet)."""
    for order, stops in truck_orders(db, truck_id, "status='In transit' AND id!=?", (order_id or 0,)):
        pending = next((s for s in stops if s["status"] != "Done"), None)
        before = next((s for s in stops if pending and s["seq"] == pending["seq"] - 1), None)
        if not pending or (before and before["kind"] == "Tractor change" and not before.get("picked_up_at")):
            continue  # left parked for the next tractor
        if trailer_at(order, stops, pending["seq"]) == trailer_id and segment_truck(order, stops, pending["seq"] - 1) == truck_id:
            return order["number"]
    return None


def attach_trailer(db, truck_id, trailer_id, plates, place=None, at=None, order_id=0):
    """The trailer is now physically on this tractor: not parked, and the tractor's current trailer. The trailer the
    tractor had until now stays parked where it hooks the new one (`place`), so it is not lost — unless another trip in
    transit of this tractor still carries it, or the tractor already has later confirmed stops (a back-dated
    confirmation: the newest event wins and nothing moves). Returns notes for the office."""
    notes = []
    if trailer_id:
        plate = plates[trailer_id]
        if place and truck_id:
            later = newer_confirmations(db, truck_id, parse_time(at), order_id) if at else []
            if later:
                return [later_note(db, truck_id, later)]
            old = db.execute("SELECT trailer_id FROM trucks WHERE id=?", (truck_id,)).fetchone()
            if old and old[0] and old[0] != trailer_id:
                busy = carried_by(db, truck_id, old[0], order_id)
                if busy:
                    city = item(db, "locations", place)["city"]
                    notes.append(f"{plates.get(old[0], '?')} is still on {busy}: it was not parked here. "
                                 f"Add a Trailer swap if it really stayed at {city}.")
                else:
                    park_trailer(db, old[0], place, at)
        db.execute("UPDATE trailers SET parked_location_id=NULL, parked_at=NULL WHERE id=?", (trailer_id,))
        # A trailer is on one tractor at a time: another tractor that had it as current trailer loses it.
        for other in db.execute("SELECT plate FROM trucks WHERE trailer_id=? AND id!=?", (trailer_id, truck_id)).fetchall():
            notes.append(f"{plate} was on {other['plate']}; {other['plate']} now has no trailer.")
        db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=? AND id!=?", (trailer_id, truck_id))
        db.execute("UPDATE trucks SET trailer_id=?, trailer=? WHERE id=?", (trailer_id, plate, truck_id))
    return notes


def later_note(db, truck_id, later):
    plate = item(db, "trucks", truck_id)["plate"]
    return (f"{plate} already has later confirmed stops ({', '.join(later)}): its trailer and the parked trailers "
            "were left as they are.")


def trailer_state(db):
    """Each tractor's current trailer and each trailer's parking, to see what a confirmation changed."""
    return ({row["id"]: row["trailer_id"] for row in db.execute("SELECT id, trailer_id FROM trucks")},
            {row["id"]: [row["parked_location_id"], row["parked_at"]] for row in
             db.execute("SELECT id, parked_location_id, parked_at FROM trailers")})


def state_change(before, after):
    trucks = {str(k): [before[0].get(k), v] for k, v in after[0].items() if before[0].get(k) != v}
    trailers = {str(k): [before[1].get(k, [None, None]), v] for k, v in after[1].items() if before[1].get(k) != v}
    return {"trucks": trucks, "trailers": trailers}


def restore_state(db, saved, plates):
    """Undo: put back what the confirmation changed, where nothing else changed it since."""
    for truck, (old, new) in saved.get("trucks", {}).items():
        db.execute("UPDATE trucks SET trailer_id=?, trailer=? WHERE id=? AND trailer_id IS ?",
                   (old, plates.get(old, "") if old else "", int(truck), new))
    for trailer, (old, new) in saved.get("trailers", {}).items():
        db.execute("UPDATE trailers SET parked_location_id=?, parked_at=? WHERE id=? AND parked_location_id IS ? AND parked_at IS ?",
                   (*old, int(trailer), *new))


def segment_truck(order, stops, seq):
    """The tractor that has the order at stop `seq` (after any tractor change before or at it)."""
    truck = order["truck_id"]
    for stop in stops:
        if stop["seq"] <= seq and stop["kind"] == "Tractor change":
            truck = stop.get("truck_id")
    return truck


def trailer_at(order, stops, seq):
    """The trailer of the order when it reaches stop `seq` (after swaps before it)."""
    trailer = order["trailer_id"]
    for stop in stops:
        if stop["seq"] < seq and stop["kind"] == "Trailer swap":
            trailer = stop["pick_trailer_id"]
    return trailer


def assign_tractor(db, data):
    """Choose (or change) the tractor that takes the trailer at a tractor change, and when: also the tractor that left it
    there, days later. The trailer stays parked until it is picked up (button, or the next stop confirmed); the later
    stops move when the pickup makes them late."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    refuse_if_pay_closed(db, [order["id"]])  # the drivers of its parts share its money
    if order["status"] in ("Cancelled", "Completed"):
        raise ValueError(f"This order is {order['status'].lower()}.")
    stops = order_stop_rows(db, order["id"])
    try:
        stop = next(s for s in stops if s["seq"] == int(data.get("seq")) and s["kind"] == "Tractor change")
    except (TypeError, ValueError, StopIteration):
        raise ValueError("Choose a valid tractor change.") from None
    truck = item(db, "trucks", data["truck_id"]) if data.get("truck_id") else None
    driver_id = data.get("driver_id") or (truck["driver_id"] if truck else None)
    driver = item(db, "drivers", driver_id) if driver_id else None
    if stop.get("picked_up_at"):
        raise ValueError("The trailer was already picked up here. Undo the next stop's confirmation to change the tractor.")
    left = parse_time(stop["done_at"] or stop["planned_end_at"])
    wanted = data.get("pickup_at")
    pickup = left if not wanted else at_hour(wanted, DAY_START) if only_day(wanted) else parse_time(wanted)
    pickup = max(pickup, left)  # never before the trailer is left there
    begin_write(db)
    stop["pickup_at"] = stamp(pickup) if truck else None
    warning = ""
    same_driver = stop.get("driver_id") == (driver["id"] if driver else None)
    stop.update(truck_id=truck["id"] if truck else None, driver_id=driver["id"] if driver else None)
    if truck or driver:
        part = [p[:4] for p in tractor_segments(order, stops) if p[4] == stop["seq"]]
        clash = conflicts(db, None, None, "", parse_time(order["pickup_at"]), parse_time(order["available_at"]),
                          order["id"], segments=part)
        if clash:
            warning = f"{truck['plate'] if truck else driver['name']} is also on {', '.join(clash)} at that time."
    # Another driver gets a new link; the old one stops working.
    db.execute("UPDATE order_stops SET truck_id=?, driver_id=?, driver_token=?, pickup_at=? WHERE id=?",
               (stop["truck_id"], stop["driver_id"], stop.get("driver_token") if same_driver else None, stop["pickup_at"],
                stop["id"]))
    # The next stop cannot be reached before the pickup plus its driving time: later stops move when needed.
    moved = ""
    after = [s for s in stops if s["seq"] > stop["seq"]]
    if truck and after and after[0]["status"] != "Done":
        earliest = pickup + timedelta(hours=after[0]["leg_hours"] or 0)
        if earliest > parse_time(after[0]["planned_at"]):
            last = shift_stops(db, order, stops, after[0]["seq"], earliest)
            moved = f"; delivery now {parse_time(last['planned_at']).astimezone(ZONE):%d.%m}"
    place = item(db, "locations", stop["location_id"])["city"]
    if truck:
        remember_driver(db, truck["id"], stop["driver_id"], stop["pickup_at"] or stamp(pickup), order["id"])
    if not truck:
        return {"message": f"No tractor chosen: the trailer waits in {place}.", "warning": warning}
    return {"message": f"{truck['plate']} takes the trailer in {place} on {pickup.astimezone(ZONE):%d.%m}{moved}.", "warning": warning}


def relay_picked_up(db, data):
    """The next tractor took the parked trailer: it is on that tractor from now (or the time given)."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    stops = order_stop_rows(db, order["id"])
    try:
        stop = next(s for s in stops if s["seq"] == int(data.get("seq")) and s["kind"] == "Tractor change")
    except (TypeError, ValueError, StopIteration):
        raise ValueError("Choose a valid tractor change.") from None
    if stop["status"] != "Done":
        raise ValueError("The trailer is not left there yet: confirm the parking first.")
    if not stop["truck_id"]:
        raise ValueError("Choose the tractor that takes the trailer first.")
    if stop.get("picked_up_at"):
        raise ValueError("Already picked up.")
    at = max(happened(data.get("at"), stop.get("pickup_at") or stop["done_at"]), parse_time(stop["done_at"]))
    begin_write(db)
    notes = pick_up_trailer(db, order, stops, stop, at)
    truck = item(db, "trucks", stop["truck_id"])
    return {"message": " ".join([f"{truck['plate']} has the trailer now.", *notes])}


def pick_up_trailer(db, order, stops, stop, at):
    plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trailers")}
    db.execute("UPDATE order_stops SET picked_up_at=? WHERE id=?", (stamp(at), stop["id"]))
    stop["picked_up_at"] = stamp(at)
    return attach_trailer(db, stop["truck_id"], trailer_at(order, stops, stop["seq"] + 1), plates, stop["location_id"], stamp(at),
                          order["id"])


def shift_stops(db, order, stops, seq, new):
    """Move stop `seq` to `new` and the later unconfirmed stops by the same amount; the order's times follow."""
    stop = next(s for s in stops if s["seq"] == seq)
    delta = new - parse_time(stop["planned_at"])
    for s in stops:
        if s["seq"] >= seq and s["status"] != "Done":
            s["planned_at"] = stamp(parse_time(s["planned_at"]) + delta)
            s["planned_end_at"] = stamp(parse_time(s["planned_end_at"]) + delta)
            db.execute("UPDATE order_stops SET planned_at=?, planned_end_at=? WHERE id=?",
                       (s["planned_at"], s["planned_end_at"], s["id"]))
    first, last = stops[0], stops[-1]
    plan = json.loads(order["plan"] or "{}")
    plan.update(arrival_at=last["planned_at"], unloading_at=last["planned_at"], available_at=last["planned_end_at"],
                eta_updated_at=stamp(datetime.now(UTC)))
    plan["stops"] = [{"arrival_at": s["planned_at"], "start_at": s["planned_at"], "end_at": s["planned_end_at"],
                      "day_only": bool(s["day_only"])} for s in stops]
    db.execute("UPDATE orders SET pickup_at=?, arrival_at=?, unloading_at=?, available_at=?, plan=? WHERE id=?",
               (first["planned_at"], last["planned_at"], last["planned_at"], last["planned_end_at"], json.dumps(plan), order["id"]))
    order.update(available_at=last["planned_end_at"], plan=json.dumps(plan))
    return last


def park_after_stop(db, data):
    """🅿 Parked: after stop `seq` the loaded trailer is left at a place (that stop's place, or another one such as the
    base) and waits there, pending to unload, until another tractor takes it to the next stops. A tractor change with
    no tractor yet is added to the order. When stop `seq` is already confirmed the trailer is parked now (at `done_at`):
    it is taken off the tractor and the first tractor is free from there."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    refuse_if_pay_closed(db, [order["id"]])  # the drivers of its parts share its money
    if order["status"] in ("Cancelled", "Completed"):
        raise ValueError(f"This order is {order['status'].lower()}.")
    stops = order_stop_rows(db, order["id"])
    try:
        seq = int(data.get("seq"))
        stop = next(s for s in stops if s["seq"] == seq)
    except (TypeError, ValueError, StopIteration):
        raise ValueError("Choose a valid stop.") from None
    after = [s for s in stops if s["seq"] > seq]
    if not after:
        raise ValueError("The trailer is parked before the final unloading, not after it.")
    if stop["kind"] == "Tractor change" or after[0]["kind"] == "Tractor change":
        raise ValueError("The trailer is already left here for another tractor.")
    if after[0]["status"] == "Done":
        raise ValueError("Later stops are already confirmed. Undo them first.")
    if not order["trailer_id"] and not trailer_at(order, stops, seq + 1):
        raise ValueError("This order has no trailer to park.")
    here = item(db, "locations", stop["location_id"])
    place = item(db, "locations", data["location_id"]) if data.get("location_id") else here
    truck_id = segment_truck(order, stops, seq)
    if not truck_id:
        raise ValueError("No tractor has the trailer at this stop yet: choose it first.")
    truck = item(db, "trucks", truck_id)
    nxt = item(db, "locations", after[0]["location_id"])
    # Km: to the parking place (0 when it is this stop's place), and from it to the next stop.
    to_park = missing_leg(here, place, truck) or (0, 0, "")
    from_park = (missing_leg(place, nxt, truck) or (0, 0, "")) if place["id"] != here["id"] else None
    left = parse_time(stop["done_at"] or stop["planned_end_at"]) + timedelta(hours=to_park[1])
    confirm = stop["status"] == "Done"
    at = None
    if confirm:
        at = max(happened(data.get("done_at"), stop["done_at"]), parse_time(stop["done_at"]))
        left = at
    begin_write(db)
    # The client's km (invoice) stay the route's, as on a trip without a swap: the way through the base is ours.
    if order.get("direct_km") is None and order["distance_km"] and not any(s["kind"] in ("Tractor change", "Trailer swap") for s in stops):
        db.execute("UPDATE orders SET direct_km=? WHERE id=?", (order["distance_km"], order["id"]))
    # Make room for the new stop (seq is unique per order: shift through negative numbers).
    db.execute("UPDATE order_stops SET seq=-(seq+1) WHERE order_id=? AND seq>?", (order["id"], seq))
    db.execute("UPDATE order_stops SET seq=-seq WHERE order_id=? AND seq<0", (order["id"],))
    db.execute("""INSERT INTO order_stops (order_id, seq, kind, location_id, planned_at, planned_end_at, handling_hours,
            leg_km, leg_hours, status, done_at, driver_done_at, day_only) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (order["id"], seq + 1, "Tractor change", place["id"], stamp(left), stamp(left + timedelta(minutes=15)),
                0.25, to_park[0], to_park[1], "Done" if confirm else "Planned", stamp(at) if at else None,
                stamp(at) if at else None, stop["day_only"]))
    if from_park:
        db.execute("UPDATE order_stops SET leg_km=?, leg_hours=? WHERE order_id=? AND seq=?",
                   (from_park[0], from_park[1], order["id"], seq + 2))
    route = json.loads(order["route_details"] or "{}")
    legs = [dict(row) for row in db.execute(
        "SELECT s.leg_km, s.leg_hours, l.city FROM order_stops s JOIN locations l ON l.id=s.location_id "
        "WHERE s.order_id=? ORDER BY s.seq", (order["id"],))]
    route["legs"] = [{"from": a["city"], "to": b["city"], "distance_km": b["leg_km"], "driving_hours": b["leg_hours"]}
                     for a, b in zip(legs, legs[1:])]
    route["distance_km"] = round(sum(b["leg_km"] for b in legs[1:]), 1)
    route["driving_hours"] = round(sum(b["leg_hours"] for b in legs[1:]), 4)
    plan = json.loads(order["plan"] or "{}")
    if isinstance(plan.get("stops"), list) and len(plan["stops"]) >= seq:
        plan["stops"].insert(seq, {"arrival_at": stamp(left), "start_at": stamp(left), "end_at": stamp(left), "next_day": False,
                                   "estimated": not confirm})
    db.execute("UPDATE orders SET distance_km=?, driving_hours=?, route_details=?, plan=? WHERE id=?",
               (route["distance_km"], route["driving_hours"], json.dumps(route), json.dumps(plan), order["id"]))
    if confirm:
        trailer_now = trailer_at(order, order_stop_rows(db, order["id"]), seq + 1)
        park_trailer(db, trailer_now, place["id"], stamp(at))
        db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=?", (trailer_now,))
        return {"message": f"Trailer parked in {place['city']}: {truck['plate']} is free. "
                           "Choose the tractor that takes it to the unloading."}
    return {"message": f"The trailer will be parked in {place['city']} after this stop; choose the tractor that takes it on."}


def tractor_km(order, stops, route=None):
    """Loaded km of each tractor part (a trailer left for another tractor splits the order); empty km are not
    counted: [{truck_id, driver_id, first, last, km}]."""
    result = []
    for truck, driver, _, _, first, last in tractor_segments(order, stops):
        km = sum(s["leg_km"] or 0 for s in stops if first < s["seq"] <= last)
        result.append({"truck_id": truck, "driver_id": driver, "first": first, "last": last, "km": round(km, 1)})
    return result


def happened(value, planned):
    """When something confirmed by the office happened: now (no value, or today's day), an hour, or another day at the
    planned hour."""
    if not value:
        return datetime.now(UTC).replace(second=0, microsecond=0)
    if not only_day(value):
        return parse_time(value)
    now = now_utc().replace(second=0, microsecond=0)
    day = date.fromisoformat(value)
    if day > local_day(now):
        raise ValueError("The confirmation day cannot be in the future.")
    return min(at_hour(value, parse_time(planned)), now) if day < local_day(now) else now


def complete_order(db, data):
    """Office shortcut when the driver forgot: confirm every pending stop, in order, each on its planned day (now when
    that is still to come). The loading asks about a trailer on the road with another tractor, as a single confirmation."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    if order["status"] in ("Cancelled", "Completed"):
        raise ValueError(f"This order is already {order['status'].lower()}.")
    stops = order_stop_rows(db, order["id"])
    # Every check comes before the first confirmation: a trip is never left half completed.
    for stop in stops:
        if stop["kind"] == "Tractor change" and not stop["truck_id"]:
            raise ValueError("Choose the tractor that takes the trailer at "
                             f"{item(db, 'locations', stop['location_id'])['city']} first, then complete the trip.")
    done, notes, result = [], [], {}
    for stop in (s for s in stops if s["status"] != "Done"):
        at = min(parse_time(stop["planned_at"]), now_utc().replace(second=0, microsecond=0))
        result = set_stop_status(db, {"order_id": order["id"], "seq": stop["seq"], "done_at": stamp(at),
                                      "check_trailer": data.get("check_trailer")})
        if result.get("ask"):
            return {**result, "seq": stop["seq"]}
        at = max([at, *(parse_time(s["done_at"]) for s in stops if s["seq"] < stop["seq"] and s["done_at"])])
        stop["done_at"] = stamp(at)
        done.append(f"{stop['kind'].lower()} {at.astimezone(ZONE):%d.%m}")
        notes += [result["message"].partition(" confirmed.")[2].strip(), result["warning"]]
    return {"status": result["status"], "message": f"{order['number']} completed: {', '.join(done)}.",
            "warning": " ".join(dict.fromkeys(note for note in notes if note))}


def set_stop_status(db, data):
    """Confirm (or undo) one stop. Stops are confirmed in order; the last unloading completes the order."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    if order["status"] == "Cancelled":
        raise ValueError("This order is cancelled.")
    stops = order_stop_rows(db, order["id"])
    try:
        seq = int(data.get("seq"))
        stop = next(s for s in stops if s["seq"] == seq)
    except (TypeError, ValueError, StopIteration):
        raise ValueError("Choose a valid stop.") from None
    place = item(db, "locations", stop["location_id"])["city"]
    plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trailers")}
    begin_write(db)
    if data.get("done", True):
        if stop["status"] == "Done":
            raise ValueError("This stop is already confirmed.")
        pending = [s for s in stops if s["seq"] < seq and s["status"] != "Done"]
        if pending:
            first = pending[0]
            raise ValueError(f"Confirm stop {first['seq']} ({first['kind'].lower()}, "
                             f"{item(db, 'locations', first['location_id'])['city']}) first.")
        at = happened(data.get("done_at"), stop["planned_at"])
        # Never before the previous stop: an hour that does not fit becomes that stop's.
        at = max([at, *(parse_time(s["done_at"]) for s in stops if s["seq"] < seq and s["done_at"])])
        if at > now_utc() + timedelta(minutes=15):
            raise ValueError("The confirmation time cannot be in the future (at most 15 minutes from now).")
        if seq == 1 and order["trailer_id"] and data.get("check_trailer"):
            used = trailer_on_the_road(db, order, at)
            if used:  # nothing is written: the office changes the trailer or confirms anyway
                return {"ask": f"Trailer {order['trailer']} {used}."}
        here = bringing_truck(order, stops, stop)
        # A back-dated confirmation: this tractor already has later confirmed stops, so its trailer and the parking stay.
        later = newer_confirmations(db, here, at, order["id"])
        notes = [later_note(db, here, later)] if later else []
        notes += unconfirmed_before(db, here, at, order["id"])
        before = trailer_state(db)
        db.execute("UPDATE order_stops SET status='Done', done_at=?, driver_done_at=? WHERE id=?", (stamp(at), stamp(at), stop["id"]))
        stop.update(status="Done", done_at=stamp(at))
        if seq == 1 and not later:
            notes += attach_trailer(db, order["truck_id"], order["trailer_id"], plates, stop["location_id"], stamp(at), order["id"])
        relay = next((s for s in stops if s["seq"] == seq - 1 and s["kind"] == "Tractor change"), None)
        picked = None
        if relay and relay["truck_id"] and not relay.get("picked_up_at"):
            notes += pick_up_trailer(db, order, stops, relay, max(parse_time(relay.get("pickup_at") or relay["done_at"]), parse_time(relay["done_at"])))
            picked = relay["id"]
        if stop["kind"] == "Trailer swap" and not later:
            park_trailer(db, stop["drop_trailer_id"], stop["location_id"], stamp(at))
            notes += attach_trailer(db, segment_truck(order, stops, seq - 1), stop["pick_trailer_id"], plates, stop["location_id"],
                                    stamp(at), order["id"])
        if stop["kind"] == "Tractor change" and not later:
            trailer_now = trailer_at(order, stops, seq)
            if stop["truck_id"] and (not stop.get("pickup_at") or parse_time(stop["pickup_at"]) <= at):
                # Handed over on the spot: the next tractor has it now.
                notes += attach_trailer(db, stop["truck_id"], trailer_now, plates, stop["location_id"], stamp(at), order["id"])
                db.execute("UPDATE order_stops SET picked_up_at=? WHERE id=?", (stamp(at), stop["id"]))
            else:
                # Nobody takes it yet: it waits, loaded, where it was left.
                park_trailer(db, trailer_now, stop["location_id"], stamp(at))
                db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE trailer_id=?", (trailer_now,))
        # What this confirmation changed on the tractors and trailers: its undo puts it back.
        change = state_change(before, trailer_state(db))
        if picked:
            change["pickup"] = picked
        db.execute("UPDATE order_stops SET undo_state=? WHERE id=?", (json.dumps(change), stop["id"]))
        message = f"{stop['kind']} in {place} confirmed."
        moved = [note for note in notes if " now has no trailer." in note]
        message = " ".join([message, *moved])
        notes = [note for note in notes if note not in moved]
    else:
        later = [s for s in stops if s["seq"] > seq and s["status"] == "Done"]
        if stop["status"] != "Done" or later:
            raise ValueError("Only the last confirmed stop can be undone.")
        db.execute("UPDATE order_stops SET status='Planned', done_at=NULL, driver_done_at=NULL, undo_state=NULL WHERE id=?",
                   (stop["id"],))
        undone_at = stop["done_at"]
        stop.update(status="Planned", done_at=None)
        notes = []
        saved = json.loads(stop.get("undo_state") or "null")
        restore = saved if saved and (seq == 1 or saved.get("pickup")) else None
        if restore:
            # The loading (or the stop whose confirmation picked up the parked trailer): the trailers as before it.
            restore_state(db, restore, plates)
            if restore.get("pickup"):
                db.execute("UPDATE order_stops SET picked_up_at=NULL WHERE id=?", (restore["pickup"],))
        if stop["kind"] == "Trailer swap" and not restore:
            # Back to the situation before the swap: the picked trailer waits at the swap point.
            park_trailer(db, stop["pick_trailer_id"], stop["location_id"], undone_at)
            here = segment_truck(order, stops, seq - 1)
            if stop["drop_trailer_id"]:
                attach_trailer(db, here, stop["drop_trailer_id"], plates)
            else:
                # The tractor arrived at the swap without a trailer: it no longer has the picked one.
                db.execute("UPDATE trucks SET trailer_id=NULL, trailer='' WHERE id=? AND trailer_id=?",
                           (here, stop["pick_trailer_id"]))
        if stop["kind"] == "Tractor change":
            db.execute("UPDATE order_stops SET picked_up_at=NULL WHERE id=?", (stop["id"],))
        if stop["kind"] == "Tractor change" and not restore:
            # Back on the tractor that brought it; the next tractor gets back the trailer it left here then.
            if stop["truck_id"] and stop.get("picked_up_at"):
                left = db.execute("SELECT id FROM trailers WHERE parked_location_id=? AND parked_at=? AND id!=?",
                                  (stop["location_id"], stop["picked_up_at"], trailer_at(order, stops, seq) or 0)).fetchone()
                if left:
                    attach_trailer(db, stop["truck_id"], left[0], plates)
            attach_trailer(db, segment_truck(order, stops, seq - 1), trailer_at(order, stops, seq), plates)
        message = f"{stop['kind']} in {place} set back to planned."
    done = [s for s in stops if s["status"] == "Done"]
    status = "Completed" if len(done) == len(stops) else "In transit" if done else "Planned"
    delivered = stops[-1]["done_at"] if status == "Completed" else None
    # The truck is free from the confirmed delivery, not the planned one (undo restores the plan).
    available = stops[-1]["planned_end_at"]
    if delivered and (not uses_rules(order["plan"]) or parse_time(delivered) < parse_time(available)):
        # A rules-clock order is only moved earlier: later clocks were carried from its planned end.
        available = delivered
    db.execute("UPDATE orders SET status=?, delivered_at=?, available_at=? WHERE id=?",
               (status, delivered, available, order["id"]))
    warning = ""
    if delivered:
        ended = {**order, "available_at": available}
        clash = conflicts(db, order["truck_id"], order["driver_id"], order["trailer"], parse_time(order["pickup_at"]),
                          parse_time(available), order["id"], trailer_id=order["trailer_id"],
                          segments=stored_segments(ended, stops), day_only=order["day_only"])
        if clash:
            warning = f"The confirmed delivery overlaps with {', '.join(clash)}. Check the next order."
    warning = " ".join([*dict.fromkeys(notes), *([warning] if warning else [])])
    return {"status": status, "message": message, "warning": warning}


def now_utc():
    """Now (a function, so tests can set the clock)."""
    return datetime.now(UTC)


def unconfirmed_before(db, truck_id, at, order_id):
    """Warnings: this tractor still has a trip in transit with a stop planned before `at` and not confirmed."""
    notes = []
    if not truck_id:
        return notes
    plate = None
    for order, stops in truck_orders(db, truck_id, "status='In transit' AND id!=?", (order_id,)):
        pending = next((s for s in stops if s["status"] != "Done"), None)
        if pending and parse_time(pending["planned_at"]) < at and bringing_truck(order, stops, pending) == truck_id:
            plate = plate or item(db, "trucks", truck_id)["plate"]
            what = f"{pending['kind'].lower()} in {item(db, 'locations', pending['location_id'])['city']}"
            notes.append(f"{plate} still has {order['number']} in transit: the {what} planned "
                         f"{parse_time(pending['planned_at']).astimezone(ZONE):%d.%m %H:%M} is not confirmed.")
    return notes


def order_overlaps(db, order_id):
    """Numbers of the other orders that use the same tractor, driver or trailer at the same time as this one."""
    order = item(db, "orders", order_id)
    stops = order_stop_rows(db, order["id"])
    return conflicts(db, order["truck_id"], order["driver_id"], order["trailer"], parse_time(order["pickup_at"]),
                     parse_time(order["available_at"]), order["id"], trailer_id=order["trailer_id"],
                     trailer_ids=[s["pick_trailer_id"] for s in stops if s["pick_trailer_id"]],
                     segments=stored_segments(order, stops), day_only=order["day_only"])


def set_card_order(db, data):
    """Daily planning: the cards of one tractor on one day in the order the dispatcher chose (freehand; no time
    changes). `items`: [{order_id, first}] from left to right."""
    day = str(data.get("day") or "")[:10]
    try:
        datetime.strptime(day, "%Y-%m-%d")
        truck_id = int(data.get("truck_id"))
        items = [(int(i["order_id"]), int(i.get("first") or 1)) for i in data.get("items") or []]
    except (TypeError, ValueError, KeyError):
        raise ValueError("Invalid card order.") from None
    item(db, "trucks", truck_id)
    begin_write(db)
    db.execute("DELETE FROM card_order WHERE day=? AND truck_id=?", (day, truck_id))
    for pos, (order_id, first) in enumerate(items):
        db.execute("INSERT OR REPLACE INTO card_order (day, truck_id, order_id, first_seq, pos) VALUES (?,?,?,?,?)",
                   (day, truck_id, order_id, first, pos))
    return {"message": "Order of the cards saved."}


def move_order(db, data):
    """Drag on Daily planning: the stops not yet confirmed move by `minutes` (earlier or later, other days too).
    A completed trip moves (or stretches) as a whole, its confirmed times with it."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    try:
        minutes = int(data.get("minutes"))
    except (TypeError, ValueError):
        raise ValueError("Choose how far to move the order.") from None
    if not minutes or abs(minutes) > 14 * 24 * 60:
        raise ValueError("Move the order by up to two weeks.")
    stops = order_stop_rows(db, order["id"])
    # `end`: the card is made longer or shorter (its right edge); otherwise the whole trip moves.
    stretch = data.get("end") in (True, 1, "1", "true")
    if order["status"] == "Completed":
        return retime_completed(db, order, stops, minutes, stretch)
    first = next((s for s in stops if s["status"] != "Done"), None)
    if first is None or order["status"] == "Cancelled":
        raise ValueError(f"{order['number']}: the unloading is already confirmed; it can no longer change."
                         if order["status"] not in ("Cancelled", "Completed") else
                         f"{order['number']} is {order['status'].lower()}; its times can no longer change.")
    if stretch:
        return stretch_order(db, order, stops, minutes)
    when = parse_time(first["planned_at"]) + timedelta(minutes=minutes)
    result = update_stop_eta(db, {"order_id": order["id"], "seq": first["seq"], "planned_at": stamp(when)})
    what = "loading" if first["kind"] == "Loading" and first["seq"] == 1 else first["kind"].lower()
    return {"message": f"{order['number']}: {what} on {when.astimezone(ZONE):%d.%m}.", "warning": result["warning"]}


def retime_completed(db, order, stops, minutes, stretch):
    """A completed trip (green card) moved or made longer/shorter: every time of it (planned and confirmed by the
    driver) moves, or stretches in proportion from its start. The client keeps seeing the real confirmation times."""
    refuse_if_invoiced(db, order)
    begin_write(db)
    start, end = parse_time(order["pickup_at"]), parse_time(order["available_at"])
    shift = timedelta(minutes=minutes)
    if stretch:
        if (end - start).total_seconds() <= 0 or (end + shift - start).total_seconds() < 15 * 60:
            raise ValueError(f"{order['number']}: a trip lasts at least 15 minutes.")
        factor = (end + shift - start) / (end - start)
        at = lambda value: stamp(start + (parse_time(value) - start) * factor) if value else value
    else:
        at = lambda value: stamp(parse_time(value) + shift) if value else value
    # A confirmed time that already happened cannot be moved to after now.
    now = datetime.now(UTC)
    if any(s["done_at"] and parse_time(s["done_at"]) <= now < parse_time(at(s["done_at"])) for s in stops):
        raise ValueError(f"{order['number']}: a confirmed time cannot be moved into the future.")
    for s in stops:
        s["planned_at"], s["planned_end_at"], s["done_at"] = at(s["planned_at"]), at(s["planned_end_at"]), at(s["done_at"])
    # Its confirmed times: from the confirmed loading to the delivery.
    refuse_moved_clashes(db, order, stops, parse_time(stops[0]["done_at"] or at(order["pickup_at"])),
                         parse_time(at(order["delivered_at"]) or at(order["available_at"])))
    for s in stops:
        db.execute("UPDATE order_stops SET planned_at=?, planned_end_at=?, done_at=? WHERE id=?",
                   (s["planned_at"], s["planned_end_at"], s["done_at"], s["id"]))
    first, last = stops[0], stops[-1]
    plan = json.loads(order["plan"] or "{}")
    plan.update(arrival_at=last["planned_at"], unloading_at=last["planned_at"], available_at=at(order["available_at"]),
                eta_updated_at=stamp(datetime.now(UTC)))
    plan["stops"] = [{"arrival_at": s["planned_at"], "start_at": s["planned_at"], "end_at": s["planned_end_at"],
                      "day_only": bool(s["day_only"])} for s in stops]
    values = (at(order["pickup_at"]), last["planned_at"], last["planned_at"], at(order["available_at"]),
              at(order["delivered_at"]), json.dumps(plan), order["id"])
    db.execute("UPDATE orders SET pickup_at=?, arrival_at=?, unloading_at=?, available_at=?, delivered_at=?, plan=? WHERE id=?", values)
    moved = {**order, "pickup_at": values[0], "available_at": values[3]}
    clash = conflicts(db, order["truck_id"], order["driver_id"], order["trailer"], parse_time(values[0]), parse_time(values[3]),
                      order["id"], trailer_id=order["trailer_id"], trailer_ids=[s["pick_trailer_id"] for s in stops if s["pick_trailer_id"]],
                      segments=stored_segments(moved, stops), day_only=order["day_only"])
    day = parse_time(values[4] or last["planned_at"]).astimezone(ZONE)
    what = ("longer" if minutes > 0 else "shorter") if stretch else "moved"
    return {"message": f"{order['number']}: {what}, delivered on {day:%d.%m} (the driver's confirmed times changed too).",
            "warning": ("Now overlaps with " + ", ".join(clash) + ". Check the next order.") if clash else ""}


def stretch_order(db, order, stops, minutes):
    """The card made longer or shorter: the trip ends `minutes` later (or earlier) and every stop not yet confirmed
    (loading, road, unloading) stretches with it, in proportion. Confirmed stops stay as they were."""
    refuse_if_invoiced(db, order)
    begin_write(db)
    done = [s for s in stops if s["status"] == "Done"]
    anchor = parse_time(done[-1]["done_at"] or done[-1]["planned_end_at"]) if done else parse_time(stops[0]["planned_at"])
    end = parse_time(stops[-1]["planned_end_at"])
    new_end = end + timedelta(minutes=minutes)
    if (end - anchor).total_seconds() <= 0 or (new_end - anchor).total_seconds() < 15 * 60:
        raise ValueError(f"{order['number']}: a trip lasts at least 15 minutes.")
    factor = (new_end - anchor) / (end - anchor)
    at = lambda value: stamp(anchor + (parse_time(value) - anchor) * factor)
    for s in stops:
        if s["status"] != "Done":
            s["planned_at"], s["planned_end_at"] = at(s["planned_at"]), at(s["planned_end_at"])
            s["handling_hours"] = round((parse_time(s["planned_end_at"]) - parse_time(s["planned_at"])).total_seconds() / 3600, 2)
    refuse_moved_clashes(db, order, stops, parse_time(stops[0]["planned_at"]), parse_time(stops[-1]["planned_end_at"]))
    for s in stops:
        if s["status"] != "Done":
            db.execute("UPDATE order_stops SET planned_at=?, planned_end_at=?, handling_hours=? WHERE id=?",
                       (s["planned_at"], s["planned_end_at"], s["handling_hours"], s["id"]))
    first, last = stops[0], stops[-1]
    plan = json.loads(order["plan"] or "{}")
    plan.update(arrival_at=last["planned_at"], unloading_at=last["planned_at"], available_at=last["planned_end_at"],
                eta_updated_at=stamp(datetime.now(UTC)))
    plan["stops"] = [{"arrival_at": s["planned_at"], "start_at": s["planned_at"], "end_at": s["planned_end_at"],
                      "day_only": bool(s["day_only"])} for s in stops]
    db.execute("UPDATE orders SET pickup_at=?, arrival_at=?, unloading_at=?, available_at=?, loading_hours=?, unloading_hours=?, "
               "plan=? WHERE id=?", (first["planned_at"], last["planned_at"], last["planned_at"], last["planned_end_at"],
                                     first["handling_hours"], last["handling_hours"], json.dumps(plan), order["id"]))
    moved = {**order, "pickup_at": first["planned_at"], "available_at": last["planned_end_at"]}
    clash = conflicts(db, order["truck_id"], order["driver_id"], order["trailer"], parse_time(first["planned_at"]),
                      parse_time(last["planned_end_at"]), order["id"], trailer_id=order["trailer_id"],
                      trailer_ids=[s["pick_trailer_id"] for s in stops if s["pick_trailer_id"]],
                      segments=stored_segments(moved, stops), day_only=order["day_only"])
    return {"message": f"{order['number']}: {'longer' if minutes > 0 else 'shorter'}, delivery on {parse_time(last['planned_at']).astimezone(ZONE):%d.%m}.",
            "warning": ("Now overlaps with " + ", ".join(clash) + ". Check the next order.") if clash else ""}


def update_stop_eta(db, data, refuse=True):
    """New planned arrival for a stop not yet confirmed (e.g. the driver calls with a new ETA).
    Later unconfirmed stops move by the same amount, so their handling times stay the same.
    `refuse`: the office's change is refused when it makes an impossible clash; a delay the driver reports is a fact
    (only the warning)."""
    order = item(db, "orders", data.get("order_id"))
    refuse_if_invoiced(db, order)
    if order["status"] in ("Cancelled", "Completed"):
        raise ValueError(f"This order is {order['status'].lower()}; its times can no longer change.")
    stops = order_stop_rows(db, order["id"])
    try:
        seq = int(data.get("seq"))
        stop = next(s for s in stops if s["seq"] == seq)
    except (TypeError, ValueError, StopIteration):
        raise ValueError("Choose a valid stop.") from None
    if stop["status"] == "Done":
        raise ValueError("This stop is already confirmed; undo the confirmation to change its time.")
    begin_write(db)
    wanted = data.get("planned_at")
    new = at_hour(wanted, parse_time(stop["planned_at"])) if only_day(wanted) else parse_time(wanted)
    # Never before the previous stop (its confirmation, or its plan when only the day is known).
    new = max([new, *(parse_time(s["done_at"]) for s in stops if s["seq"] < seq and s["done_at"]),
               *(parse_time(s["planned_end_at"]) for s in stops if s["seq"] == seq - 1 and s["status"] != "Done"
                 and (only_day(wanted) or local_day(new) < local_day(parse_time(s["planned_at"]))))])
    if only_day(wanted) or data.get("fixed"):
        stop["day_only"] = 1 if only_day(wanted) else 0
    delta = new - parse_time(stop["planned_at"])
    for s in stops:
        if s["seq"] >= seq and s["status"] != "Done":
            s["planned_at"] = stamp(parse_time(s["planned_at"]) + delta)
            s["planned_end_at"] = stamp(parse_time(s["planned_end_at"]) + delta)
    if refuse:
        refuse_moved_clashes(db, order, stops, parse_time(stops[0]["planned_at"]), parse_time(stops[-1]["planned_end_at"]))
    for s in stops:
        if s["seq"] >= seq and s["status"] != "Done":
            db.execute("UPDATE order_stops SET planned_at=?, planned_end_at=?, day_only=? WHERE id=?",
                       (s["planned_at"], s["planned_end_at"], s["day_only"], s["id"]))
    first, last = stops[0], stops[-1]
    plan = json.loads(order["plan"] or "{}")
    plan.update(arrival_at=last["planned_at"], unloading_at=last["planned_at"], available_at=last["planned_end_at"],
                eta_updated_at=stamp(datetime.now(UTC)))
    plan["stops"] = [{"arrival_at": s["planned_at"], "start_at": s["planned_at"], "end_at": s["planned_end_at"],
                      "day_only": bool(s["day_only"])} for s in stops]
    db.execute("UPDATE orders SET pickup_at=?, arrival_at=?, unloading_at=?, available_at=?, day_only=?, plan=? WHERE id=?",
               (first["planned_at"], last["planned_at"], last["planned_at"], last["planned_end_at"], first["day_only"],
                json.dumps(plan), order["id"]))
    place = item(db, "locations", stop["location_id"])["city"]
    when = lambda s: f"{s['planned_at'][8:10]}.{s['planned_at'][5:7]}" + ("" if s["day_only"] else f" {s['planned_at'][11:16]}")
    message = f"New ETA in {place}: {when(stop) if stop['day_only'] else stop['planned_at'][11:16]}"
    if stop is not last:
        message += f"; delivery now {when(last)}"
    moved = {**order, "pickup_at": first["planned_at"], "available_at": last["planned_end_at"]}
    clash = conflicts(db, order["truck_id"], order["driver_id"], order["trailer"], parse_time(first["planned_at"]),
                      parse_time(last["planned_end_at"]), order["id"], trailer_id=order["trailer_id"],
                      trailer_ids=[s["pick_trailer_id"] for s in stops if s["pick_trailer_id"]],
                      segments=stored_segments(moved, stops), day_only=order["day_only"])
    return {"message": message + ".", "warning": ("Now overlaps with " + ", ".join(clash) + ". Check the next order.") if clash else ""}


def clock_fields(clock):
    return {"drive_today":clock.day/60,"drive_since_break":clock.block/60,"duty_today":clock.duty/60,
            "drive_week":clock.weeks.get(week_key(clock.t),0)/60,
            "drive_previous_week":clock.weeks.get(week_key(clock.t-timedelta(days=7)),0)/60,
            "weekly_rest_due_in":max(0,(clock.weekly_due-clock.t).total_seconds()/3600)}


def carry_clock(db,data):
    driver = identity(data.get("driver_id"))
    wanted = data.get("pickup_at")
    at = auto_pickup(db, identity(data.get("truck_id")), wanted, int(data.get("id") or 0)) if only_day(wanted) else parse_time(wanted)
    all_orders = rows(db,"orders")
    previous = [o for o in all_orders if o["driver_id"]==driver and o["status"]!="Cancelled" and o["id"]!=data.get("id") and parse_time(o["available_at"])<=at]
    if not previous:
        return {"clock":clock_fields(Clock(at)),"message":"No prior order. Enter actual hours, or confirm a fresh-rest assumption."}
    order = max(previous,key=lambda o:parse_time(o["available_at"]))
    if not uses_rules(order["plan"]):
        return {"clock":clock_fields(Clock(at)),"message":f"{order['number']} uses manual times, so there is no planned clock to carry. Enter the driver's actual hours."}
    clock = Clock(parse_time(order["available_at"]),state=order["plan"]["end_state"])
    clock.advance_idle(at)
    return {"clock":clock_fields(clock),"message":f"Carried from {order['number']}. Unassigned gaps are assumed to be rest/breaks; verify against the tachograph."}
