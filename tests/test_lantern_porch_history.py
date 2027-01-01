"""Pre-purchase comparisons, ties and held-out public-price proxy."""

import random
import unittest
from collections import Counter
from copy import deepcopy

from optional import lantern_porch_history as h


def sample(rows):
    data = h.blank()
    data["coverage"]["rows"] = len(rows)
    h.product(rows, 0, data)
    h.verify_part(data, len(rows))
    return data


T = h.DAY


class Prices(unittest.TestCase):
    def test_exact_window_and_age_boundaries(self):
        for age in (1, 5, 6, 30, 60, 61, 300, 301, 3600, h.DAY):
            data = sample([(T - age, 0, 4, 100), (T, 2, 4, 101)])
            for cut, totals in h.cumulative(data):
                self.assertEqual(
                    totals, Counter(up=1, up1=1) if cut >= age else Counter()
                )
        left = sample([(0, 0, 4, 100), (T - 1, 2, 4, 100)])
        self.assertEqual(left["coverage"]["left"], 1)
        early = sample([(0, 0, 4, 100), (T + 1, 2, 4, 100)])
        self.assertEqual(early["coverage"]["no_prior"], 1)

    def test_reset_and_duplicate_buyers(self):
        data = sample(
            [
                (T - 10, 0, 4, 100),
                (T, 1, 4, 90),
                (T, 2, 4, 90),
                (T, 2, 4, 90),
                (T + 1, 2, 4, 100),
                (T + 1, 1, 4, 90),
                (T + 1, 2, 5, 100),
            ]
        )
        c = data["coverage"]
        self.assertEqual((c["purchases"], c["purchase_rows"], c["paired"]), (3, 4, 1))
        self.assertEqual(
            (c["simultaneous"], c["simultaneous_only"], c["no_prior"]), (2, 1, 2)
        )
        self.assertEqual(data["latest"], Counter(down=1, down5=1))

    def test_conflicts_do_not_pick_another_second(self):
        data = sample(
            [
                (T - 3, 0, 4, 100),
                (T - 2, 1, 4, 90),
                (T - 2, 0, 4, 95),
                (T, 2, 4, 90),
                (T, 2, 5, 90),
                (T, 2, 5, 95),
                (T - 1, 0, 6, 0),
                (T, 2, 6, 90),
            ]
        )
        c = data["coverage"]
        self.assertEqual(
            (c["sale_unknown"], c["prior_unknown"], c["paired"]), (1, 2, 0)
        )
        mixed = sample([(T - 1, 0, 1, 0), (T - 1, 1, 1, 100), (T, 2, 1, 100)])
        self.assertEqual(mixed["both"], Counter(same=1))

    def test_last_price_can_fail_after_a_drop(self):
        data = sample([(0, 0, 1, 100), (T - 2, 1, 1, 95), (T, 2, 1, 100)])
        self.assertEqual(data["drop"], Counter(up=1, up5=1))
        self.assertEqual(data["coverage"]["first_match"], 1)
        self.assertEqual(data["coverage"]["drop_back"], 1)
        data = sample(
            [(0, 0, 1, 100), (T - 3, 1, 1, 95), (T - 2, 1, 1, 96), (T, 2, 1, 96)]
        )
        self.assertEqual(data["first_drop"], Counter(up=1, up1=1))
        self.assertEqual(data["coverage"]["first_drop_lost"], 1)
        self.assertEqual(data["coverage"]["first_drop_back"], 0)
        self.assertEqual(data["drop"], Counter())
        self.assertEqual(data["coverage"]["latest_match"], 1)

    def test_only_strictly_newer_external_views_are_used(self):
        data = sample(
            [
                (T - 10, 0, 4, 100),
                (T - 10, 0, 5, 90),
                (T - 1, 1, 5, 99),
                (T, 2, 4, 90),
                (T, 0, 5, 90),
                (T + 1, 0, 5, 90),
            ]
        )
        self.assertEqual(data["recent"], Counter(down=1, down5=1))

    def test_last_conflict_preserves_personal_price(self):
        data = sample(
            [
                (0, 0, 1, 90),
                (T - 301, 0, 2, 100),
                (T - 10, 0, 2, 80),
                (T - 10, 0, 3, 100),
                (T, 2, 1, 100),
            ]
        )
        self.assertEqual(data["next"], Counter(known=1, moved=1, same=1, fixed=1))
        self.assertEqual(data["recent"], Counter(up=1, up5=1, unknown=1))
        self.assertEqual(data["before300"], data["next"])

    def test_proxy_cutoffs_both_directions(self):
        data = sample(
            [(0, 0, 1, 100), (T - 300, 0, 2, 101), (T - 60, 0, 2, 102), (T, 2, 1, 100)]
        )
        self.assertEqual(
            data["next"], Counter(known=1, moved=1, down=1, down1=1, spoiled=1)
        )
        self.assertEqual(data["before300"], data["next"])
        self.assertEqual(data["before60"], data["recent"])
        self.assertEqual(data["before3600"], Counter(same=1))
        self.assertEqual(data["within300"], data["recent"])
        self.assertEqual(data["recent"]["down1"], 0)

    def test_product_order_does_not_change_evidence(self):
        rng = random.Random(152)
        rows = [
            (
                T + rng.randrange(-10, 20),
                rng.randrange(3),
                rng.randrange(15),
                rng.choice((0, 1, 2, 3)),
            )
            for _ in range(140)
        ]
        original = sample(rows)
        for _ in range(10):
            rng.shuffle(rows)
            self.assertEqual(sample(rows), original)

    def test_first_change_then_first_drop(self):
        data = sample(
            [
                (0, 1, 1, 100),
                (T - 3800, 0, 2, 100),
                (T - 305, 0, 2, 105),
                (T - 60, 0, 2, 95),
                (T - 59, 0, 2, 110),
                (T, 2, 1, 95),
            ]
        )
        self.assertEqual(
            data["difference"],
            Counter(known=1, moved=1, down=1, down5=1, still=1, **{"300": 1, "60": 1}),
        )
        self.assertEqual(
            data["discount"],
            Counter(known=1, moved=1, fixed=1, same=1, still=1, **{"60": 1}),
        )
        self.assertEqual(data["recent"]["down"], 1)

    def test_exclusions_for_ambiguous_seconds(self):
        data = sample(
            [
                (0, 0, 1, 100),
                (T - 10, 0, 2, 95),
                (T - 10, 0, 3, 99),
                (T - 9, 0, 4, 0),
                (T, 2, 1, 100),
            ]
        )
        self.assertEqual(data["difference"], Counter(same=1))
        self.assertEqual(data["discount"], Counter(same=1))
        self.assertEqual(data["recent"], Counter(same=1, unknown=1))

    def test_random_differences_against_direct_filter(self):
        rng = random.Random(985)
        for _ in range(120):
            ages = rng.sample(range(1, 4500), 35)
            rows = [
                (T - a, rng.randrange(2), 2, rng.choice((0, 94, 95, 96, 100, 104, 105)))
                for a in ages
            ]
            final = rng.randrange(1, 5000)
            rows.extend([(T - final, 1, 1, 100), (T, 2, 1, 95)])
            data = sample(rows)
            for k, threshold in (("difference", None), ("discount", 95)):
                changed = sorted(
                    (sec, p)
                    for sec, kind, user, p in rows
                    if user == 2
                    and kind == 0
                    and T - final < sec < T
                    and p
                    and p != 100
                    and (not threshold or p <= threshold)
                )
                self.assertEqual(data[k]["moved"], int(bool(changed)))
                if changed:
                    self.assertEqual(data[k]["fixed"], int(changed[0][1] == 95))
                    for window in (60, 300, 3600):
                        self.assertEqual(
                            data[k][str(window)], int(T - changed[0][0] >= window)
                        )

    def test_report_and_omitted_month(self):
        doc = h.load()
        total = h.combine(doc)
        c = total["coverage"]
        self.assertEqual(
            (c["rows"], c["purchases"], c["paired"]), (21577969, 1323406, 987448)
        )
        self.assertEqual(
            (c["latest_match"], c["first_match"], c["neither"]), (965, 4, 3149)
        )
        self.assertEqual(
            [c["paired"] - total[k]["same"] for k in ("first", "latest", "recent")],
            [4114, 3153, 1459],
        )
        other = h.combine(doc, ("nov",))
        self.assertEqual(
            [
                other["coverage"]["paired"] - other[k]["same"]
                for k in ("first", "latest", "recent")
            ],
            [425, 333, 224],
        )

    def test_reject_modified_or_leaked_counts(self):
        original = h.load()
        for group, key, value in (
            ("coverage", "paired", False),
            ("coverage", "rows", 10),
            ("coverage", "user", 17),
            ("view", "down", 12345),
            ("changed", "same", 11),
            ("first", "down1", 1000000),
            ("discount", "60", 10000),
            ("recent", "spoiled", 10),
            ("first_drop", "same", 10000),
            ("86400", "down", 123),
        ):
            with self.subTest(group=group, key=key, value=value):
                doc = deepcopy(original)
                doc["parts"]["nov"][group][key] = value
                with self.assertRaises(ValueError):
                    h.verify(doc)

    def test_change_signal_coverage_and_reversals(self):
        doc = h.load()
        data = h.combine(doc)
        self.assertEqual(
            [
                data["difference"][field]
                for field in ("known", "moved", "fixed", "spoiled")
            ],
            [227774, 1727, 1696, 31],
        )
        self.assertEqual(
            [
                data["discount"][field]
                for field in ("moved", "still", "spoiled", "3600")
            ],
            [1239, 1220, 19, 1017],
        )
        other = h.combine(doc, ("nov",))
        self.assertEqual(
            [other["discount"][field] for field in ("moved", "still", "spoiled")],
            [58, 39, 19],
        )
