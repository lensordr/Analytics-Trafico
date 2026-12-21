from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from masters import hitch_trailer, park_truck_trailer
from storage import connect, initialize


class HitchTrailerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "test.sqlite3"
        initialize(self.database)
        with connect(self.database) as db:
            self.base = app.save_master(db, "locations", {"company": "MalcomTrans (Base)", "city": "Sant Vicenç", "postal_code": "08295",
                                                          "country": "Spain", "kind": "Parking"})
            self.yard = app.save_master(db, "locations", {"company": "Yard", "city": "Lleida", "postal_code": "25001", "country": "Spain"})
            self.t1 = app.save_master(db, "trailers", {"plate": "R-1"})
            self.t2 = app.save_master(db, "trailers", {"plate": "R-2"})
            self.truck = app.save_master(db, "trucks", {"plate": "K-1", "trailer": "R-1", "operation": "Local"})
            app.save_master(db, "trailers", {"id": self.t2, "plate": "R-2", "parked_location_id": self.yard})

    def tearDown(self):
        self.temp.cleanup()

    def test_tractor_takes_parked_trailer_and_leaves_its_own_there(self):
        with connect(self.database) as db:
            result = hitch_trailer(db, {"trailer_id": self.t2, "truck_id": self.truck})
            self.assertIn("R-1 stays parked in Lleida", result["message"])
        with connect(self.database) as db:
            truck = app.item(db, "trucks", self.truck)
            self.assertEqual((truck["trailer_id"], truck["trailer"]), (self.t2, "R-2"))
            self.assertIsNone(app.item(db, "trailers", self.t2)["parked_location_id"])
            self.assertEqual(app.item(db, "trailers", self.t1)["parked_location_id"], self.yard)

    def test_park_the_trailer_of_a_tractor_at_the_base(self):
        with connect(self.database) as db:
            park_truck_trailer(db, {"truck_id": self.truck})
        with connect(self.database) as db:
            self.assertIsNone(app.item(db, "trucks", self.truck)["trailer_id"])
            self.assertEqual(app.item(db, "trailers", self.t1)["parked_location_id"], self.base)
            with self.assertRaisesRegex(ValueError, "no trailer"):
                park_truck_trailer(db, {"truck_id": self.truck})


if __name__ == "__main__":
    unittest.main()
