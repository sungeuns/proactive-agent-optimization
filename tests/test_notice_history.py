"""Independent price-state completions for ranked and single-item withdrawal scopes."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import notice_history as h


def complete(future):
    # For a missing item test exactly unchanged, newly eligible, and above the limit.
    return product(*((future[i],) if i in future else (70, 80, 100) for i in range(3)))


def old_still_ok(selected, values, cap_only):
    top = next((i for i, v in enumerate(values) if v <= 90), None)
    return top == selected and (cap_only or values[top] == 80)


class Notice(unittest.TestCase):
    def test_price_filter_cannot_detect_silent_loss(self):
        order = (0, 1, 2)
        limit = [90] * 3
        self.assertFalse(h.withdraw(order, 1, limit, {0: 91, 2: 40}))
        self.assertTrue(h.withdraw(order, 1, limit, {0: 90, 2: 40}))
        self.assertFalse(h.withdraw(order, 1, limit, {2: 40}))
        self.assertTrue(h.withdraw(order, 1, limit, {2: 40}, {0}))
        self.assertFalse(h.withdraw(order, 1, limit, {}, {2}))
        self.assertTrue(h.withdraw(order, 1, limit, {1: 75}))
        with self.assertRaises(ValueError):
            h.withdraw(order, 3, limit, {})

    def test_every_possible_next_price_class(self):
        order = (0, 1, 2)
        for base in product((80, 100), repeat=3):
            if 80 not in base:
                continue
            chosen = base.index(80)
            for result in product((None, 70, 80, 95, 100, 120), repeat=3):
                future = {i: x for i, x in enumerate(result) if x}
                changed = {i for i, x in future.items() if x != base[i]}
                lower = {i for i, x in future.items() if x < base[i]}
                counts = Counter()
                h.classify(
                    counts,
                    order,
                    chosen,
                    [90] * 3,
                    future,
                    changed,
                    lower,
                    len(changed),
                )
                for cap_only in (False, True):
                    possible = {
                        old_still_ok(chosen, filled, cap_only)
                        for filled in complete(future)
                    }
                    label = "cap_" if cap_only else ""
                    self.assertEqual(counts[label + "valid"], possible == {True})
                    self.assertEqual(counts[label + "wrong"], possible == {False})
                    self.assertEqual(counts[label + "unknown"], len(possible) > 1)
                    for scope in ("direction", "higher", "group", "shop"):
                        self.assertEqual(
                            h.score(counts, scope, cap_only)["wrong_left"], 0
                        )

    def test_same_shop_only_and_ignored_categories(self):
        frames = iter(
            (
                {1: {1: 100}, 2: {1: 100}},
                {1: {1: 90, 2: 210}, 2: {1: 100}},
                {1: {1: 90, 2: 211}, 2: {1: 95}},
            )
        )
        d = h.replay(frames, {1: ("A",), 2: ("B",)}, 1)
        c = d["panels"]["single"]["all"]
        self.assertEqual(c["valid"], 1)
        self.assertEqual(h.score(c, "shop")["raw"], 1)
        self.assertEqual(h.score(c, "category")["raw"], 0)
        self.assertEqual(d["events"]["items"], 2)
        self.assertEqual(d["events"]["shops"], 2)

    def test_nonoverlap_and_no_future_input(self):
        p = {0: 80, 1: 100, 2: 110, 3: 125, 4: 160, 5: 170, 6: 180, 7: 180}
        tags = {i: "food" for i in p}
        tags[4] = "drink"
        self.assertEqual(list(h.triples(p, p, tags)), [(1, 2, 3), (5, 6, 7)])
        before = p.copy()
        after = before | {1: 90, 6: 150}
        for then in ({}, {1: {1: 90, 6: 150}}, {1: before}):
            d = h.replay(iter(({1: before}, {1: after}, then)), tags, 1)
            self.assertEqual(d["panels"]["triple10"]["all"]["n"], 12)
            self.assertEqual(d["events"]["triples"], 2)

    def test_rank_and_change_exceptions(self):
        def one(price):
            out = Counter()
            now = (100, 80, 85)
            next_ = {0: price, 1: 80, 2: 100}
            changes = {i for i, v in next_.items() if v != now[i]}
            lower = {i for i, v in next_.items() if v < now[i]}
            h.classify(out, (0, 1, 2), 1, [90] * 3, next_, changes, lower, 2)
            return out

        self.assertEqual(h.score(one(90), "item")["wrong_left"], 1)
        self.assertEqual(h.score(one(95), "direction")["lost"], 1)
        self.assertEqual(h.score(one(105), "direction")["lost"], 0)
        self.assertEqual(h.score(one(105), "higher")["lost"], 1)
        self.assertEqual(h.score(one(105), "group")["raw"], 2)
        self.assertEqual(h.score(one(105), "group")["sent"], 1)

    def test_frozen_panels(self):
        self.assertEqual(hashlib.sha256(h.RESULT.read_bytes()).hexdigest(), h.EXPECTED)
        data = json.loads(h.RESULT.read_bytes())
        h.verify(data)
        keys = [m for m in data if m != "appliances"]
        c = h.combined(data, "triple10", keys)
        self.assertEqual(
            [
                c[x]
                for x in (
                    "n",
                    "valid",
                    "wrong",
                    "unknown",
                    "rerank_only",
                    "higher_only",
                )
            ],
            [516228, 323084, 147745, 45399, 15217, 14092],
        )
        self.assertEqual(
            [h.score(c, k)["lost"] for k in ("higher", "group", "shop")],
            [23711, 67661, 285713],
        )
        self.assertGreater(h.loss_bounds(c, "higher")[0], 10)
        self.assertLess(h.loss_bounds(c, "group")[1], 10)
        self.assertLess(c["shop_cap_valid"], 10 * c["higher_cap_valid"])
        self.assertLess(c["shop_valid"], 10 * c["group_valid"])
        for key in ("top_day", "top_site"):
            rest = c.copy()
            for month in keys:
                rest.subtract(data[month]["panels"]["triple10"][key])
            self.assertGreater(rest["shop_valid"], 10 * rest["higher_valid"])
        published = sum(data[k]["events"]["items"] for k in keys)
        self.assertEqual(published, 533843)
        for n in (1, 15, 16, 37, 38, 100):
            self.assertEqual(
                h.volume(c, published, n, "shop")
                >= 10 * h.volume(c, published, n, "higher"),
                n >= 16,
            )
            self.assertEqual(
                h.volume(c, published, n, "shop")
                >= 10 * h.volume(c, published, n, "group"),
                n >= 38,
            )
            self.assertLess(
                h.volume(c, published, n, "shop", 1),
                10 * h.volume(c, published, n, "higher", 1),
            )
        data["2026-11"]["panels"]["triple10"]["all"]["wrong"] += 1
        with self.assertRaises(ValueError):
            h.verify(data)
