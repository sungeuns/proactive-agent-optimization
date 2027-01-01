"""Check delay counts by replaying receipts and each possible checkout second."""

import unittest
from itertools import pairwise, product

from optional import catch_carry_history as study


def receipts(prices, entry, stop, depth, skip):
    """What can a reader prove about this entrance after each publication?"""
    previous = 0
    current = carry = False
    known = {0: (False, False, False, False)}
    high = entry - 1
    for slot in range(1, stop):
        if slot % 4 == skip:
            continue
        # A gap before the target high does not matter if the high itself
        # was received. Missing a later publication breaks a current-only run.
        current = previous + 1 == slot and (slot == entry or current)
        header = list(range(slot + 1))[-depth:]
        suffix = []
        for j in reversed(header):
            if not prices[j]:
                break
            suffix.append(j)
        fresh = (
            previous in header
            and bool(prices[previous])
            and previous <= high < slot
            and high in suffix
        )
        carry = fresh or (carry and previous in suffix)
        known[slot] = (current, fresh, carry and high in suffix, carry)
        previous = slot
    return known


def brute(times, prices, entry, stop, delay, skip):
    """Review independently at t using the last receipt, then reprice at t+1."""
    rows = []
    for depth in (2, 4, 8):
        history = receipts(prices, entry, stop, depth, skip)
        counters = [0] * 7
        for t in range(times[entry], times[entry] + delay):
            counters[0] += 1
            checkout = t + 1
            if checkout >= times[stop]:
                continue
            counters[1] += 1
            if checkout - times[entry - 1] > 10_800:
                continue
            counters[2] += 1
            actual = max(j for j, stamp in enumerate(times) if stamp <= checkout)
            latest = max(j for j in history if times[j] <= t)
            if prices[latest] != prices[actual]:
                continue
            for col, success in enumerate(history[latest], 3):
                counters[col] += success
        rows.append(tuple(counters))
    return tuple(rows)


def entrances(prices, cap):
    for i in range(1, len(prices)):
        if prices[i - 1] > cap and 0 < prices[i] <= cap:
            stop = i + 1
            while stop < len(prices) and 0 < prices[stop] <= cap:
                stop += 1
            yield i, stop


class CarryHistory(unittest.TestCase):
    def compare(self, times, prices, delay):
        self.assertEqual(len(times), len(prices) + 1)
        self.assertTrue(all(a < b for a, b in pairwise(times)))
        for i, stop in entrances(prices, 100):
            for skip in (-1, 0, 1, 2, 3):
                args = (times, prices, i, stop, delay, skip)
                self.assertEqual(study.outcome(*args), brute(*args), args)

    def test_short_sequences_all_loss_phases(self):
        # Include missing registration, a missing quote before the high,
        # and repeated entrances separated by a single high.
        for prices in product((0, 96, 100, 130), repeat=5):
            for times in ([0, 1, 2, 3, 4, 5], [1, 4, 6, 7, 10, 14]):
                self.compare(times, prices, 12)

    def test_several_windows_and_midnight_sentinel(self):
        self.compare(
            [0, 5, 9, 17, 19, 22, 23, 27, 28, 32, 39, 41, 44, 50, 52],
            [91, 110, 99, 99, 96, 100, 93, 93, 92, 99, 100, 93, 98, 90],
            53,
        )
        self.compare(
            [0, 81880, 85700, 85945, 86200, 86399, 86400],
            [120, 102, 99, 90, 100, 97],
            3600,
        )

    def test_checkout_clock_inclusive_age_and_exclusive_sale_end(self):
        for distance in (10798, 10799, 10800, 10801):
            times = [37, 37 + distance, 38 + distance, 10845]
            self.compare(times, [101, 99, 99], 9)
        # Exactly one valid second before the original evidence ages out.
        args = ([0, 10799, 10820], [120, 98], 1, 2, 10, -1)
        self.assertEqual(study.outcome(*args)[0], (10, 10, 1, 1, 1, 1, 1))
        self.compare([0, 3, 4, 10], [120, 90, 0], 7)
        self.compare([0, 3, 4, 10], [120, 90, 120], 7)

    def test_checkout_can_match_after_a_missed_price_change(self):
        # At t=2 the receipt says 99 but checkout says 95. At t=5 the
        # same receipt still says 99 and checkout returns exactly to 99.
        times = [0, 1, 3, 6, 8]
        prices = [120, 99, 95, 99]
        self.compare(times, prices, 7)
        args = (times, prices, 1, 4, 7, 2)
        self.assertEqual(study.outcome(*args)[1], (7, 6, 6, 2, 2, 3, 3))
        # Skip slot 2 again. What matters is the price at t+1, whether
        # or not an intervening equal observation was delivered.
        for middle, final in product((99, 98), repeat=2):
            for delay in (1, 2, 4, 5, 6):
                self.compare(times, [120, 99, middle, final], delay)

    def test_gap_before_high_and_missing_prior_item(self):
        times = [0, 3, 4, 5, 9]
        # Slot 1 was skipped, then the high and entry both arrived.
        a = study.outcome(times, [99, 0, 120, 100], 3, 4, 5, 1)
        self.assertEqual(a[0], (5, 3, 3, 3, 3, 3, 3))
        # Missing slot 2 instead hides the high. A four-row history has
        # the pair but the last receipt lacked the item, so no recognition.
        b = study.outcome(times, [99, 0, 120, 100], 3, 4, 5, 2)
        self.assertEqual(b[1], (5, 3, 3, 0, 0, 0, 0))
        self.compare(times, [99, 0, 120, 100], 5)

    def test_panel_totals_keep_separate_opportunities_and_delays(self):
        times = [0, 3, 4, 7, 11, 14, 15, 16, 19, 24]
        prices = [110, 99, 94, 120, 100, 0, 115, 92, 92]
        delay = 12
        panel = study.Panel(delay)
        panel.observe(times[:-1], prices, 100, times[-1])
        report = panel.report(len(prices))
        self.assertEqual(report["entries"], 3)
        self.assertEqual(report["publications"], len(prices))
        for mode, phases in (("all", [-1]), ("loss", range(4))):
            trials = [
                brute(times, prices, i, stop, delay, phase)
                for i, stop in entrances(prices, 100)
                for phase in phases
            ]
            for arm, depth in enumerate((2, 4, 8)):
                row = report[mode][str(depth)]
                for col, field in enumerate(
                    (
                        "trials",
                        "live",
                        "in_time",
                        "adjacent",
                        "replace",
                        "visible",
                        "carry",
                    )
                ):
                    self.assertEqual(row[field], sum(x[arm][col] for x in trials))
