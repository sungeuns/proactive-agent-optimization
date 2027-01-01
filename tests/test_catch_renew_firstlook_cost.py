import json
import unittest

from optional import catch_renew_firstlook_cost as cost
from optional import catch_renew_firstlook_kit as kit
from tools import offerwatch_renew_firstlook_work as work


class TestWork(unittest.TestCase):
    def setUp(self):
        self.row = dict(cost.cases())["300Long"]

    def test_margin(self):
        table = cost.audit()
        self.assertEqual(table["300Long"]["headroom_10x"], 88587)
        self.assertEqual(table["3600Long"]["net_saved"], -59048)
        key = "cost_10x_and_reach_preserved"
        for field, floor in (("common", 98430), ("extra", 88587)):
            self.assertTrue(work.compare(self.row | {field: floor})[key])
            self.assertFalse(work.compare(self.row | {field: floor + 1})[key])
        for losses in [0, 76, 77, 78]:
            trial = self.row | {"signal_hits": self.row["signal_hits"] - losses}
            self.assertEqual(work.compare(trial)[key], losses <= 77)
        self.assertFalse(work.compare(self.row | {"check_hits": 0})[key])

    def test_integer_costs(self):
        for k in self.row:
            for value in [-1, True, None, 1.2, 10**15 + 1]:
                with self.assertRaises(ValueError):
                    work.compare(self.row | {k: value})
        with self.assertRaises(ValueError):
            work.compare(self.row | {"new": 1})
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=work.unique)
        r = work.compare(self.row | {"reads": 10**15, "read_cost": 10**15})
        self.assertEqual(r["headroom_100x"], 10**28 - 797302)

    def test_package(self):
        f = kit.files()
        self.assertEqual(json.loads(f["work.json"]), self.row)
        self.assertEqual(len(f["cosmetics.csv"].splitlines()), 5001)
        self.assertEqual(len(f["games.csv"].splitlines()), 35)
        self.assertEqual(
            work.compare(json.loads(f["work.json"])), cost.audit()["300Long"]
        )
