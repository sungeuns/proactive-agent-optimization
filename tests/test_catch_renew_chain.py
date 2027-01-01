"""Strict archive, a separate NUL interpretation and short-budget failure."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_chain as chain


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(chain.FILE.read_bytes())
        cls.out = chain.verify(cls.doc)

    def test_nul_only_as_a_triple(self):
        row = [""] * 15
        self.assertFalse(chain.nul_triple(row))
        row[10:13] = ["0", "", ""]
        self.assertFalse(chain.nul_triple(row))
        row[10:13] = ["\x00"] * 3
        self.assertTrue(chain.nul_triple(row))
        for i in range(15):
            for mark in ("\x00A", "\x00\x00", " \x00"):
                with self.assertRaises(ValueError):
                    chain.nul_triple(row[:i] + [mark] + row[i + 1 :])
        for i in (10, 11, 12):
            with self.assertRaises(ValueError):
                chain.nul_triple(row[:i] + [""] + row[i + 1 :])

    def test_unavailable_and_changed_source(self):
        with (
            patch.object(chain, "RAW", chain.FILE.parent),
            self.assertRaises(FileNotFoundError),
        ):
            chain.extract()
        for field in ("source", "sha256", "uri"):
            bad = deepcopy(self.doc)
            bad["sources"]["idea"][field] = "other"
            with self.assertRaises(ValueError):
                chain.verify(bad)

    def test_strict_and_posthoc_are_distinct(self):
        x = self.out["idea"]
        self.assertEqual((x["source_rows"], x["nul"]), (305586, 202517))
        self.assertEqual(x["strict"], x["alternate"])
        self.assertEqual(x["strict"]["overview"]["eligible"], 0)
        self.assertEqual(x["posthoc_nul"]["overview"]["eligible"], 6193)
        self.assertEqual(x["strict"]["series"]["open"]["reads"], 25496)
        self.assertEqual(x["strict"]["series"]["16"]["reads"], 48)
        lidl = self.out["lidl"]
        self.assertEqual(lidl["source_rows"], 16265)
        self.assertEqual(lidl["strict"], lidl["posthoc_nul"])
        self.assertEqual(lidl["strict"]["series"]["16"]["hits"], 2)
        self.assertEqual(
            lidl["strict"]["series"]["16"], lidl["strict"]["series"]["open"]
        )

    def test_misses_and_displacement(self):
        stats = self.out["idea"]["posthoc_nul"]["series"]
        self.assertEqual(
            [(stats[s]["reads"], stats[s]["hits"]) for s in ("16", "32", "64", "open")],
            [(40, 10), (72, 10), (97, 12), (97, 12)],
        )
        first = self.out["idea"]["posthoc_order"]["nul"]
        self.assertEqual(first["reverse_ties"]["hits"], 10)
        self.assertEqual(
            first["change_first"],
            {"hits": 12, "reads": 28, "same": 0, "retained": 6, "unknown": 0},
        )
        self.assertEqual(first["expiry"]["same"], 4)
        self.assertEqual(first["price"]["hits"], 0)
        repeated = self.doc["evidence"]["idea"]["diagnostic"]
        self.assertEqual(repeated["distinct_missed_barcode_units"], 1)
        self.assertEqual(sum(q.get("same_all_dates", 0) for q in repeated["lists"]), 23)

    def test_no_invented_result_or_repaired_rank(self):
        bad = deepcopy(self.doc)
        bad["evidence"]["idea"]["nul_sensitivity"][0]["rows"][0][7] = 0
        bad["evidence"]["idea"]["nul_sensitivity"][0]["rows"][0][6] = 8
        with self.assertRaises(ValueError):
            chain.verify(bad)
        bad = deepcopy(self.doc)
        bad["results"]["idea"]["posthoc_nul"]["series"]["16"]["hits"] = 12
        with self.assertRaises(ValueError):
            chain.verify(bad)
