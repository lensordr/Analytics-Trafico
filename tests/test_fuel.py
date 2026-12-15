"""Fuel cards: every fill once, on the tractor its card had that day, and never counted again with its invoice."""
import base64
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app
import expenses
import fleet
import fuel
import xlsx
from storage import connect
from test_fleet import FleetTests

HEAD = ["Fecha", "Hora", "Número de matrícula", "Tarjeta", "Cantidad", "Combustible", "Estación de servicio", "Código del país",
        "Cuentakilómetros", "Alias", "Precio total (IVA excluido)"]


def book(rows, head=HEAD):
    return base64.b64encode(xlsx.write_workbook("Export", [head, *rows])).decode()


def fill(day, plate, card, litres, amount, product="Diesel", country="DE"):
    return [f"{day}.01.2030", "10:00:00", plate, card, litres, product, "X", country, "0", "", amount]


class FuelTests(FleetTests):
    def load(self, db, rows, **extra):
        return fuel.import_file(db, {"file": book(rows), "name": "f.xlsx", "confirm": True, **extra})

    def test_overlapping_files_are_counted_once(self):
        a, b, c = fill("08", "1111AAA", "700", 100, 150), fill("09", "2222BBB", "701", 50, 75), fill("20", "1111AAA", "700", 10, 12, "AdBlue")
        with connect(self.database) as db:
            self.load(db, [a, a, b])  # two equal fills in one file are two fills
        with connect(self.database) as db:
            seen = fuel.import_file(db, {"file": book([a, a, b, c])})
            self.assertEqual((seen["new"], seen["known"]), (1, 3))
            self.load(db, [a, a, b, c])
        with connect(self.database) as db:
            with self.assertRaisesRegex(ValueError, "already imported"):
                self.load(db, [c, b])
            _, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"], trucks["2222"]["costs"]), ({"fuel": 300, "adblue": 12}, {"fuel": 75}))

    def test_typed_by_hand_and_not_again_from_the_file(self):
        with connect(self.database) as db:
            one = {"provider": "eurowag", "product": "fuel", "day": "2030-01-08", "truck_id": self.trucks[0], "litres": 100, "amount": 150}
            class Clock(fuel.datetime):
                @classmethod
                def now(cls, tz=None):
                    return app.parse_time("2030-02-10T00:00")
            with patch.object(fuel, "datetime", Clock):
                fuel.add(db, one)
                for bad in ({}, {"amount": 900, "day": "2030-01-09"}, {"day": "2030-03-01"}, {"litres": "", "day": "2030-01-09"}):
                    with self.assertRaises(ValueError):
                        fuel.add(db, {**one, **bad})
            self.assertEqual(self.month(db)[1]["1111"]["costs"]["fuel"], 150)
            self.assertEqual(fuel.import_file(db, {"file": book([fill("08", "1111AAA", "700", 100, 150)])})["known"], 1)
            state = fuel.state(db)
            self.assertEqual((len(state["typed"]), state["imports"], state["cards"]), (1, [], []))
            fuel.delete(db, {"id": state["typed"][0]["id"]})
            self.assertEqual(fuel.state(db)["typed"], [])

    def test_a_card_moves_and_an_unknown_plate_waits(self):
        with connect(self.database) as db:
            self.load(db, [fill("08", "1111AAA", "700", 100, 150), fill("20", "1111AAA", "700", 100, 160),
                           fill("21", "9999ZZZ", "", 10, 15)])
            fuel.assign(db, {"code": "700", "who": self.trucks[1], "day_from": "2030-01-15"})
            result, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"]["fuel"], trucks["2222"]["costs"]["fuel"]), (150, 160))
            self.assertEqual(result["other"]["fuel"]["amount"], 15)
            fuel.assign(db, {"code": "9999-ZZZ", "who": "company"})
            result, _ = self.month(db)
            self.assertEqual((result["other"]["fuel"]["amount"], result["other"]["company"]["amount"]), (0, 15))

    def test_lei_wait_for_their_euros(self):
        with connect(self.database) as db:
            self.load(db, [fill("08", "1111AAA", "700", 441.07, 2844.9, country="RO")])
            result, trucks = self.month(db)
            self.assertEqual((result["no_euros"], trucks.get("1111")), (1, None))
            waiting = fuel.state(db)["foreign"][0]["id"]
            with self.assertRaises(ValueError):
                fuel.set_euros(db, {"id": waiting, "amount": 2844.9})
            fuel.set_euros(db, {"id": waiting, "amount": 559.02})
            self.assertEqual(self.month(db)[1]["1111"]["costs"]["fuel"], 559.02)

    def test_the_card_invoice_is_not_counted_again(self):
        with connect(self.database) as db:
            self.load(db, [fill("08", "1111AAA", "700", 100, 150)])
            for supplier in ("W.A.G. payment solutions, a.s.", "Petromiralles 3 SL", "Gasolinera Pepe"):
                expenses.save(db, {"supplier": supplier, "number": "1", "issue_date": "2030-01-15", "category": "fuel", "total": 150,
                                   "parts": [{"who": f"truck-{self.trucks[0]}", "amount": 150}]})
            result, trucks = self.month(db)
            self.assertEqual((trucks["1111"]["costs"]["fuel"], result["other"]["cards"]["amount"]), (300, 300))

    def test_petromiralles_totals_are_not_fills(self):
        head = ["Fecha", "Hora", "Matricula", "Estacion", "Producto", "Kmtos", "Litros", "Precio", "Importe sin iva"]
        data = base64.b64decode(book([["08/01/2030", "10:00", "1111AAA", "S", "GAS A", 0, 200, 1.1677, 233.54],
                                      ["08/01/2030", "10:00", "1111AAA", "S", "ADB", 0, 10, 0.66, 6.6],
                                      ["", "", "", "", "TOTAL", "", 210, "", 240.14], ["", "", "", "", "", "", "", "", -832.64]], head))
        provider, fills, skipped = fuel.parse(data)
        self.assertEqual((provider, [(f["product"], f["amount"]) for f in fills], len(skipped)),
                         ("petromiralles", [("fuel", 233.54), ("adblue", 6.6)], 2))


# The fleet tests run in their own file.
for name in [n for n in dir(FleetTests) if n.startswith("test_")]:
    setattr(FuelTests, name, None)
del FleetTests

if __name__ == "__main__":
    unittest.main()
