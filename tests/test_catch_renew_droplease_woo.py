"""DropLease WooCommerce recording checks without launching a store."""

import json
import subprocess
import sys
import unittest
from collections import Counter
from copy import deepcopy
from statistics import median
from unittest.mock import patch

from optional import catch_renew_droplease_woo as lease


class SellerWait(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lease.frozen()
        cls.score = lease.audit(cls.raw)
        cls.rows = [r for rows in cls.raw["runs"] for r in rows]

    def test_cli(self):
        out = subprocess.check_output(
            [sys.executable, "-B", "-S", "-m", "optional.catch_renew_droplease_woo"],
            cwd=lease.lab.fixture.ROOT,
        )
        self.assertEqual(json.loads(out), self.score)

    def test_orders(self):
        self.assertEqual(self.score["edits"], 162)
        for rows in self.raw["runs"]:
            self.assertEqual(len(rows), 39)
            self.assertEqual(
                Counter((r["kind"], r["term"], r["mode"]) for r in rows[:-3]),
                Counter(
                    {
                        (k, t, m): 2
                        for k in ("price", "fee", "empty")
                        for t in (100, 350, 650)
                        for m in ("direct", "guard")
                    }
                ),
            )
            self.assertEqual([r["kind"] for r in rows[-3:]], ["price", "fee", "empty"])
        first, second = self.raw["runs"]
        for a, b in zip(first[:36], second[:36], strict=True):
            self.assertEqual((a["term"], a["kind"]), (b["term"], b["kind"]))
            self.assertNotEqual(a["mode"], b["mode"])

    def test_each_cart(self):
        for r in self.rows:
            self.assertEqual(r["original"]["amount"], 105000)
            self.assertEqual(r["until"] - r["original"]["end"], r["term"])
            w = r["write"]
            for k in ("cart", "oracle"):
                self.assertEqual(
                    r[k]["amount"], None if r["kind"] == "empty" else 110001
                )
                self.assertEqual(r[k]["version"], w["edit"]["version"])
            self.assertEqual(
                r["start"]["html"] == w["edit"]["html"], r["kind"] != "price"
            )
            if r["mode"] != "direct":
                self.assertGreaterEqual(w["call"], r["until"])
                self.assertGreaterEqual(w["edit"]["begin"], r["until"])

    def test_pair_cost(self):
        for term, d in self.score["by_term"].items():
            rows = [r for r in self.rows if r["term"] == int(term)]
            self.assertEqual(len(rows), 24)
            for mark in ("begin", "end"):
                paired = []
                for a, b in zip(rows[::2], rows[1::2], strict=True):
                    delta = {
                        r["mode"]: r["write"]["edit"][mark] - r["write"]["request"]
                        for r in (a, b)
                    }
                    paired.append(delta["guard"] - delta["direct"])
                self.assertEqual(
                    d["paired_extra_" + mark],
                    [min(paired), median(paired), max(paired)],
                )

    def test_side_writes(self):
        rows = [r for r in self.rows if r["mode"] == "bypass"]
        self.assertEqual(len(rows), 6)
        for r in rows:
            self.assertLessEqual(r["write"]["request"], r["side"]["call"])
            self.assertLess(r["side"]["edit"]["end"], r["until"])
            for k in ("side_cart", "side_oracle"):
                self.assertEqual(r[k]["amount"], r["oracle"]["amount"])
                self.assertEqual(r[k]["version"], r["original"]["version"] + 1)
                self.assertLess(r[k]["end"], r["until"])

    def test_deadline_samples(self):
        self.assertEqual(self.score["guest_carts"], {"warm": 234, "independent": 84})
        expected = ((0, 12, 104.5), (12, 11, 366.5), (12, 12, 665.5))
        for term, (early, still_valid, penalty) in zip(
            ("100", "350", "650"), expected, strict=True
        ):
            d = self.score["by_term"][term]
            self.assertEqual(d["direct"]["changed_cart_early"], early)
            self.assertEqual(d["direct"]["probe_changed_early"], early)
            self.assertEqual(d["guard"]["probe_old_early"], still_valid)
            self.assertEqual(d["guard"]["begin_early"], 0)
            self.assertEqual(d["paired_extra_begin"][1], penalty)
        (late,) = [
            r for r in self.rows if "probe" in r and r["probe"]["end"] >= r["until"]
        ]
        self.assertEqual(late["probe"]["end"] - late["until"], 18)
        self.assertEqual(late["probe"]["amount"], 105000)

    def test_end_exclusive(self):
        rows = deepcopy(self.rows[:2])
        rows[1]["probe"]["end"] = rows[1]["until"]
        branch = lease.breakdown([rows])["guard"]
        self.assertEqual(branch["probe_late"], 1)
        self.assertEqual(branch["probe_old_early"], 0)

    def test_reject_invalid_evidence(self):
        cases = [
            (0, ("until",), 1234),
            (1, ("write", "call"), self.rows[1]["until"] - 1),
            (2, ("oracle", "amount"), 105000),
            (3, ("probe", "version"), 0),
            (36, ("side_cart", "amount"), 105000),
            (37, ("side", "edit", "fee"), 0),
            (38, ("side_oracle", "status"), 201),
        ]
        for i, path, value in cases:
            with self.subTest(i=i):
                d = deepcopy(self.raw)
                row = d["runs"][0][i]
                for k in path[:-1]:
                    row = row[k]
                row[path[-1]] = value
                with self.assertRaises(ValueError):
                    lease.audit(d)

    def test_reject_file_change(self):
        with patch.object(lease, "PIN", "0" * 64), self.assertRaises(ValueError):
            lease.frozen()
