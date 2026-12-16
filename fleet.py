"""What each tractor produces and costs in a month (Analytics › Result per truck). All money without IVA, in cents.

Income: every invoice, shared over the tractors that drove its trips by their loaded km (a trip with a tractor change
counts for both), penalizaciones, manual invoices and rectificativas included. A trip counts in the month it was loaded.
Costs: the invoices to pay (Billing › Payments), split over plates when they were typed; one with a period (insurance)
is shared over its days. A trailer's cost goes to the tractors that pulled it: by days (insurance, leasing: the days
nobody used it stay apart), its repairs by the km each tractor drove with it. The drivers: what Driver pay gives them (its types, % and prices) for the trips loaded in the month, so a trip's
income and its driver are always in the same month; Driver pay itself may pay a part of it a month later. Plus the
Seguridad Social of the company drivers. An autónomo's own invoice (category carriers) is that same money: shown, not
counted twice. The fuel: the fills of the card files (fuel.py); the invoices of those card companies are the same fuel.

Nothing is dropped: what cannot be tied to a tractor is listed as company, unused trailers or not split, and the page
compares the sum of everything with the invoices (`check`).
"""
import json
from collections import defaultdict
from datetime import date, datetime, timedelta

import billing
import expenses
import fuel
import pay
import workshop
from common import item
from orders import tractor_km, tractor_segments, trailer_spans
from planner import ZONE, number, parse_time

BY_KM = {"workshop"}  # trailer costs that come from the km (tyres, brakes, repairs)
IDLE_DAYS = 7  # a trailer stays with its last tractor this many days without a trip, then it counts as unused


def cents(value):
    return int(round((value or 0) * 100))


def split(total, weights):
    """Share `total` cents by weights (equally when all are 0): whole cents that always add up to the total."""
    if not weights:
        return []
    size = sum(weights)
    if size <= 0:
        weights, size = [1] * len(weights), len(weights)
    sign, left = (-1 if total < 0 else 1), abs(total)
    exact = [left * w / size for w in weights]
    shares = [int(x) for x in exact]
    order = sorted(range(len(weights)), key=lambda i: exact[i] - shares[i], reverse=True)
    for i in order[:left - sum(shares)]:
        shares[i] += 1
    return [sign * share for share in shares]


def _bounds(month):
    try:
        first = date.fromisoformat(f"{month}-01")
    except ValueError:
        raise ValueError("Choose a month (YYYY-MM).") from None
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def period_share(total, start, end, month):
    """The part of a cost over start..end (both included) that falls in a month, by days. The months add up exactly."""
    first, last = _bounds(month)
    days = (end - start).days + 1
    until = lambda day: round(total * min(max((day - start).days + 1, 0), days) / days)
    return until(last) - until(first - timedelta(days=1))


class _Trips:
    """Orders, their tractors with the km each drove, and the month each was loaded."""

    def __init__(self, db):
        self.orders = {r["id"]: {k.lower(): r[k] for k in r.keys()} for r in db.execute("SELECT * FROM orders WHERE status!='Cancelled'")}
        self.stops = defaultdict(list)
        for r in db.execute("SELECT * FROM order_stops ORDER BY order_id, seq"):
            self.stops[r["order_id"]].append({k.lower(): r[k] for k in r.keys()})
        self.km, self.month, self.splits, self.firsts = {}, {}, {}, defaultdict(list)
        self.typed = splits = billing.stored_splits(db)
        for order_id, order in self.orders.items():
            parts = defaultdict(float)
            for part in tractor_km(order, self.stops[order_id]):
                if part["truck_id"]:
                    parts[part["truck_id"]] += part["km"]
            self.km[order_id] = dict(parts) or {order["truck_id"]: 0}
            loaded = next((s["done_at"] for s in self.stops[order_id] if s["kind"] == "Loading" and s["done_at"]), None)
            self.splits[order_id] = defaultdict(float)
            for part in tractor_km(order, self.stops[order_id]):
                self.firsts[order_id].append((order_id, part["first"]))
                if part["truck_id"]:
                    self.splits[order_id][part["truck_id"]] += splits.get(order_id, {}).get(part["first"], 0)
            self.month[order_id] = parse_time(loaded or order["pickup_at"]).astimezone(ZONE).strftime("%Y-%m")

    def share(self, total, order_ids, by_km=False):
        """[(order id, truck id, cents)] of an amount over the tractors of these orders: as the office split the trip
        between its drivers, else by km."""
        typed = not by_km and billing.split_shares(self.typed, [key for o in order_ids for key in self.firsts.get(o, [])])
        weights = self.splits if typed else self.km
        keys = [(o, t, km) for o in order_ids if o in weights for t, km in weights[o].items()]
        return [(o, t, part) for (o, t, _), part in zip(keys, split(total, [km for *_, km in keys]))]


def _income(db, trips):
    """Every invoice as rows {month, truck_id, cents, invoice, label}; truck_id None = no tractor of ours found."""
    plates = defaultdict(set)
    for r in db.execute("SELECT id, plate FROM trucks"):
        plates[fuel.plate_key(r["plate"])].add(r["id"])
    by_plate = {key: next(iter(ids)) for key, ids in plates.items() if key and len(ids) == 1}
    invoices = [{k.lower(): r[k] for k in r.keys()} for r in db.execute("SELECT * FROM invoices WHERE status!='Cancelled' ORDER BY id")]
    corrected = defaultdict(int)
    for inv in invoices:
        if inv["rectifies_id"]:
            corrected[inv["rectifies_id"]] += cents(inv["base"])
    current = defaultdict(list)
    for line in billing._lines(db, "o.invoice_id IS NOT NULL"):
        current[line["invoice_id"]].append(line)
    penalties = defaultdict(dict)
    for r in db.execute("SELECT id, number, penalty_invoice_id FROM orders WHERE penalty_invoice_id IS NOT NULL"):
        penalties[r["penalty_invoice_id"]][r["number"]] = [r["id"]]
    rows = []
    for inv in invoices:
        if inv["rectifies_id"]:
            continue  # counted with the invoice it corrects
        lines = json.loads(inv["lines"] or "[]")
        matched = {id(line): ids for line, ids in pay._printed_orders(lines, current.get(inv["id"], []))}
        values = [(line.get("amount") or 0) * (1 + (inv["index_pct"] or 0) / 100 * bool(line.get("indexed", True) and inv["index_amount"]))
                  for line in lines]
        total = cents(inv["base"]) + corrected[inv["id"]]
        for line, value in zip(lines, split(total, values)):
            ids = [i for i in matched.get(id(line)) or penalties[inv["id"]].get(line.get("number")) or [] if i in trips.km]
            what = {"invoice": inv["number"], "recharge": bool(inv["carrier_id"]),
                    "label": f"{line.get('number') or line.get('material') or ''}" + (" · penalizaciones" if line.get("penalties") else "")}
            if ids:
                rows += [{**what, "month": trips.month[o], "truck_id": t, "cents": part} for o, t, part in trips.share(value, ids, bool(line.get("penalties")))]
            else:
                rows.append({**what, "month": str(line.get("day") or inv["issue_date"])[:7],
                             "truck_id": by_plate.get(fuel.plate_key(line.get("plate"))), "cents": value})
        if not lines and total:
            rows.append({"invoice": inv["number"], "recharge": bool(inv["carrier_id"]), "label": "", "month": inv["month"],
                         "truck_id": None, "cents": total})
    return rows, sum(cents(inv["base"]) for inv in invoices)


def trailer_days(db, trips, month, today):
    """{trailer id: {truck id or None: days}} of a month: each day to the tractor that pulled the trailer longest that
    day; a day without a trip to the last one, for IDLE_DAYS; then nobody (None). Days still to come do not count."""
    uses = defaultdict(list)
    for order_id, spans in trailer_spans(db).items():
        if order_id not in trips.orders or trips.orders[order_id]["status"] != "Completed":
            continue  # only delivered trips: a trailer put on a plan moves no money
        for truck, _, start, end, *_ in tractor_segments(trips.orders[order_id], trips.stops[order_id]):
            for trailer, _, since, until, waiting in spans:
                a, b = max(start, since), min(end, until)
                if trailer and truck and not waiting and a < b:
                    uses[trailer].append((a, b, truck))
    first, last = _bounds(month)
    result = {}
    for row in db.execute("SELECT id FROM trailers"):
        days, used = defaultdict(int), sorted(uses[row["id"]], key=lambda u: u[0])
        day = first
        while day <= min(last, today):
            start = datetime(day.year, day.month, day.day, tzinfo=ZONE)
            end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=ZONE)
            hours = defaultdict(float)
            for a, b, truck in used:
                if a < end and b > start:
                    hours[truck] += (min(b, end) - max(a, start)).total_seconds()
            if hours:
                days[max(hours, key=hours.get)] += 1
            else:
                before = [u for u in used if u[1] <= start]
                holder = max(before, key=lambda u: u[1]) if before else None
                days[holder[2] if holder and start - holder[1] < timedelta(days=IDLE_DAYS) else None] += 1
            day += timedelta(days=1)
        result[row["id"]] = dict(days)
    return result


def trailer_km(trips, month):
    """{trailer id: {truck id: loaded km}} of the delivered trips of a month, leg by leg."""
    result = defaultdict(lambda: defaultdict(float))
    for order_id, order in trips.orders.items():
        if order["status"] != "Completed" or trips.month[order_id] != month:
            continue
        truck, trailer = order["truck_id"], order["trailer_id"]
        for stop in trips.stops[order_id]:
            if stop["seq"] > 1 and truck and trailer and stop["leg_km"]:
                result[trailer][truck] += stop["leg_km"]
            if stop["kind"] == "Tractor change":
                truck = stop["truck_id"]
            elif stop["kind"] == "Trailer swap":
                trailer = stop["pick_trailer_id"]
    return result


def _expense_rows(db, month):
    """The costs of a month: {cents, category, label, truck_id, trailer_id, kind} (kind: vehicle, company, unsplit, or
    carriers: the invoice of an autónomo, already counted from Driver pay)."""
    parts, rows = expenses.parts(db), []
    for r in db.execute("SELECT * FROM expenses"):
        e = {k.lower(): r[k] for k in r.keys()}
        start = date.fromisoformat(e["period_from"] or e["issue_date"])
        # Without a period the whole invoice is a cost of its month.
        end = date.fromisoformat(e["period_to"]) if e["period_to"] else start
        for part in parts.get(e["id"]) or [{"truck_id": e["truck_id"], "trailer_id": None, "amount": expenses.cost(e),
                                            "unsplit": not e["truck_id"]}]:
            value = period_share(cents(part["amount"]), start, end, month)
            if value:
                rows.append({"cents": value, "category": e["category"], "label": f"{e['supplier']} {e['number']}".strip(),
                             "expense_id": e["id"], "truck_id": part["truck_id"], "trailer_id": part["trailer_id"],
                             "kind": "carriers" if e["category"] == "carriers" else
                             "cards" if e["category"] in ("fuel", "adblue") and fuel.card_supplier(e["supplier"]) else "unsplit" if part.get("unsplit") else "vehicle" if part["truck_id"] or part["trailer_id"] else "company"})
    return rows


def social_costs(db, month):
    """{driver id: € of Seguridad Social a month}: the last amount entered up to this month."""
    found = {}
    for r in db.execute("SELECT driver_id, month_from, amount FROM staff_costs WHERE month_from<=? ORDER BY month_from", (month,)):
        found[r["driver_id"]] = r["amount"]
    return found


def save_social(db, data):
    """The company's Seguridad Social of a driver, from a month on (0 = nothing from then)."""
    driver = item(db, "drivers", data.get("driver_id"))
    month = str(data.get("month") or "")[:7]
    _bounds(month)
    amount = number(data, "amount", None, 0, 20000)
    db.execute("INSERT INTO staff_costs (driver_id, month_from, amount) VALUES (?,?,?) "
               "ON CONFLICT(driver_id, month_from) DO UPDATE SET amount=excluded.amount", (driver["id"], month, round(amount, 2)))
    return {"message": f"{driver['name']}: {amount:.2f} € of Seguridad Social a month from {month}."}


def _work(db, trips, month):
    """The delivered trips loaded in the month: every tractor part with its driver and price as Driver pay has it."""
    later = datetime.combine(_bounds(month)[1] + timedelta(days=62), datetime.min.time(), tzinfo=ZONE)
    return [part for part in pay._parts(db, later) if part["status"] == "Completed" and trips.month.get(part["order_id"]) == month]


def _penalties(db):
    """{order id: € of penalizaciones}: as invoiced, else as Billing would invoice them now."""
    found = {line["order_id"]: (line["amount"], False) for line in billing._penalty_lines(db) if line["amount"]}
    for r in db.execute("SELECT o.id, o.number, i.lines FROM orders o JOIN invoices i ON i.id=o.penalty_invoice_id"):
        line = next((l for l in json.loads(r["lines"] or "[]") if l.get("number") == r["number"]), None)
        if line and line.get("amount"):
            found[r["id"]] = (line["amount"], True)
    return found


def _index_pct(db, work):
    """{order id: % of indexación} its invoice charged."""
    ids, current, found = {part["invoice_id"] for part in work if part["invoice_id"]}, defaultdict(list), {}
    rows = [r for r in db.execute("SELECT id, lines, index_pct FROM invoices WHERE COALESCE(index_pct, 0)!=0 "
                                  "AND COALESCE(index_amount, 0)!=0") if r["id"] in ids]
    if rows:
        for line in billing._lines(db, f"o.invoice_id IN ({','.join('?' * len(rows))})", [r["id"] for r in rows]):
            current[line["invoice_id"]].append(line)
    for r in rows:
        for line, orders in pay._printed_orders(json.loads(r["lines"] or "[]"), current[r["id"]]):
            if line.get("indexed", True):
                found.update({order_id: r["index_pct"] for order_id in orders})
    return found


def _driver_rows(db, month, work, penalties):
    """What the drivers of these trips cost, over the tractors they drove, plus the Seguridad Social of the company
    drivers. A closed Driver pay record keeps the type, % and fixed amount it was closed with."""
    social, profiles = social_costs(db, month), pay.profiles(db)
    names = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM drivers")}
    usual = {r["driver_id"]: r["id"] for r in db.execute("SELECT id, driver_id FROM trucks WHERE driver_id IS NOT NULL AND archived_at IS NULL")}
    closed = {r["driver_id"]: r for r in db.execute("SELECT driver_id, pay_type, pct, monthly_fixed, extras FROM pay_settlements "
                                                    "WHERE status='Closed' AND month=?", (month,))}
    index, rows, staff = _index_pct(db, work), [], set()
    groups = defaultdict(list)
    for part in work:
        groups[part["driver_id"]].append(part)
    for driver_id, parts in groups.items():
        profile = closed.get(driver_id) or profiles[driver_id]
        kind, pct = profile["pay_type"], profile["pct"]
        weights = defaultdict(float)
        for part in parts:
            weights[part["truck_id"] or usual.get(driver_id)] += part["amount"] or 0
        total = sum(part["amount"] or 0 for part in parts)
        if kind == "autonomo_local":  # as Driver pay: the % off every row, indexación and penalizaciones too
            due = sum(pay._net(part["amount"] or 0, pct) + pay._net((part["amount"] or 0) * index.get(part["order_id"], 0) / 100, pct)
                      for part in parts)
            due += sum(pay._net(penalties[part["order_id"]][0], pct) for part in parts
                       if part["first"] == 1 and part["order_id"] in penalties)
            due -= profile["monthly_fixed"] or 0
        elif kind == "autonomo_int" and driver_id in closed and profile["extras"] is None:
            due = total  # closed before its % came off every trip: the whole sum was recorded
        elif kind == "autonomo_int":
            due = sum(pay._net(part["amount"] or 0, pct) + pay._net((part["amount"] or 0) * index.get(part["order_id"], 0) / 100, pct)
                      for part in parts)
        else:
            due = pay.pay_amount(kind, pct, 0, total)[0]
        costs = [("driver" if kind == "employee" else "carrier_pay", cents(due))]
        if kind == "employee":
            costs.append(("social", cents(social.get(driver_id))))
            staff.add(driver_id)
        for category, value in costs:
            rows += [{"cents": share, "category": category, "label": names.get(driver_id, "?"), "truck_id": truck}
                     for truck, share in zip(weights, split(value, list(weights.values()))) if share]
    for driver_id, amount in social.items():  # a company driver without trips this month still costs it
        if driver_id not in groups and amount and profiles.get(driver_id, {}).get("pay_type") == "employee":
            rows.append({"cents": cents(amount), "category": "social", "label": names.get(driver_id, "?"), "truck_id": usual.get(driver_id)})
            staff.add(driver_id)
    return rows, [{"driver_id": d, "name": names.get(d, "?"), "amount": social.get(d)} for d in sorted(staff, key=lambda d: names.get(d, ""))]


def month_result(db, data):
    today = datetime.now(ZONE).date()
    month = str(data.get("month") or today.isoformat())[:7]
    first, _ = _bounds(month)
    trips = _Trips(db)
    trucks = {r["id"]: {"truck_id": r["id"], "plate": r["plate"], "own": bool(r["own_fleet"]), "trips": 0, "km": 0.0, "income": 0,
                        "to_invoice": 0, "estimated": 0, "no_price": 0, "costs": defaultdict(int), "details": []}
              for r in db.execute("SELECT id, plate, own_fleet FROM trucks")}
    trailers = {r["id"]: r["plate"] for r in db.execute("SELECT id, plate FROM trailers")}
    other = {key: {"cents": 0, "details": []} for key in ("income", "recharges", "company", "unsplit", "idle", "drivers", "carriers", "cards", "fuel")}

    def note(target, kind, label, value, extra=""):
        target["details"].append({"kind": kind, "label": label, "extra": extra, "amount": value / 100})

    income, invoiced = _income(db, trips)
    for row in income:
        if row["month"] != month:
            continue
        truck = trucks.get(row["truck_id"])
        if row["recharge"]:  # an invoice to an autónomo gives back a cost we paid: it is no transport income
            other["recharges"]["cents"] += row["cents"]
            note(other["recharges"], "income", row["invoice"], row["cents"], row["label"])
        elif truck:
            truck["income"] += row["cents"]
            note(truck, "income", row["invoice"], row["cents"], row["label"])
        else:
            other["income"]["cents"] += row["cents"]
            note(other["income"], "income", row["invoice"], row["cents"], row["label"])
    for driver_id, jobs in workshop.pay_jobs(db, month).items():  # workshop hours taken off an autónomo's pay
        for job in jobs:
            other["recharges"]["cents"] += cents(job["amount"])
            note(other["recharges"], "income", f"Workshop {job['plate']}", cents(job["amount"]), str(job["day"]))
    # Delivered, not invoiced yet: at the price Driver pay uses (a price per tonne without weight: 24 t, estimated).
    work, penalties = _work(db, trips, month), _penalties(db)
    for part in work:
        if not part["invoiced"] and part["truck_id"] in trucks:
            truck = trucks[part["truck_id"]]
            truck["to_invoice"] += cents(part["amount"])
            truck["estimated"] += part["estimated"]
            truck["no_price"] += part["amount"] is None
    for order_id in {i for i, order in trips.orders.items() if order["status"] == "Completed" and not order["invoice_id"]
                     and trips.month[i] == month} - {part["order_id"] for part in work}:
        for truck_id in trips.km[order_id]:  # no driver on it: Driver pay has no price for it, but it is not forgotten
            if truck_id in trucks:
                trucks[truck_id]["no_price"] += 1
    for order_id, (amount, done) in penalties.items():
        if not done and trips.month.get(order_id) == month:
            for _, truck_id, part in trips.share(cents(amount), [order_id], True):
                if truck_id in trucks:
                    trucks[truck_id]["to_invoice"] += part
    for order_id, parts in trips.km.items():
        if trips.month[order_id] == month and trips.orders[order_id]["status"] == "Completed":
            for truck_id, km in parts.items():
                if truck_id in trucks:
                    trucks[truck_id]["trips"] += 1
                    trucks[truck_id]["km"] += km

    booked = 0
    days, by_km = trailer_days(db, trips, month, today), trailer_km(trips, month)
    fills, no_euros = fuel.month_rows(db, month)
    for row in [*_expense_rows(db, month), *fills]:
        if row["kind"] not in ("carriers", "cards"):
            booked += row["cents"]
        if row["kind"] != "vehicle":
            other[row["kind"]]["cents"] += row["cents"]
            note(other[row["kind"]], row["category"], row["label"], row["cents"], row.get("extra", ""))
        elif row["truck_id"]:
            trucks[row["truck_id"]]["costs"][row["category"]] += row["cents"]
            note(trucks[row["truck_id"]], row["category"], row["label"], row["cents"], row.get("extra", ""))
        else:
            used, unit = days.get(row["trailer_id"]) or {None: 1}, "days"
            if row["category"] in BY_KM and by_km.get(row["trailer_id"]):
                used, unit = by_km[row["trailer_id"]], "km"
            for (truck_id, count), part in zip(used.items(), split(row["cents"], list(used.values()))):
                label = f"{trailers.get(row['trailer_id'], '?')} · {row['label']}"
                if truck_id:
                    trucks[truck_id]["costs"]["trailer"] += part
                    note(trucks[truck_id], "trailer", label, part, f"{count:.0f} of {sum(used.values()):.0f} {unit}")
                else:
                    other["idle"]["cents"] += part
                    note(other["idle"], "trailer", label, part, f"{count} of {sum(used.values())} days")
    people, staff = _driver_rows(db, month, work, penalties)
    for row in people:
        booked += row["cents"]
        if row["truck_id"] in trucks:
            trucks[row["truck_id"]]["costs"][row["category"]] += row["cents"]
            note(trucks[row["truck_id"]], row["category"], row["label"], row["cents"])
        else:
            other["drivers"]["cents"] += row["cents"]
            note(other["drivers"], row["category"], row["label"], row["cents"])

    shown, spent = [], sum(other[key]["cents"] for key in ("company", "unsplit", "idle", "drivers", "fuel"))
    for truck in trucks.values():
        cost = sum(truck["costs"].values())
        spent += cost
        if truck["income"] or truck["to_invoice"] or cost or truck["trips"]:
            shown.append({**truck, "km": round(truck["km"], 1), "income": truck["income"] / 100, "to_invoice": truck["to_invoice"] / 100,
                          "costs": {key: value / 100 for key, value in truck["costs"].items()}, "cost": cost / 100,
                          "result": (truck["income"] - cost) / 100, "result_all": (truck["income"] + truck["to_invoice"] - cost) / 100})
    return {"month": month, "running": first <= today <= _bounds(month)[1],
            "trucks": sorted(shown, key=lambda t: (not t["own"], -t["result_all"])),
            "other": {key: {"amount": value["cents"] / 100, "details": value["details"]} for key, value in other.items()},
            "staff": staff, "no_euros": no_euros, "categories": {**expenses.CATEGORIES, "driver": "Driver", "social": "Seguridad Social",
                                           "carrier_pay": "Autónomo pay", "trailer": "Trailer"},
            # Both must be 0: every invoice (all months) and every cost of the month is somewhere on the page.
            "check": {"invoices": invoiced / 100, "income_gap": (invoiced - sum(r["cents"] for r in income)) / 100,
                      "costs": booked / 100, "cost_gap": (booked - spent) / 100}}


def trend(db, data, months=6):
    """The last months up to the one shown: income, costs and fuel of every tractor, from the first month with trips."""
    month = str(data.get("month") or datetime.now(ZONE).date().isoformat())[:7]
    first = db.execute("SELECT MIN(pickup_at) FROM orders WHERE status!='Cancelled'").fetchone()[0]
    start = parse_time(first).astimezone(ZONE).strftime("%Y-%m") if first else month
    found = [month]
    while len(found) < months and found[0] > start:
        found.insert(0, (_bounds(found[0])[0] - timedelta(days=1)).strftime("%Y-%m"))
    return {"month": month, "months": [{"month": m, "trucks": [
        {"truck_id": t["truck_id"], "own": t["own"], "income": round(t["income"] + t["to_invoice"], 2), "cost": t["cost"],
         "fuel": t["costs"].get("fuel", 0)} for t in month_result(db, {"month": m})["trucks"]]} for m in found]}
