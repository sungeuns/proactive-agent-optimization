"""Check message accounting without running all catalog sizes in every test."""

import gzip
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from optional import catch_renew_rateshift_bytes as b


class RateShiftBytes(unittest.TestCase):
    def test_profile(self):
        for edits in [0, 2, 24]:
            sheets = list(b.sheets(24, 24, edits))
            self.assertEqual(len(sheets), 13)
            for i, x in enumerate(sheets):
                self.assertEqual(x.free, 95000 if i % 2 else 100000)
                self.assertEqual(sum(v >= 95000 for _, v in x.prices), 1)
                self.assertTrue(all(90000 <= v < 100000 for _, v in x.prices))
                self.assertEqual(b.totals(x), [x.total(k) for k, _ in x.prices])
                if i:
                    self.assertEqual(
                        sum(
                            a != v
                            for a, v in zip(x.prices, sheets[i - 1].prices, strict=True)
                        ),
                        edits,
                    )
        for args in [(0, 1, 0), (24, 2, 0), (24, 1, -1), (24, 1, 25)]:
            with self.assertRaises(ValueError):
                next(b.sheets(*args))

    def test_individual_gzip_choice(self):
        x, y = b"one", b"long" * 512
        g = lambda data: len(gzip.compress(data, compresslevel=6, mtime=0))
        self.assertGreater(g(x), len(x))
        self.assertLess(g(y), len(y))
        self.assertEqual(b.cost([]), (0, 0, 0, 0))
        self.assertEqual(
            b.cost([x, y]), (2, len(x) + len(y), g(x) + g(y), len(x) + g(y))
        )

    def test_grouped_sparse_and_dense_forms(self):
        head = [2, 100]
        old = [95001] * 24
        now = [95002] + old[1:]
        dense = b.cost([b.feed.canonical(head + [now])])
        sparse = b.cost([b.feed.canonical(head + [{"0": 95002}])])
        self.assertEqual(
            b.grouped(old, now, head, False), tuple(map(min, zip(dense, sparse)))
        )
        self.assertEqual(b.grouped(old, old, head, False), (0, 0, 0, 0))
        self.assertEqual(b.grouped(old, old, head, True)[0], 1)
        self.assertEqual(b.grouped([], now, head, False), dense)

    def test_one_subscription_versus_unaffected(self):
        a, c = b.sheets(24, 24, 0, cycles=1)
        at = lambda s, i: replace(s, prices=(s.prices[i],))
        quiet = b.sample(at(a, 1), at(c, 1), False)
        self.assertEqual(quiet["onePerItem"], (0, 0, 0, 0))
        self.assertEqual(quiet["totalVector"], (0, 0, 0, 0))
        self.assertEqual(quiet["ruleVector"][0], 1)
        self.assertEqual(quiet["patch"][0], 1)
        hit = b.sample(at(a, 0), at(c, 0), False)
        self.assertEqual(
            hit["onePerItem"],
            b.cost([b.feed.canonical([2, b.expiry(c), c.prices[0][1]])]),
        )

    def test_public_replay_and_registration(self):
        case = b.study(24, 1, 0)
        public = case["public"]
        self.assertEqual(public["full"][0], public["patch"][0])
        self.assertEqual(public["patch"], case["subscribed"]["all"]["patch"])
        expected = next(
            c
            for c in json.loads(b.OUT.read_text())["cases"]
            if c["size"] == c["inBand"] == 24 and c["editsPerUpdate"] == 0
        )
        self.assertEqual(case, expected)
        self.assertLess(public["patch"][1][2], public["full"][1][2])
        self.assertGreater(
            public["patch"][1][3], case["subscribed"]["1"]["onePerItem"][1][3]
        )

    def test_prefix_windows(self):
        data = json.loads(b.OUT.read_text())
        self.assertEqual(len(data["cases"]), 18)
        self.assertEqual(sum(len(c["subscribed"]) for c in data["cases"]), 75)
        for case in data["cases"]:
            if "prefixesAgainstTotalVector" not in case:
                continue
            sweep = case["prefixesAgainstTotalVector"]
            for key, n in (("updates", 47), ("includingRegistration", 83)):
                if case["inBand"] == 240:
                    self.assertEqual(sweep[key]["firstSmaller"][0], n)
                    self.assertEqual(sweep[key]["lastNoBetter"][0], n - 1)
                    self.assertEqual(sweep[key]["prefixesWherePatchSmaller"], 241 - n)
                else:
                    self.assertEqual(sweep[key]["prefixesWherePatchSmaller"], 0)
                    self.assertIsNone(sweep[key]["firstSmaller"])

    def test_file_tamper_rejected(self):
        data = json.loads(b.OUT.read_text())
        b.check(data)
        data["cases"][0]["public"]["full"][0][-1] += 1
        with self.assertRaises(ValueError):
            b.check(data)

    def test_replay_compares_every_size_across_zlib_versions(self):
        data = json.loads(b.OUT.read_bytes())
        with patch.object(b.zlib, "ZLIB_RUNTIME_VERSION", "1.3.1"):
            with self.assertRaises(ValueError):
                b.check_replay(data)
            data["gzip"]["zlib"] = "1.3.1"
            b.check_replay(data)
            self.assertEqual(data["gzip"]["zlib"], "1.3.1")
            data["cases"][-1]["public"]["full"][1][2] += 1
            with self.assertRaises(ValueError):
                b.check_replay(data)
