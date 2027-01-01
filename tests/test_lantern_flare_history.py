"""Watch outcomes and resource use for paired, delayed change hints."""

import random
import unittest
from copy import deepcopy

from optional import lantern_flare_history as f


def brute(changes, start, stop, limit, interval, lag, loss, copies=None):
    """Run a ticking clock without using a future price or first-period labels."""
    market = {t: (i, p, drop) for i, (t, p, drop) in enumerate(changes)}
    events = {}
    channel = {}
    polls = checks = sent = lost = 0
    price = 100
    seen = -1
    for now in range(start + 1, stop):
        if now in market:
            i, price, drop = market[now]
            if lag:
                events.setdefault(now, []).append((i, price, drop and loss))
                if copies is not None:
                    for off, bit in zip((30, 60), copies[i], strict=True):
                        events.setdefault(now + off, []).append((i, price, bit))
        for i, p, missing in events.get(now, []):
            sent += 1
            if missing:
                lost += 1
            else:
                channel.setdefault(now + lag, []).append((i, p))
        poll = bool(interval and (now - start) % interval == 0)
        observe = False
        if now in channel:
            idx, amount = max(channel[now])
            if idx > seen:
                seen = idx
                observe = 0 < amount <= limit
        polls += poll
        checks += observe and not poll
        if (poll or observe) and 0 < price <= limit:
            return now, polls, checks, sent, lost
    return stop, polls, checks, sent, lost


class Flare(unittest.TestCase):
    def test_ticking_clock_matches_skipped_intervals(self):
        rng = random.Random(153)
        for _ in range(250):
            start = rng.randrange(-200, 120)
            stop = start + rng.randrange(80, 200)
            events = sorted(rng.sample(range(start + 1, stop), rng.randrange(12)))
            changes = [
                (t, rng.choice([0, 94, 95, 96, 110]), rng.choice((False, True)))
                for t in events
            ]
            copies = [(rng.randrange(2), rng.randrange(2)) for t in events]
            for arg in ((15, 0, False), (0, 5, True), (30, 5, True), (15, 60, False)):
                given = (changes, start, stop, 95, *arg)
                self.assertEqual(f.evaluate(*given), brute(*given))
            self.assertEqual(
                f.resend(changes, copies, stop, 95, False),
                brute(changes, start, stop, 95, 0, 5, True, copies),
            )

    def test_first_and_later(self):
        changes = [(10, 95, False), (14, 96, False), (18, 94, False)]
        self.assertEqual(f.opportunity(changes, 95, 100), (10, 14))
        data = f.blank()
        f.watch(data, changes, 0, 100, 100, [10, 14, 18], [(False, False)] * 3)
        self.assertEqual(data["hint5"]["extra"], 2)
        self.assertEqual(data["hint5"]["first"], 0)
        self.assertEqual(data["hint5"]["later"], 1)

    def test_loss_and_copies(self):
        changes = [(10, 95, True)]
        copies = [(False, False)]
        self.assertEqual(f.resend(changes, copies, 100, 95, False), (45, 0, 1, 2, 1))
        self.assertEqual(f.resend(changes, copies, 100, 95, True), (100, 0, 0, 3, 3))
        self.assertEqual(f.resend(changes, copies, 45, 95, False), (45, 0, 0, 2, 1))

    def test_cancelled_older_copy(self):
        changes = [(5, 95, True), (35, 96, False)]
        self.assertEqual(
            f.resend(changes, [(False, False)] * 2, 110, 95, False), (110, 0, 0, 6, 1)
        )

    def test_poll_and_arrival_together(self):
        self.assertEqual(
            f.evaluate([(15, 95, False)], 0, 40, 95, 20, 5, False), (20, 1, 0, 1, 0)
        )
        self.assertEqual(
            f.evaluate([(15, 95, True)], 0, 20, 95, 20, 5, True), (20, 0, 0, 1, 1)
        )

    def test_no_own_actions_or_same_second_prices(self):
        data = f.blank()
        f.product(
            [(0, 0, 11, 100), (5, 0, 11, 94), (5, 0, 12, 94), (6, 2, 12, 0)],
            f.DAY,
            data,
            "test",
        )
        self.assertEqual(data["coverage"]["return"], 1)
        self.assertEqual(data["coverage"]["watches"], 1)
        self.assertEqual(data["coverage"]["opportunity"], 0)
        self.assertEqual(data["hint5"]["sends"], 0)
        self.assertEqual(data["poll300"]["scheduled"], 0)

    def test_interest_with_or_without_action(self):
        rows = [
            (0, 0, 11, 100),
            (0, 0, 12, 100),
            (100, 0, 13, 95),
            (160, 0, 14, 95),
            (300, 2, 11, 0),
        ]
        data = f.blank()
        f.product(rows, f.DAY, data, "test")
        self.assertEqual(data["coverage"]["watches"], 2)
        self.assertEqual(data["coverage"]["opportunity"], 2)
        self.assertEqual(data["coverage"]["before_return"], 1)
        self.assertEqual(data["coverage"]["seen_again"], 2)
        self.assertEqual(data["poll300"]["first"], 1)
        self.assertEqual(data["poll300"]["before_return"], 0)
        self.assertEqual(data["hint5"]["first"], 2)
        self.assertEqual(f.cost(data, "hint5"), 10)

    def test_conflict_unknown_and_excluded(self):
        data = f.blank()
        f.product(
            [
                (0, 0, 1, 100),
                (0, 0, 2, 101),
                (1, 0, 1, 90),
                (2, 0, 3, 0),
                (3, 0, 4, 95),
                (3, 1, 4, 0),
                (10, 0, 5, 100),
            ],
            f.DAY + 5,
            data,
            "test",
        )
        c = data["coverage"]
        self.assertEqual(
            (c["first"], c["unknown"], c["tied"], c["right"], c["watches"]),
            (5, 3, 1, 1, 0),
        )

    def test_one_positive_required_on_first_view(self):
        data = f.blank()
        f.product([(0, 0, 1, 100), (0, 0, 2, 0), (1, 0, 2, 95)], f.DAY, data, "t")
        self.assertEqual(data["coverage"]["unknown"], 1)
        self.assertEqual(data["coverage"]["watches"], 1)
        self.assertEqual(data["coverage"]["opportunity"], 1)

    def test_no_news(self):
        data = f.blank()
        f.product([(0, 0, 1, 100), (f.DAY, 0, 2, 95)], f.DAY, data, "test")
        self.assertEqual(data["coverage"]["opportunity"], 0)
        self.assertEqual(data["poll300"]["scheduled"], 287)
        self.assertEqual(f.cost(data, "poll300"), 288)
        self.assertEqual(f.cost(data, "hint5"), 3)

    def test_view_prices_do_not_depend_on_later_purchases(self):
        rows = [(0, 0, 1, 100), (100, 0, 2, 95), (110, 0, 3, 94), (400, 0, 4, 96)]
        before, after = f.blank(), f.blank()
        f.product(rows.copy(), f.DAY, before, "test")
        f.product([*reversed(rows), (410, 2, 1, 99)], f.DAY, after, "test")
        for data in (before, after):
            self.assertEqual(data["coverage"]["opportunity"], 1)
            self.assertEqual(data["coverage"]["short"], 0)
            self.assertEqual(data["coverage"]["reversed"], 1)
            self.assertEqual(data["coverage"]["seen_again"], 0)
            self.assertEqual(data["poll300"]["first"], 1)
            self.assertEqual(data["poll900"]["first"], 0)
            self.assertEqual(data["hint5"]["first"], 1)
        self.assertEqual(before["coverage"]["before_return"], 0)
        self.assertEqual(after["coverage"]["before_return"], 1)

    def test_stale_signal_can_trigger_check_but_not_price_confirmation(self):
        changes = [(10, 95, False), (14, 0, True)]
        self.assertEqual(f.opportunity(changes, 95, 100), (10, 14))
        self.assertEqual(f.evaluate(changes, 0, 100, 95, 0, 5, True), (100, 0, 1, 2, 1))
        self.assertEqual(
            f.evaluate(changes, 0, 100, 95, 15, 0, False), (100, 6, 0, 0, 0)
        )

    def test_summary_tables_use_full_cost_and_observed_denominators(self):
        data = f.combine(f.load())
        report = f.PLAN.with_name("lantern-flare-history.ko.md").read_text()
        tables = [
            line.split("|")[2:-1]
            for line in report.splitlines()
            if line.startswith("| ")
        ]
        for name in f.ARMS:
            row = data[name]
            periods = [
                row["first"],
                data["coverage"]["opportunity"] - row["first"],
                row["before_return"],
                row["under60"],
                row["under900"],
            ]
            costs = [
                row["scheduled"] + row["extra"],
                row["sends"],
                row["lost"],
                f.cost(data, name),
            ]
            for values in (periods, costs):
                self.assertIn([f" {n:,} " for n in values], tables)

    def test_pinned_aggregate(self):
        doc = f.load()
        data = f.combine(doc)
        f.verify_part(data, 21577969)
        self.assertEqual(data["coverage"]["watches"], 7469664)
        self.assertEqual(data["coverage"]["opportunity"], 46618)
        self.assertEqual(data["poll300"]["first"], 46402)
        self.assertEqual(data["hint5"]["first"], 46615)
        self.assertEqual(data["loss"]["first"], 41907)
        self.assertEqual(f.combine(doc, ("nov",))["coverage"]["opportunity"], 4743)

    def test_tampering(self):
        doc = f.load()
        for section, key, value in (
            ("coverage", "return", True),
            ("hint5", "sends", 0),
            ("poll300", "phone", 1),
            ("loss", "lost", -1),
            ("coverage", "rows", 0),
            ("poll300", "under60", 999999),
        ):
            bad = deepcopy(doc)
            bad["parts"]["nov"][section][key] = value
            with self.assertRaises(ValueError):
                f.verify(bad)
