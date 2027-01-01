"""Independent online expectations and calendar-only controls."""

import unittest
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
from itertools import product

from optional import wake_early as w
from tools.sale_times import Invalid


def online(rows, lost, activation):
    open_pending = bool(activation)
    done = set()
    chosen = []
    for day in range(1, 9):
        if len(chosen) == 2:
            break
        if day == activation:
            open_pending = False
        else:
            if open_pending and chosen:
                continue
            if day == 1 or (day - 1) in lost:
                continue
            if all(
                i in done or (day - 1) not in candidates
                for i, (_, candidates) in enumerate(rows)
            ):
                continue
        chosen.append(day)
        for i, (days, _) in enumerate(rows):
            if day in days:
                done.add(i)
    return chosen


class WakeEarly(unittest.TestCase):
    def test_all_single_item_eligible_stale_and_missing_days(self):
        another = ({2, 3, 6, 7}, {2, 7})
        for flags in product(range(3), repeat=8):
            eligible = {t for t, x in enumerate(flags, 1) if x}
            leads = {t for t, x in enumerate(flags, 1) if x == 2}
            rows = [(eligible, leads), another]
            packed = tuple((w.mask(a), w.mask(b)) for a, b in rows)
            for start, lost in ((0, set()), (4, {1, 2, 6})):
                expected = online(rows, lost, start)
                actual = w.choose(packed, w.mask(lost), w.bit(start))
                self.assertEqual(actual, w.mask(expected))
                self.assertLessEqual(actual.bit_count(), 2)

    def test_future_prices_cannot_advance_a_read(self):
        # A changed current price can only change today's outcome or tomorrow's decision.
        for goal in range(256):
            for activation in (0, 4):
                opening = w.bit(activation)
                whole = w.choose(((goal, goal),), 0, opening)
                for day in range(1, 9):
                    before = goal & (w.bit(day) - 1)
                    prefix = w.choose(((before, before),), 0, opening)
                    self.assertEqual((whole ^ prefix) & (2 * w.bit(day) - 1), 0)

    def test_cut_ends_or_observation_stops(self):
        for goal in range(1, 256):
            days = [t for t in range(1, 9) if w.bit(t) & goal]
            first = days[0]
            last = first
            while last + 1 in days:
                last += 1
            row = w.horizons(Counter({goal: 3}), 8)
            self.assertEqual(row["next_valid"], 3 * int(last > first))
            self.assertEqual(row["last"], 3 * int(first == 8))
            self.assertEqual(row["next_lost"], 3 * int(first == last < 8))
            self.assertEqual(row["censored"], 3 * int(last == 8))
            for slots in ((1, 2), (3, 4), (4, 8)):
                f = w.measures({goal: 1}, w.mask(slots))
                self.assertEqual(
                    f["episode"], int(any(first <= t <= last for t in slots))
                )
                self.assertEqual(f["ever"], int(any(t in days for t in slots)))

    def test_no_observations_before_or_after_horizon(self):
        rows = [(1, [2, 3, 10], 1, 1), (4, [1, 2, 3], 4, 1)]
        result = w.short_score(rows)["policies"]
        self.assertEqual(result["advance1"]["first"], 1)
        self.assertEqual(result["advance2"]["first"], 0)
        self.assertEqual(result["late"]["ever"], 0)
        self.assertEqual(result["late"]["reads"], 1)
        self.assertEqual(w.due([8, 11, 16], 17), 0)
        self.assertEqual(w.due([8, 11, 16], 11), 2)

    def test_prior_registration_ignores_future_and_ambiguous_prices(self):
        base = date(2026, 9, 1)

        def p(i, rows):
            return w.notice.Page(
                base + timedelta(i),
                {},
                set(),
                {
                    (1, item, base + timedelta(day)): dict(enumerate(amounts))
                    for item, day, amounts in rows
                },
            )

        weeks = [
            p(0, [("a", 0, [11]), ("b", 0, [20, 22]), ("c", 2, [10])]),
            p(1, [("a", 0, [9, 11]), ("b", 0, [10])]),
            p(2, [("a", 2, [9]), ("c", 2, [10])]),
            p(3, []),
        ]
        r = w.registered(weeks)
        self.assertEqual(r["paths"], [[2, 1]])
        self.assertEqual(r["drop_with_preview"], 0)
        self.assertEqual(r["policies"]["advance0"]["first"], 1)

    def test_identical_ticks_do_not_spend_twice(self):
        clocks = w.choices([60, 80, 600], 50)
        self.assertEqual(clocks["before_open"], 1)
        self.assertEqual(clocks["open_next"], 3)
        result = w.weekly([1, 2, 3, 4, 5, 6, 600000], [1] * 7)
        self.assertEqual(result["wed_thu"]["slots"], [7])
        self.assertEqual(result["wed_thu"]["first"], 1)

    def test_recent_week_choice_is_immune_to_this_weeks_counts(self):
        observed = w.read(w.OUT)["mx"]
        reference = w.sequence(observed)
        for k, policies in reference.items():
            copy = deepcopy(observed)
            copy[k]["first"] = list(reversed(observed[k]["first"]))
            altered = w.sequence(copy)[k]
            for mode in policies:
                for field in ("targets", "slots"):
                    self.assertEqual(altered[mode][field], policies[mode][field])
                self.assertLessEqual(len(altered[mode]["slots"]), 2)
        self.assertEqual(reference["2026-11-23"]["prior_event"]["targets"][1], 324000)
        self.assertEqual(
            reference["2026-12-07"]["prior_event"], reference["2026-12-07"]["prior"]
        )

    def test_aggregate_checks_are_offline(self):
        self.assertEqual(w.notice.digest(w.OUT), w.PIN)
        data = w.validate(w.read(w.OUT))
        known = data["announced"]["price"]
        self.assertEqual(known["windows"]["matches"], 116)
        self.assertEqual(known["windows"]["last"], 40)
        self.assertEqual(known["windows"]["next_lost"], 7)
        self.assertEqual(data["prior"]["2026-10-03"]["drop_with_preview"], 1)
        for frame in data["sales"].values():
            self.assertEqual(frame["fixed"]["before_open"]["slots"], [3, 4])
        for path, k in (
            (["sales", "winter", "alerts", "late"], "reads"),
            (["mx", "2026-12-14", "policies", "fixed34"], "first"),
            (["prior", "2026-10-04", "windows"], "matches"),
        ):
            copy = deepcopy(data)
            value = copy
            for key in path:
                value = value[key]
            value[k] = 10**8
            with self.assertRaises(Invalid):
                w.validate(copy)


if __name__ == "__main__":
    unittest.main()
