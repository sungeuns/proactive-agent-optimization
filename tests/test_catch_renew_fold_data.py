"""Issue-gap counters and policy tradeoffs, without a local archive."""

from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_renew_fold_data as lab


def day(n):
    return f"2026-12-{n:02d}"


def offer(price=100, end=10, identity="a"):
    return price, identity, day(1), day(end)


def page(n, *rows, missing=False):
    stores = set() if missing else {("chain", "shop")}
    products = {("chain", "shop", "sku"): set(rows)} if rows else {}
    return day(n), stores, products


class Fold(TestCase):
    def test_differential_with_prior(self):
        def cases(i):
            return [
                page(i, offer()),
                page(i, offer(90)),
                page(i, offer(end=3)),
                page(i),
                page(i, missing=True),
                page(i, offer(), offer(90)),
            ]

        for series in product(cases(1), cases(2), cases(3)):
            old = lab.paired.score(series)
            result = lab.score(series)
            one = result["one"]
            for key in ("issued", "expired"):
                self.assertEqual(one[key], old["standard"][key])
            for key in lab.UNKNOWN:
                self.assertEqual(one["end_" + key], old["standard"][key])
            for mode, prior in (("two", "standard"), ("two_inclusive", "inclusive")):
                for kind in ("ambiguous", "absent"):
                    self.assertEqual(
                        result[mode]["gap_supported_" + kind],
                        old[prior][kind + "_return"],
                    )

    def test_unique_paths(self):
        old = offer()
        choices = [old, offer(price=90), offer(price=110), offer(end=8), offer(end=14)]
        for updates in product(choices, repeat=4):
            path = (old, *updates)
            boards = [lab.index(page(i, row), False) for i, row in enumerate(path, 1)]
            row = lab.window(boards)
            lab.check(row, 4)
            final_ok = updates[-1][0] == 100 and updates[-1][3] >= day(10)
            changed = len({r[0] for r in path}) > 1
            shorter = min(r[3] for r in path) < day(10)
            self.assertEqual(row["hidden"], int(final_ok and (changed or shorter)))
            self.assertEqual(
                row["identical"], int(path[-1] == old and (changed or shorter))
            )
            self.assertEqual(row["folded_updates"], int(changed or shorter))
            self.assertEqual(
                row["adjacent_updates"],
                sum(
                    lab.paired.classify(a, b) in ("lower", "higher", "shorter")
                    for a, b in zip(path, updates)
                ),
            )

    def test_earlier_deadline_lapsed_then_restored_and_later(self):
        series = [page(1, offer()), page(2, offer(end=3)), page(3, offer(end=11))]
        result = lab.score(series)
        self.assertEqual(result["two"], result["two_daily"])
        row = result["two"]
        self.assertEqual(row["hidden"], 1)
        self.assertEqual(row["shorter_only"], 1)
        self.assertEqual(row["lapsed"], 1)
        self.assertEqual(row["identical"], 0)
        self.assertEqual(row["same_promo"], 1)
        self.assertEqual(row["same_end"], 0)
        self.assertEqual(result["two_inclusive"]["lapsed"], 0)

    def test_endpoint_precedes_middle_in_unresolved_cases(self):
        first = page(1, offer())
        for middle, why in (
            (page(2, missing=True), "missing_shop"),
            (page(2), "absent"),
            (page(2, offer(), offer(90)), "ambiguous"),
        ):
            for last, expected in (
                (page(3, offer()), "gap_supported_" + why),
                (page(3, offer(99)), "gap_revised_" + why),
                (page(3, missing=True), "end_missing_shop"),
            ):
                row = lab.score([first, middle, last])["two"]
                self.assertEqual(row[expected], 1)
                self.assertEqual(row["resolved"], 0)
                self.assertEqual(row["hidden"], 0)
                lab.check(row, 2)

    def test_original_expiry_is_not_a_revision(self):
        old = offer(end=6)
        rows = lab.score([page(1, old), page(2, offer(90)), page(6, old)])
        self.assertEqual(rows["two_daily"]["windows"], 0)
        self.assertEqual(rows["two"]["expired"], 1)
        self.assertEqual(rows["two"]["calendar_days"], 5)
        self.assertEqual(rows["two"]["end_absent"], 0)
        self.assertEqual(rows["two_inclusive"]["price_only"], 1)

    def test_two_kinds_and_first_gap(self):
        series = [
            page(1, offer()),
            page(2, offer(90)),
            page(4, offer(end=7)),
            page(5, offer()),
            page(6, offer(identity="b")),
        ]
        result = lab.score(series)
        self.assertEqual(result["four"]["both"], 1)
        self.assertEqual(result["four"]["identical"], 0)
        self.assertEqual(result["four"]["same_promo"], 0)
        self.assertEqual(result["four"]["same_end"], 1)
        self.assertEqual(result["four"]["adjacent_updates"], 2)
        series[2], series[3] = page(4), page(5, missing=True)
        self.assertEqual(lab.score(series)["four"]["gap_supported_absent"], 1)

    def test_multiple_affected_products_share_one_window(self):
        pages = []
        for i in range(1, 9):
            day_label, stores, products = page(i, offer(end=9 if i == 6 else 10))
            products[("chain", "shop", "other")] = {offer(price=90 if i == 2 else 100)}
            pages.append((day_label, stores, products))
        result = lab.score(pages)
        for mode in ("seven", "seven_inclusive"):
            row = result[mode]
            self.assertEqual(row["hidden"], 2)
            self.assertEqual(row["windows_with_hidden"], 1)
            self.assertEqual(row["lapsed"], 0)
            self.assertEqual(row["adjacent_updates"], 3)
            lab.check(row, 7)

    def test_invalid_order_and_ambiguous_first(self):
        with self.assertRaises(ValueError):
            lab.score([page(1, offer()), page(1, offer())])
        row = lab.score([page(1, offer(), offer(90)), page(2, offer())])["one"]
        self.assertEqual(row["issued"], 0)

    def test_aggregate_and_prior_crosscheck(self):
        obj = lab.read()
        self.assertEqual(obj["totals"]["one"]["revised"], 1951)
        broken = deepcopy(obj)
        first = next(iter(broken["periods"].values()))["one"]
        first["issued"] += 1
        first["expired"] += 1
        broken["totals"] = lab.data.roll(broken["periods"].values())
        with self.assertRaises(ValueError):
            lab.validate(broken)
        corrupted = deepcopy(obj["totals"]["seven"])
        corrupted["hidden"] += 1
        with self.assertRaises(ValueError):
            lab.check(corrupted, 7)
