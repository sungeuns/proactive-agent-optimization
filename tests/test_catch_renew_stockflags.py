"""Independent endpoint enumeration on small traces of observed prices."""

import itertools
import json
import unittest
from collections import Counter

from optional import catch_renew_stockflags as s


def record(available, status, price=400, ts=1):
    return {
        "timestamp": ts,
        "price": price,
        "productId": "test",
        "store": 1004,
        "multiBuyPriceInfo": None,
        "memberPriceInfo": None,
        "promotionInfo": None,
        "wasPrice": None,
        "isAvailable": available,
        "inStoreAvailabilityInfo": {"status": status} if status else None,
    }


def path(*seq):
    entries = [(5, 3), *seq]
    values = entries + [(0, 4)] * (11 - len(entries))
    return [(q, m, 12 + i * 13, abs(q)) for i, (q, m) in enumerate(values)]


def brute(p, price_normal):
    regular = [k for k, r in enumerate(p) if r[0] < 0 and (price_normal or r[1] == 3)]
    eligible = []
    for i in regular:
        lim = min([j for j in regular if j > i] + [11])
        hits = [u for u in range(i + 1, lim) if 0 < p[u][0] < abs(p[i][0])]
        if hits:
            eligible.append((i, hits, lim <= 10))
    return eligible


def independent(p, w, dates):
    yes = {
        "available": [1, 3, 5, 13],
        "stock": [2, 3, 6],
        "both": [3],
        "legacy": [3, 13],
    }

    def pick(mask):
        return min([u for u in dates if p[u][1] in mask] + [20])

    answers = {name: pick(values) for name, values in yes.items()}
    answers["price"] = min(dates)
    dual = answers["both"]
    answers["next"] = dual if dual <= min(dates) + 1 else 20
    answers["continuous"] = (
        dual if not any(r[1] != 3 or not r[0] for r in p[w : dual + 1]) else 20
    )
    return answers


class StockFlagsTest(unittest.TestCase):
    def test_frozen(self):
        doc = s.verify()
        doc["samples"]["1009"]["scores"]["price_normal"]["proxies"]["stock"]["arms"][
            "legacy"
        ]["miss"] += 1
        with self.assertRaises(ValueError):
            s.validate(doc)

    def test_availability(self):
        for available, status, mask in (
            (False, "SEE_IN_STORE", 0),
            (True, "SEE_IN_STORE", 1),
            (False, "IN_STOCK", 2),
            (True, "IN_STOCK", 3),
            (None, "IN_STOCK", 6),
            (True, None, 13),
            (False, None, 4),
            (1, "IN_STOCK", 6),
        ):
            r = record(available, status)
            self.assertEqual(s.observed(r), (-400, mask, 1, 400))
            r["memberPriceInfo"] = {"amount": 5}
            self.assertEqual(s.observed(r), (0, mask, 1, 400))
        self.assertEqual(s.observed(record(True, "IN_STOCK", price=True)), (0, 3, 1, 0))

    def test_duplicate_even_across_cut(self):
        row = json.dumps(record(True, "IN_STOCK"))
        self.assertFalse(s.parse([row, row], 1)[1004])
        self.assertFalse(s.parse([row], 1)[1004])
        self.assertTrue(s.parse([row], 0)[1004])

    def test_follow(self):
        st = s.raw()
        before = {i: (2, 10, 5) for i in range(7)}
        after = {
            i: (0, m, 16, p)
            for i, (m, p) in enumerate(((3, 5), (3, 6), (2, 5), (1, 4), (4, 4), (0, 0)))
        }
        s.follow(st, before, after)
        s.follow(st, {"last": (2, 20, 6)}, None)
        row = st["follow"]["stock"]
        for k in (
            "same",
            "changed",
            "stock",
            "available",
            "missing",
            "no_price",
            "absent",
            "end",
        ):
            self.assertEqual(row[k], 1)
        self.assertEqual(row["seconds"], {6: 6})

    def test_delayed_change(self):
        g = s.blank()
        s.grade(path((-10, 3), (5, 2), (0, 4), (6, 3), (-9, 3), (7, 1)), False, g)
        z = g["proxies"]["both"]["arms"]
        self.assertEqual(
            (z["price"]["early"], z["price"]["changed"], z["price"]["gap"]), (1, 1, 1)
        )
        self.assertEqual(z["stock"]["before_s"], {26: 1})
        self.assertEqual(z["both"]["hit"], 1)
        self.assertEqual(z["continuous"]["miss"], 1)
        self.assertEqual(z["next"]["miss"], 1)
        self.assertEqual(z["available"]["unseen"], 1)
        self.assertEqual(z["available"]["unseen_closed"], 0)

    def test_distinguish_previously_affirmative(self):
        g = s.blank()
        s.grade(path((-10, 3), (5, 1), (4, 2), (4, 3)), False, g)
        p = g["proxies"]["available"]["arms"]
        self.assertEqual(p["stock"]["after"], 1)
        self.assertEqual(p["both"]["late"], 1)
        self.assertEqual(p["available"]["hit"], 1)

    def test_reference(self):
        for seq in itertools.product(
            ((-7, 3), (-9, 1), (6, 3), (6, 1), (6, 2), (8, 13), (0, 4)), repeat=3
        ):
            p = path((-10, 3), *seq, (7, 3))
            for loose in (True, False):
                periods = brute(p, loose)
                self.assertEqual(list(s.episodes(p, loose)), periods)
                g = s.blank()
                s.grade(p, loose, g)
                count = Counter()
                for w, valid, _ in periods:
                    chosen = independent(p, w, valid)
                    for rule, i in chosen.items():
                        count[rule] += int(i <= 10)
                        for ref, masks in {
                            "stock": (2, 3),
                            "available": (1, 3, 13),
                            "both": (3,),
                        }.items():
                            count[rule, ref] += int(i <= 10 and p[i][1] in masks)
                for ref, proxy in g["proxies"].items():
                    for rule, row in proxy["arms"].items():
                        self.assertEqual(row["issued"], count[rule])
                        self.assertEqual(row["hit"], count[rule, ref])

    def test_tracking_first_only(self):
        stats = s.explore()
        rows, seen = stats["later"], {}
        sample = {1: (-5, 2, 10, 5)}
        s.track(rows, seen, sample, {1: (2, 10, 5)}, False)
        s.track(rows, seen, {}, {}, False)
        s.track(rows, seen, {1: (-5, 2, 20, 5)}, {1: (2, 20, 5)}, False)
        s.track(rows, seen, {1: (-5, 3, 25, 5)}, {}, False)
        s.track(rows, seen, sample, {1: (2, 10, 5)}, True)
        self.assertEqual(rows["stock"]["unique"], 1)
        self.assertEqual(rows["stock"]["seconds"], {15: 1})
        self.assertEqual(rows["stock"]["gap"], 1)

    def test_later_normal_can_reverse_endpoint(self):
        rows = s.explore()["single"]
        s.endpoint(rows, path((-10, 3), (-5, 13), *[(0, 4)] * 7, (7, 3)))
        self.assertEqual(rows["stock"]["hit"], 1)
        self.assertEqual(rows["available"]["miss"], 1)
        self.assertEqual(rows["legacy"]["miss"], 1)
        s.endpoint(rows, path((-10, 3), (-9, 13), *[(0, 4)] * 7, (7, 3)))
        self.assertEqual(rows["available"]["seconds"], {13: 1})

    def test_lower_median(self):
        self.assertEqual(
            s.lag({4: 1, 1: 1, 9: 2}), {"n": 4, "min": 1, "median": 4, "max": 9}
        )
        self.assertIsNone(s.lag({})["median"])
