"""Fuel cards (Analytics › Fuel cards): the fills of Eurowag and Petromiralles, each on its tractor: typed by hand, or
from their Excel files.

A fill goes to the tractor its card was assigned to on that day; else to the one its plate (or the plate as the file
writes it) was assigned to; else to the tractor with that plate; else it stays listed as without a tractor. Nothing is
stored on the fill, so assigning a card later also settles the fills already imported.

The same fill in two files (exports that overlap) is imported once. Amounts are without IVA and in euros: a price per
litre that cannot be euros (Eurowag gives Romania in lei) waits for the office to type the euros, and is not counted.
"""
import base64
import os
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime

import billing
import xlsx
from common import item
from planner import UTC, ZONE, number, stamp
from storage import begin_write

PROVIDERS = {"eurowag": "Eurowag", "petromiralles": "Petromiralles"}
PRODUCTS = {"fuel": "Diesel", "adblue": "AdBlue", "other": "Other"}
MAX_EUR_LITRE = 3.5  # above this a litre is not priced in euros (a leu is about 0.20 €)
_SUPPLIER = re.compile(r"eurowag|\bw\.?\s?a\.?\s?g\b|petromiralles", re.I)


def card_supplier(name):
    """Is this invoice from a fuel card company (its fills come from the Excel files)?"""
    return bool(_SUPPLIER.search(name or ""))


def plate_key(plate):
    return re.sub(r"[^A-Z0-9]", "", billing.registration(plate).upper())


def _plain(value):
    text = unicodedata.normalize("NFD", str("" if value is None else value))
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Mn").lower().split())


def _read_xls(data):
    try:
        import xlrd
    except ImportError:
        raise ValueError("This old .xls file needs an update of the app (Setup MalcomTrans). "
                         "Or save it in Excel as .xlsx and choose it again.") from None
    try:
        with open(os.devnull, "w") as quiet:
            book = xlrd.open_workbook(file_contents=data, logfile=quiet)
            sheets = {}
            for sheet in book.sheets():
                rows = sheets[sheet.name] = []
                for r in range(sheet.nrows):
                    rows.append([xlrd.xldate_as_datetime(c.value, book.datemode) if c.ctype == xlrd.XL_CELL_DATE
                                 else None if c.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR) else c.value
                                 for c in sheet.row(r)])
            return sheets
    except Exception as error:  # xlrd raises many kinds on a damaged file
        raise ValueError(f"The Excel file could not be read ({error}).") from None


def _number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    raw = str(value or "").replace("€", "").replace(" ", "").replace("\xa0", "")
    if "," in raw:  # 1.234,56
        raw = raw.replace(".", "").replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def _day(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    for shape in ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%y"):
        try:
            return datetime.strptime(str(value or "").strip()[:10], shape).date().isoformat()
        except ValueError:
            pass
    return None


def _code(value):
    """A card number or a plate as text (Excel may keep a card as a number)."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str("" if value is None else value).strip()


def _product(value):
    name = _plain(value)
    if name.startswith("adb") or "adblue" in name or "ad blue" in name:
        return "adblue"
    return "fuel" if re.search(r"diesel|gas ?a\b|gasoleo|motorin|gas-?oil", name) else "other"


_COLUMNS = {"day": r"^fecha", "time": r"^hora", "plate": r"matric", "card": r"^(n\w*\W* de )?tarjeta",
            "litres": r"^(cantidad|litros)", "product": r"^(combustible|producto)", "station": r"^estacion",
            "country": r"pais", "amount": r"(importe|precio total|total).*(sin iva|iva exclu)"}


def parse(data):
    """(provider, fills, skipped rows) of a Eurowag or Petromiralles Excel."""
    sheets = _read_xls(data) if data[:4] == b"\xd0\xcf\x11\xe0" else xlsx.read_workbook(data)
    provider, fills, skipped = None, [], []
    for name, rows in sheets.items():
        columns = start = None
        for n, row in enumerate(rows[:20]):
            titles = [_plain(v) for v in row]
            found = {key: next((i for i, t in enumerate(titles) if re.search(shape, t)), None) for key, shape in _COLUMNS.items()}
            if all(found[key] is not None for key in ("day", "plate", "litres", "product", "amount")):
                columns, start = found, n + 1
                provider = "eurowag" if titles[found["product"]].startswith("combustible") else "petromiralles"
                break
        if columns is None:
            continue
        for n, row in enumerate(rows[start:], start + 1):
            if not any(v not in (None, "") for v in row):
                continue
            get = lambda key: row[columns[key]] if columns[key] is not None and columns[key] < len(row) else None
            day, litres, amount = _day(get("day")), _number(get("litres")), _number(get("amount"))
            plate, card = _code(get("plate")).upper(), _code(get("card"))
            if not day or litres is None or amount is None or not (plate or card):
                skipped.append({"row": f"{name} {n}", "text": " · ".join(_code(v) for v in row if v not in (None, ""))[:160]})
                continue
            foreign = litres and abs(amount / litres) > MAX_EUR_LITRE
            fills.append({"provider": provider, "day": day, "time": _code(get("time"))[:5], "plate": plate[:40], "card": card[:40],
                          "station": _code(get("station"))[:120], "country": _code(get("country"))[:4],
                          "product": _product(get("product")), "litres": round(litres, 3),
                          "file_amount": round(amount, 2), "amount": None if foreign else round(amount, 2)})
    if not fills:
        raise ValueError("No fills found. The file needs the columns Fecha, Matrícula, Cantidad or Litros, Combustible or "
                         "Producto, and the amount without IVA (as Eurowag and Petromiralles export it).")
    return provider, fills, skipped


def _same(fill):
    return (fill["provider"], fill["day"], plate_key(fill["plate"]), fill["product"], round(fill["litres"], 2),
            round(fill["file_amount"], 2))


class _Cards:
    """Which tractor a fill belongs to."""

    def __init__(self, db):
        self.assigned = defaultdict(list)
        for r in db.execute("SELECT code, day_from, truck_id FROM fuel_cards ORDER BY day_from"):
            self.assigned[r["code"]].append((r["day_from"], r["truck_id"]))
        self.plates = {}
        for r in db.execute("SELECT id, plate FROM trucks ORDER BY archived_at IS NULL, id"):  # an active one wins
            self.plates[plate_key(r["plate"])] = r["id"]

    def of(self, fill):
        """("truck", id), ("company", None) or ("none", None)."""
        if fill["truck_id"]:
            return "truck", fill["truck_id"]  # typed by hand on this tractor
        for code in (fill["card"], plate_key(fill["plate"])):
            found = [truck for day, truck in self.assigned.get(code, []) if day <= fill["day"]] if code else []
            if found:
                return ("truck", found[-1]) if found[-1] else ("company", None)
        truck = self.plates.get(plate_key(fill["plate"]))
        return ("truck", truck) if truck else ("none", None)


def _fills(db, where="1=1", args=()):
    return [{k.lower(): r[k] for k in r.keys()} for r in db.execute(f"SELECT * FROM fuel_fills WHERE {where} ORDER BY day, time, id", args)]


def import_file(db, data, user=""):
    """Preview (default) or save the fills of an Excel file; those already imported are left out."""
    try:
        content = base64.b64decode(str(data.get("file", "")), validate=True)
    except ValueError:
        raise ValueError("The file could not be read. Choose the Excel file again.") from None
    provider, fills, skipped = parse(content)
    first, last = min(f["day"] for f in fills), max(f["day"] for f in fills)
    had = Counter(_same(f) for f in _fills(db, "provider=? AND day BETWEEN ? AND ?", (provider, first, last)))
    fresh = []
    for fill in fills:
        fill["truck_id"] = None
    for fill in fills:
        if had[_same(fill)] > 0:
            had[_same(fill)] -= 1
        else:
            fresh.append(fill)
    if not data.get("confirm"):
        cards, loose = _Cards(db), defaultdict(float)
        for fill in fresh:
            if cards.of(fill)[0] == "none":
                loose[fill["plate"] or fill["card"]] += fill["amount"] or 0
        return {"provider": PROVIDERS[provider], "from": first, "to": last, "new": len(fresh), "known": len(fills) - len(fresh),
                "total": round(sum(f["amount"] or 0 for f in fresh), 2), "litres": round(sum(f["litres"] for f in fresh), 1),
                "foreign": sum(f["amount"] is None for f in fresh), "skipped": skipped[:30], "skipped_count": len(skipped),
                "loose": [{"plate": plate, "amount": round(amount, 2)} for plate, amount in sorted(loose.items())]}
    if not fresh:
        raise ValueError("Every fill of this file is already imported.")
    now, name = stamp(datetime.now(UTC)), str(data.get("name") or "")[:120]
    begin_write(db)
    for f in fresh:
        db.execute("INSERT INTO fuel_fills (provider, day, time, plate, card, station, country, product, litres, file_amount, amount, "
                   "file_name, imported_at, imported_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (*(f[k] for k in ("provider", "day", "time", "plate", "card", "station", "country", "product", "litres",
                                     "file_amount", "amount")), name, now, user))
    return {"message": f"{PROVIDERS[provider]}: {len(fresh)} fills imported."}


def add(db, data, user=""):
    """One fill (or the total of a month) typed by hand for a tractor."""
    provider, product = data.get("provider"), data.get("product")
    if provider not in PROVIDERS or product not in PRODUCTS:
        raise ValueError("Choose Eurowag or Petromiralles, and the product.")
    day = _day(data.get("day"))
    if not day or day > datetime.now(ZONE).date().isoformat():
        raise ValueError("Enter the day of the fill (not in the future).")
    truck = item(db, "trucks", data.get("truck_id"))
    litres, amount = number(data, "litres", None, 0.01, 100000), round(number(data, "amount", None, 0.01, 200000), 2)
    if amount / litres > MAX_EUR_LITRE:
        raise ValueError(f"{amount:.2f} € for {litres:g} litres is too much: check the litres and the euros without IVA.")
    fill = {"provider": provider, "day": day, "plate": truck["plate"], "product": product, "litres": round(litres, 3), "file_amount": amount}
    if any(_same(f) == _same(fill) for f in _fills(db, "provider=? AND day=?", (provider, day))):
        raise ValueError(f"This fill of {truck['plate']} is already there: same day, litres and amount.")
    db.execute("INSERT INTO fuel_fills (provider, day, time, plate, card, station, country, product, litres, file_amount, amount, "
               "file_name, imported_at, imported_by, truck_id) VALUES (?,?,'',?,'','','',?,?,?,?,'',?,?,?)",
               (provider, day, truck["plate"], product, fill["litres"], amount, amount, stamp(datetime.now(UTC)), user, truck["id"]))
    return {"message": f"{truck['plate']}: {litres:g} l, {amount:.2f} € added."}


def delete(db, data):
    """Remove one fill typed by hand."""
    fill = next(iter(_fills(db, "id=? AND truck_id IS NOT NULL", (data.get("id"),))), None)
    if fill is None:
        raise ValueError("This fill is no longer here. Reload the page.")
    db.execute("DELETE FROM fuel_fills WHERE id=?", (fill["id"],))
    return {"message": f"{fill['plate']}: {fill['litres']:g} l removed."}


def delete_import(db, data):
    when, name = str(data.get("imported_at") or ""), str(data.get("file_name") or "")
    count = db.execute("SELECT COUNT(*) FROM fuel_fills WHERE imported_at=? AND file_name=?", (when, name)).fetchone()[0]
    if not count:
        raise ValueError("This import is no longer here. Reload the page.")
    db.execute("DELETE FROM fuel_fills WHERE imported_at=? AND file_name=?", (when, name))
    return {"message": f"Import removed: {count} fills."}


def assign(db, data):
    """A card (or a plate as the file writes it) belongs to a tractor, or to the company, from a day on."""
    code, who = str(data.get("code") or "").strip()[:40], str(data.get("who") or "")
    if not code:
        raise ValueError("Type the card number.")
    if not code.isdigit():
        code = plate_key(code)
    day = _day(data.get("day_from") or "2020-01-01")
    if not day:
        raise ValueError("The date is not valid.")
    if who == "remove":
        db.execute("DELETE FROM fuel_cards WHERE code=? AND day_from=?", (code, day))
        return {"message": f"{code}: assignment removed."}
    if not who:
        raise ValueError("Choose the tractor.")
    truck = None if who == "company" else item(db, "trucks", who)
    db.execute("INSERT INTO fuel_cards (code, day_from, truck_id) VALUES (?,?,?) ON CONFLICT(code, day_from) "
               "DO UPDATE SET truck_id=excluded.truck_id", (code, day, truck["id"] if truck else None))
    return {"message": f"{code} → {truck['plate'] if truck else 'Company'}."}


def set_euros(db, data):
    """The euros (without IVA) of a fill the file gives in another currency."""
    fill = next(iter(_fills(db, "id=?", (data.get("id"),))), None)
    if fill is None:
        raise ValueError("This fill is no longer here. Reload the page.")
    amount = number(data, "amount", None, 0, 100000)
    if fill["litres"] and amount / abs(fill["litres"]) > MAX_EUR_LITRE:
        raise ValueError(f"{amount:.2f} € for {fill['litres']:g} litres is too much: type the amount in euros, without IVA.")
    db.execute("UPDATE fuel_fills SET amount=? WHERE id=?", (round(amount, 2), fill["id"]))
    return {"message": "Saved in euros."}


def state(db):
    """The cards and plates seen in the files, what has no tractor, what has no euros, and the imports."""
    cards, seen, imports = _Cards(db), {}, {}
    foreign, typed = [], []
    for f in _fills(db):
        if f["truck_id"]:
            typed.append({k: f[k] for k in ("id", "provider", "day", "truck_id", "product", "litres", "amount")})
            continue
        kind, truck = cards.of(f)
        code = f["card"] or plate_key(f["plate"])
        entry = seen.setdefault((f["provider"], code), {"provider": PROVIDERS[f["provider"]], "code": code, "is_card": bool(f["card"])})
        entry.update(plate=f["plate"], last=f["day"], kind=kind, truck_id=truck)
        entry["loose"] = round(entry.get("loose", 0) + ((f["amount"] or 0) if kind == "none" else 0), 2)
        entry["loose_count"] = entry.get("loose_count", 0) + (kind == "none")
        one = imports.setdefault((f["imported_at"], f["file_name"]), {
            "imported_at": f["imported_at"], "file_name": f["file_name"], "by": f["imported_by"], "provider": PROVIDERS[f["provider"]],
            "from": f["day"], "to": f["day"], "count": 0, "litres": 0, "amount": 0})
        one["to"], one["count"] = f["day"], one["count"] + 1
        one["litres"], one["amount"] = round(one["litres"] + f["litres"], 2), round(one["amount"] + (f["amount"] or 0), 2)
        if round(f["file_amount"], 2) != f["amount"]:
            foreign.append({k: f[k] for k in ("id", "day", "plate", "station", "country", "product", "litres", "file_amount", "amount")})
    assigned = [dict(r) for r in db.execute("SELECT code, day_from, truck_id FROM fuel_cards ORDER BY code, day_from")]
    return {"cards": sorted(seen.values(), key=lambda c: (c["kind"] != "none", c["provider"], c["plate"])), "assigned": assigned,
            "typed": typed[::-1][:300], "providers": PROVIDERS, "products": PRODUCTS, "foreign": foreign, "imports": sorted(imports.values(), key=lambda i: i["imported_at"], reverse=True)}


def month_rows(db, month):
    """(the fuel of a month for Result per truck, how many fills still have no euros)."""
    cards, sums, waiting = _Cards(db), defaultdict(lambda: [0, 0.0, 0]), 0
    for f in _fills(db, "substr(day, 1, 7)=?", (month,)):
        if f["amount"] is None:
            waiting += 1
            continue
        total = sums[(*cards.of(f), f["provider"], f["product"], f["plate"])]
        total[0] += int(round(f["amount"] * 100))
        total[1] += f["litres"]
        total[2] += 1
    return [{"cents": value, "kind": {"truck": "vehicle", "company": "company", "none": "fuel"}[kind], "truck_id": truck,
             "trailer_id": None, "category": product, "label": f"{PROVIDERS[provider]} {PRODUCTS[product]}",
             "extra": f"{plate} · {count} fills · {litres:.0f} l"}
            for (kind, truck, provider, product, plate), (value, litres, count) in sums.items()], waiting
