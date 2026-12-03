"""Driver pay: what each driver earns in a month from the trips they drove, by pay type.

- Company driver: a % of what was invoiced for their trips (16% unless agreed otherwise).
- Autónomo internacional: the route prices are already net (16% retained on each route): they get the sum.
- Autónomo local: the sum less a % (8%) and a fixed monthly amount (1,000 € trailer).

A trip counts for the driver of each tractor part (a trailer parked for another tractor splits it by loaded km). A trip
that runs over the month end is split between the months: by default by its days in each month; the office can choose
another % for this month and the rest stays pending for the next one. Closing a driver's month records which % of each
trip was paid in it, so nothing is counted twice; cancelling the record makes those trips pending again.
Workshop jobs the office charged to an autónomo (workshop.py) are taken off that driver's pay of their pay month;
closing the month records them (and locks them), cancelling the record frees them again.
"""
import json
from datetime import datetime

import billing
import workshop
from common import item, text
from orders import tractor_segments
from planner import UTC, ZONE, number, parse_time, stamp
from tariffs import MIN_BILLED_KG

PAY_TYPES = {"employee": ("Company driver", 16.0, 0.0), "autonomo_int": ("Autónomo internacional", 16.0, 0.0),
             "autonomo_local": ("Autónomo local", 8.0, 1000.0)}


def _month_bounds(month):
    try:
        year, mon = int(month[:4]), int(month[5:7])
        start = datetime(year, mon, 1, tzinfo=ZONE)
    except (TypeError, ValueError):
        raise ValueError("Choose a month (YYYY-MM).") from None
    end = datetime(year + (mon == 12), mon % 12 + 1, 1, tzinfo=ZONE)
    return start.astimezone(UTC), end.astimezone(UTC)


def profiles(db):
    """Pay type of every driver: the one saved, else a guess (MalcomTrans → company driver; an autónomo whose tractor
    works international → autónomo internacional, else local)."""
    saved = {row["driver_id"]: dict(row) for row in db.execute("SELECT * FROM pay_profiles")}
    operation = {row["driver_id"]: row["operation"] for row in db.execute(
        "SELECT driver_id, operation FROM trucks WHERE driver_id IS NOT NULL AND archived_at IS NULL")}
    result = {}
    for driver in db.execute("SELECT id, name, carrier FROM drivers"):
        if driver["id"] in saved:
            p = saved[driver["id"]]
            result[driver["id"]] = {"pay_type": p["pay_type"], "pct": p["pct"], "monthly_fixed": p["monthly_fixed"], "saved": True}
            continue
        own = "malcom" in (driver["carrier"] or "malcom").casefold()
        kind = "employee" if own else "autonomo_int" if operation.get(driver["id"]) == "International" else "autonomo_local"
        result[driver["id"]] = {"pay_type": kind, "pct": PAY_TYPES[kind][1], "monthly_fixed": PAY_TYPES[kind][2], "saved": False}
    return result


def save_profile(db, data):
    driver = item(db, "drivers", data.get("driver_id"))
    kind = data.get("pay_type")
    if kind not in PAY_TYPES:
        raise ValueError("Choose the pay type.")
    pct = number(data, "pct", PAY_TYPES[kind][1], 0, 100)
    fixed = number(data, "monthly_fixed", PAY_TYPES[kind][2], 0, 100000)
    db.execute("INSERT INTO pay_profiles (driver_id, pay_type, pct, monthly_fixed) VALUES (?,?,?,?) "
               "ON CONFLICT(driver_id) DO UPDATE SET pay_type=excluded.pay_type, pct=excluded.pct, "
               "monthly_fixed=excluded.monthly_fixed", (driver["id"], kind, pct, fixed))
    return {"message": f"{driver['name']}: {PAY_TYPES[kind][0]} saved."}


def pay_amount(kind, pct, fixed, counted):
    """(pay, deducted) for a month's counted amount."""
    if kind == "employee":
        pay = counted * pct / 100
        return round(pay, 2), round(counted - pay, 2)
    if kind == "autonomo_local":
        kept = counted * pct / 100
        return round(counted - kept - fixed, 2), round(kept + fixed, 2)
    return round(counted, 2), 0.0  # autónomo internacional: the route prices are already net


def _parts(db, month_end):
    """Every tractor part of a trip that started before `month_end`: its driver, times, km and share of the amount."""
    lines = {line["order_id"]: line for line in billing._lines(db, "o.status!='Cancelled'", merge=False)}
    stops = {}
    for row in db.execute("SELECT * FROM order_stops ORDER BY order_id, seq"):
        stops.setdefault(row["order_id"], []).append({key.lower(): row[key] for key in row.keys()})
    orders = {row["id"]: {key.lower(): row[key] for key in row.keys()} for row in db.execute(
        "SELECT id, number, truck_id, driver_id, pickup_at, available_at, delivered_at, status FROM orders "
        "WHERE status!='Cancelled'")}
    result = []
    for order_id, order in orders.items():
        if parse_time(order["pickup_at"]) >= month_end:
            continue
        line, rows = lines.get(order_id), stops.get(order_id, [])
        parts = tractor_segments(order, rows)
        kms = [sum(s["leg_km"] or 0 for s in rows if first < s["seq"] <= last) for *_, first, last in parts]
        total_km = sum(kms)
        for (truck_id, driver_id, start, end, first, last), km in zip(parts, kms):
            if not driver_id or start >= month_end:
                continue
            share = km / total_km if len(parts) > 1 and total_km else 1 / len(parts)
            amount = line["amount"] * share if line and line["amount"] is not None else None
            # A price per tonne without the weight yet: an estimate on the minimum billed weight (24 t).
            estimated = False
            if amount is None and line and line["rate"] is not None and line["basis"] in ("loading_t", "unloading_t"):
                amount, estimated = MIN_BILLED_KG / 1000 * line["rate"] * share, True
            result.append({"order_id": order_id, "number": order["number"], "first": first, "driver_id": driver_id,
                           "truck_id": truck_id, "start": start, "end": end, "status": order["status"],
                           "from": line["from"] if line else "", "to": line["to"] if line else "", "km": round(km, 1),
                           "share": round(share, 4), "amount": round(amount, 2) if amount is not None else None,
                           "estimated": estimated, "basis": line["basis"] if line else "",
                           "weight_kg": line["weight_kg"] if line else None, "invoiced": bool(line and line["invoice_id"])})
    return result


def month_state(db, data):
    """The month's pay of every driver with trips in it, the drafts, and the month's closed records."""
    month = str(data.get("month") or datetime.now(ZONE).strftime("%Y-%m"))[:7]
    month_start, month_end = _month_bounds(month)
    allocations = {}
    for row in db.execute("SELECT a.*, s.month AS closed_month FROM pay_allocations a "
                          "LEFT JOIN pay_settlements s ON s.id=a.settlement_id AND s.status='Closed'"):
        allocations.setdefault((row["order_id"], row["first_seq"]), []).append(dict(row))
    all_profiles = profiles(db)
    names = {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM drivers")}
    plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trucks")}
    closed_for = {row["driver_id"] for row in db.execute(
        "SELECT driver_id FROM pay_settlements WHERE month=? AND status='Closed'", (month,))}
    drivers = {}
    for part in _parts(db, month_end):
        rows = allocations.get((part["order_id"], part["first"]), [])
        paid = sum(r["pct"] for r in rows if r["settlement_id"] and r["closed_month"])
        pending = round(100 - paid, 2)
        if pending <= 0.001 or part["driver_id"] in closed_for:
            continue
        # By default: the share of the part's time that is over by the end of this month.
        span = (part["end"] - part["start"]).total_seconds()
        done = 1.0 if part["end"] <= month_end or span <= 0 else max(0.0, (month_end - part["start"]).total_seconds() / span)
        default = max(0.0, round(min(pending, done * 100 - paid), 2))
        draft = next((r for r in rows if not r["settlement_id"] and r["month"] == month), None)
        if default <= 0 and not draft and part["start"] < month_start:
            continue
        pct = draft["pct"] if draft else default
        line = {**{k: part[k] for k in ("order_id", "number", "first", "from", "to", "km", "share", "amount", "status",
                                        "estimated", "basis", "weight_kg", "invoiced")},
                "plate": plates.get(part["truck_id"], ""), "start": stamp(part["start"]), "end": stamp(part["end"]),
                "paid_pct": paid, "pending_pct": pending, "default_pct": default, "pct": pct, "chosen": bool(draft),
                "counted": round(part["amount"] * pct / 100, 2) if part["amount"] is not None else None}
        group = drivers.setdefault(part["driver_id"], {"driver_id": part["driver_id"], "name": names.get(part["driver_id"], "?"),
                                                       **all_profiles.get(part["driver_id"], {}), "lines": []})
        group["lines"].append(line)
    # Workshop jobs charged to the driver in this month (a driver with only workshop jobs gets a card too).
    for driver_id, jobs in workshop.pay_jobs(db, month).items():
        if driver_id in closed_for:
            continue  # cannot happen (refused when confirming); never take anything off a closed month
        group = drivers.setdefault(driver_id, {"driver_id": driver_id, "name": names.get(driver_id, "?"),
                                               **all_profiles.get(driver_id, {}), "lines": []})
        group["workshop"] = jobs
    for group in drivers.values():
        group["lines"].sort(key=lambda l: l["start"])
        group.setdefault("workshop", [])
        group["workshop_total"] = round(sum(job["amount"] for job in group["workshop"]), 2)
        group["counted"] = round(sum(l["counted"] or 0 for l in group["lines"]), 2)
        group["missing"] = [l["number"] for l in group["lines"] if l["amount"] is None and l["pct"] > 0]
        group["estimated"] = [l["number"] for l in group["lines"] if l["estimated"] and l["pct"] > 0]
        # Only workshop jobs, no trip: nothing else is counted or deducted (no monthly fixed amount).
        group["pay"], group["deducted"] = (pay_amount(group["pay_type"], group["pct"], group["monthly_fixed"], group["counted"])
                                          if group["lines"] else (0.0, 0.0))
        group["pay"] = round(group["pay"] - group["workshop_total"], 2)
    settlements = [dict(row) for row in db.execute(
        "SELECT id, driver_id, month, pay_type, pct, monthly_fixed, counted, deducted, pay, status, closed_at, closed_by, "
        "cancelled_at, cancelled_by, lines, workshop, workshop_total FROM pay_settlements WHERE month=? ORDER BY id DESC", (month,))]
    for s in settlements:
        s["name"], s["lines"] = names.get(s["driver_id"], "?"), json.loads(s["lines"])
        s["workshop"] = json.loads(s["workshop"] or "[]")
    return {"month": month, "types": {k: v[0] for k, v in PAY_TYPES.items()},
            "drivers": sorted(drivers.values(), key=lambda g: g["name"].casefold()), "settlements": settlements}


def set_line_pct(db, data):
    """The % of a trip counted in this month's pay (the rest stays pending for the next month)."""
    month = str(data.get("month") or "")[:7]
    _month_bounds(month)
    order = item(db, "orders", data.get("order_id"))
    try:
        first = int(data.get("first"))
    except (TypeError, ValueError):
        raise ValueError("Choose a trip.") from None
    paid = db.execute("SELECT COALESCE(SUM(a.pct), 0) FROM pay_allocations a JOIN pay_settlements s ON s.id=a.settlement_id "
                      "AND s.status='Closed' WHERE a.order_id=? AND a.first_seq=?", (order["id"], first)).fetchone()[0]
    pending = round(100 - paid, 2)
    if data.get("pct") in (None, ""):
        db.execute("DELETE FROM pay_allocations WHERE order_id=? AND first_seq=? AND month=? AND settlement_id IS NULL",
                   (order["id"], first, month))
        return {"message": f"{order['number']}: back to the default %."}
    pct = number(data, "pct", 0, 0, 100)
    if pct > pending + 0.001:
        raise ValueError(f"{order['number']}: only {pending:g}% is still pending.")
    db.execute("DELETE FROM pay_allocations WHERE order_id=? AND first_seq=? AND month=? AND settlement_id IS NULL",
               (order["id"], first, month))
    db.execute("INSERT INTO pay_allocations (order_id, first_seq, month, pct) VALUES (?,?,?,?)", (order["id"], first, month, pct))
    return {"message": f"{order['number']}: {pct:g}% in this month, {pending - pct:g}% stays pending."}


def close_month(db, data, user=""):
    """Record a driver's pay of the month: which % of every trip was paid in it, and the totals."""
    month = str(data.get("month") or "")[:7]
    driver = item(db, "drivers", data.get("driver_id"))
    state = month_state(db, {"month": month})
    group = next((g for g in state["drivers"] if g["driver_id"] == driver["id"]), None)
    if group is None:
        raise ValueError(f"{driver['name']} has nothing pending in this month (or it is already closed).")
    if not group["lines"]:
        # Closing would also close the month for trips that may still come: the charge waits for a month with trips.
        raise ValueError(f"{driver['name']} has no trip in {state['month']}: move the workshop charge to a month with "
                         "trips (Workshop › Change who pays).")
    if group["missing"]:
        raise ValueError(f"Enter the price of {', '.join(group['missing'])} in Billing first.")
    if group["estimated"]:
        raise ValueError(f"Enter the weight of {', '.join(group['estimated'])} in Billing first (now estimated at 24 t).")
    lines = [line for line in group["lines"] if line["pct"] > 0]
    printed = [{k: line[k] for k in ("number", "plate", "from", "to", "start", "end", "km", "amount", "pct", "counted")}
               for line in lines]
    jobs = [{k: job[k] for k in ("id", "day", "plate", "hours", "rate", "amount", "work")} for job in group["workshop"]]
    cursor = db.execute(
        "INSERT INTO pay_settlements (driver_id, month, pay_type, pct, monthly_fixed, counted, deducted, pay, lines, status, "
        "closed_at, closed_by, workshop, workshop_total) VALUES (?,?,?,?,?,?,?,?,?,'Closed',?,?,?,?)",
        (driver["id"], state["month"], group["pay_type"], group["pct"], group["monthly_fixed"], group["counted"],
         group["deducted"], group["pay"], json.dumps(printed), stamp(datetime.now(UTC)), user, json.dumps(jobs),
         group["workshop_total"]))
    settlement = cursor.lastrowid
    for job in jobs:  # locked: in this closed record
        db.execute("UPDATE workshop_jobs SET settlement_id=? WHERE id=? AND settlement_id IS NULL", (settlement, job["id"]))
    for line in group["lines"]:
        db.execute("DELETE FROM pay_allocations WHERE order_id=? AND first_seq=? AND month=? AND settlement_id IS NULL",
                   (line["order_id"], line["first"], state["month"]))
        if line["pct"] > 0:
            db.execute("INSERT INTO pay_allocations (order_id, first_seq, month, pct, settlement_id) VALUES (?,?,?,?,?)",
                       (line["order_id"], line["first"], state["month"], line["pct"], settlement))
    return {"id": settlement, "message": f"{driver['name']} · {state['month']}: {group['pay']:.2f} € recorded "
                                         f"({len(lines)} trip{'s' if len(lines) != 1 else ''}"
                                         f"{f', {len(jobs)} workshop job' + ('s' if len(jobs) != 1 else '') if jobs else ''})."}


def cancel_settlement(db, data, user=""):
    """Undo a closed month: the record stays (cancelled) and its trips are pending again, with the same %."""
    try:
        row = db.execute("SELECT * FROM pay_settlements WHERE id=?", (int(data.get("id")),)).fetchone()
    except (TypeError, ValueError):
        row = None
    if row is None or row["status"] != "Closed":
        raise ValueError("This record is not closed.")
    db.execute("UPDATE pay_settlements SET status='Cancelled', cancelled_at=?, cancelled_by=? WHERE id=?",
               (stamp(datetime.now(UTC)), user, row["id"]))
    db.execute("UPDATE pay_allocations SET settlement_id=NULL WHERE settlement_id=?", (row["id"],))
    db.execute("UPDATE workshop_jobs SET settlement_id=NULL WHERE settlement_id=?", (row["id"],))
    return {"message": "Record cancelled: its trips and workshop jobs are pending again."}
