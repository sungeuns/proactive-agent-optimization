"""Audit age, grouping, timing boundaries and common request budget without source logs."""

import hashlib
import io
import json
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import stow_clock as clock

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "research/stow-clock-plan.ko.md": "f440fd9aed823c66f083ed16329b033bac3b74f9d676b68f1ab15cac49e754da",
    "results/stow-clock.json": "bdb40c30f54b252d88a79b0fd448406632d51f4cc56c1501bcfaf743a8bcd863",
    "results/stow-frontier.json": "db54a6ee5bf216486c60ccf8e98889e42cabe6fc75ca68cd26104f94f2875144",
    "results/stow-demand.json": "c05fa042ef77ae5599374ef8fa28ccc97e6ae7eeccb2f13d5fb9ae84c1396664",
}


def read(name):
    return json.loads((ROOT / f"results/stow-{name}.json").read_bytes())


class PreparedCart(unittest.TestCase):
    def test_completed_slots_only(self):
        # Walk the clock forward. The view on this tick cannot refresh the
        # session until the next tick starts.
        for views in product((0, 1), repeat=11):
            mask = sum(x * 2**t for t, x in enumerate(views))
            age = 0
            for t, view in enumerate(views):
                self.assertEqual(clock.age(t, mask), age)
                age = 0 if view else age + 1
            self.assertEqual(clock.age(len(views), mask), age)
        self.assertEqual(clock.age(67, 1 << 67), 67)
        self.assertEqual(clock.age(67, 1 << 66), 0)

    def test_enrollment_in_memory(self):
        # The buyer views another product during tick 1. At tick 4 the
        # current view cannot count. A tick-3 purchase cannot count either.
        records = [
            "event_time,event_type,product_id,category_id,category_code,brand,price,user_id,user_session"
        ]
        for day, hour, event, item, price, buyer in (
            (1, 6, "view", 10, 100, 6),
            (2, 12, "view", 10, 100, 6),
            (11, 11, "view", 11, 1, 6),
            (11, 19, "purchase", 11, 1, 6),
            (11, 19, "view", 12, 1, 59),
            (12, 0, "view", 10, 94, 6),
            (12, 17, "view", 10, 94, 6),
            (28, 0, "view", 10, 90, 6),
        ):
            records.append(
                f"2019-11-{day:02d} {hour:02d}:00:00 UTC,{event},{item},,,,{price},{buyer},"
            )
        with (
            patch.object(
                clock, "digest", return_value=clock.SOURCE.lead.board.MONTHS["2019-Nov"]
            ),
            patch.object(
                clock.gzip, "open", return_value=io.StringIO("\n".join(records))
            ),
        ):
            cohorts, slots = clock.enroll(ROOT, "2019-Nov")
        self.assertEqual(cohorts, [([(10, 9500)], 2 + 16 + 64)])
        result = clock.count(cohorts, slots)
        self.assertEqual(result["items"]["initial"][4], 1)
        self.assertEqual(result["items"]["prior_view"][2], 1)
        self.assertEqual(result["second"], 1)

    def test_item_confirmations_are_not_merged(self):
        slots = [{} for _ in range(68)]
        slots[0] = {1: 9901}
        slots[4] = {1: 9900, 2: 9900}
        slots[8] = {1: 9900, 3: 9900}
        owners = [
            ([(1, 10000), (2, 10000), (3, 10000), (4, 10000)], 1 << 3),
            ([(1, 10000)], 1 << 4),
        ]
        r = clock.count(owners, slots)
        self.assertEqual(r["second"], 2)
        for k, mode, expected in (
            ("items", "initial", {4: 3, 8: 1}),
            ("groups", "initial", {4: 2, 8: 1}),
            ("items", "prior_view", {0: 2, 4: 2}),
            ("groups", "prior_view", {0: 1, 4: 2}),
        ):
            self.assertEqual(r[k][mode], [expected.get(i, 0) for i in range(68)])

    def test_pinned_monthly_activity(self):
        for path, pin in PINS.items():
            self.assertEqual(
                hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), pin
            )
        actual = read("clock")
        self.assertEqual(clock.load(), actual)
        demand = read("demand")["months"]
        frontier = read("frontier")["months"]
        reference = {
            "2019-Nov": (956, 921, 747, 0, 177),
            "2019-Dec": (125, 120, 121, 0, 24),
            "2020-Jan": (96, 93, 93, 4, 20),
            "2020-Feb": (123, 117, 120, 2, 22),
        }
        self.assertEqual(set(reference), set(actual["months"]))
        for month, row in actual["months"].items():
            first, second, groups, initial, recent = reference[month]
            self.assertEqual(
                (row["second"], demand[month]["second"], frontier[month]["second"]),
                (second,) * 3,
            )
            self.assertEqual(
                (
                    demand[month]["first"],
                    frontier[month]["first"],
                    frontier[month]["ideal_0"],
                ),
                (first, first, groups),
            )
            for counts, total in ((row["items"], first), (row["groups"], groups)):
                for bins in counts.values():
                    self.assertEqual(len(bins), 68)
                    self.assertEqual(sum(bins), total)
                a, b = (
                    [i for i, n in enumerate(counts[s]) for _ in range(n)]
                    for s in ("initial", "prior_view")
                )
                self.assertTrue(all(new <= old for old, new in zip(a, b, strict=True)))
            self.assertEqual(sum(row["items"]["initial"][:4]), initial)
            self.assertEqual(sum(row["items"]["prior_view"][:4]), recent)

    def test_charges_and_threshold(self):
        data = read("clock")
        demand = read("demand")["months"].values()
        frontier = read("frontier")["months"].values()
        poll = sum(d["reads_0"] + d["first"] for d in demand)
        notices = sum(r["cancel_0"] + r["first"] for r in frontier) + sum(
            d["seller"] for d in demand
        )
        self.assertEqual((poll, notices), (310525, 2556))
        budget = max(n for n in range(1301) if poll + n >= 100 * (notices + n))
        self.assertEqual(budget, 554)
        self.assertEqual(1300 - budget, 746)
        pairs = clock.totals(data)
        for unit, source, expired in (
            ("items", "initial", [1296, 1297, 1294, 1294]),
            ("items", "prior_view", [1153, 1203, 1057, 1108]),
            ("groups", "initial", [1077, 1078, 1075, 1075]),
            ("groups", "prior_view", [974, 1015, 901, 937]),
        ):
            hist = [
                sum(seq)
                for seq in zip(
                    *(m[unit][source] for m in data["months"].values()), strict=True
                )
            ]
            self.assertEqual(pairs[unit][source], hist)
            for (hours, edge), expected in zip(
                product((12, 24), (0, 1)), expired, strict=True
            ):
                # Age exactly equal to the window always requires another GET.
                valid = sum(hist[: hours // 6 - edge])
                x = sum(hist) - valid
                self.assertEqual(x, expected)
                self.assertGreater(x, budget)
                self.assertEqual(
                    clock.charges(pairs, hours, edge, unit, source),
                    (x, poll + x, notices + x),
                )

    def test_invalid_setup_or_age(self):
        data = read("clock")
        for args in (
            (13, 0, "items", "initial"),
            (12, 2, "items", "initial"),
            (12, 0, "foo", "initial"),
            (24, 0, "items", "current"),
        ):
            with self.assertRaises(ValueError):
                clock.charges(clock.totals(data), *args)
        # Move earlier groups to impossible older ages without changing counts.
        row = data["months"]["2019-Nov"]
        for kind in ("items", "groups"):
            bins = row[kind]["prior_view"]
            bins[-1] += bins[0]
            bins[0] = 0
        with self.assertRaises(ValueError):
            clock.check(data)
