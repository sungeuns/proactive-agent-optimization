"""Small-trace comparisons independent of the original archive."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_renew_factor as factor


def direct(values, visits, inbox):
    """Look backwards at each prefix, without a running price or evidence cache."""
    picked = {key: [] for key in factor.NAMES}
    for t in visits:
        price = values[t]
        if price < 0:
            continue
        before = [j for j in (0, *visits) if j < t]
        previous = max(j for j in before if values[j] > 0)
        observed = max((j for j in before if values[j] < 0), default=0)
        actual = max((j for j in range(t) if values[j] < 0), default=0)
        latest = max(
            (proof for time, (_, proof) in inbox.items() if time <= t), default=0
        )

        def used(rule):
            return max(picked[rule], default=0)

        seen = bool(observed and price < -values[observed])
        eligible = bool(actual and price < -values[actual])
        current = inbox.get(t, (None, None))[0] == 0
        flags = {
            "price": True,
            "changed": price != values[previous],
            "drop": price < abs(values[max(before)]),
            "local": seen and observed > used("local"),
            "fresh": current or (seen and observed > used("fresh")),
            "aware": latest > max(observed, used("aware"))
            or (seen and observed > used("aware")),
            "seller": eligible and actual > used("seller"),
        }
        flags["union"] = flags["local"] or flags["changed"]
        flags["aware_union"] = flags["aware"] or flags["changed"]
        flags["html"] = flags["seller"]
        for key, condition in flags.items():
            if condition:
                picked[key].append(t)
    return {key: tuple(dates) for key, dates in picked.items()}


def outcomes(values, visits, inbox):
    series = factor.decide(factor.views(values), visits, inbox)
    return dict(zip(factor.NAMES, series, strict=True))


class FactorTest(unittest.TestCase):
    def test_exhaustive_four_observations(self):
        for tail in itertools.product((-3, -2, 2, 3), repeat=4):
            values = (2, *tail)
            _, events = factor.ref.public(values)
            messages = [factor.ref.arrivals(events, delays) for delays in factor.DELAYS]
            for bits in range(16):
                visits = tuple(j + 1 for j in range(4) if bits & (1 << j))
                for inbox in messages:
                    self.assertEqual(
                        outcomes(values, visits, inbox), direct(values, visits, inbox)
                    )

    def test_identical_visible_price_different_history(self):
        steady = (4, 4, 4, -8)
        returned = (4, -8, 4, -8)
        self.assertEqual(factor.views(steady)[2][0], factor.views(returned)[2][0])
        a, b = (outcomes(values, (2,), {}) for values in (steady, returned))
        for rule in ("drop", "changed", "union", "local", "aware_union"):
            self.assertEqual(a[rule], b[rule])
        self.assertEqual(a["price"], b["price"])
        self.assertEqual(a["seller"], ())
        self.assertEqual(b["seller"], (2,))
        self.assertEqual(b["seller"], b["html"])
        c = outcomes(returned, (2,), {2: (0, 1)})
        self.assertEqual((c["fresh"], c["aware"], c["union"]), ((2,), (2,), ()))

    def test_already_spent_proof_still_moves_shared_clock(self):
        values = (2, -3, 2, 2, -3, 2, -3)
        messages = {3: (1, 1)}
        self.assertEqual(factor.clock(7, 6, 2, 2, messages, True), ((2, 3, 6), 1))
        self.assertEqual(factor.clock(7, 6, 2, 2, messages, False), ((2, 4, 6), 0))
        picks = outcomes(values, (2, 3, 6), messages)
        self.assertEqual(picks["seller"], (2,))
        self.assertEqual(picks["aware"], (3,))
        self.assertEqual(picks["union"], ())

    def test_no_carryover_or_extra_slots_and_no_late_movement(self):
        inbox = {2: (0, 1), 3: (0, 2), 6: (4, 1), 8: (2, 5), 9: (0, 8)}
        self.assertEqual(factor.clock(11, 10, 4, 4, inbox, True), ((2, 8), 1))
        self.assertEqual(factor.clock(8, 10, 4, 4, inbox, True), ((2,), 1))
        self.assertEqual(factor.clock(10, 3, 4, 4, inbox, True), ((), 0))
        self.assertEqual(factor.clock(8, 9, 4, 4, {7: (2, 4)}, True), ((4, 7), 1))

    def test_latest_arrival_tie_and_no_peek(self):
        mail = factor.ref.arrivals(((2, 1), (5, 4)), (4, 1))
        self.assertEqual(mail, {6: (1, 4)})
        values = (2, -4, 2, 2, -5, 2, 2, 2)
        picks = outcomes(values, (2, 5, 6, 7), mail)
        self.assertEqual(picks["aware"], (6,))
        self.assertEqual(picks["fresh"], ())
        self.assertEqual(picks["seller"], (2, 5))
        self.assertEqual(picks, outcomes((*values, -4), (2, 5, 6, 7), mail))

    def test_stale_receipt_cannot_replace_more_recent_direct_normal(self):
        values = (1, -6, 2, -1, 3, -7)
        self.assertEqual(outcomes(values, (3, 4), {4: (2, 1)})["aware"], ())
        # Without the intervening observation the same message can be a false positive.
        implicit = outcomes(values, (4,), {4: (2, 1)})
        self.assertEqual(implicit["aware"], (4,))
        self.assertEqual(implicit["seller"], ())

    def test_classification_precedence(self):
        picks = (1, 2, 3, 4, 5, 6)
        proof = (0, 0, 0, 1, 1, 0, 4)
        labels = (0, 0, 2, 2, 2, -1, -1)
        self.assertEqual(factor.grade(picks, proof, labels), ({2}, 1, 2, 2))

    def test_human_readable_and_structured_adapters(self):
        self.assertEqual(factor.read_html("<p>할인 9센트</p>"), (9, 0, 0))
        self.assertEqual(factor.inputs(9, 1, 10), (9, (9, 1, 10), (9, 1, 10)))
        for bad in ("<p>할인 9센트</p>오류", "<p>할인 0센트</p>", "<p>일반 1센트"):
            with self.assertRaises(ValueError):
                factor.read_html(bad)

    def test_rank_reduction_matches_raw_prices_including_gap_and_ties(self):
        paths = [
            (3, -5, 3, 3, 4, -5, 4, -3, 4, 0),
            (6, -10, 6, 6, 8, -10, 8, -6, 8, 0),
            (4, -8, 3, -5, -6, 2, 2, 2, -4, 2),
            (8, 0),
            (1, -3, -3, -3, -3, -3, -3, -3, -3, -3),
        ]
        panels = [
            {j: path[t] for j, path in enumerate(paths) if t < len(path) and path[t]}
            for t in range(10)
        ]
        result = factor.group(panels)
        for period in factor.ref.PERIODS:
            plain = factor.blank()
            for values in paths:
                factor.accumulate(plain, 9, values, 1, period)
            self.assertEqual(result[str(period)], plain)

    def test_paired_switches_do_not_cancel(self):
        row = factor.blank()["mixed"]
        scores = (({1}, 0, 0, 0),) * len(factor.NAMES)
        before = (({2}, 0, 0, 0),) * len(factor.NAMES)
        factor.add(row, (1,), 1, scores, before, {1}, {1, 2}, {1}, 3)
        seller = row["arms"]["seller"]
        self.assertEqual((seller["timing_gain"], seller["timing_loss"]), (3, 3))
        self.assertEqual(seller["same_hit"], 3)

    def test_pinned_aggregate_and_five_prior_controls(self):
        data = factor.verify()
        self.assertEqual(
            sum(s["7"]["profiles"] for s in data["groups"].values()), 52340
        )
        self.assertEqual(data["groups"]["initial"]["7"]["eligible"], 0)
        for field in ("seller_gain", "unclosed", "same_hit", "timing_loss"):
            changed = deepcopy(data)
            arm = changed["groups"]["holdout"]["7"]["mixed"]["arms"]["aware_union"]
            arm[field] += 1 if field != "same_hit" else arm["hit"]
            with self.assertRaises(ValueError):
                factor.validate(changed)
