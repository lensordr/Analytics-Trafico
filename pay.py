"""Driver pay: what each driver earns in a month from the trips they drove, by pay type.

- Company driver: a % of what was invoiced for their trips (16% unless agreed otherwise).
- Autónomo internacional: the client's price of each trip less a % (16%), taken off every trip and
  off the indexación invoiced to the client on it.
- Autónomo local: the sum less a % (8%) and a fixed monthly amount (1,000 € trailer).

A trip counts for the driver of each tractor part (a trailer parked for another tractor splits it by loaded km). A trip
that runs over the month end is split between the months: by default by its days in each month; the office can choose
another % for this month and the rest stays pending for the next one. Closing a driver's month records which % of each
trip was paid in it, so nothing is counted twice; cancelling the record makes those trips pending again.
Workshop jobs the office charged to an autónomo (workshop.py) are taken off that driver's pay of their pay month;
closing the month records them (and locks them), cancelling the record frees them again.
A trip without any price on its order takes the price of its route in Tariffs (client, loading, unloading).
Each autónomo firm (the carrier linked to its drivers) gets an Excel of the month to invoice us (export_xlsx).
"""
import json
from datetime import datetime

import billing
import workshop
from carriers import firm_names
import xlsx
from common import item, text
from orders import tractor_segments
from planner import UTC, ZONE, number, parse_time, stamp
from tariffs import MIN_BILLED_KG, matching_tariff

PAY_TYPES = {"employee": ("Company driver", 16.0, 0.0), "autonomo_int": ("Autónomo internacional", 16.0, 0.0),
             "autonomo_local": ("Autónomo local", 8.0, 1000.0)}
# The % comes off every row (its "net"), not off the total.
PER_ROW = ("autonomo_int", "autonomo_local")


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
    result, firms = {}, firm_names(db)
    for driver in db.execute("SELECT id, name FROM drivers"):
        if driver["id"] in saved:
            p = saved[driver["id"]]
            result[driver["id"]] = {"pay_type": p["pay_type"], "pct": p["pct"], "monthly_fixed": p["monthly_fixed"], "saved": True}
            continue
        own = "malcom" in (firms.get(driver["id"]) or "malcom").casefold()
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
    kept = counted * pct / 100  # autónomo internacional: no fixed amount
    return round(counted - kept, 2), round(kept, 2)


def _parts(db, month_end):
    """Every tractor part of a trip that started before `month_end`: its driver, times, km and share of the amount."""
    raw = billing._lines(db, "o.status!='Cancelled'", merge=False)
    lines = {line["order_id"]: line for line in raw}
    stops = {}
    for row in db.execute("SELECT * FROM order_stops ORDER BY order_id, seq"):
        stops.setdefault(row["order_id"], []).append({key.lower(): row[key] for key in row.keys()})
    orders = {row["id"]: {key.lower(): row[key] for key in row.keys()} for row in db.execute(
        "SELECT id, number, load_order, truck_id, driver_id, pickup_at, available_at, delivered_at, status, tariff_id FROM orders "
        "WHERE status!='Cancelled'")}
    # An OC with several routes is one price (on the route that carries it): shared over its routes by their km.
    merged = billing._merge_load_orders(db, [dict(line, oc=billing.load_order_of(orders[line["order_id"]]))
                                             for line in raw if line["order_id"] in orders])
    oc_line = {order_id: m for m in merged if len(m["order_ids"]) > 1 for order_id in m["order_ids"]}
    order_km, firsts, splits = {}, {}, billing.stored_splits(db)
    for order_id, order in orders.items():
        rows = stops.get(order_id, [])
        firsts[order_id] = [(order_id, first) for *_, first, _ in tractor_segments(order, rows)]
        order_km[order_id] = sum(sum(s["leg_km"] or 0 for s in rows if first < s["seq"] <= last)
                                 for *_, first, last in tractor_segments(order, rows))
    # The route price in Tariffs, for trips whose order has no price at all: the order's own tariff (as it is, even
    # inactive now), else the client's active tariff of this route priced by the pickup day (same choice as orders).
    def route_tariff(order, line, rows):
        if order["tariff_id"]:
            tariff = db.execute("SELECT * FROM tariffs WHERE id=?", (order["tariff_id"],)).fetchone()
        else:
            route = ([{"kind": s["kind"], "location": {"id": s["location_id"]}} for s in rows]
                     if order["id"] not in oc_line and rows else
                     [{"kind": "Loading", "location": {"id": line["loading_id"]}},
                      {"kind": "Unloading", "location": {"id": line["unloading_id"]}}])
            day = parse_time(order["pickup_at"]).astimezone(ZONE).date().isoformat()
            tariff = matching_tariff(db, line["client_id"], route, day)
        return (tariff["basis"], tariff["rate"]) if tariff and (tariff["rate"] or 0) > 0 else None
    result = []
    for order_id, order in orders.items():
        if parse_time(order["pickup_at"]) >= month_end:
            continue
        line, rows = lines.get(order_id), stops.get(order_id, [])
        oc_share = 1.0
        if order_id in oc_line:
            m = oc_line[order_id]
            oc_km = sum(order_km.get(i, 0) for i in m["order_ids"])
            oc_share = order_km[order_id] / oc_km if oc_km else 1 / len(m["order_ids"])
            # The OC's price, weight and client on this route (its own places and km stay).
            line = {**line, **{k: m[k] for k in ("amount", "basis", "rate", "price_eur", "amount_manual", "weight_kg",
                                                  "client_id", "loading_id", "unloading_id", "invoice_id", "client",
                                                  "client_vat")}}
        parts = tractor_segments(order, rows)
        kms = [sum(s["leg_km"] or 0 for s in rows if first < s["seq"] <= last) for *_, first, last in parts]
        total_km = sum(kms)
        # The split typed by the office (Billing) instead of the km.
        typed = splits and billing.split_shares(splits, [key for i in (oc_line[order_id]["order_ids"] if order_id in oc_line
                                                                       else [order_id]) for key in firsts.get(i, [])])
        for (truck_id, driver_id, start, end, first, last), km in zip(parts, kms):
            if not driver_id or start >= month_end:
                continue
            share = (km / total_km if len(parts) > 1 and total_km else 1 / len(parts)) * oc_share
            if typed:
                share = typed[(order_id, first)]
            amount = line["amount"] * share if line and line["amount"] is not None else None
            basis, rate, from_tariff = (line["basis"], line["rate"], False) if line else ("", None, False)
            if amount is None and line and not rate and not line["price_eur"] and not line["amount_manual"]:
                route = route_tariff(order, line, rows)
                if route and route[0] in ("trip", "loading_t", "unloading_t"):
                    basis, rate, from_tariff = route[0], route[1], True
                    if basis == "trip":
                        amount = rate * share
                    elif line["weight_kg"]:
                        amount = line["weight_kg"] / 1000 * rate * share
            # A price per tonne without the weight yet: an estimate on the minimum billed weight (24 t).
            estimated = False
            if amount is None and rate is not None and basis in ("loading_t", "unloading_t"):
                amount, estimated = MIN_BILLED_KG / 1000 * rate * share, True
            result.append({"order_id": order_id, "number": order["number"], "first": first, "driver_id": driver_id,
                           "truck_id": truck_id, "start": start, "end": end, "status": order["status"],
                           "from": line["from"] if line else "", "to": line["to"] if line else "", "km": round(km, 1),
                           "share": round(share, 8), "by_hand": bool(typed), "amount": round(amount, 2) if amount is not None else None,
                           "estimated": estimated, "basis": basis, "from_tariff": from_tariff,
                           "oc": billing.load_order_of(order),
                           "weight_kg": line["weight_kg"] if line else None, "invoiced": bool(line and line["invoice_id"]),
                           # For the autónomo's Excel: the trip as on the client's invoice.
                           "invoice_id": line["invoice_id"] if line else None, "day": line["day"] if line else "",
                           "material": line["material"] if line else "", "client": line["client"] if line else "",
                           "vat_type": line["client_vat"][0] if line else "", "rate": rate,
                           "manual": bool(line and line["amount_manual"] is not None),
                           "trailer": (line["vehicles"] or "").partition(" / ")[2] if line else ""})
    return result


def _net(amount, pct):
    """An autónomo's amount less its % (8 % local, 16 % internacional), rounded to cents on its own: each trip, indexación and
    penalizaciones row (as the office did it before the app: the % comes off every row, not off the total)."""
    return billing._money(amount * (100 - pct) / 100)


def _printed_orders(printed, current):
    """The orders of each line printed on an invoice: matched by its number (a route, an OC), else by its day and
    amount, else by its amount (a number or day the office changed on the invoice only)."""
    left, result, later = list(current), [], []
    for line in printed:
        found = next((l for l in left if l["number"] == line.get("number")), None)
        if found:
            left.remove(found)
            result.append((line, found["order_ids"]))
        else:
            later.append(line)
    for line in later:
        found = next((l for l in left if l["day"] == line.get("day") and l["amount"] == line.get("amount")), None) or \
            next((l for l in left if l["amount"] == line.get("amount")), None)
        if found:
            left.remove(found)
            result.append((line, found["order_ids"]))
    return result


def _invoiced_extras(db, month, parts):
    """Indexación and penalizaciones invoiced to the clients in the month (by invoice date), per driver: an autónomo
    is paid them in the month they are invoiced (an internacional only the indexación). Indexación: per invoice, on the driver's share of the trips that
    invoice indexed (as stored on it). Penalizaciones: per trip, to the trip's driver, count and price as invoiced."""
    amounts = {}
    for part in parts:
        if part["amount"] is not None:
            amounts.setdefault(part["order_id"], []).append((part["driver_id"], part["amount"]))
    result = {}
    invoices = {row["id"]: dict(row) for row in db.execute(
        "SELECT id, number, issue_date, index_pct, iva_pct, lines FROM invoices WHERE substr(issue_date, 1, 7)<=? "
        "AND COALESCE(index_pct, 0)!=0 AND COALESCE(index_amount, 0)!=0", (month,))}
    current = {}
    if invoices:
        for line in billing._lines(db, f"o.invoice_id IN ({','.join('?' * len(invoices))})", list(invoices)):
            current.setdefault(line["invoice_id"], []).append(line)
    for invoice_id, invoice in sorted(invoices.items(), key=lambda kv: (kv[1]["issue_date"], kv[1]["number"])):
        indexed = {order_id for line, ids in _printed_orders(json.loads(invoice["lines"] or "[]"), current.get(invoice_id, []))
                   if line.get("indexed", True) for order_id in ids}  # older invoices: indexación on every line
        base = {}
        for order_id in indexed:
            for driver_id, amount in amounts.get(order_id, []):
                base[driver_id] = base.get(driver_id, 0) + amount
        for driver_id, value in base.items():
            value = billing._money(value)
            result.setdefault(driver_id, {"index": [], "penalties": []})["index"].append({
                "invoice_id": invoice_id, "invoice": invoice["number"], "day": invoice["issue_date"],
                "invoice_month": invoice["issue_date"][:7],
                "pct": invoice["index_pct"], "iva_pct": invoice["iva_pct"], "base": value,
                "amount": billing._money(value * invoice["index_pct"] / 100)})
    for row in db.execute("SELECT o.id, o.number, o.driver_id, i.id AS invoice_id, i.number AS invoice, i.iva_pct, i.lines, "
                          "i.issue_date FROM orders o JOIN invoices i ON i.id=o.penalty_invoice_id "
                          "WHERE substr(i.issue_date, 1, 7)<=? AND o.driver_id IS NOT NULL ORDER BY o.id", (month,)):
        line = next((l for l in json.loads(row["lines"] or "[]") if l.get("number") == row["number"]), None)
        if not line or not line.get("penalties"):
            continue
        result.setdefault(row["driver_id"], {"index": [], "penalties": []})["penalties"].append({
            "order_id": row["id"], "invoice_id": row["invoice_id"], "invoice": row["invoice"], "month": line["day"][:7],
            "invoice_month": row["issue_date"][:7],
            "count": line["penalties"], "price": line["rate"], "amount": line["amount"], "iva_pct": row["iva_pct"]})
    return result


def _penalty_rows(items, month):
    """The invoiced penalizaciones of a driver, one row per month of the trips (and price): "penalizaciones octubre"."""
    groups = {}
    for p in items:
        group = groups.setdefault((p["month"], p["price"]), {"month": p["month"], "price": p["price"], "count": 0,
                                                            "amount": 0.0, "iva_pct": p["iva_pct"], "order_ids": [],
                                                            "invoices": []})
        group["count"] += p["count"]
        group["amount"] += p["amount"]
        group["order_ids"].append(p["order_id"])
        if p["invoice"] not in group["invoices"]:
            group["invoices"].append(p["invoice"])
    rows = []
    for (trips_month, _), group in sorted(groups.items()):
        name = MONTHS_ES[int(trips_month[5:7]) - 1] + ("" if trips_month[:4] == month[:4] else f" {trips_month[:4]}")
        rows.append({**group, "label": f"penalizaciones {name}", "amount": billing._money(group["amount"])})
    return rows


def _recorded(db):
    """What the closed pay records already paid an autónomo local, per driver: the invoices of its indexación rows and
    the trips of its penalizaciones rows (never paid twice; a cancelled record frees them)."""
    result = {}
    for row in db.execute("SELECT driver_id, extras FROM pay_settlements WHERE status='Closed' AND extras IS NOT NULL"):
        try:
            extras = json.loads(row["extras"] or "{}")
        except ValueError:
            continue
        invoices, orders = result.setdefault(row["driver_id"], (set(), set()))
        invoices.update(r.get("invoice_id") for r in extras.get("index") or [])
        orders.update(i for r in extras.get("penalties") or [] for i in r.get("order_ids") or [])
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
    firms = firm_names(db)  # the linked carrier's name, else the text on the driver
    plates = {row["id"]: row["plate"] for row in db.execute("SELECT id, plate FROM trucks")}
    closed_for = {row["driver_id"] for row in db.execute(
        "SELECT driver_id FROM pay_settlements WHERE month=? AND status='Closed'", (month,))}
    drivers, starts_here = {}, set()
    parts = _parts(db, month_end)
    vat = {row["id"]: row["iva_pct"] for row in db.execute("SELECT id, iva_pct FROM invoices")}
    for part in parts:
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
        line = {**{k: part[k] for k in ("order_id", "number", "first", "from", "to", "km", "share", "by_hand", "amount", "status",
                                        "estimated", "basis", "weight_kg", "invoiced", "oc", "from_tariff")},
                "plate": plates.get(part["truck_id"], ""), "start": stamp(part["start"]), "end": stamp(part["end"]),
                **{k: part[k] for k in ("day", "material", "client", "rate", "manual", "trailer")},
                "vat_pct": vat.get(part["invoice_id"], billing.VAT_TYPES.get(part["vat_type"], {}).get("pct")),
                "paid_pct": paid, "pending_pct": pending, "default_pct": default, "pct": pct, "chosen": bool(draft),
                "counted": round(part["amount"] * pct / 100, 2) if part["amount"] is not None else None}
        group = drivers.setdefault(part["driver_id"], {"driver_id": part["driver_id"], "name": names.get(part["driver_id"], "?"),
                                                       "carrier": firms.get(part["driver_id"], ""),
                                                       **all_profiles.get(part["driver_id"], {}), "lines": []})
        group["lines"].append(line)
        if pct > 0 and part["start"] >= month_start:
            starts_here.add(part["driver_id"])
    # Workshop jobs charged to the driver in this month (a driver with only workshop jobs gets a card too).
    for driver_id, jobs in workshop.pay_jobs(db, month).items():
        if driver_id in closed_for:
            continue  # cannot happen (refused when confirming); never take anything off a closed month
        group = drivers.setdefault(driver_id, {"driver_id": driver_id, "name": names.get(driver_id, "?"),
                                               "carrier": firms.get(driver_id, ""),
                                               **all_profiles.get(driver_id, {}), "lines": []})
        group["workshop"] = jobs
    # Autónomos: the indexación (and, local only, penalizaciones) invoiced this month (not paid in a closed record yet).
    # Invoiced in this month, or in an earlier month already closed for the driver (closed before the invoice was
    # made, or a backdated invoice): carried to the first month still open.
    extras, recorded = _invoiced_extras(db, month, parts), _recorded(db)
    closed_months = {(row["driver_id"], row["month"]) for row in db.execute(
        "SELECT driver_id, month FROM pay_settlements WHERE status='Closed'")}
    due = lambda driver_id, r: r["invoice_month"] == month or (driver_id, r["invoice_month"]) in closed_months
    pending_penalties, counts = {}, {l["order_id"]: l["count"] for l in billing._penalty_lines(db) if l["count"] > 0}
    for row in db.execute("SELECT id, driver_id FROM orders WHERE penalty_invoice_id IS NULL AND driver_id IS NOT NULL"):
        if row["id"] in counts:  # not invoiced yet: paid when they are invoiced
            pending_penalties[row["driver_id"]] = pending_penalties.get(row["driver_id"], 0) + counts[row["id"]]
    for driver_id, found in extras.items():
        if driver_id in closed_for or all_profiles.get(driver_id, {}).get("pay_type") not in PER_ROW:
            continue
        local = all_profiles[driver_id]["pay_type"] == "autonomo_local"
        invoices, orders = recorded.get(driver_id, (set(), set()))
        index = [r for r in found["index"] if r["invoice_id"] not in invoices and due(driver_id, r)]
        penalties = _penalty_rows([p for p in found["penalties"] if p["order_id"] not in orders and due(driver_id, p)], month) if local else []
        if not index and not penalties:
            continue
        group = drivers.setdefault(driver_id, {"driver_id": driver_id, "name": names.get(driver_id, "?"),
                                               "carrier": firms.get(driver_id, ""),
                                               **all_profiles.get(driver_id, {}), "lines": []})
        group["index"], group["penalties"] = index, penalties
    for group in drivers.values():
        group.setdefault("index", [])
        group.setdefault("penalties", [])
        group["pending_penalties"] = pending_penalties.get(group["driver_id"], 0) if group["pay_type"] == "autonomo_local" else 0
        group["lines"].sort(key=lambda l: l["start"])
        group.setdefault("workshop", [])
        group["workshop_total"] = round(sum(job["amount"] for job in group["workshop"]), 2)
        group["counted"] = round(sum(l["counted"] or 0 for l in group["lines"]), 2)
        group["missing"] = [l["number"] for l in group["lines"] if l["amount"] is None and l["pct"] > 0]
        group["estimated"] = [l["number"] for l in group["lines"] if l["estimated"] and l["pct"] > 0]
        # The fixed monthly amount only in a month where one of the driver's trips starts (a trip that only runs on
        # from last month does not take it a second time).
        group["fixed_applied"] = group["monthly_fixed"] if group["driver_id"] in starts_here and group["pay_type"] != "autonomo_int" else 0.0
        # Only workshop jobs, no trip: nothing else is counted or deducted (no monthly fixed amount).
        group["pay"], group["deducted"] = (pay_amount(group["pay_type"], group["pct"], group["fixed_applied"], group["counted"])
                                          if group["lines"] else (0.0, 0.0))
        group["extras_amount"] = 0.0
        if group["pay_type"] in PER_ROW:
            # The % comes off each trip, indexación and penalizaciones row (rounded on each), then the fixed amount.
            for row in (*group["lines"], *group["index"], *group["penalties"]):
                amount = row["counted"] if "counted" in row else row["amount"]
                row["net"] = _net(amount, group["pct"]) if amount is not None else None
            extras = [*group["index"], *group["penalties"]]
            group["extras_amount"] = billing._money(sum(r["amount"] for r in extras))
            net = sum(l["net"] or 0 for l in group["lines"]) + sum(r["net"] for r in extras)
            if group["lines"] or extras:
                group["pay"] = billing._money(net - group["fixed_applied"])
                group["deducted"] = billing._money(group["counted"] + group["extras_amount"] - net + group["fixed_applied"])
        group["pay"] = round(group["pay"] - group["workshop_total"], 2)
    settlements = [dict(row) for row in db.execute(
        "SELECT id, driver_id, month, pay_type, pct, monthly_fixed, counted, deducted, pay, status, closed_at, closed_by, "
        "cancelled_at, cancelled_by, lines, workshop, workshop_total, extras FROM pay_settlements WHERE month=? ORDER BY id DESC", (month,))]
    for s in settlements:
        s["name"], s["lines"], s["carrier"] = names.get(s["driver_id"], "?"), json.loads(s["lines"]), firms.get(s["driver_id"], "")
        s["workshop"] = json.loads(s["workshop"] or "[]")
        # Closed before the 8 % per row (no extras): shown as it was recorded.
        s["extras"] = json.loads(s["extras"]) if s["extras"] else None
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
    if not group["lines"] and not group["index"] and not group["penalties"]:
        # Closing would also close the month for trips that may still come: the charge waits for a month with trips.
        raise ValueError(f"{driver['name']} has no trip in {state['month']}: move the workshop charge to a month with "
                         "trips (Workshop › Change who pays).")
    if group["missing"]:
        raise ValueError(f"Enter the price of {', '.join(group['missing'])} in Billing first.")
    if group["estimated"]:
        raise ValueError(f"Enter the weight of {', '.join(group['estimated'])} in Billing first (now estimated at 24 t).")
    lines = [line for line in group["lines"] if line["pct"] > 0]
    local = group["pay_type"] in PER_ROW
    printed = [{k: line[k] for k in ("number", "oc", "plate", "from", "to", "start", "end", "km", "amount", "pct", "counted",
                                     "weight_kg", "estimated", "from_tariff", "basis")
                + (("net", "share", "by_hand", "invoiced", "day", "material", "client", "rate", "manual", "trailer", "vat_pct")
                   if local else ())}
               for line in lines]
    # Autónomo local: the indexación and penalizaciones paid in this record (never paid again).
    extras = json.dumps({"index": group["index"], "penalties": group["penalties"],
                         "amount": group["extras_amount"]}) if local else None
    jobs = [{k: job[k] for k in ("id", "day", "plate", "hours", "rate", "amount", "work")} for job in group["workshop"]]
    try:
        cursor = db.execute(
            "INSERT INTO pay_settlements (driver_id, month, pay_type, pct, monthly_fixed, counted, deducted, pay, lines, status, "
            "closed_at, closed_by, workshop, workshop_total, extras) VALUES (?,?,?,?,?,?,?,?,?,'Closed',?,?,?,?,?)",
            (driver["id"], state["month"], group["pay_type"], group["pct"], group["fixed_applied"], group["counted"],
             group["deducted"], group["pay"], json.dumps(printed), stamp(datetime.now(UTC)), user, json.dumps(jobs),
             group["workshop_total"], extras))
    except Exception as error:  # sqlite3 or libsql (Turso): the unique close of the month
        if 'UNIQUE' not in str(error).upper():
            raise
        raise ValueError(f"{driver['name']} · {state['month']} is already closed. Refresh Driver pay.") from None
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


# ---------------------------------------------------------------- Excel for an autónomo firm (to invoice us)
MONTHS_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre")


def _es_day(value):
    return parse_time(value).astimezone(ZONE).strftime("%d/%m/%Y") if value else ""


def export_xlsx(db, data):
    """(filename, bytes): the month of every driver of a firm (open and closed), in Spanish, with the total to invoice."""
    month = str(data.get("month") or "")[:7]
    _month_bounds(month)
    firm = " ".join(str(data.get("carrier") or "").split())
    if not firm:
        raise ValueError("Choose the firm.")
    same = lambda value: " ".join(str(value or "").split()).casefold() == firm.casefold()
    # One driver only (driver_id): a MalcomTrans or Cozba driver, who is paid by us and invoices nothing.
    only = int(data["driver_id"]) if str(data.get("driver_id") or "").isdigit() else None
    mine = lambda g: same(g.get("carrier")) and (only is None or g["driver_id"] == only)
    state = month_state(db, {"month": month})
    open_groups = [g for g in state["drivers"] if mine(g)]
    closed = [s for s in state["settlements"] if s["status"] == "Closed" and mine(s)]
    if not open_groups and not closed:
        raise ValueError(f"{firm} has no trips in {month}.")
    firm = (open_groups or closed)[0]["carrier"] or firm  # as written on the drivers
    company = db.execute("SELECT * FROM carriers WHERE name=? COLLATE NOCASE", (firm,)).fetchone()
    own = next((i for i in billing.issuers(db) if i.get("own")), None)
    label = f"{MONTHS_ES[int(month[5:7]) - 1]} {month[:4]}"
    who = (open_groups or closed)[0]["name"] if only else ""
    total_word = "Total a pagar" if only else "Total a facturar"
    rows = [[(f"Viajes de {label} · " + (f"{who} · {firm}" if only else
                                         (company['legal_name'] if company and company['legal_name'] else firm)), "title")]]
    if company and company["nif"] and not only:
        rows.append([f"NIF {company['nif']}"])
    if own and not only:
        rows.append([f"Facturar a: {own['name']}" + (f" · NIF {own['nif']}" if own.get("nif") else "")])
    head = [(h, "head") for h in ("Fecha carga", "Fecha descarga", "Viaje", "OC", "Tractor", "Remolque", "Origen", "Destino", "Km",
                                  "Peso kg", "Importe viaje", "% este mes", "Importe")]
    grand = 0.0

    def block(name, kind, pct, fixed, lines, jobs, counted, pay, note):
        nonlocal grand
        rows.extend([[], [(f"Conductor: {name} · {PAY_TYPES.get(kind, ('',))[0]}", "bold"), "", "", "", "", note], head])
        for l in lines:
            amount = l.get("amount")
            rows.append([_es_day(l.get("start")), _es_day(l.get("end")), l.get("number", ""), l.get("oc") or l.get("number", ""),
                         billing.registration(l.get("plate", "")), billing.registration(l.get("trailer", "")), l.get("from", ""), l.get("to", ""),
                         round(l.get("km") or 0),
                         round(l["weight_kg"]) if l.get("weight_kg") else "",
                         (amount, "euro") if amount is not None else "sin precio", l.get("pct"),
                         (l["counted"], "euro") if l.get("counted") is not None else ""]
                        + (["≈ estimado a 24 t (sin peso)"] if l.get("estimated") else ["precio de la ruta (tarifa)"] if l.get("from_tariff") else []))
        total = [("", "")] * 11
        rows.append(total + [("Suma viajes", "bold"), (round(counted, 2), "euro_bold")])
        if kind == "employee" and lines:
            rows.append(total + [f"{pct:g} % de la suma", (round(counted * pct / 100, 2), "euro")])
        if kind == "autonomo_local" and lines:
            rows.append(total + [f"− {pct:g} %", (-round(counted * pct / 100, 2), "euro")])
            if fixed:
                rows.append(total + ["− Remolque (fijo mes)", (-round(fixed, 2), "euro")])
        for job in jobs:
            rows.append([job.get("day", "")[8:10] + "/" + job.get("day", "")[5:7] + "/" + job.get("day", "")[:4], "", "Taller", "",
                         job.get("plate", ""), "", f"{job.get('hours'):g} h × {job.get('rate'):g} €/h", job.get("work", ""), "", "", "",
                         "− Taller", (-round(job.get("amount") or 0, 2), "euro")])
        rows.append(total + [(total_word, "bold"), (round(pay, 2), "euro_bold")])
        grand += pay

    def local_block(name, kind, pct, fixed, lines, index, penalties, jobs, pay, note, pending=0):
        """An autónomo, as the office did it before the app: every row with its client amount and less the %."""
        nonlocal grand
        es = lambda value: f"{value:g}".replace(".", ",")  # 14.9 → 14,9
        less = f"−{es(pct)} %"
        rows.extend([[], [(f"Conductor: {name} · {PAY_TYPES[kind][0]}", "bold"), "", "", "", "", note],
                     [(h, "head") for h in ("Orden de carga (OC)", "Fecha", "Tractora", "Remolque", "Origen", "Destino",
                                            "Material", "Tn", "€/t", f"€/t {less}", "Total", f"Total {less}", "IVA %",
                                            "Cliente", "Nota")]])
        gross = net = 0.0
        for l in lines:
            per_trip = l.get("basis") == "trip" and not l.get("manual")
            rate = l.get("rate") if l.get("rate") and not l.get("manual") and (per_trip or l.get("basis") in ("loading_t", "unloading_t")) else None
            if rate and (l.get("share") or 1) < 1:
                rate = billing._money(rate * l["share"])  # a shared trip: this driver's part, not the client's whole price
            tn = 1 if per_trip else round(l["weight_kg"] / 1000, 2) if l.get("weight_kg") else ""
            notes = (["sin facturar aún"] if not l.get("invoiced") else []) + \
                    (["≈ estimado a 24 t (sin peso)"] if l.get("estimated") else []) + \
                    (["precio de la ruta (tarifa)"] if l.get("from_tariff") else []) + \
                    (["viaje compartido" if l.get("by_hand") else f"{es(round(l['share'] * 100, 2))} % del viaje (km)"] if (l.get("share") or 1) < 1 else []) + \
                    ([f"{es(l['pct'])} % este mes"] if l.get("pct") != 100 else [])
            day = l.get("day") or ""
            rows.append([l.get("oc") or l.get("number", ""), f"{day[8:10]}/{day[5:7]}/{day[:4]}" if day else _es_day(l.get("start")),
                         billing.registration(l.get("plate", "")), billing.registration(l.get("trailer", "")),
                         l.get("from", ""), l.get("to", ""), l.get("material") or "", tn,
                         (rate, "euro") if rate else "", (_net(rate, pct), "euro") if rate else "",
                         (l["counted"], "euro") if l.get("counted") is not None else "sin precio",
                         (l["net"], "euro") if l.get("net") is not None else "",
                         f"{es(l['vat_pct'])} %" if l.get("vat_pct") is not None else "", l.get("client") or "",
                         " · ".join(notes)])
            gross += l.get("counted") or 0
            net += l.get("net") or 0
        for p in penalties:
            rows.append(["", "", "", "", p["label"], "", "", p["count"], (p["price"], "euro"), (_net(p["price"], pct), "euro"),
                         (p["amount"], "euro"), (p["net"], "euro"), f"{es(p['iva_pct'])} %", "",
                         "factura " + ", ".join(p["invoices"])])
            gross, net = gross + p["amount"], net + p["net"]
        for r in index:
            day = r["day"]
            rows.append([f"Indexación {es(r['pct'])} % · factura {r['invoice']} ({day[8:10]}/{day[5:7]}/{day[:4]})", "", "", "",
                         "", "", "", "", "", "", (r["amount"], "euro"), (r["net"], "euro"), f"{es(r['iva_pct'])} %", "",
                         f"{es(r['pct'])} % sobre {r['base']:.2f} € de viajes indexados".replace(".", ",")])
            gross, net = gross + r["amount"], net + r["net"]
        if pending:
            rows.append([f"{pending} penalizaci{'ones' if pending != 1 else 'ón'} pendiente{'s' if pending != 1 else ''} de "
                         "facturar (se pagan cuando se facturen)"])
        blank = [("", "")] * 9
        rows.append(blank + [("TOTAL FACTURADO", "bold"), (billing._money(gross), "euro_bold"), (billing._money(net), "euro_bold")])
        if fixed:
            rows.append(blank + ["", "− Remolque (fijo mes)", (-round(fixed, 2), "euro")])
        for job in jobs:
            day = job.get("day", "")
            rows.append([f"{day[8:10]}/{day[5:7]}/{day[:4]}", "Taller", job.get("plate", ""), "",
                         f"{job.get('hours'):g} h × {job.get('rate'):g} €/h", job.get("work", ""), "", "", "", "", "− Taller",
                         (-round(job.get("amount") or 0, 2), "euro")])
        rows.append(blank + ["", (total_word, "bold"), (round(pay, 2), "euro_bold")])
        grand += pay

    for s in closed:
        if s["pay_type"] in PER_ROW and s.get("extras") is not None:
            local_block(s["name"], s["pay_type"], s["pct"], s["monthly_fixed"], s["lines"], s["extras"].get("index") or [],
                        s["extras"].get("penalties") or [], s.get("workshop") or [], s["pay"],
                        f"Mes cerrado el {_es_day(s['closed_at'])}")
            continue
        block(s["name"], s["pay_type"], s["pct"], s["monthly_fixed"], s["lines"], s.get("workshop") or [], s["counted"],
              s["pay"], f"Mes cerrado el {_es_day(s['closed_at'])}")
    for g in open_groups:
        lines = [l for l in g["lines"] if l["pct"] > 0]
        note = "Pendiente de cerrar: puede cambiar" + (" · faltan precios o pesos" if g["missing"] or g["estimated"] else "")
        if g["pay_type"] in PER_ROW:
            local_block(g["name"], g["pay_type"], g["pct"], g["fixed_applied"], lines, g["index"], g["penalties"], g["workshop"], g["pay"],
                        note, g["pending_penalties"])
            continue
        block(g["name"], g["pay_type"], g["pct"], g["fixed_applied"], lines, g["workshop"], g["counted"], g["pay"], note)
    local = any(g["pay_type"] in PER_ROW for g in open_groups) or \
        any(s["pay_type"] in PER_ROW and s.get("extras") is not None for s in closed)
    rows.extend([[], [("", "")] * (10 if local else 11) + [(f"TOTAL {who or firm}", "bold"), (round(grand, 2), "euro_bold")]])
    safe = "".join(ch if ch.isascii() and ch.isalnum() else "-" for ch in (f"{who}-{firm}" if only else firm)).strip("-")[:40] or "firma"
    widths = (14, 11, 10, 10, 30, 30, 12, 7, 9, 9, 11, 11, 7, 26, 30) if local else (12, 12, 11, 9, 11, 11, 34, 34, 7, 9, 13, 9, 13, 26)
    body = xlsx.write_workbook(f"{label}", rows, widths)
    return f"Viajes-{month}-{safe}.xlsx", body
