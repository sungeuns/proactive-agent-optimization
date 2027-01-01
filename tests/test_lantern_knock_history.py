"""Independent checks for bounded seller-change replay and branch outages."""

import itertools
import json
import unittest
from copy import deepcopy
from datetime import date

from optional import lantern_knock_history as study

BRANCH = ("a", "1")
PRODUCT = BRANCH, "b"
DAY = date(2026, 12, 15)


def page(price=10, stamp=1, end=26, body=b"terms"):
    offer = study.source.a.c.Offer(DAY, DAY.replace(day=end), body)
    row = {
        ("id", offer, p, stamp) for p in (price if isinstance(price, list) else [price])
    }
    return study.Frame({BRANCH}, {PRODUCT: row} if row else {})


class Signals(unittest.TestCase):
    def test_time_other_terms_range_and_price(self):
        pages = [
            page(),
            page(stamp=2),
            page(body=b"edited"),
            page(end=25),
            page(8, end=25),
        ]
        self.assertEqual(study.trace(pages, PRODUCT), (8, 15, 14, 12, 4, 8, 8))
        self.assertEqual(study.cohort([page([8, 10]), page(1)]), [])

    def test_do_not_confuse_missing_branch_with_missing_product(self):
        gap = study.Frame(set(), {})
        self.assertEqual(
            study.trace([page(), gap, page(), page(8)], PRODUCT), (4, 4, 4, 4, 0, 4, 7)
        )
        self.assertEqual(
            study.trace([page(), page([]), page(), page(8)], PRODUCT),
            (4, 7, 7, 7, 3, 7, 7),
        )
        self.assertEqual(study.trace([page(), page([10, 9]), page(9)], PRODUCT)[0], 2)

    def test_deleted_offer_or_expiry_never_active(self):
        raw = study.Capture()
        index = (*BRANCH, "id")
        raw[index] = {"b": 12}
        raw.times[index] = {("stamp", None)}
        for d, active in ((14, False), (15, True), (16, False)):
            offer = study.source.a.c.Offer(DAY, DAY.replace(day=16), b"terms")
            snapshot = study.frame(DAY.replace(day=d), {index: offer}, raw)
            self.assertEqual(PRODUCT in snapshot.products, active)
        raw.clear()
        self.assertEqual(raw.times, {})

    def test_event_loss_and_stale_read(self):
        pages = [page(), page(stamp=2), page(stamp=3), page(8), page()]
        rows = study.cohort(pages)
        score = study.evaluate(rows, 4)
        self.assertEqual(score["signals"]["row"]["two"]["blocked"], 1)
        self.assertEqual(score["signals"]["dates"]["two"]["caught"], 0)
        self.assertEqual(score["signals"]["dates_amount"]["two"]["caught"], 1)
        self.assertEqual(score["signals"]["amount"]["next"]["caught"], 0)
        self.assertEqual(score["signals"]["row"]["next"]["immediate"], 1)

    def test_product_repeat_is_counted_once_per_seller(self):
        pages = [page(), page(stamp=2), page(stamp=3), page(8)]
        other = ("a", "2")
        for day, value in zip(pages, [10, 10, 10, 8], strict=True):
            day.branches.add(other)
            day.products[other, "b"] = page(value).products[PRODUCT]
        summary = study.repeat(pages)
        self.assertEqual(summary["eligible"], [2, 1, 2])
        self.assertEqual(summary["by_filter"]["row"]["caught"], [1, 1, 1])
        self.assertEqual(summary["by_filter"]["row"]["local_gain"], [1, 1, 1])
        self.assertEqual(summary["by_filter"]["dates_amount"]["caught"], [2, 1, 2])
        self.assertEqual(summary["by_filter"]["dates"]["missed"], [2, 1, 2])

    def test_timestamps_can_disagree_with_daily_presence(self):
        pages = [page(), page(8), study.Frame(set(), {}), page(8)]
        self.assertEqual(study.trace(pages, PRODUCT), (5, 1, 1, 1, 0, 1, 7))
        self.assertEqual(study.evaluate(study.cohort(pages), 3)["opportunities"], 1)

    def test_exhaustive_stop_and_limited_lookups(self):
        for events, reads in itertools.product(range(32), repeat=2):
            cheaper = [i for i in range(5) if events & (1 << i)]
            dates = [i for i in range(5) if reads & (1 << i)]
            for limit in (1, 2, 5):
                used = []
                for pos in dates[:limit]:
                    used.append(pos)
                    if pos in cheaper:
                        break
                hits = set(used) & set(cheaper)
                first = min(cheaper, default=None)
                self.assertEqual(
                    study.play(events, reads, limit),
                    (
                        len(used),
                        int(bool(hits)),
                        int(first in hits),
                        int(first in dates[limit:]),
                    ),
                )

    def test_nesting_and_duplicates(self):
        row = [1, 1, 1, 1, 0, 1, 1, 2]
        for invalid in (
            [row, row],
            [[True, *row[1:]]],
            [[1, 0, *row[2:]]],
            [[1, 1, 1, 1, 0, 0, 1, 2]],
        ):
            with self.assertRaises(ValueError):
                study.evaluate(invalid, 2)


class Measured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.OUT.read_bytes())

    def test_archive(self):
        self.assertEqual(study.digest(study.OUT), study.PIN)
        cohorts = study.verify(self.data)["cohorts"]
        self.assertEqual(cohorts["0"]["all"]["registered"], 14066)
        for shift, expected in (
            ("0", [148, 158, 161, 161, 161]),
            ("6", [2, 22, 22, 8, 22]),
        ):
            cell = cohorts[shift]["all"]
            self.assertEqual(
                [cell["signals"][s]["two"]["caught"] for s in study.FILTERS], expected
            )

    def test_recalculate_all_fixed_pairs(self):
        for shift, group in self.data["cohorts"].items():
            width = 12 - int(shift)
            by_pair = {}
            for a, b in itertools.combinations(range(width), 2):
                when = {a, b}
                hits = first = 0
                for seller in study.source.SELLERS:
                    for row in group[seller]["rows"]:
                        lower = [i for i in range(width) if row[0] & (1 << i)]
                        if when.intersection(lower):
                            hits += row[-1]
                            first += row[-1] * (min(lower) in when)
                by_pair[a, b] = (hits, first)
            self.assertEqual(
                max(by_pair.values()),
                (
                    group["all"]["best_ever"]["caught"],
                    group["all"]["best_ever"]["immediate"],
                ),
            )

    def test_archive_tampering(self):
        sample = deepcopy(self.data)
        sample["windows"]["bareket"]["6+6"]["by_filter"]["dates"]["caught"][0] += 1
        with self.assertRaises(ValueError):
            study.verify(sample)
        sample = deepcopy(self.data)
        sample["cohorts"]["6"]["all"]["opportunities"] = 23
        with self.assertRaises(ValueError):
            study.verify(sample)
