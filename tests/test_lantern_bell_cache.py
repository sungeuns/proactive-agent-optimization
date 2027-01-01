"""Recompute the synthetic REST/Artisan PriceBuddy traces offline."""

import unittest

from optional import lantern_bell_cache as lab


class BellCache(unittest.TestCase):
    def test_shared_setup_and_origin(self):
        docs = [lab.load(i) for i in range(3)]
        for i, doc in enumerate(docs):
            self.assertEqual(doc["source"], docs[0]["source"])
            lab.verify(doc, i)
        self.assertEqual(sum(len(a["rows"]) for a in docs[0]["arms"]), 65)
        self.assertEqual(sum(len(a["rows"]) for a in docs[2]["arms"]), 44)

    def test_refresh_path(self):
        results = lab.verify(lab.load(), 0)
        self.assertEqual([results[k]["match"] for k in lab.ARMS], [5, 5, 9, 13, 13])
        self.assertEqual(
            [len(results[k]["requests"]) for k in lab.ARMS], [1, 3, 7, 13, 5]
        )
        self.assertEqual(results["sometimes"]["alerts"], [10, 30, 70, 90])
        for mode in ("always", "target"):
            self.assertEqual(results[mode]["alerts"], [10, 70])

    def test_current_timestamp_can_be_stale(self):
        rows = lab.load()["arms"][0]["rows"]
        self.assertEqual(rows[1]["op"], "widget")
        self.assertEqual(rows[1]["detail"], [103000, 10])
        self.assertEqual(rows[1]["meta"][:2], [97000, False])
        self.assertFalse(rows[1]["fetch"])
        self.assertTrue(rows[2]["regenerated"])
        self.assertEqual(rows[2]["detail"], [103000, 20])

    def test_two_call_mixed_result(self):
        for i in (1, 2):
            for arm in lab.load(i)["arms"]:
                self.assertEqual(sum(arm["mixed"][:2]), 97000)
                self.assertNotIn(
                    arm["mixed"][:2], [row["preview"] for row in arm["rows"]]
                )
                self.assertEqual(len(set(arm["mixed"][2])), 2)

    def test_due_jitter_and_cadence(self):
        sparse = lab.verify(lab.load(1), 1)
        frequent = lab.verify(lab.load(2), 2)
        self.assertEqual(sparse["minute"]["alerts"], [])
        self.assertEqual(frequent["default"]["alerts"], [])
        self.assertEqual(frequent["minute"]["alerts"], [370, 1090])
        self.assertEqual(lab.load(2)["arms"][1]["rows"][-1]["detail"], 100000)
        self.assertEqual(lab.load(2)["arms"][1]["rows"][-1]["preview"], [100000, 3000])

    def test_trace_mutations(self):
        for i, key, value in [
            (0, "history", []),
            (0, "meta", []),
            (0, "op", "force"),
            (0, "detail", [100000, 10]),
            (1, "next", 0),
            (1, "probe", []),
            (2, "due", [0, []]),
        ]:
            doc = lab.load(i)
            doc["arms"][0]["rows"][1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.verify(doc, i)
