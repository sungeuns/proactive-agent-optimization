"""Policy tests from invented histories. No customer event files required."""

import hashlib
import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from optional import catch_renew_relaycart_history as relay


def show(t, user, amount):
    return t, user, relay.EV["view"], amount


class RelayCartHistory(unittest.TestCase):
    def test_current_price_requires_independent_witnesses_and_exact_threshold(self):
        self.assertEqual(
            relay.changes([show(1, 1, 95), show(2, 1, 95)], 100), (0, None, 0)
        )
        self.assertEqual(
            relay.changes([show(1, 1, 95), show(1, 2, 95)], 100), (0, None, 0)
        )
        self.assertEqual(
            relay.changes([show(1, 1, 96), show(2, 2, 96)], 100), (96, None, 0)
        )
        before = [show(1, 1, 95), show(2, 2, 95)]
        after = before + [show(3, 3, 110), show(4, 4, 110)]
        self.assertEqual(relay.changes(before, 100), (95, (2, 95), 0))
        self.assertEqual(relay.changes(after, 100), (110, (2, 95), 0))
        self.assertEqual(relay.changes(before, None), (95, None, 0))

    def test_ambiguous_price_resets_the_run(self):
        rows = [show(1, 1, 90), show(2, 1, 90), show(2, 2, 91), show(3, 3, 90)]
        self.assertEqual(relay.changes(rows, 100), (0, None, 1))
        rows.append(show(4, 2, 90))
        self.assertEqual(relay.changes(rows, 100), (90, (4, 90), 1))

    def test_first_drop_does_not_use_the_closing_price(self):
        rows = [show(1, 1, 95), show(2, 2, 95), show(3, 3, 80), show(4, 4, 80)]
        self.assertEqual(relay.changes(rows, 100), (80, (2, 95), 0))
        self.assertEqual(relay.changes(rows + [show(5, 3, 0)], 100), (0, (2, 95), 0))

    def test_cancel_buy_reactivate_and_repeat(self):
        events = [
            (
                1,
                {
                    7: [
                        show(1, 8, 100),
                        show(2, 8, 101),
                        show(3, 9, 102),
                        show(4, 10, 100),
                    ]
                },
            ),
            (2, {7: [show(1, 8, 111), (2, 8, 1, 110), (3, 9, 3, 0), (4, 10, 2, 0)]}),
            (3, {7: [show(1, 10, 130)]}),
        ]
        self.assertEqual(
            relay.audience(events, 7), {8: [2, 111, 2, 2, 110], 10: [3, 130, 1, 0, 0]}
        )

    def test_consumption_is_separate_for_each_watch_signal(self):
        c = relay.report()["cohorts"]
        seen = {k: {} for k in relay.KINDS}
        sample = {1: [10, 100, 2, 9, 110], 2: [11, 100, 1, 0, 0], 3: [11, 95, 1, 0, 0]}
        for day in (12, 13):
            relay.review("toy", c, seen, 4, day, sample, {2}, 95, True)
        for k in relay.KINDS:
            self.assertEqual(c[k]["flow"]["watchers"], 1)
            self.assertEqual(c[k]["flow"]["alreadySent"], 1)
        self.assertEqual(c["view"]["flow"]["aboveTarget"], 2)
        self.assertEqual(c["view"]["flow"]["alreadyActive"], 2)
        relay.review("toy", c, seen, 4, 15, {1: [14, 100, 2, 9, 110]}, set(), 95, False)
        self.assertEqual(c["view"]["flow"]["watchers"], 2)
        self.assertEqual(c["cart"]["flow"]["watchers"], 1)

    def test_delivery_coverage_and_personalization_do_not_cross_scopes(self):
        row = relay.report()["cohorts"]["view"]["adoption"]["100"]
        group = [(0, 0, 8, 1, 4), (0, 1, 1, 2, 14), (0, 1, 1, 2, 99), (0, 9, 1, 2, 99)]
        relay.tally(row, group, True, 40)
        m = row["counts"]
        m["peakDay"] = m["peakMonth"] = 4
        relay.check_policy(row, 1)
        self.assertEqual(
            (m["watchers"], m["zones"], m["classes"], m["fiveWindows"]), (4, 3, 2, 3)
        )
        self.assertEqual((m["private10"], m["private50"], m["mixed"]), (3, 4, 3))
        self.assertEqual((m["merchant10"], m["merchant50"]), (4, 2))
        self.assertEqual(m["sameAtClose"], 4)
        m["classes"] += 1
        with self.assertRaises(ValueError):
            relay.check_policy(row, 1)

    def test_cross_month_and_exclusion_through_trigger_second(self):
        start = date(2020, 1, 18)
        events = []
        for i in range(15):
            d = (start + timedelta(days=i)).isoformat()
            events.append((d, 99, 0, 1, 1, 10))
            if not i:
                events.extend([(d, 7, 2, 3, 1, 100), (d, 7, 3, 4, 1, 100)])
            if i == 13:
                events.extend([(d, 7, 1, 8, 0, 100), (d, 7, 2, 9, 0, 100)])
            if i == 14:
                events.extend(
                    [
                        (d, 7, 1, 6, 0, 95),
                        (d, 7, 3, 7, 0, 95),
                        (d, 7, 3, 3, 2, 0),
                        (d, 7, 4, 4, 2, 0),
                    ]
                )
        out = relay.report()
        with (
            patch.dict(relay.START, toy="2020-01-18"),
            patch.dict(relay.STOP, toy="2020-02-01"),
        ):
            relay.simulate("toy", events, out)
        self.assertEqual(out["market"]["drops"], 1)
        self.assertEqual(out["cohorts"]["cart"]["flow"]["alreadyActive"], 1)
        self.assertEqual(out["months"]["2020-02"]["cart"]["100"]["watchers"], 1)

    def test_hundred_candidate_class_cannot_span_two_events(self):
        policy = relay.report()["cohorts"]["cart"]["adoption"]["100"]
        group = [(2, 0, 0, 2, 40)] * 100
        relay.tally(policy, group[:50], True, 20)
        relay.tally(policy, group[50:], True, 20)
        self.assertEqual(policy["counts"]["hundredClasses"], 0)
        self.assertEqual(policy["counts"]["classes"], 2)
        relay.tally(policy, group, False, 20)
        self.assertEqual(policy["counts"]["hundredClasses"], 1)
        self.assertEqual(policy["counts"]["usersInHundredClasses"], 100)

    def test_pinned_report(self):
        raw = relay.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), relay.PIN)
        data = json.loads(raw)
        relay.validate(data)
        data["stores"]["cosmetics"]["market"]["drops"] += 1
        with self.assertRaises(ValueError):
            relay.validate(data)


if __name__ == "__main__":
    unittest.main()
