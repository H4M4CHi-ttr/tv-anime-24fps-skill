"""Regression checks for the 24 fps rush audit."""
import json
import unittest
from pathlib import Path

from rush import marker, runs, timeline
from stage import sole_band

ROOT = Path(__file__).resolve().parents[1] / "assets"


def sheet(name):
    return json.loads((ROOT/name/"stage.json").read_text(encoding="utf8"))


class RushTest(unittest.TestCase):
    def test_cut_and_repeated_cel(self):
        doc = {"fps":24, "frames":7,
               "cels":{k:{"plate":p} for k,p in zip("abc","XXY")},
               "exposures":[[1,2,"a","a"],[3,3,"a","b"],[4,4,"b","c"],
                            [5,5,"a","d"],[6,7,"c","e"]]}
        ids, notes = timeline(doc)
        rs = runs(doc,ids,notes,ids,{"a":(6,5),"b":(0,7),"c":(40,10)})
        self.assertEqual([r["frames"] for r in rs],[3,1,1,2])
        self.assertEqual(rs[1]["dx_per_frame"],-2)
        self.assertEqual(rs[2]["dx"],6)
        self.assertIsNone(rs[-1]["dx"])
        self.assertIsNone(rs[-1]["prev_frames"])

    def test_no_marker(self):
        self.assertIsNone(marker(bytes([105,0,0,255,255,255]),2,105))
        self.assertEqual(marker(bytes([105,1,1,10,10,10,9,9,9,110,0,0]),2,105),(.5,0))

    def test_gap(self):
        doc = sheet("example")
        doc["exposures"][1][0] += 1
        with self.assertRaisesRegex(ValueError, "non-contiguous"):
            timeline(doc)

    def test_walk_and_turn(self):
        doc = sheet("example")
        ids, notes = timeline(doc)
        self.assertEqual(len(ids), 120)
        self.assertTrue(all(notes))
        self.assertEqual({doc["cels"][i]["plate"] for i in ids[:50]}, {"wide"})
        self.assertEqual({doc["cels"][i]["plate"] for i in ids[50:]}, {"look"})
        self.assertEqual(ids[64], "T7")
        self.assertEqual(ids.count("T7"), 1)
        self.assertNotEqual(ids[64], ids[65])
        self.assertEqual(ids[-1], "L12")

    def test_separate_feet(self):
        spans = [(100,2,7),(96,6,10),(100,21,28),(92,0,31)]
        self.assertEqual(sole_band(spans,6),(100,2,10))
        self.assertEqual(sole_band(spans,25),(100,21,28))
        self.assertEqual(sole_band(spans,14),(100,None,None))


if __name__ == "__main__":
    unittest.main()
