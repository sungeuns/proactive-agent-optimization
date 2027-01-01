"""Independent full-cart enumeration of fee-blind wait routing."""

import hashlib
import json
import unittest
from itertools import product

from optional import settle_prefix as h


def bits(flags):
    return sum(1 << i for i, v in enumerate(flags) if v)


def choose(unit, charged):
    return next(
        (
            (i, p + 5 * charged[i])
            for i, p in enumerate(unit)
            if p + 5 * charged[i] <= 100
        ),
        None,
    )


class Prefix(unittest.TestCase):
    def test_every_unit_charge_change(self):
        for unit in product((95, 100, 101), repeat=3):
            possible = [i for i, p in enumerate(unit) if p <= 100]
            if not possible:
                continue
            e = bits(p <= 100 for p in unit)
            sure = bits(p <= 95 for p in unit)
            self.assertEqual(
                h.route("prefix", e, sure), sum(1 << i for i in range(possible[0] + 1))
            )
            self.assertEqual(
                h.route("through_last", e, sure),
                sum(1 << i for i in range(possible[-1] + 1)),
            )
            for fee in product((0, 1), repeat=3):
                before = choose(unit, fee)
                a = 1 << before[0] if before else 0
                self.assertEqual(h.pick(e, sure, bits(fee)), a)
                for future in product((0, 1), repeat=3):
                    after = choose(unit, future)
                    b = 1 << after[0] if after else 0
                    edit = bits(x != y for x, y in zip(fee, future, strict=True))
                    for arm in ("through_last", "through_sure", "prefix"):
                        wait = 1000 if edit & h.route(arm, e, sure) else 0
                        status, private, guard = h.attempt(
                            b, a, edit, edit, wait, 1200, True
                        )
                        if arm != "prefix":
                            self.assertEqual(status, "right" if b else "empty")
                        if status == "held":
                            self.assertEqual(private, 3)
                            self.assertTrue(guard)
                            self.assertTrue(
                                any(fee[j] != future[j] for j in range(before[0] + 1))
                            )
                        if not wait:
                            no_guard = h.attempt(b, a, edit, edit, wait, 1200, False)[0]
                            self.assertEqual(
                                no_guard == "wrong", bool(before and before != after)
                            )

    def test_indistinguishable_public_rows(self):
        # A and B tie at the cap. Only B is editing. The initial panel is identical.
        self.assertEqual(h.route("prefix", 3, 0) & 2, 0)
        self.assertEqual(h.attempt(1, 1, 2, 2, 0, 1200, True)[0], "right")
        self.assertEqual(h.attempt(2, 0, 2, 2, 0, 1200, True)[0], "empty")
        self.assertEqual(h.attempt(2, 0, 2, 2, 1000, 1200, True)[0], "right")
        self.assertEqual(h.attempt(0, 2, 2, 2, 0, 1200, True)[0], "held")
        self.assertEqual(h.attempt(0, 2, 2, 2, 0, 1200, False)[0], "wrong")

    def test_slack_and_wrong_bound(self):
        self.assertEqual(h.attempt(1, 1, 0, 0, 1000, 999, True)[0], "declined")
        self.assertEqual(h.attempt(1, 1, 0, 0, 1000, 1000, True)[0], "right")
        self.assertEqual(h.attempt(1, 1, 0, 0, 1501, 2500, True)[0], "declined")
        self.assertEqual(h.route("adaptive", 7, 0, 999), 1)
        self.assertEqual(h.route("adaptive", 7, 0, 1000), 7)
        self.assertEqual(h.route("through_sure", 7, 1), 1)
        self.assertEqual(h.route("through_sure", 7, 0), 7)
        for i in range(11):
            self.assertEqual(sum(weight for _, weight in h.weights(i)), 1000)

    def test_panel_and_replay(self):
        data = json.loads(h.panel.REPORT.read_bytes())
        self.assertEqual(
            hashlib.sha256(h.panel.REPORT.read_bytes()).hexdigest(), h.panel.EXPECTED
        )
        h.panel.verify(data)
        d = h.build(data)
        h.check_scores(d)
        self.assertEqual(d, json.loads(h.REPORT.read_bytes()))
        x = d["base"]["by_slack"]
        self.assertEqual(
            x["600"]["prefix"]["right"] - x["600"]["all"]["right"], 79459.5
        )
        self.assertEqual(
            x["1200"]["all"]["right"] - x["1200"]["prefix"]["right"], 1373.75
        )
        self.assertEqual(
            d["tied"]["cohort"]["can"]
            - d["tied"]["by_slack"]["1200"]["prefix"]["right"],
            55004,
        )
        self.assertEqual(
            d["base"]["bounds"],
            {
                "short_gain_min": 72305,
                "short_gain_max": 86489,
                "long_loss_min": 0,
                "long_loss_max": 3329,
            },
        )
        all_tied = h.bounds({"7001": 2, "7002": 2, "7004": 2})
        self.assertEqual(
            all_tied,
            {
                "short_gain_min": 0,
                "short_gain_max": 4,
                "long_loss_min": 0,
                "long_loss_max": 4,
            },
        )
        del data[h.panel.source.NEW]
        with self.assertRaises(ValueError):
            h.panel.verify(data)

    def test_previous_price_changes_cannot_enter_without_an_edit_marker(self):
        old = {1: {1: 100, 2: 100, 3: 100}}
        now = {1: {1: 90, 2: 88, 3: 93}}
        tags = {i: "A" for i in range(1, 4)}
        above = h.panel.panel(iter([old, now, {1: {1: 99, 2: 88, 3: 93}}]), tags)
        below = h.panel.panel(iter([old, now, {1: {1: 70, 2: 88, 3: 93}}]), tags)
        self.assertEqual(above, below)
        self.assertEqual(sum(above.values()), 6)
