"""Compare policy replay with independent stock counts at every second."""

import unittest
from collections import Counter
from itertools import product

from optional import catch_renew_rechecktime_data as d


def seconds(start, entries, initial, ttl, scenario):
    # Each reserved unit occupies a separate slot. These bookings never use
    # the replay's batched event schedule or its expiration arithmetic.
    slots = [expiry for expiry, q in initial for _ in range(q)]
    available = {}
    for t in range(start, start + ttl + d.EXTRA):
        slots = [e for e in slots if e > t]
        if t == start + ttl // 3:
            if scenario == "cancel":
                slots = [e for e in slots if e != start + ttl]
            elif scenario == "extend":
                slots = [e + ttl // 2 if e == start + ttl else e for e in slots]
        if scenario != "quiet":
            for date, q in entries:
                if date == t and q <= d.STOCK - len(slots):
                    slots.extend([t + ttl] * q)
        available[t] = d.STOCK - len(slots)
    return available


class TimeReplay(unittest.TestCase):
    def test_every_second_and_periodic_checks(self):
        start = 40
        ttl = 6
        stop = start + ttl + d.EXTRA
        trials = 0
        for q, r in product((1, 2, 3), repeat=2):
            if q + r > d.STOCK:
                continue
            initial = ((start + 1, q), (start + ttl, r))
            for quantities in product((0, 1, 4), repeat=3):
                entries = [
                    (start + i, n)
                    for i, n in zip((1, 2, 6), quantities, strict=True)
                    if n
                ]
                for scene in ("quiet", "inflow", "cancel", "extend"):
                    trace = d.trajectory(start, initial, entries, ttl, scene)
                    rows = trace[0]
                    exact = seconds(start, entries, initial, ttl, scene)
                    for want in range(1, 5):
                        windows = d.intervals(rows, want, stop)
                        found = [t for a, b in windows for t in range(a, b)]
                        self.assertEqual(
                            found, [t for t, n in exact.items() if n >= want]
                        )
                        result = d.compare(trace, want, stop)
                        if exact[start] >= want:
                            self.assertEqual(result["immediate"], 1)
                        else:
                            self.assertEqual(result["possible"], int(bool(found)))
                            self.assertEqual(result["signal"]["hit"], int(bool(found)))
                            for step in (1, 5, 30, 60):
                                tests = [
                                    s for s in range(start + 1, stop) if s % step == 0
                                ]
                                expected = next(
                                    (s for s in tests if exact[s] >= want), None
                                )
                                reads = (
                                    len(tests)
                                    if expected is None
                                    else tests.index(expected) + 1
                                )
                                self.assertEqual(
                                    d.fixed(start, stop, windows, step),
                                    (expected, reads, 0),
                                )
                        trials += 1
        self.assertEqual(trials, 2592)

    def test_quantity_uses_free_stock_and_tied_expirations(self):
        holds = ((101, 1), (105, 1), (105, 1))
        self.assertEqual(d.due(holds, 2), 101)
        self.assertEqual(d.due(holds, 3), 105)
        self.assertEqual(d.due(holds, 4), 105)
        self.assertEqual(d.due(((101, 2), (105, 1)), 3), 101)

    def test_capacity_and_malformed_asks(self):
        for holds, want in (
            (((4, 1),), 1),
            (((4, 1),), 5),
            (((4, 1),), 4.0),
            (((4, 4),), True),
            (((4, 5),), 3),
            (((4, 2), (2, 1)), 3),
            (((4, -1), (5, 4)), 4),
            (((0, 3),), 2),
            (((4, 3),), 0),
        ):
            with self.assertRaises(ValueError):
                d.due(holds, want)
        held = []
        self.assertEqual(d.admit(held, 21, [5, 2, 3, 2], 30), 2)
        self.assertEqual(d.stock(held), 0)
        for q in (0, -1, False, 1.25):
            with self.assertRaises(ValueError):
                d.admit([], 20, [q], 30)

    def test_first_overlapping_snapshot_is_causal(self):
        self.assertIsNone(d.anchor([(31, 1), (31, 2)], 30))
        self.assertIsNone(d.anchor([(31, 1), (61, 1)], 30))
        self.assertIsNone(d.anchor([(d.DAY - 10, 1), (d.DAY - 9, 1)], 30))
        entries = [(20, 1), (30, 2), (30, 2)]
        expected = (30, ((50, 1), (60, 2)))
        self.assertEqual(d.anchor(entries, 30), expected)
        self.assertEqual(d.anchor([*entries, (31, 1), (32, 1)], 30), expected)

    def test_same_second_arrival_invalidates_projection(self):
        trace = d.trajectory(100, ((105, 1), (130, 2)), [(105, 2)], 30, "inflow")
        result = d.compare(trace, 3, 145)
        self.assertEqual(d.intervals(trace[0], 3, 145), [(135, 145)])
        self.assertEqual(result["onceDue"]["hit"], 0)
        self.assertEqual(result["first"]["checks"], 3)
        self.assertEqual(result["due1"]["checks"], 2)
        self.assertEqual(result["due1"]["firstFail"], 1)
        self.assertEqual(result["due1"]["early"], 1)

    def test_exclusive_deadline_and_ceiling(self):
        trace = d.trajectory(100, ((105, 1), (130, 2)), [], 30, "quiet")
        no = d.compare(trace, 3, 130)
        yes = d.compare(trace, 3, 131)
        self.assertEqual(no["possible"], 0)
        self.assertEqual(no["guard30"]["checks"], 0)
        self.assertEqual(yes["due30"]["checks"], 0)
        self.assertEqual(yes["guard30"]["hit"], 1)
        self.assertEqual(yes["due1"]["hit"], 1)
        self.assertEqual(yes["once"]["hit"], 0)
        self.assertEqual(yes["final"]["hit"], 1)
        self.assertEqual(yes["first"]["checks"], 2)

    def test_early_release_and_extension_have_distinct_costs(self):
        holds = ((123, 1), (130, 2))
        early = d.compare(d.trajectory(100, holds, [], 30, "cancel"), 3, 145)
        self.assertEqual(early["due1"]["wait"], 20)
        self.assertEqual(early["guard5"]["early"], 1)
        self.assertEqual(early["guard5"]["notices"], 1)
        late = d.compare(d.trajectory(100, holds, [], 30, "extend"), 3, 145)
        self.assertEqual(late["possible"], 0)
        self.assertEqual(late["due1"]["checks"], 1)
        self.assertEqual(late["guard5"]["checks"], 1)
        # An extension notice replaces the scheduled read if no other expiry
        # could make enough stock available before closing.
        self.assertEqual(late["signal"]["checks"], 1)
        early_other = d.compare(
            d.trajectory(100, ((123, 1), (130, 1)), [], 30, "extend"), 3, 145
        )
        self.assertEqual(early_other["signal"]["checks"], 2)
        self.assertEqual(early_other["guard5"]["checks"], 1)
        self.assertEqual(early_other["guard5"]["early"], 1)
        self.assertEqual(late["signal"]["notices"], 1)

    def test_higher_counts_and_sensitivity_groups(self):
        records = d.template()
        d.replay_day({"A": [(31, 2), (32, 2)], "B": [(31, 1), (32, 1)]}, 30, records)
        self.assertEqual(records["inflow"]["trials"], 2)
        self.assertEqual(records["four"]["needSeveral"], 2)
        self.assertEqual(records["one"]["immediate"], 1)
        self.assertEqual(records["needSeveral"]["trials"], 1)
        for label in d.SCENES:
            d.verify_scene(label, records[label])

    def test_pinned_report_and_tamper_detection(self):
        doc = d.read()
        doc["panels"]["olist"]["inflow"]["due1"]["hit"] -= 1
        with self.assertRaises(ValueError):
            d.verify(doc)

    def test_invalid_counter(self):
        with self.assertRaises(ValueError):
            d.natural(Counter(immediate=-1))


if __name__ == "__main__":
    unittest.main()
