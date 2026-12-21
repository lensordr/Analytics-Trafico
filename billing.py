"""Billing: delivered trips waiting for an invoice (Pending) and the invoices made from them (Done).

One invoice = one client + one tractor + one month (month of the delivery). MalcomTrans issues every invoice:
for its own trucks in its own name, and for the trucks of the autónomos who work through it "en nombre y por
cuenta de" the autónomo (facturación por terceros), with the autónomo's name, NIF, series, IVA and IRPF.
Who issues is found from the carrier of the order: a carrier with its own issuer record, else MalcomTrans.

The weight of every trip is entered by hand here; the price comes from the order's rate (copied from the
client's tariff), so per-tonne prices follow the weight. Km, material, rate and the line total can be changed
before the invoice is made. An invoice keeps a copy of everything printed on it, so later changes never alter
it; cancelling an invoice deletes it, puts its trips back to Pending and frees its number for the next invoice.
"""
from datetime import date, datetime, timedelta
import json
import re
from pathlib import Path

from carriers import carrier_key
from common import identity, item, text
from orders import missing_leg, order_stop_rows, refuse_if_pay_closed, tractor_km
from storage import begin_write
from deca import settings as company_settings, _pdf_text, _wrap
from planner import UTC, ZONE, number, parse_time, stamp

OWN_CONTACT = "655208089 · administracion@malcomtrans.com · www.malcomtrans.com"
OWN_REGISTRY = "Inscrita en el Registro Mercantil de Barcelona, en el tomo 45.298, folio 192, hoja B-483323."
# The IVA types of Malcom Trans: the % and the mention the invoice must carry. Chosen per client.
VAT_TYPES = {
    "es21": {"label": "IVA 21 % · transporte, cliente español", "pct": 21.0, "note": ""},
    "es10": {"label": "IVA 10 % · transporte de chatarra / residuos, cliente español", "pct": 10.0,
             "note": "Servicio de transporte de residuos – IVA 10 % según art. 91.Uno.2.6º Ley 37/1992."},
    "eu0": {"label": "Sin IVA 0 % · cliente de la UE (NIF-IVA en VIES)", "pct": 0.0,
            "note": "Operación no sujeta a IVA en España. Inversión del sujeto pasivo – Art. 196 Directiva 2006/112/CE "
                    "(art. 69 Ley 37/1992)."},
}
REVERSE_CHARGE = VAT_TYPES["eu0"]["note"]
# Invoices to an autónomo (gastos): taller and AdBlue carry IVA; multas and peajes paid for them go without.
CARRIER_VAT_TYPES = {
    "es21": {"label": "IVA 21 %", "pct": 21.0, "note": ""},
    "es10": {"label": "IVA 10 %", "pct": 10.0, "note": ""},
    "none0": {"label": "Sin IVA 0 % · multas, peajes, suplidos", "pct": 0.0, "note": ""},
}


def client_vat_type(client):
    """The client's IVA type: the one chosen, else a guess (a NIF that starts with a country code other than ES, or a
    country other than Spain → EU client without IVA; otherwise 21 %)."""
    if client.get("vat_type") in VAT_TYPES:
        return client["vat_type"], True
    nif, country = (client.get("nif") or "").upper(), (client.get("country") or "").casefold()
    foreign = (len(nif) > 2 and nif[:2].isalpha() and nif[:2] != "ES") or country not in ("", "spain", "españa", "espana", "es")
    return ("eu0" if foreign else "es21"), False
BASIS_LABEL = {"loading_t": "€/t cargada", "unloading_t": "€/t descargada", "trip": "€/viaje", "hour": "€/hora"}


def _issuer_row(row):
    issuer = {key.lower(): row[key] for key in row.keys()}
    issuer["accounts"] = _accounts(issuer)
    return issuer


def iban_text(iban):
    """'ES9121000418450200051332' → 'ES91 2100 0418 4502 0005 1332'."""
    iban = "".join(ch for ch in (iban or "") if ch.isalnum()).upper()
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def _valid_iban(iban):
    if len(iban) < 15 or not iban[:2].isalpha() or not iban[2:4].isdigit():
        return False
    moved = iban[4:] + iban[:4]
    return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1


def _accounts(issuer):
    """The issuer's bank accounts [{bank, iban, bic}]; an older single IBAN counts as one."""
    try:
        accounts = json.loads(issuer.get("accounts") or "[]") if isinstance(issuer.get("accounts"), str) else issuer.get("accounts") or []
    except ValueError:
        accounts = []
    accounts = [a for a in accounts if isinstance(a, dict) and a.get("iban")]
    old = "".join(ch for ch in (issuer.get("iban") or "") if ch.isalnum()).upper()
    if old and not any(a["iban"] == old for a in accounts):
        accounts.append({"bank": "", "iban": old, "bic": ""})
    return accounts


def _read_accounts(data):
    """Bank accounts from the issuer form (acc_bank_N, acc_iban_N, acc_bic_N) or a list."""
    form = any(key.startswith("acc_iban_") for key in data)
    rows = data.get("accounts") if not form and isinstance(data.get("accounts"), list) else [
        {"bank": data.get(f"acc_bank_{n}", ""), "iban": data.get(f"acc_iban_{n}", ""), "bic": data.get(f"acc_bic_{n}", "")}
        for n in range(20) if f"acc_iban_{n}" in data]
    accounts = []
    for row in rows:
        iban = "".join(ch for ch in str(row.get("iban") or "") if ch.isalnum()).upper()
        if not iban:
            continue
        if not _valid_iban(iban):
            raise ValueError(f"IBAN {iban_text(iban)} is not valid: check the digits.")
        accounts.append({"bank": str(row.get("bank") or "").strip()[:60], "iban": iban,
                         "bic": "".join(ch for ch in str(row.get("bic") or "") if ch.isalnum()).upper()[:11]})
    return accounts


def issuers(db):
    """Who can issue invoices: MalcomTrans itself (made on first use) and the autónomos set up for it."""
    if not db.execute("SELECT 1 FROM billing_issuers WHERE own=1").fetchone():
        company = company_settings(db)
        db.execute("INSERT INTO billing_issuers (carrier, name, nif, series, own, contact, registry) VALUES ('MalcomTrans', ?, ?, 'MT', 1, ?, ?)",
                   (company["carrier_name"] or "MalcomTrans", company["carrier_nif"], OWN_CONTACT, OWN_REGISTRY))
    year = datetime.now(ZONE).strftime("%Y")
    result = []
    for row in db.execute("SELECT * FROM billing_issuers ORDER BY own DESC, name COLLATE NOCASE"):
        issuer = _issuer_row(row)
        issuer["next_number"] = _next_seq(db, issuer, year)
        issuer["next_invoice"] = invoice_number(issuer["series"], issuer["next_number"], year)
        result.append(issuer)
    return result


def _next_seq(db, issuer, year):
    """The next invoice number of an issuer in a year: the first number free from where the office said it continues
    (a deleted invoice frees its number)."""
    start = issuer.get("next_seq") if issuer.get("next_seq_year") == year and issuer.get("next_seq") else 1
    used = {row[0] for row in db.execute("SELECT seq FROM invoices WHERE issuer_id=? AND year=? AND seq>=?",
                                         (issuer["id"], year, start))}
    seq = start
    while seq in used:
        seq += 1
    return seq


def invoice_number(series, seq, year):
    """V-581-2026: series, number, year."""
    return f"{series}-{seq}-{year}"


def save_issuer(db, data):
    values = {"carrier": text(data, "carrier", True, 200), "name": text(data, "name", True, 200),
              "nif": text(data, "nif", True, 30).upper().replace(" ", ""), "address": text(data, "address", False, 200),
              "postal_code": text(data, "postal_code", False, 12), "city": text(data, "city", False, 120),
              "country": text(data, "country", False, 60) or "España", "iban": text(data, "iban", False, 40).upper(),
              "series": text(data, "series", True, 12).upper().replace(" ", ""),
              "iva_pct": number(data, "iva_pct", 21, 0, 30), "irpf_pct": number(data, "irpf_pct", 0, 0, 30),
              "contact": text(data, "contact", False, 200), "registry": text(data, "registry", False, 300)}
    if data.get("next_number") not in (None, ""):
        # The number the next invoice of this year takes (an invoice never reuses a number already issued).
        values["next_seq"] = int(number(data, "next_number", 1, 1, 999999))
        values["next_seq_year"] = datetime.now(ZONE).strftime("%Y")
    if "accounts" in data or any(key.startswith("acc_iban_") for key in data):
        accounts = _read_accounts(data)
        values["accounts"] = json.dumps(accounts)
        values["iban"] = accounts[0]["iban"] if accounts else values["iban"]
    if data.get("id"):
        current = _issuer(db, data["id"])
        if current["own"]:
            values["carrier"] = "MalcomTrans"
        clash = db.execute("SELECT 1 FROM billing_issuers WHERE (carrier=? COLLATE NOCASE OR series=?) AND id!=?",
                           (values["carrier"], values["series"], current["id"])).fetchone()
        if clash:
            raise ValueError("Another issuer already uses this carrier or series.")
        db.execute("UPDATE billing_issuers SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?",
                   (*values.values(), current["id"]))
        return {"id": current["id"], "message": f"{values['name']} saved."}
    if db.execute("SELECT 1 FROM billing_issuers WHERE carrier=? COLLATE NOCASE OR series=?",
                  (values["carrier"], values["series"])).fetchone():
        raise ValueError("Another issuer already uses this carrier or series.")
    cursor = db.execute("INSERT INTO billing_issuers (" + ",".join(values) + ") VALUES (" + ",".join("?" * len(values)) + ")",
                        tuple(values.values()))
    return {"id": cursor.lastrowid, "message": f"{values['name']} saved."}


def _issuer(db, issuer_id):
    try:
        row = db.execute("SELECT * FROM billing_issuers WHERE id=?", (int(issuer_id),)).fetchone()
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise ValueError("This issuer no longer exists. Refresh and try again.")
    return _issuer_row(row)


def _issuer_for(carrier, all_issuers):
    own = next(i for i in all_issuers if i["own"])
    # Same firm whatever the writing ("Lusax Star S.L" = "LUSAX STAR, S.L"): a typo does not fall back to MalcomTrans.
    key = carrier_key(carrier)
    return next((i for i in all_issuers if not i["own"] and key and carrier_key(i["carrier"]) == key), own)


MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _period(day):
    """The half month of an invoice: 'YYYY-MM-1' (days 1–15) or 'YYYY-MM-2' (16 to the end)."""
    return f"{day[:7]}-{1 if int(day[8:10]) <= 15 else 2}"


def period_label(period):
    year, month, half = period.split("-")
    last = 15 if half == "1" else (date(int(year) + (month == "12"), int(month) % 12 + 1, 1) - date.resolution).day
    return f"{'1' if half == '1' else '16'}–{last} {MONTHS_ES[int(month) - 1]} {year}"


def registration(plate):
    """A tractor's registration as on its papers: '0934GCD (NAZAR)' → '0934GCD'."""
    return re.sub(r"\s*\(.*?\)", "", str(plate or "")).strip()


def line_amount(line):
    """Total of one trip: a total typed by hand, else the rate on the real weight or per trip.
    The order's total (price_eur) counts only without a usable rate: Witruck orders carry both, and the weight typed
    in Billing must keep changing their amount."""
    # A price of 0 (or less) is never a price: the line stays "price missing" (amount None).
    price = line.get("price_eur")
    price = _money(price) if price is not None and price > 0 else None
    if line["amount_manual"] is not None:
        return _money(line["amount_manual"]) if _money(line["amount_manual"]) > 0 else None
    rate, basis = line["rate"], line["basis"]
    if rate is None or rate <= 0 or not basis:
        # No rate: the total entered on the order, if any.
        return price
    if basis == "trip":
        return _money(rate)
    if basis in ("loading_t", "unloading_t"):
        if not line["weight_kg"]:
            return None
        return _money(line["weight_kg"] / 1000 * rate)
    return price  # per hour: the total entered on the order


def client_km(db, order):
    """Km of the trip as the client sees it, from the loading to the unloading: Witruck's OC distance, else the
    order's route without the detours to leave or pick up a trailer (parked at the base, swapped), calculated once."""
    if order.get("oc_km") is not None:
        return round(order["oc_km"])
    if order.get("direct_km") is not None:
        return round(order["direct_km"])
    stops = order_stop_rows(db, order["id"])
    if not any(stop["kind"] in ("Tractor change", "Trailer swap") for stop in stops):
        return round(order.get("distance_km") or 0)
    places = [stop["location_id"] for stop in stops if stop["kind"] in ("Loading", "Unloading")]
    truck = item(db, "trucks", order["truck_id"])
    total = 0.0
    for a, b in zip(places, places[1:]):
        leg = missing_leg(item(db, "locations", a), item(db, "locations", b), truck)
        total += leg[0] if leg else 0
    total = round(total, 1)
    db.execute("UPDATE orders SET direct_km=? WHERE id=?", (total, order["id"]))
    return round(total)


def _json_dict(value):
    try:
        result = json.loads(value or "{}")
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}


EDIT_KEYS = {"day": 10, "number": 40, "from": 200, "to": 200, "reference": 80, "unload_reference": 80, "tractor": 80,
             "trailer": 80}


def _clean_edits(edits):
    """The texts the office changed on a trip for its invoice (only the known fields, trimmed; a valid date)."""
    if not isinstance(edits, dict):
        raise ValueError("Invalid changes.")
    result = {}
    for key, limit in EDIT_KEYS.items():
        if key in edits:
            value = " ".join(str(edits[key] or "").split())[:limit]
            if key == "day" and value:
                try:
                    value = date.fromisoformat(value).isoformat()
                except ValueError:
                    raise ValueError("The date must be YYYY-MM-DD.") from None
            result[key] = value
    return result


def load_order_of(order):
    """The loading order (OC) a trip belongs to: Witruck's OC of an imported route, or the order's own number for the
    orders made in the app (16011… continue the OC numbering)."""
    if order.get("load_order"):
        return str(order["load_order"])
    number = str(order.get("number") or "")
    return number if number.isdigit() else ""


def has_price(line):
    """A route that carries a price: a rate with its basis, or a total on the order (more than 0)."""
    return bool((line["rate"] or 0) > 0 and line["basis"]) or (line.get("price_eur") or 0) > 0


def _priced_route(parts):
    """The route of an OC that carries the client's price (Witruck puts it only on the delivering route): the first
    route with a price, else the first route."""
    return next((l for l in parts if has_price(l)), parts[0])


CLIENT_KEYS = ("client_id", "client", "client_vat_pct", "client_vat", "client_index_pct", "by_loading", "client_bank_iban")


def _merge_load_orders(db, lines):
    """One invoice line per loading order (OC): the routes of an OC (loaded, parked, taken on by another tractor) are
    invoiced once, from the loading to the final unloading. The price (basis, rate, total, weight) comes from the route
    that carries it (price_order_id: Billing saves the weight, rate and total there); an OC whose other routes are not
    delivered yet waits."""
    groups, result = {}, []
    for line in lines:
        oc = line.pop("oc", "")
        line["order_ids"], line["routes"] = [line["order_id"]], [line["number"]]
        if not oc:
            result.append(line)
            continue
        if oc not in groups:
            groups[oc] = []
            result.append(oc)
        groups[oc].append(line)
    siblings = {}
    if groups:
        marks = ",".join("?" * len(groups))
        for row in db.execute(f"SELECT id, number, status, invoice_id, load_order FROM orders WHERE status!='Cancelled' "
                              f"AND (load_order IN ({marks}) OR number IN ({marks}))", (*groups, *groups)):
            siblings.setdefault(row["load_order"] or row["number"], []).append(dict(row))
    merged = []
    for entry in result:
        if not isinstance(entry, str):
            merged.append(entry)
            continue
        oc, parts = entry, sorted(groups[entry], key=lambda l: (l["day"], l["number"]))
        first, last = parts[0], parts[-1]
        priced = _priced_route(parts)
        line = dict(first)
        line.update(basis=priced["basis"], rate=priced["rate"], price_eur=priced["price_eur"], price_order_id=priced["order_id"])
        if not first["client_id"]:
            line.update({key: priced[key] for key in CLIENT_KEYS})
        line.update(number=f"OC {oc}", oc=oc, order_ids=[l["order_id"] for l in parts], routes=[l["number"] for l in parts],
                    to=last["to"], unload_reference=last["unload_reference"] or first["unload_reference"],
                    unloading_id=last["unloading_id"],
                    # Typed km first, else the OC's distance (the same on all its routes), else the routes' km.
                    km=next((l["km"] for l in parts if l["km_typed"]),
                            round(first["oc_km"]) if first["oc_km"] is not None else round(sum(l["km"] or 0 for l in parts))),
                    vehicles=" · ".join(dict.fromkeys(l["vehicles"] for l in parts if l["vehicles"])),
                    parts=[p for l in parts for p in l["parts"]],
                    invoice_id=next((l["invoice_id"] for l in parts if l["invoice_id"]), None),
                    notes=" · ".join(dict.fromkeys(l["notes"] for l in parts if l["notes"])))
        for key in ("weight_kg", "amount_manual", "material"):
            # Weight and total: the priced route's first (where Billing saves them), else any route's.
            order = [priced, *parts] if key != "material" else parts
            line[key] = next((l[key] for l in order if l[key] not in (None, "")), first[key])
        line["amount"] = line_amount(line)
        per_tonne = line["amount_manual"] is None and line["basis"] in ("loading_t", "unloading_t")
        line["missing"] = [label for label, bad in (("weight", per_tonne and not line["weight_kg"]),
                                                    ("price", line["amount"] is None), ("client", not line["client_id"])) if bad]
        here = set(line["order_ids"])
        waiting = [s["number"] for s in siblings.get(oc, []) if s["id"] not in here or s["status"] != "Completed"]
        billed = [s["number"] for s in siblings.get(oc, []) if s["invoice_id"] and s["id"] not in here]
        if waiting or billed:
            line["missing"].append("other route")
            line["wait"] = (f"{', '.join(waiting)} not delivered yet" if waiting else "") + \
                           ("; " if waiting and billed else "") + (f"{', '.join(billed)} already invoiced" if billed else "")
        merged.append(line)
    return merged


def _office_notes(text):
    """The notes the office typed on an order, without the automatic ones (Witruck import, "Next load after …")."""
    keep = []
    for part in str(text or "").splitlines():
        part = re.sub(r"\s*·?\s*Next load after \S+", "", part).strip(" ·")
        if part and not part.startswith("Witruck ruta "):
            keep.append(" ".join(part.split()))
    return " · ".join(keep)


def _lines(db, where, args=(), merge=True):
    rows = db.execute(
        "SELECT o.*, f.city AS from_city, f.company AS from_company, d.city AS to_city, d.company AS to_company, "
        "c.company AS client_name, c.vat_pct AS client_vat_pct, c.index_pct AS client_index_pct, "
        "c.vat_type AS client_vat_type, c.nif AS client_nif, c.country AS client_country, c.bank_iban AS client_bank_iban, "
        "c.invoice_by_loading AS client_by_loading FROM orders o JOIN locations f ON f.id=o.loading_id JOIN locations d ON d.id=o.unloading_id "
        f"LEFT JOIN locations c ON c.id=o.client_id WHERE {where} ORDER BY o.pickup_at, o.id", args).fetchall()
    no_index = {(row[0], row[1], row[2]) for row in db.execute("SELECT client_id, from_id, to_id FROM route_index WHERE indexed=0")}
    materials = {}
    for stop in db.execute("SELECT order_id, material FROM order_stops WHERE kind='Loading' AND material!='' ORDER BY order_id, seq"):
        materials.setdefault(stop["order_id"], stop["material"].split(" · ")[-1])
    # Trips with a tractor change (trailer parked for another tractor): the km of each tractor, for its driver's pay.
    relays = {r["order_id"] for r in db.execute("SELECT DISTINCT order_id FROM order_stops WHERE kind='Tractor change'")}
    plates = {r["id"]: r["plate"] for r in db.execute("SELECT id, plate FROM trucks")}
    # The tractors and trailers that did each trip, in order: the next tractor at a tractor change, the trailer
    # picked up at a swap.
    changes = {}
    for r in db.execute("SELECT order_id, kind, truck_id, pick_trailer FROM order_stops "
                        "WHERE kind IN ('Tractor change', 'Trailer swap') ORDER BY order_id, seq"):
        changes.setdefault(r["order_id"], []).append(dict(r))
    names = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM drivers")}
    # The date on the invoice is the loading day: the confirmed first loading, else the planned one.
    loaded = {}
    for r in db.execute("SELECT order_id, done_at FROM order_stops WHERE kind='Loading' AND done_at IS NOT NULL ORDER BY order_id, seq"):
        loaded.setdefault(r["order_id"], r["done_at"])
    result = []
    for row in rows:
        o = {key.lower(): row[key] for key in row.keys()}
        parts = []
        if o["id"] in relays:
            for part in tractor_km(o, order_stop_rows(db, o["id"]), json.loads(o["route_details"] or "{}")):
                parts.append({"plate": plates.get(part["truck_id"], "—"), "driver": names.get(part["driver_id"], ""),
                              "km": part["km"]})
        day = parse_time(loaded.get(o["id"]) or o["pickup_at"]).astimezone(ZONE).date()
        line = {"order_id": o["id"], "number": o["number"], "day": day.isoformat(), "month": day.isoformat()[:7],
                "period": _period(day.isoformat()),
                "client_id": o["client_id"], "client": o["client_name"] or "", "client_vat_pct": o["client_vat_pct"],
                "client_vat": client_vat_type({"vat_type": o["client_vat_type"], "nif": o["client_nif"],
                                               "country": o["client_country"]}),
                "client_index_pct": o["client_index_pct"], "by_loading": bool(o["client_by_loading"]),
                "client_bank_iban": o["client_bank_iban"],
                "loading_id": o["loading_id"], "truck_id": o["truck_id"], "plate": registration(plates.get(o["truck_id"]) or o["plate"]),
                "carrier": o["carrier"], "from": f"{o['from_company']} ({o['from_city']})", "to": f"{o['to_company']} ({o['to_city']})",
                "reference": o.get("reference") or "", "unload_reference": o.get("unload_reference") or "",
                "km": o["bill_km"] if o["bill_km"] is not None else client_km(db, o),
                "km_typed": o["bill_km"] is not None, "oc_km": o.get("oc_km"),
                "material": o["bill_material"] if o["bill_material"] is not None else materials.get(o["id"], ""),
                "weight_kg": o["bill_weight_kg"], "basis": o["rate_basis"] or "",
                "rate": o["bill_rate"] if o["bill_rate"] is not None else o["rate"], "price_eur": o["price_eur"],
                "amount_manual": o["bill_amount"], "invoice_id": o["invoice_id"], "parts": parts,
                "status": o["status"], "oc": load_order_of(o), "unloading_id": o["unloading_id"],
                "indexed": bool(o["bill_indexed"]) if o.get("bill_indexed") is not None
                           else (o["client_id"], o["loading_id"], o["unloading_id"]) not in no_index,
                "edits": _json_dict(o.get("bill_edits")),
                # The order's notes, shown in Billing under the route (never printed on the invoice).
                "notes": _office_notes(o.get("notes"))}
        tractors, trailers = [line["plate"]], [registration(o["trailer"])]
        for change in changes.get(o["id"], []):
            if change["kind"] == "Tractor change" and change["truck_id"]:
                tractors.append(registration(plates.get(change["truck_id"], "")))
            if change["kind"] == "Trailer swap" and change["pick_trailer"]:
                trailers.append(registration(change["pick_trailer"]))
        tractors = list(dict.fromkeys(p for p in tractors if p))
        trailers = list(dict.fromkeys(p for p in trailers if p))
        line["vehicles"] = " / ".join(p for p in (" → ".join(tractors), " → ".join(trailers)) if p)
        line["amount"] = line_amount(line)
        # The weight is needed only for a price per tonne (a price per trip or a typed total does not depend on it).
        per_tonne = line["amount_manual"] is None and line["basis"] in ("loading_t", "unloading_t")
        line["missing"] = [label for label, bad in (("weight", per_tonne and not line["weight_kg"]), ("price", line["amount"] is None),
                                                    ("client", not line["client_id"])) if bad]
        result.append(line)
    if not merge:
        for line in result:
            line.pop("oc", None)
        return result
    return _merge_load_orders(db, result)


def stored_splits(db):
    """{order id: {first stop of the part: value}}: the splits between tractors typed by the office."""
    found = {}
    for row in db.execute("SELECT order_id, first_seq, value FROM part_splits"):
        found.setdefault(row["order_id"], {})[row["first_seq"]] = row["value"]
    return found


def split_shares(splits, parts):
    """{(order id, first stop): share of the price} of a trip (all the tractor parts of its order, or of every route of
    its OC) when the office typed its split; None = by km. A split made before the parts changed is not used."""
    typed = {(order_id, first): value for order_id in {o for o, _ in parts} for first, value in splits.get(order_id, {}).items()}
    total = sum(typed.values())
    if set(typed) != set(parts) or total <= 0:
        return None
    return {key: value / total for key, value in typed.items()}


def trip_split(db, line, splits=None):
    """How the price of a Billing line is split between its tractors, for Driver pay and Result per truck (never on the
    invoice): in € per tonne for a price per tonne, else in €. None when one driver did it all."""
    parts = []
    for order_id in line["order_ids"]:
        for part in tractor_km(item(db, "orders", order_id), order_stop_rows(db, order_id)):
            parts.append({**part, "order_id": order_id})
    if len({(p["truck_id"], p["driver_id"]) for p in parts}) < 2:
        return None
    per_tonne = line["amount_manual"] is None and line["basis"] in ("loading_t", "unloading_t") and (line["rate"] or 0) > 0
    total, digits = (line["rate"], 3) if per_tonne else (line["amount"], 2)
    typed = split_shares(stored_splits(db) if splits is None else splits, [(p["order_id"], p["first"]) for p in parts])
    km = sum(p["km"] for p in parts)
    names = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM drivers")}
    plates = {r["id"]: r["plate"] for r in db.execute("SELECT id, plate FROM trucks")}
    left, shown = total, []
    for n, p in enumerate(parts):
        share = typed[(p["order_id"], p["first"])] if typed else p["km"] / km if km else 1 / len(parts)
        value = None if total is None else round(left if n == len(parts) - 1 else total * share, digits)
        left = None if total is None else left - value
        shown.append({"order_id": p["order_id"], "first": p["first"], "plate": plates.get(p["truck_id"], "—"),
                      "driver": names.get(p["driver_id"], ""), "km": p["km"], "value": value})
    return {"order_id": line["order_id"], "number": line["number"], "unit": "€/t" if per_tonne else "€", "digits": digits,
            "total": total, "by_hand": bool(typed), "parts": shown}


def _split_line(db, order_id):
    order = item(db, "orders", order_id)
    oc = load_order_of(order)
    lines = _lines(db, "o.status!='Cancelled' AND (o.load_order=? OR o.number=?)", (oc, oc)) if oc else \
        _lines(db, "o.id=?", (order["id"],))
    return next((l for l in lines if order["id"] in l["order_ids"]), None)


def split_state(db, data):
    """The split of one trip, to change it from Driver pay (also after its invoice is made)."""
    line = _split_line(db, data.get("order_id"))
    split = trip_split(db, line) if line else None
    if not split:
        raise ValueError("This trip has only one driver: there is nothing to split.")
    return {"split": split}


def save_split(db, data):
    """What part of the client's price each tractor of a trip gets (`values`: one per part, adding up to the price), or
    back to the split by km (`reset`). The invoice and the client's price do not change."""
    line = _split_line(db, data.get("order_id"))
    split = trip_split(db, line) if line else None
    if not split:
        raise ValueError("This trip has only one driver: there is nothing to split.")
    refuse_if_pay_closed(db, line["order_ids"])
    values = {}
    if not data.get("reset"):
        if line.get("wait"):
            raise ValueError(f"{line['number']}: {line['wait']}. Split it when the whole trip is delivered.")
        if split["total"] is None:
            raise ValueError(f"{line['number']} has no price yet: enter it first.")
        for part in data.get("values") if isinstance(data.get("values"), list) else []:
            if not isinstance(part, dict):
                raise ValueError("Enter the part of each tractor.")
            values[(part.get("order_id"), part.get("first"))] = round(number(part, "value", None, 0, 1000000), split["digits"])
        if set(values) != {(p["order_id"], p["first"]) for p in split["parts"]}:
            raise ValueError(f"The tractors of {line['number']} changed meanwhile. Refresh and try again.")
        total = round(split["total"], split["digits"])
        if abs(sum(values.values()) - total) > 0.5 * 10 ** -split["digits"]:
            raise ValueError(f"The parts must add up to {total:g} {split['unit']}, the price of the trip.")
    begin_write(db)
    db.execute(f"DELETE FROM part_splits WHERE order_id IN ({','.join('?' * len(line['order_ids']))})", line["order_ids"])
    for (order_id, first), value in values.items():
        db.execute("INSERT INTO part_splits (order_id, first_seq, value) VALUES (?,?,?)", (order_id, first, value))
    return {"split": trip_split(db, line),
            "message": f"{line['number']}: " + ("split between the drivers saved." if values else "split by km again.")}


def billing_state(db, data=None):
    """Pending groups (client + half month, 1–15 and 16–end; split by issuer when an autónomo issues its own) and the
    invoices, for the Billing page."""
    all_issuers = issuers(db)
    groups, splits = {}, stored_splits(db)
    for line in _lines(db, "o.status='Completed' AND o.invoice_id IS NULL"):
        if not line.get("wait") and (line["parts"] or len(line["order_ids"]) > 1):
            line["split"] = trip_split(db, line, splits)
        issuer = _issuer_for(line["carrier"], all_issuers)
        key = (line["client_id"] or 0, line["period"], issuer["id"], line["loading_id"] if line["by_loading"] else 0)
        group = groups.setdefault(key, {"key": "_".join(map(str, key)), "client_id": line["client_id"], "client": line["client"],
                                        "period": line["period"], "period_label": period_label(line["period"]),
                                        "month": line["month"], "issuer_id": issuer["id"],
                                        "client_vat_pct": line["client_vat_pct"],
                                        "vat_type": line["client_vat"][0], "vat_type_set": line["client_vat"][1],
                                        "client_bank_iban": line["client_bank_iban"],
                                        "client_index_pct": line["client_index_pct"], "by_loading": line["by_loading"],
                                        "loading": line["from"] if line["by_loading"] else "", "lines": []})
        group["lines"].append(line)
    for group in groups.values():
        group["lines"].sort(key=lambda l: (l["day"], l["number"]))
        group["plates"] = sorted({l["plate"] for l in group["lines"] if l["plate"]})
        group["base"] = _money(sum(l["amount"] or 0 for l in group["lines"]))
        group["ready"] = bool(group["client_id"]) and not any(l["missing"] for l in group["lines"])
    invoices = [{key.lower(): row[key] for key in row.keys() if key.lower() not in ("lines", "issuer_data", "client_data")}
                for row in db.execute(
                    # The last 500, and every older one still to collect.
                    "SELECT * FROM invoices WHERE pay_status<>'Charged' OR id IN (SELECT id FROM invoices "
                    "ORDER BY issue_date DESC, id DESC LIMIT 500) ORDER BY issue_date DESC, id DESC")]
    for invoice in invoices:
        invoice.update(collection(invoice))
        invoice["rectifies"], invoice["rectified_by"] = "", []
    # Facturas rectificativas and the invoice each corrects, linked both ways.
    shown = {invoice["id"]: invoice for invoice in invoices}
    for row in db.execute("SELECT r.id, r.number, r.total, r.base, r.rectifies_id, o.number AS original FROM invoices r "
                          "JOIN invoices o ON o.id=r.rectifies_id ORDER BY r.id"):
        if row["id"] in shown:
            shown[row["id"]]["rectifies"] = row["original"]
        if row["rectifies_id"] in shown:
            shown[row["rectifies_id"]]["rectified_by"].append(
                {"id": row["id"], "number": row["number"], "total": row["total"], "base": row["base"]})
        invoice["period_label"] = period_label(invoice["period"]) if invoice.get("period") else ""
    return {"vat_types": VAT_TYPES, "carrier_vat_types": CARRIER_VAT_TYPES, "issuers": all_issuers, "pending": sorted(groups.values(), key=lambda g: (g["period"], g["client"].casefold(), g["issuer_id"], g["loading"])),
            "invoices": invoices, "penalties": penalty_groups(db, all_issuers)}


def penalty_count(notes):
    """Penalizaciones written in an order's notes: "4 penalizaciones" → 4 (several mentions add up); the word without a
    number, or after "sin" / "no", → 0 (the office types the count in Billing › Penalizaciones)."""
    text = str(notes or "")
    found = [int(m.group(1)) for m in re.finditer(r"(\d+)\s*(?:x\s*)?penalizaci", text, re.IGNORECASE)
             if not re.search(r"\b(?:sin|no)\s*$", text[:m.start()], re.IGNORECASE)]
    # The word without a number ("sin penalización", "penalización?") is not a count: the office types it in Billing.
    return min(sum(found), 999)


def penalty_mentioned(notes):
    """The notes speak of penalizaciones (not "sin penalización" / "no penalizaciones"): shown in Billing to type the count."""
    text = str(notes or "")
    return any(not re.search(r"\b(?:sin|no)\s*$", text[:m.start()], re.IGNORECASE)
               for m in re.finditer(r"penalizaci", text, re.IGNORECASE))


def _penalty_lines(db, where="1=1", args=()):
    """Delivered trips with penalizaciones not invoiced yet (count typed in Billing, else read from the notes)."""
    rows = {r["id"]: r for r in db.execute(
        "SELECT o.id, o.notes, o.bill_penalties, c.penalty_eur FROM orders o LEFT JOIN locations c ON c.id=o.client_id "
        "WHERE o.status='Completed' AND o.penalty_invoice_id IS NULL AND (o.bill_penalties>0 OR "
        f"(o.bill_penalties IS NULL AND LOWER(o.notes) LIKE '%penaliz%')) AND ({where})", args)}
    if not rows:
        return []
    lines = []
    for line in _lines(db, f"o.id IN ({','.join('?' * len(rows))})", list(rows), merge=False):
        row = rows[line["order_id"]]
        count = row["bill_penalties"] if row["bill_penalties"] is not None else penalty_count(row["notes"])
        if count <= 0 and (row["bill_penalties"] is not None or not penalty_mentioned(row["notes"])):
            continue  # a word without a number stays listed with 0 until the office types the count
        price = row["penalty_eur"] if row["penalty_eur"] and row["penalty_eur"] > 0 else None
        lines.append({**line, "count": count, "count_typed": row["bill_penalties"] is not None,
                      "from_notes": penalty_count(row["notes"]), "price": price,
                      "amount": _money(count * price) if price else None})
    return lines


def penalty_groups(db, all_issuers=None):
    """Penalizaciones to invoice, one block per client (and issuer)."""
    all_issuers = all_issuers or issuers(db)
    groups = {}
    for line in _penalty_lines(db):
        issuer = _issuer_for(line["carrier"], all_issuers)
        key = (line["client_id"] or 0, issuer["id"])
        group = groups.setdefault(key, {"key": "p_" + "_".join(map(str, key)), "client_id": line["client_id"],
                                        "client": line["client"], "issuer_id": issuer["id"], "price": line["price"],
                                        "vat_type": line["client_vat"][0], "lines": []})
        group["lines"].append(line)
    for group in groups.values():
        group["lines"].sort(key=lambda l: (l["day"], l["number"]))
        group["count"] = sum(l["count"] for l in group["lines"])
        group["base"] = _money(sum(l["amount"] or 0 for l in group["lines"]))
    return sorted(groups.values(), key=lambda g: g["client"].casefold())


def save_penalties(db, data):
    """The number of penalizaciones of a trip, typed in Billing (empty = read from the notes again)."""
    order = item(db, "orders", data.get("order_id"))
    if order["penalty_invoice_id"]:
        raise ValueError(f"{order['number']}: its penalizaciones are already invoiced. Cancel that invoice to change them.")
    count = None if data.get("count") in (None, "") else int(number(data, "count", 0, 0, 999))
    db.execute("UPDATE orders SET bill_penalties=? WHERE id=?", (count, order["id"]))
    return {"message": f"{order['number']}: " + ("penalizaciones from the notes." if count is None else f"{count} penalizaciones.")}


def create_penalty_invoice(db, data, user=""):
    """The separate invoice of a client's penalizaciones: one line per trip, count × the client's price per penalización."""
    client = item(db, "locations", data.get("client_id"))
    try:
        ids = sorted({int(value) for value in data.get("order_ids") or []})
    except (TypeError, ValueError):
        ids = []
    if not ids:
        raise ValueError("Choose the trips with penalizaciones.")
    lines = _penalty_lines(db, f"o.id IN ({','.join('?' * len(ids))})", ids)
    if len(lines) != len(ids):
        raise ValueError("A trip has no penalizaciones to invoice any more. Refresh and try again.")
    lines = [l for l in lines if l["count"] > 0]  # still 0 (count not typed yet): stays for a later invoice
    if not lines:
        raise ValueError("Type the number of penalizaciones first.")
    ids = sorted(l["order_id"] for l in lines)
    all_issuers = issuers(db)
    keys = {(l["client_id"], _issuer_for(l["carrier"], all_issuers)["id"]) for l in lines}
    if keys != {(client["id"], _issuer_for(lines[0]["carrier"], all_issuers)["id"])}:
        raise ValueError("A penalizaciones invoice has one client and one issuer.")
    price = client.get("penalty_eur")
    if not price or price <= 0:
        raise ValueError(f"Set the price per penalización of {client['company']} first.")
    issuer_id = keys.pop()[1]
    printed = [{"number": l["number"], "day": l["day"], "from": l["from"], "to": l["to"], "reference": l["reference"],
                "unload_reference": l["unload_reference"], "km": None, "material": "", "weight_kg": None,
                "basis": "penalty", "rate": price, "amount": _money(l["count"] * price), "amount_manual": None,
                "plate": l["plate"], "vehicles": l["vehicles"], "indexed": False, "penalties": l["count"]} for l in lines]
    period = _period(min(l["day"] for l in printed))
    plates = sorted({l["plate"] for l in printed if l["plate"]})
    invoice_id, number_text, total, _ = _issue(db, data, user, issuer_id, client["id"], period, plates, None, printed,
                                               manual=True)
    _link_orders(db, "penalty_invoice_id", invoice_id, ids)
    count = sum(l["count"] for l in lines)
    return {"id": invoice_id, "number": number_text,
            "message": f"Invoice {number_text} made: {count} penalizaci{'ones' if count > 1 else 'ón'}, total {total:.2f} €."}


def move_client(db, data):
    """Put a delivered trip in another client's invoice block: changes the client of its order(s).
    Only before the invoice is made; an invoiced trip keeps its client (cancel the invoice first)."""
    client = item(db, "locations", data.get("client_id"))
    ids = data.get("order_ids")
    if not isinstance(ids, list) or not 0 < len(ids) <= 50:
        raise ValueError("Choose the trip.")
    orders = [item(db, "orders", value) for value in ids]
    for order in orders:
        if order["invoice_id"]:
            raise ValueError(f"{order['number']} is already on an invoice. Cancel the invoice to change its client.")
        if order["status"] != "Completed":
            raise ValueError(f"{order['number']} is not delivered yet.")
    for order in orders:
        db.execute("UPDATE orders SET client_id=? WHERE id=?", (client["id"], order["id"]))
    names = ", ".join(order["number"] for order in orders)
    return {"message": f"{names} moved to {client['company'].rstrip('.')}."}


def set_client_billing(db, data):
    """A client's invoicing choice: one invoice per loading point (e.g. a client with several sites) or all together."""
    client = item(db, "locations", data.get("client_id"))
    if "penalty_eur" in data:
        price = None if data["penalty_eur"] in (None, "") else number(data, "penalty_eur", None, 0, 100000)
        if price is not None and _money(price) <= 0:
            raise ValueError("The price per penalización must be more than 0 € (leave it empty for none).")
        db.execute("UPDATE locations SET penalty_eur=? WHERE id=?", (price, client["id"]))
        return {"message": f"{client['company']}: " + (f"{price:.2f} € per penalización." if price else "no price per penalización.")}
    if "vat_type" in data:
        if data["vat_type"] not in VAT_TYPES:
            raise ValueError("Choose the IVA type.")
        db.execute("UPDATE locations SET vat_type=?, vat_pct=? WHERE id=?",
                   (data["vat_type"], VAT_TYPES[data["vat_type"]]["pct"], client["id"]))
        return {"message": f"{client['company']}: {VAT_TYPES[data['vat_type']]['label']}."}
    split = 1 if data.get("invoice_by_loading") in (True, 1, "1", "true", "on") else 0
    db.execute("UPDATE locations SET invoice_by_loading=? WHERE id=?", (split, client["id"]))
    return {"message": f"{client['company']}: " + ("one invoice per loading point." if split else "one invoice for all loading points.")}


def save_line(db, data):
    """The billing data of one trip (weight, km, material, rate, total), before its invoice is made."""
    order = item(db, "orders", data.get("order_id"))
    if order["invoice_id"]:
        raise ValueError(f"{order['number']} is already on an invoice. Cancel the invoice to change it.")
    if order["status"] != "Completed":
        raise ValueError(f"{order['number']} is not delivered yet.")
    optional = lambda key, low, high: number(data, key, None, low, high) if data.get(key) not in (None, "") else None
    fields = {"bill_weight_kg": ("weight_kg", lambda: optional("weight_kg", 1, 60000)),
              "bill_km": ("km", lambda: optional("km", 0, 15000)),
              "bill_material": ("material", lambda: text(data, "material", False, 120)),
              "bill_rate": ("rate", lambda: optional("rate", 0, 100000)),
              "bill_amount": ("amount", lambda: optional("amount", 0, 1000000))}
    values = {column: read() for column, (key, read) in fields.items() if key in data}
    if "edits" in data:
        values["bill_edits"] = json.dumps(_clean_edits(data["edits"]), ensure_ascii=False)
    if "indexed" in data:
        values["bill_indexed"] = None if data["indexed"] is None else int(bool(data["indexed"]))
    if not values:
        raise ValueError("Nothing to save.")
    # 0 is not a price: clear the field (empty) instead of typing 0.
    if values.get("bill_rate") is not None and _money(values["bill_rate"]) <= 0:
        raise ValueError("The rate must be more than 0 € (leave it empty if there is no price yet).")
    if values.get("bill_amount") is not None and _money(values["bill_amount"]) <= 0:
        raise ValueError("The total must be more than 0 € (leave it empty to use the rate).")
    oc = load_order_of(order)
    load = lambda: _lines(db, "(o.load_order=? OR o.number=?) AND o.status='Completed' AND o.invoice_id IS NULL", (oc, oc)) \
        if oc else _lines(db, "o.id=?", (order["id"],))
    line = next(l for l in load() if order["id"] in l["order_ids"])
    # The money of a closed pay month stays as it was paid (all the routes of an OC share one price).
    refuse_if_pay_closed(db, line["order_ids"])
    # Weight, rate and total of an OC go on the route that carries its price (the texts stay on the route sent).
    priced = line.get("price_order_id") or order["id"]
    money = {key: values.pop(key) for key in ("bill_weight_kg", "bill_rate", "bill_amount") if key in values} \
        if priced != order["id"] else {}
    for target, changes in ((order["id"], values), (priced, money)):
        if changes:
            db.execute("UPDATE orders SET " + ",".join(f"{key}=?" for key in changes) + " WHERE id=?",
                       (*changes.values(), target))
    line = next(l for l in load() if order["id"] in l["order_ids"])
    if not line.get("wait") and (line["parts"] or len(line["order_ids"]) > 1):
        line["split"] = trip_split(db, line)
    return {"line": line, "message": f"{line['number']} saved."}


def _money(value):
    return round(value + 1e-9, 2)


def _link_orders(db, column, invoice_id, ids):
    """Put the trips on the new invoice, only those still without one (two invoices made at the same time never take
    the same trip): a trip already invoiced meanwhile undoes the whole invoice."""
    marks = ",".join("?" * len(ids))
    taken = db.execute(f"SELECT number FROM orders WHERE id IN ({marks}) AND {column} IS NOT NULL", ids).fetchone()
    if taken:
        raise ValueError(f"{taken['number']} is already on an invoice. Refresh and try again.")
    cursor = db.execute(f"UPDATE orders SET {column}=? WHERE id IN ({marks}) AND {column} IS NULL", (invoice_id, *ids))
    # rowcount is -1 when a write is only queued (Turso batch): the check above, in the same request, covers it.
    if cursor.rowcount is not None and cursor.rowcount >= 0 and cursor.rowcount != len(ids):
        raise ValueError("A trip of this invoice was invoiced meanwhile. Refresh and try again.")


def create_invoice(db, data, user=""):
    """The invoice of a Pending group: a number in the issuer's series, the taxes, a copy of every line."""
    try:
        ids = sorted({int(value) for value in data.get("order_ids") or []})
    except (TypeError, ValueError):
        ids = []
    if not ids:
        raise ValueError("Choose the trips of the invoice.")
    lines = _lines(db, f"o.id IN ({','.join('?' * len(ids))})", ids)
    if sum(len(line["order_ids"]) for line in lines) != len(ids):
        raise ValueError("A trip of this invoice no longer exists. Refresh and try again.")
    # Only delivered trips are invoiced: every order of every line (all the routes of a merged OC).
    for row in db.execute(f"SELECT number, status FROM orders WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids):
        if row["status"] != "Completed":
            raise ValueError(f"{row['number']} is not delivered yet.")
    for line in lines:
        if line["invoice_id"]:
            raise ValueError(f"{line['number']} is already on an invoice.")
        if line["missing"]:
            if line.get("wait"):
                raise ValueError(f"{line['number']}: {line['wait']}.")
            raise ValueError(f"{line['number']}: enter the {' and '.join(line['missing'])} first.")
        if not line["amount"] or line["amount"] <= 0:
            raise ValueError(f"{line['number']}: the price must be more than 0 €.")
    all_issuers = issuers(db)
    keys = {(l["client_id"], l["period"], _issuer_for(l["carrier"], all_issuers)["id"],
             l["loading_id"] if l["by_loading"] else 0) for l in lines}
    if len(keys) != 1:
        raise ValueError("An invoice has one client and one half month (1–15 or 16 to the end)"
                         + (", and one loading point for this client." if lines[0]["by_loading"] else "."))
    client_id, period, issuer_id, _ = keys.pop()
    plates = sorted({l["plate"] for l in lines if l["plate"]})
    trucks = {l["truck_id"] for l in lines}
    truck_id = trucks.pop() if len(trucks) == 1 else None
    # Indexación only on the trips ticked for it (by default the routes of the client that had it last time).
    if isinstance(data.get("index_ids"), list):
        chosen = {int(value) for value in data["index_ids"]}
        for line in lines:
            line["indexed"] = line["order_id"] in chosen
    edits = data.get("edits") if isinstance(data.get("edits"), dict) else {}
    printed = [_edited({k: line[k] for k in ("number", "day", "from", "to", "reference", "unload_reference", "km", "material",
                                             "weight_kg", "basis", "rate", "amount", "amount_manual", "plate", "vehicles",
                                             "indexed")},
                       {**line["edits"], **(edits.get(str(line["order_id"])) or {})})
               for line in lines]
    invoice_id, number_text, total, index_pct = _issue(db, data, user, issuer_id, client_id, period, plates, truck_id, printed)
    _link_orders(db, "invoice_id", invoice_id, ids)
    if index_pct:
        # The client's next invoice offers indexación again on the same routes.
        routes = {}
        for line in lines:
            key = (client_id, line["loading_id"], line["unloading_id"])
            routes[key] = routes.get(key, False) or line["indexed"]
        for (client, start, end), indexed in routes.items():
            db.execute("INSERT INTO route_index (client_id, from_id, to_id, indexed) VALUES (?,?,?,?) "
                       "ON CONFLICT (client_id, from_id, to_id) DO UPDATE SET indexed=excluded.indexed",
                       (client, start, end, int(indexed)))
    return {"id": invoice_id, "number": number_text,
            "message": f"Invoice {number_text} made: {len(lines)} trip{'s' if len(lines) > 1 else ''}, total {total:.2f} €."}


def _issue(db, data, user, issuer_id, client_id, period, plates, truck_id, printed, manual=False, carrier=None):
    """Number, taxes and stored copy of an invoice whose lines are ready (printed). Returns (id, number, total, index %).
    A manual invoice has no indexación and leaves the client's remembered indexación as it was.
    An invoice to an autónomo (carrier, a row of carriers) has no client: the carrier's company data are printed."""
    all_issuers = issuers(db)
    month = period[:7]
    issuer, own = _issuer(db, issuer_id), next(i for i in all_issuers if i["own"])
    if carrier:
        client = {"company": carrier["legal_name"] or carrier["name"], "nif": carrier["nif"], "address": carrier["address"],
                  "postal_code": carrier["postal_code"], "city": carrier["city"], "country": carrier["country"]}
        if not client["nif"] or not (client["address"] or client["city"]):
            raise ValueError(f"Add the NIF and address of {carrier['name']} (Drivers & carriers › Carriers) first: an invoice needs them.")
    else:
        client = item(db, "locations", client_id)
    if not issuer["nif"] or not issuer["address"] or not issuer["city"]:
        raise ValueError(f"Add the NIF and address of {issuer['name'] or issuer['carrier']} in Billing › Issuers first: an invoice needs them.")
    if not client.get("nif") or not (client.get("address") or client.get("city")):
        raise ValueError(f"Add the NIF and address of {client['company']} (Clients) first: an invoice needs them.")
    issue_day = str(data.get("issue_date") or date.today().isoformat())[:10]
    try:
        issue_day = date.fromisoformat(issue_day).isoformat()
    except ValueError:
        raise ValueError("Invoice date: use the format YYYY-MM-DD.") from None
    due_day = str(data.get("due_date") or "")[:10] or None
    if due_day:
        try:
            due_day = date.fromisoformat(due_day).isoformat()
        except ValueError:
            raise ValueError("Payment date: use the format YYYY-MM-DD.") from None
        if due_day < issue_day:
            raise ValueError("The payment date cannot be before the invoice date.")
    if data.get("vat_type") not in (None, "") or "iva_pct" not in data:
        types = CARRIER_VAT_TYPES if carrier else VAT_TYPES
        vat_type = data.get("vat_type") or ("es21" if carrier else client_vat_type(client)[0])
        if vat_type not in types:
            raise ValueError("Choose the IVA type.")
        iva_pct, vat_note = types[vat_type]["pct"], types[vat_type]["note"]
    else:  # a % given by hand (older screens): no type, no mention
        vat_type, vat_note = None, ""
        iva_pct = number(data, "iva_pct", issuer["iva_pct"], 0, 30)
    irpf_pct = number(data, "irpf_pct", issuer["irpf_pct"], 0, 30)
    index_pct = 0 if manual else number(data, "index_pct", client.get("index_pct") or 0, -50, 100)
    year = issue_day[:4]
    seq = _next_seq(db, issuer, year)
    number_text = invoice_number(issuer["series"], seq, year)
    trips = _money(sum(line["amount"] for line in printed))
    indexed_trips = _money(sum(line["amount"] for line in printed if line["indexed"]))
    index_amount = _money(indexed_trips * index_pct / 100)
    base = _money(trips + index_amount)
    iva, irpf = _money(base * iva_pct / 100), _money(base * irpf_pct / 100)
    total = _money(base + iva - irpf)
    if base <= 0 or total <= 0:
        raise ValueError("The invoice total must be more than 0 €.")
    issuer_data = {k: issuer[k] for k in ("name", "nif", "address", "postal_code", "city", "country", "iban", "own",
                                          "contact", "registry")}
    accounts = issuer["accounts"]
    wanted = "".join(ch for ch in str(data.get("iban") or "") if ch.isalnum()).upper()
    if wanted:
        account = next((a for a in accounts if a["iban"] == wanted), None)
        if account is None:
            raise ValueError("Choose one of the issuer's bank accounts.")
    else:
        account = next((a for a in accounts if a["iban"] == (client.get("bank_iban") or "")), accounts[0] if accounts else None)
    if account:
        issuer_data.update(iban=account["iban"], bank=account["bank"], bic=account["bic"])
    if not issuer["own"]:
        issuer_data["on_behalf_by"] = {"name": own["name"], "nif": own["nif"]}
    client_data = {k: client.get(k) or "" for k in ("company", "nif", "address", "postal_code", "city", "country")}
    printed.sort(key=lambda l: (l["day"], l["number"]))
    cursor = db.execute(
        "INSERT INTO invoices (issuer_id, series, year, seq, number, issue_date, month, client_id, client, truck_id, plate, "
        "base, iva_pct, iva, irpf_pct, irpf, total, notes, lines, issuer_data, client_data, status, created_at, created_by, due_date, "
        "period, index_pct, index_amount, vat_type, vat_note, carrier_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'Issued',?,?,?,?,?,?,?,?,?)",
        (issuer["id"], issuer["series"], year, seq, number_text, issue_day, month, client_id, client["company"], truck_id,
         ", ".join(plates), base, iva_pct, iva, irpf_pct, irpf, total, text(data, "notes", False, 500), json.dumps(printed),
         json.dumps(issuer_data), json.dumps(client_data), stamp(datetime.now(UTC)), user, due_day, period,
         index_pct, index_amount, vat_type, vat_note, carrier["id"] if carrier else None))
    if carrier:
        return cursor.lastrowid, number_text, total, index_pct
    # The client's next invoice offers the same IVA (e.g. 0% for a client in another EU country).
    db.execute("UPDATE locations SET vat_pct=?, index_pct=COALESCE(?, index_pct), vat_type=COALESCE(?, vat_type), "
               "bank_iban=COALESCE(?, bank_iban) WHERE id=?",
               (iva_pct, None if manual else index_pct, vat_type, account["iban"] if account else None, client_id))
    return cursor.lastrowid, number_text, total, index_pct


MANUAL_BASES = ("trip", "loading_t")  # € per trip, or € per tonne (weight on the line)
MAX_MANUAL_LINES = 60


def create_manual_invoice(db, data, user=""):
    """An invoice typed by hand (trips that are not in the app, or extra services): client, issuer and its lines.
    No order is created or linked: Daily planning, Analytics and Driver pay do not change."""
    client = item(db, "locations", data.get("client_id"))
    all_issuers = issuers(db)
    issuer_id = data.get("issuer_id") or next(i for i in all_issuers if i["own"])["id"]
    issuer = _issuer(db, issuer_id)
    raw = data.get("lines")
    if not isinstance(raw, list) or not raw:
        raise ValueError("Add at least one line.")
    if len(raw) > MAX_MANUAL_LINES:
        raise ValueError(f"At most {MAX_MANUAL_LINES} lines on one invoice.")
    clean = lambda value, limit: " ".join(str(value or "").split())[:limit]
    place = lambda line, key: (lambda loc: f"{loc['company']} ({loc['city']})" if loc else "")(
        item(db, "locations", line[key + "_id"]) if line.get(key + "_id") else None) or clean(line.get(key), 200)
    printed = []
    for n, line in enumerate(raw, 1):
        if not isinstance(line, dict):
            raise ValueError(f"Line {n}: not valid.")
        try:
            day = date.fromisoformat(str(line.get("day") or "")[:10]).isoformat()
        except ValueError:
            raise ValueError(f"Line {n}: choose the date.") from None
        # The route is optional (a client-only invoice): then the line needs its concept text.
        start, end = place(line, "from"), place(line, "to")
        if not start and not end and not clean(line.get("material"), 200):
            raise ValueError(f"Line {n}: choose the loading and unloading, or type the concept.")
        basis = line.get("basis") or "trip"
        if basis not in MANUAL_BASES:
            raise ValueError(f"Line {n}: choose how the price is calculated.")
        rate = number(line, "rate", None, 0, 100000)
        if rate is None or rate <= 0:
            raise ValueError(f"Line {n}: the price must be more than 0 €.")
        weight = number(line, "weight_kg", None, 0, 100000) if line.get("weight_kg") not in (None, "") else None
        if basis == "loading_t":
            if not weight:
                raise ValueError(f"Line {n}: enter the weight (kg) for a price per tonne.")
            amount = _money(weight / 1000 * rate)
        else:
            amount = _money(rate)
        tractor, trailer = registration(clean(line.get("tractor"), 80)), clean(line.get("trailer"), 80)
        printed.append({"number": clean(line.get("number"), 40), "day": day, "from": start, "to": end,
                        "reference": clean(line.get("reference"), 80), "unload_reference": clean(line.get("unload_reference"), 80),
                        "km": None, "material": clean(line.get("material"), 200), "weight_kg": weight, "basis": basis,
                        "rate": rate, "amount": amount, "amount_manual": None, "plate": tractor,
                        "vehicles": " / ".join(p for p in (tractor, trailer) if p), "indexed": False})
    period = _period(min(l["day"] for l in printed))
    plates = sorted({l["plate"] for l in printed if l["plate"]})
    invoice_id, number_text, total, _ = _issue(db, data, user, issuer["id"], client["id"], period, plates, None, printed,
                                               manual=True)
    return {"id": invoice_id, "number": number_text,
            "message": f"Invoice {number_text} made by hand: {len(printed)} line{'s' if len(printed) > 1 else ''}, total {total:.2f} €."}


def create_carrier_invoice(db, data, user=""):
    """An invoice to an autónomo for what we paid for them (taller, multas, AdBlue, peajes…): typed lines, each a concept
    with units × price. Issued like a manual invoice (next number of the issuer's series); Driver pay does not change."""
    row = db.execute("SELECT * FROM carriers WHERE id=?", (identity(data.get("carrier_id")),)).fetchone() if data.get("carrier_id") else None
    if row is None:
        raise ValueError("Choose the autónomo.")
    carrier = {key.lower(): row[key] for key in row.keys()}
    # MalcomTrans charges the autónomo: always its own issuer (never an autónomo's series).
    issuer_id = next(i for i in issuers(db) if i["own"])["id"]
    if data.get("issuer_id") not in (None, "", issuer_id, str(issuer_id)):
        raise ValueError("An invoice to an autónomo is always issued by MalcomTrans.")
    raw = data.get("lines")
    if not isinstance(raw, list) or not raw:
        raise ValueError("Add at least one line.")
    if len(raw) > MAX_MANUAL_LINES:
        raise ValueError(f"At most {MAX_MANUAL_LINES} lines on one invoice.")
    clean = lambda value, limit: " ".join(str(value or "").split())[:limit]
    printed = []
    for n, line in enumerate(raw, 1):
        if not isinstance(line, dict):
            raise ValueError(f"Line {n}: not valid.")
        try:
            day = date.fromisoformat(str(line.get("day") or "")[:10]).isoformat()
        except ValueError:
            raise ValueError(f"Line {n}: choose the date.") from None
        concept = clean(line.get("concept"), 200)
        if not concept:
            raise ValueError(f"Line {n}: type the concept (e.g. Taller, Multa, AdBlue, Peajes).")
        qty = number(line, "qty", 1, 0, 100000) if line.get("qty") not in (None, "") else 1
        rate = number(line, "rate", None, 0, 100000)
        if not qty or qty <= 0:
            raise ValueError(f"Line {n}: the units must be more than 0.")
        if rate is None or rate <= 0:
            raise ValueError(f"Line {n}: the price must be more than 0 €.")
        tractor = registration(clean(line.get("tractor"), 80))
        printed.append({"number": "", "day": day, "from": "", "to": "", "reference": clean(line.get("reference"), 80),
                        "unload_reference": "", "km": None, "material": concept, "weight_kg": None, "basis": "expense",
                        "qty": qty, "rate": rate, "amount": _money(qty * rate), "amount_manual": None, "plate": tractor,
                        "vehicles": tractor, "indexed": False})
    period = _period(min(l["day"] for l in printed))
    plates = sorted({l["plate"] for l in printed if l["plate"]})
    invoice_id, number_text, total, _ = _issue(db, data, user, issuer_id, None, period, plates, None, printed,
                                               manual=True, carrier=carrier)
    return {"id": invoice_id, "number": number_text,
            "message": f"Invoice {number_text} to {carrier['name']}: {len(printed)} line{'s' if len(printed) > 1 else ''}, total {total:.2f} €."}


MAX_RECTIFY_LINES = 20
# MalcomTrans's rectificativas continue the numbering of the old program: in 2026 the first one made here is RV-49-2026.
# A year not listed starts at 1.
RECTIFY_FIRST = {"2026": 49}


def create_rectification(db, data, user=""):
    """A factura rectificativa "por diferencias" of an invoice already issued: only the difference, less (minus) or more
    (plus), in its own series (R + the issuer's: RV-1-2026), naming the invoice it corrects and the reason. The issuer,
    client, IVA and IRPF are the ones printed on that invoice, which does not change."""
    original = _invoice(db, data.get("invoice_id"))
    if original["status"] == "Cancelled":
        raise ValueError(f"{original['number']} is cancelled.")
    if original["rectifies_id"]:
        raise ValueError(f"{original['number']} is already a rectificativa: rectify the original invoice again.")
    if data.get("kind") not in ("minus", "plus"):
        raise ValueError("Choose if the invoice goes down (−) or up (+).")
    sign = -1 if data["kind"] == "minus" else 1
    reason = " ".join(text(data, "reason", False, 200).split())
    if not reason:
        raise ValueError("Type the reason: it is printed on the rectificativa.")
    days = {}
    for key, label in (("issue_date", "Invoice date"), ("due_date", "Payment date")):
        value = str(data.get(key) or "")[:10]
        if not value and key == "due_date":
            days[key] = None
            continue
        try:
            days[key] = date.fromisoformat(value or today_iso()).isoformat()
        except ValueError:
            raise ValueError(f"{label}: use the format YYYY-MM-DD.") from None
    issue_day, due_day = days["issue_date"], days["due_date"]
    if issue_day < original["issue_date"][:10]:
        raise ValueError(f"The date cannot be before the one of {original['number']} ({_day(original['issue_date'])}).")
    if due_day and due_day < issue_day:
        raise ValueError("The payment date cannot be before the invoice date.")
    raw = data.get("lines")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_RECTIFY_LINES:
        raise ValueError(f"Add between 1 and {MAX_RECTIFY_LINES} lines.")
    printed = []
    for n, line in enumerate(raw, 1):
        concept = " ".join(str((line if isinstance(line, dict) else {}).get("concept") or "").split())[:200]
        if not concept:
            raise ValueError(f"Line {n}: type the concept.")
        amount = number(line, "amount", None, 0, 1000000)
        if amount is None or _money(amount) <= 0:
            raise ValueError(f"Line {n}: the amount must be more than 0 € (choose − or + above).")
        amount = sign * _money(amount)
        printed.append({"number": "", "day": issue_day, "from": "", "to": "", "reference": "", "unload_reference": "",
                        "km": None, "material": concept, "weight_kg": None, "basis": "trip", "rate": amount, "amount": amount,
                        "amount_manual": None, "plate": "", "vehicles": "", "indexed": False})
    size = _money(sum(abs(line["amount"]) for line in printed))
    left = _money(original["base"] + (db.execute("SELECT COALESCE(SUM(base), 0) FROM invoices WHERE rectifies_id=?",
                                                 (original["id"],)).fetchone()[0] or 0))
    if sign < 0 and size > left:
        raise ValueError(f"{original['number']} has {_eur(left)} left without IVA: the rectificativa cannot take off more.")
    iva, irpf = _money(size * original["iva_pct"] / 100), _money(size * original["irpf_pct"] / 100)
    total = sign * _money(size + iva - irpf)
    year, series = issue_day[:4], "R" + original["series"]
    # Numbered apart (a deleted one frees its number, like the invoices). Stored as a negative seq: the invoices'
    # own numbers (issuer, year, seq) are never touched.
    used = {-row[0] for row in db.execute("SELECT seq FROM invoices WHERE issuer_id=? AND year=? AND seq<0",
                                          (original["issuer_id"], year))}
    own = db.execute("SELECT own FROM billing_issuers WHERE id=?", (original["issuer_id"],)).fetchone()
    first = RECTIFY_FIRST.get(year, 1) if own and own[0] else 1
    seq = next(n for n in range(first, first + len(used) + 1) if n not in used)
    values = {key: original[key] for key in ("issuer_id", "month", "period", "client_id", "client", "truck_id", "plate",
                                             "iva_pct", "irpf_pct", "vat_type", "vat_note", "issuer_data", "client_data",
                                             "carrier_id")}
    values.update(series=series, year=year, seq=-seq, number=invoice_number(series, seq, year), issue_date=issue_day,
                  due_date=due_day, base=sign * size, iva=sign * iva, irpf=sign * irpf, total=total,
                  notes=text(data, "notes", False, 300), lines=json.dumps(printed), status="Issued",
                  created_at=stamp(datetime.now(UTC)), created_by=user, rectifies_id=original["id"], rectify_reason=reason)
    if sign < 0 and not due_day and original["pay_status"] != "Charged":
        values["collect_due"] = collection(original)["pay_due"]  # discounted when the client pays that invoice
    cursor = db.execute("INSERT INTO invoices (" + ",".join(values) + ") VALUES (" + ",".join("?" * len(values)) + ")",
                        tuple(values.values()))
    return {"id": cursor.lastrowid, "number": values["number"],
            "message": f"{values['number']} made: rectifies {original['number']}, total {_eur(total)}."}


def _edited(row, edit):
    """A trip line as the office changed it for this invoice only (the order keeps its data): the texts, the date and
    the tractor / trailer printed."""
    if not isinstance(edit, dict):
        return row
    for key, limit in (("number", 40), ("from", 200), ("to", 200), ("material", 200), ("reference", 80),
                       ("unload_reference", 80)):
        if key in edit:
            row[key] = " ".join(str(edit[key] or "").split())[:limit]
    if edit.get("day"):
        try:
            row["day"] = date.fromisoformat(str(edit["day"])[:10]).isoformat()
        except ValueError:
            raise ValueError(f"{row['number']}: the date must be YYYY-MM-DD.") from None
    if "tractor" in edit or "trailer" in edit:
        tractor, _, trailer = (row["vehicles"] or row["plate"] or "").partition(" / ")
        new_tractor = " ".join(str(edit.get("tractor", tractor) or "").split())[:80]
        new_trailer = " ".join(str(edit.get("trailer", trailer) or "").split())[:80]
        if (new_tractor, new_trailer) != (tractor, trailer):
            row["vehicles"] = " / ".join(p for p in (new_tractor, new_trailer) if p)
            row["plate"] = new_tractor
    return row


def invoiced_amounts(db):
    """What each invoiced trip was billed, without IVA: the invoice base (indexación and edits included) shared over
    its trips in proportion to their own prices (equally when none has one). Manual invoices have no trips. What its
    rectificativas took off or added counts too."""
    by_invoice = {}
    rectified = {row[0]: row[1] for row in db.execute("SELECT rectifies_id, SUM(base) FROM invoices "
                                                      "WHERE rectifies_id IS NOT NULL GROUP BY rectifies_id")}
    for row in db.execute("SELECT o.id, o.invoice_id, o.bill_amount, o.bill_rate, o.rate, o.rate_basis, o.bill_weight_kg, "
                          "o.price_eur, i.base FROM orders o JOIN invoices i ON i.id=o.invoice_id"):
        weight = line_amount({"price_eur": row["price_eur"], "amount_manual": row["bill_amount"],
                              "rate": row["bill_rate"] if row["bill_rate"] is not None else row["rate"],
                              "basis": row["rate_basis"] or "", "weight_kg": row["bill_weight_kg"]}) or 0
        by_invoice.setdefault(row["invoice_id"], {"base": row["base"] + rectified.get(row["invoice_id"], 0), "orders": []})["orders"].append((row["id"], weight))
    result = {}
    for invoice in by_invoice.values():
        total = sum(weight for _, weight in invoice["orders"])
        for order_id, weight in invoice["orders"]:
            share = weight / total if total > 0 else 1 / len(invoice["orders"])
            result[order_id] = _money(invoice["base"] * share)
    return result


def cancel_invoice(db, data, user=""):
    """Cancel an invoice: it is deleted, its trips go back to Pending and its number is free for the next invoice."""
    row = _invoice(db, data.get("id"))
    rectified = db.execute("SELECT number FROM invoices WHERE rectifies_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
    if rectified:
        raise ValueError(f"{row['number']} is rectified by {rectified['number']}: delete {rectified['number']} first.")
    if row["rectifies_id"]:
        db.execute("DELETE FROM invoices WHERE id=?", (row["id"],))
        return {"message": f"{row['number']} deleted: the next rectificativa takes its number."}
    # Its trips' money is in a closed pay month: that pay is cancelled first.
    refuse_if_pay_closed(db, [r["id"] for r in db.execute("SELECT id FROM orders WHERE invoice_id=?", (row["id"],))])
    db.execute("UPDATE orders SET invoice_id=NULL WHERE invoice_id=?", (row["id"],))
    db.execute("UPDATE orders SET penalty_invoice_id=NULL WHERE penalty_invoice_id=?", (row["id"],))
    db.execute("DELETE FROM invoices WHERE id=?", (row["id"],))
    return {"message": f"{row['number']} deleted: its trips are Pending again and the next invoice takes {row['number']}."}


PAY_STATES = ("Pending", "Charged", "Expired")
PAY_DAYS = 30  # an invoice without a payment date is expected this many days after its date


def today_iso():
    return datetime.now(ZONE).date().isoformat()


def collection(invoice, today=None):
    """Where the collection of an invoice stands: the date expected (agreed later, else printed on it, else PAY_DAYS after
    its date) and the state: Charged by hand; Pending turns Expired after that date unless the office chose another."""
    due = invoice.get("collect_due") or invoice.get("due_date")
    estimated = not due
    if estimated:
        due = (date.fromisoformat(invoice["issue_date"][:10]) + timedelta(days=PAY_DAYS)).isoformat()
    automatic = "Expired" if due < (today or today_iso()) else "Pending"
    chosen = invoice.get("pay_status") or ""
    return {"pay_due": due, "pay_due_estimated": estimated, "pay_state": chosen or automatic,
            "pay_by_hand": chosen in ("Pending", "Expired") and chosen != automatic}


def save_collection(db, data, user=""):
    """The office changes the payment status of an invoice or the date it expects the money. The invoice itself (its
    lines, amounts and printed payment date) never changes."""
    invoice = _invoice(db, data.get("id"))
    if invoice["status"] == "Cancelled":
        raise ValueError(f"{invoice['number']} is cancelled.")
    values = {}
    if "due" in data:  # a new date: the status follows it again (a charged invoice stays charged)
        due = str(data["due"] or "")[:10] or None
        if due:
            try:
                due = date.fromisoformat(due).isoformat()
            except ValueError:
                raise ValueError("Payment date: use the format YYYY-MM-DD.") from None
            if due < invoice["issue_date"][:10]:
                raise ValueError("The payment date cannot be before the invoice date.")
        values["collect_due"] = due
        if invoice["pay_status"] != "Charged":
            values["pay_status"] = ""
    if "state" in data:
        state = data["state"]
        if state not in PAY_STATES:
            raise ValueError("Choose Pending, Charged or Expired.")
        automatic = collection({**invoice, **values, "pay_status": ""})["pay_state"]
        values["pay_status"] = "" if state == automatic else state
        values["charged_on"] = (invoice["charged_on"] or today_iso()) if state == "Charged" else None
    if not values:
        raise ValueError("Nothing to change.")
    values["pay_by"] = user
    db.execute("UPDATE invoices SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), invoice["id"]))
    now = collection({**invoice, **values})
    return {"message": f"{invoice['number']}: {now['pay_state']}.", **now}


def _invoice(db, invoice_id):
    try:
        row = db.execute("SELECT * FROM invoices WHERE id=?", (int(invoice_id),)).fetchone()
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise ValueError("This invoice no longer exists.")
    return {key.lower(): row[key] for key in row.keys()}


# ------------------------------------------------------------------ PDF
def _eur(value):
    whole, cents = f"{value:,.2f}".split(".")
    return whole.replace(",", ".") + "," + cents + " €"


def _kg(value):
    return f"{value:,.0f}".replace(",", ".") + " kg" if value else ""


def _day(value):
    return f"{value[8:10]}/{value[5:7]}/{value[:4]}"


# Helvetica / Helvetica-Bold character widths (1/1000 em) for ASCII 32..126, to right-align and wrap text by width.
_W_REGULAR = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667,
    778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556,
    556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_W_BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667,
    778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611,
    611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
_ACCENTED = str.maketrans("áàâäãåéèêëíìîïóòôöõúùûüñçÁÀÂÄÃÅÉÈÊËÍÌÎÏÓÒÔÖÕÚÙÛÜÑÇ",
                          "aaaaaaeeeeiiiiooooouuuuncAAAAAAEEEEIIIIOOOOOUUUUNC")
RED, GRAY = b"0.753 0.314 0.302", b"0.898"
ASSETS = Path(__file__).parent / "assets"


def _width(value, font, size):
    table = _W_BOLD if font == b"F2" else _W_REGULAR
    return sum(table[ord(c) - 32] if 32 <= ord(c) <= 126 else 556 for c in str(value).translate(_ACCENTED)) * size / 1000


def _wrap_width(value, font, size, width):
    words, lines, line = str(value).split(), [], ""
    for word in words:
        candidate = f"{line} {word}" if line else word
        if line and _width(candidate, font, size) > width:
            lines.append(line)
            line = word
        else:
            line = candidate
    return lines + [line] if line else [""]


def _num(value, decimals=2):
    whole, cents = f"{value:,.{decimals}f}".split(".")
    return whole.replace(",", ".") + "," + cents


def _money_text(value):
    return _num(value) + "€"


def _quantity(line):
    """Quantity and unit price of a trip line: billed tonnes × €/t, penalizaciones × price, else 1 trip × its total."""
    if line.get("penalties"):
        return str(line["penalties"]), line["rate"]
    if line.get("basis") == "expense":
        return _num(line["qty"], 2).rstrip("0").rstrip(",.") or "0", line["rate"]
    if line.get("amount_manual") is None and line.get("basis") in ("loading_t", "unloading_t") and line.get("weight_kg"):
        return f"{_num(line['weight_kg'] / 1000, 3)} t", line["rate"]
    return "1", line["amount"]


def invoice_pdf(db, invoice_id):
    """(file name, PDF) of an invoice, from its own copy of the data, laid out like the Malcom Trans template."""
    inv = _invoice(db, invoice_id)
    issuer, client, lines = json.loads(inv["issuer_data"]), json.loads(inv["client_data"]), json.loads(inv["lines"])
    logo = bool(issuer.get("own")) and (ASSETS / "invoice_logo_rgb.zz").exists()
    pages, ops = [], []
    L, R = 57, 538  # page margins (points)

    def text(font, size, x, y, value, right=False, color=None):
        value = str(value)
        if right:
            x -= _width(value, font, size)
        ops.append(b"BT %s/%s %.1f Tf %.2f %.2f Td (%s) Tj ET%s" % (
            b"%s rg " % color if color else b"", font, size, x, y, _pdf_text(value), b" 0 g" if color else b""))

    def rule(x1, y, x2, gray=b"0.85", width=0.6):
        ops.append(b"%s G %.2f w %.2f %.2f m %.2f %.2f l S 0 G" % (gray, width, x1, y, x2, y))

    def band(y, height):
        ops.append(b"%s g %.2f %.2f %.2f %.2f re f 0 g" % (GRAY, L, y, R - L, height))
        rule(L, y + height, R, b"0.7")
        rule(L, y, R, b"0.7")

    def header(page):
        if logo:
            ops.append(b"q 149 0 0 30.8 61 779 cm /Logo Do Q")
        else:
            text(b"F2", 16, L, 790, issuer.get("name", ""))
        text(b"F2", 12, R, 797, ("FACTURA RECTIFICATIVA" if inv.get("rectifies_id") else "INVOICE") + (" (CANCELLED)" if inv["status"] == "Cancelled" else ""), True, RED)
        rule(275, 789, R)
        rule(275, 772, R)
        text(b"F1", 9.5, 281, 777, f"Date: {_day(inv['issue_date'])}")
        text(b"F1", 9.5, 386, 777, f"Invoice number: {inv['number']}")
        y = 758
        text(b"F2", 7.5, L, y, issuer.get("name", ""))
        for row in (issuer.get("nif", ""), issuer.get("address", ""),
                    " ".join(p for p in (issuer.get("postal_code", ""), issuer.get("city", ""), issuer.get("country", "")) if p)):
            if row:
                y -= 13.5
                text(b"F1", 7.5, L, y, row)
        ops.append(b"0 G 0.6 w 275 681 %.2f 80 re S" % (R - 275))
        text(b"F2", 7.5, 281, 750, "CUSTOMER")
        rule(275, 741, R, b"0")
        y = 730
        rows = (client.get("company", ""), f"NIF: {client['nif']}" if client.get("nif") else "", client.get("address", ""),
                " ".join(p for p in (client.get("postal_code", ""), client.get("city", ""), client.get("country", "")) if p))
        for index, row in enumerate(rows):
            font = b"F2" if index == 0 else b"F1"
            for part in (_wrap_width(row, font, 8, R - 287)[:2] if row else []):
                text(font, 8, 281, y, part)
                y -= 11
        text(b"F1", 9.5, L, 580, f"Page: {page}")
        band(548, 22)
        for x, label, right in ((61, "Line", False), (349, "Quantity", True), (452, "Precio unitario", True),
                                (536, "Precio sin IVA", True)):
            text(b"F2", 8.5, x, 556, label, right, RED)
        return 532

    def footer():
        if issuer.get("contact"):
            contact = issuer["contact"]
            text(b"F1", 6.5, (595.28 - _width(contact, b"F1", 6.5)) / 2, 86, contact)
        if issuer.get("registry"):
            text(b"F1", 6, 61, 66, issuer["registry"])

    def new_page():
        nonlocal ops, page
        footer()
        pages.append(ops)
        ops, page = [], page + 1
        return header(page)

    page_has_lines = lambda y: y < 532
    page = 1
    y = header(page)
    for index, line in enumerate(lines):
        quantity, unit = _quantity(line)
        # A manual line may have no route (or only one end): then its concept is the title.
        route = " → ".join(p for p in (line.get("from"), line.get("to")) if p)
        concept_title = not route and line.get("material")
        title = f"{_day(line['day'])} · " + (f"Transporte {route}" if route else line.get("material") or "Transporte")
        if line.get("penalties"):
            title = (f"{_day(line['day'])} · Penalización {line['penalties']} × {_money_text(line['rate'])}"
                     + (f" · {route}" if route else ""))
        details = " · ".join(p for p in ("" if concept_title else line.get("material"), f"Ref. {line['reference']}" if line.get("reference") else "",
                                         f"Ref. descarga {line['unload_reference']}" if line.get("unload_reference") else "",
                                         ("Tractora " + line["vehicles"].replace(" / ", " · Remolque ")) if line.get("vehicles")
                                         else line.get("plate", ""),
                                         line["number"]) if p)
        wrapped = [(8, part) for part in _wrap_width(title, b"F1", 8, 250)] + \
                  [(7, part) for part in _wrap_width(details, b"F1", 7, 250)]
        height = 11 * len(wrapped) + 6
        # The totals need the bottom of the last page: a last line that would end there goes to a new page with them.
        if y - height < 120 or (index == len(lines) - 1 and y - height < 300 and page_has_lines(y)):
            y = new_page()
        for row, (size, part) in enumerate(wrapped):
            text(b"F1", size, 61, y - row * 11, part)
        text(b"F1", 8, 349, y, quantity, True)
        text(b"F1", 8, 452, y, _money_text(unit) if unit is not None else "", True)
        text(b"F1", 8, 536, y, _money_text(line["amount"]), True)
        y -= height
        rule(L, y + 9, R, b"0.9", 0.4)
    if inv.get("index_amount"):
        trips = sum(line["amount"] for line in lines if line.get("indexed", True))
        if y - 17 < 120:
            y = new_page()
        text(b"F1", 8, 61, y, f"Indexación {_num(inv['index_pct'])} % sobre {_money_text(trips)}")
        text(b"F1", 8, 349, y, f"{_num(inv['index_pct'])} %", True)
        text(b"F1", 8, 452, y, _money_text(trips), True)
        text(b"F1", 8, 536, y, _money_text(inv["index_amount"]), True)
        y -= 17
        rule(L, y + 9, R, b"0.9", 0.4)
    notes = []
    if inv.get("rectifies_id"):
        original = _invoice(db, inv["rectifies_id"])
        notes.append(f"Factura rectificativa por diferencias de la factura {original['number']} de fecha "
                     f"{_day(original['issue_date'])}. Motivo: {inv['rectify_reason']}")
    if issuer.get("on_behalf_by"):
        by = issuer["on_behalf_by"]
        notes.append(f"Factura expedida por {by['name']} (NIF {by['nif']}) en nombre y por cuenta de {issuer['name']} "
                     f"(NIF {issuer['nif']}).")
    if inv.get("vat_note"):
        notes.append(inv["vat_note"])
    if inv.get("notes") and inv["notes"] != inv.get("vat_note"):
        notes.append(inv["notes"])
    note_rows = [part for note in notes for part in _wrap_width(note, b"F1", 7.5, R - L)][:7 if inv.get("rectifies_id") else 4]
    # Totals and payment sit at the bottom of the last page, as on the template.
    if y < 300:
        new_page()
    y = 273
    totals = [(f"Tax base VAT {_num(inv['iva_pct'])} %", inv["base"]), (f"Quote VAT {_num(inv['iva_pct'])} %", inv["iva"])]
    if inv["irpf_pct"]:
        totals.append((f"Retención IRPF {_num(inv['irpf_pct'])} %", -inv["irpf"]))
    for label, value in totals:
        text(b"F1", 7.5, 433, y, label, True)
        text(b"F1", 7.5, 538, y, _money_text(value), True)
        y -= 16
    text(b"F2", 15, 430, y - 12, "Total (Euro)", True)
    text(b"F2", 15, 538, y - 12, _money_text(inv["total"]), True)
    text(b"F2", 9.5, L, 215 - (16 if inv["irpf_pct"] else 0), "Date of payment")
    top = 181 - (16 if inv["irpf_pct"] else 0)
    band(top, 22)
    for x, label in ((71, "Date"), (137, "Amount"), (207, "Payment by")):
        text(b"F2", 8.5, x, top + 8, label, color=RED)
    text(b"F1", 8, 66, top - 11, _day(inv["due_date"]) if inv.get("due_date") else "")
    text(b"F1", 8, 132, top - 11, _money_text(inv["total"]))
    credit = inv["total"] < 0  # a rectificativa in the client's favour: nothing to transfer to us
    text(b"F1", 8, 207, top - 11, "Importe a favor del cliente" if credit else f"Bank transfer IBAN: {iban_text(issuer.get('iban', ''))}")
    bank = "" if credit else " · ".join(p for p in (issuer.get("bank"), f"BIC {issuer['bic']}" if issuer.get("bic") else "") if p)
    if bank:
        text(b"F1", 7, 207, top - 21, bank)
    y = top - 32
    for part in note_rows:
        text(b"F1", 7.5, L, y, part)
        y -= 10
    footer()
    pages.append(ops)

    count = len(pages)
    first_page = 5 if logo else 3
    font_regular, font_bold = first_page + 2 * count, first_page + 1 + 2 * count
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % (first_page + 2 * i) for i in range(count)), count)]
    if logo:
        alpha, rgb = (ASSETS / "invoice_logo_alpha.zz").read_bytes(), (ASSETS / "invoice_logo_rgb.zz").read_bytes()
        objects.append(b"<< /Type /XObject /Subtype /Image /Width 2000 /Height 413 /BitsPerComponent 8 /ColorSpace /DeviceGray "
                       b"/Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream" % (len(alpha), alpha))
        objects.append(b"<< /Type /XObject /Subtype /Image /Width 2000 /Height 413 /BitsPerComponent 8 /ColorSpace /DeviceRGB "
                       b"/SMask 3 0 R /Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream" % (len(rgb), rgb))
    resources = b"/Font << /F1 %d 0 R /F2 %d 0 R >>%s" % (font_regular, font_bold, b" /XObject << /Logo 4 0 R >>" if logo else b"")
    for index, page_ops in enumerate(pages):
        content = b"\n".join(page_ops)
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Resources << %s >> /Contents %d 0 R >>"
                       % (resources, first_page + 1 + 2 * index))
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Title (%s) /Producer (MalcomTrans) >>" % _pdf_text("Invoice " + inv["number"]))
    out, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (index, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, len(objects), xref)
    return f"Factura-{inv['number']}.pdf", bytes(out)
