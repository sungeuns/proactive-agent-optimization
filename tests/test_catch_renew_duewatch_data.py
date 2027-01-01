"""Independent checks for wake counting, timing, and the optimistic lower bound."""

import unittest
from itertools import combinations, product

from optional import catch_renew_duewatch_data as d


def opens(t, start=0, stop=50):
    return d.Watch(start, stop, 4, [(start, ((t, 1),)), (t, ())], None, "inflow", t, t)


def minimum(spans, fixed):
    slots = sorted({t for s in spans for t in s} - fixed)
    for n in range(len(slots) + 1):
        for choices in combinations(slots, n):
            chosen = set(choices) | fixed
            if all(chosen & s for s in spans):
                return len(chosen)
    raise AssertionError


class WakeCost(unittest.TestCase):
    def test_bound_by_brute_force_including_required_registrations(self):
        for times in product(range(1, 6), repeat=3):
            watches = [opens(t, stop=8) for t in times]
            for max_wait in (0, 1, 4, None):
                spans = [
                    set(range(t, 8 if max_wait is None else min(t + max_wait + 1, 8)))
                    for t in times
                ]
                for fixed in (set(), {0, 2, 4}):
                    self.assertEqual(
                        d.floor(watches, max_wait, sorted(fixed)), minimum(spans, fixed)
                    )

    def test_coincident_timers_do_not_reduce_product_checks(self):
        r = d.device([opens(11), opens(11), opens(11)])
        for policy in ("exact", "known4", "slot2", "slack4"):
            self.assertEqual(r[policy]["rounds"], 1)
            self.assertEqual(r[policy]["checks"], 3)
            self.assertEqual(r[policy]["wakes"], 2)

    def test_wait_for_a_known_partner_only(self):
        groups = d.device([opens(11), opens(14)])
        self.assertEqual(groups["known4"]["rounds"], 1)
        self.assertEqual(groups["known4"]["delay"], 3)
        self.assertEqual(groups["known1"]["rounds"], 2)
        self.assertEqual(groups["known1"]["delay"], 0)
        unseen = d.device([opens(11), opens(14, start=12)])
        self.assertEqual(unseen["known4"]["rounds"], 2)
        self.assertEqual(unseen["known4"]["delay"], 0)

    def test_peer_rescheduled_to_an_earlier_time(self):
        # A change preempts the later timer, while the earlier timer is already due.
        changed = d.Watch(0, 50, 4, [(0, ((14, 1),)), (13, ())], 13, "cancel", 13, 14)
        watches = [opens(11), changed]
        row = d.device(watches)["known4"]
        self.assertEqual((row["signals"], row["rounds"], row["checks"]), (1, 1, 2))
        self.assertEqual((row["delay"], row["quick"]), (2, 2))

    def test_join_while_already_waiting(self):
        r = d.device([opens(11), opens(22, start=12)])
        self.assertEqual(r["ride4"]["checks"], 2)
        self.assertEqual(r["ride4"]["rounds"], 2)
        self.assertEqual(r["ride4"]["wakes"], 3)
        self.assertEqual(r["ride4"]["withJoin"], 1)
        self.assertEqual(r["slack4"]["wakes"], 4)
        self.assertEqual(r["totalFloor"], 3)

    def test_rolling_over_the_deadline_and_a_lost_window(self):
        w = opens(21, stop=23)
        clock = d.device([w])
        self.assertEqual(clock["slot30"]["hit"], 0)
        self.assertEqual(clock["guard30"]["delay"], 1)
        brief = d.Watch(
            0,
            23,
            4,
            [(0, ((11, 1),)), (11, ()), (12, ((60, 1),))],
            None,
            "inflow",
            11,
            11,
        )
        r = d.device([brief, opens(12)])
        self.assertEqual(r["exact"]["hit"], 2)
        self.assertEqual(r["known1"]["hit"], 1)
        self.assertEqual(r["known1"]["checks"], 2)
        self.assertEqual(r["quickFloor"], 1)

    def test_exact_matches_previous_single_item_baseline(self):
        for action, forecast, add, want in product(
            ("inflow", "cancel", "extend"), (1, 2, 5), (0, 1, 3), (3, 4)
        ):
            initial = ((40 + forecast, 1), (49, 1))
            entries = [(42, add)] if add else []
            w = d.prepare(40, initial, entries, 9, want, action)
            trace = d.base.trajectory(40, initial, entries, 9, action)
            prior = d.base.compare(trace, want, w.stop)
            out = d.device([w])
            self.assertEqual(out["exact"]["checks"], prior["signal"]["checks"])
            self.assertEqual(out["silent"]["checks"], prior["due1"]["checks"])
            self.assertEqual(out["silent"]["hit"], prior["due1"]["hit"])
            self.assertEqual(out["exact"]["hit"], prior["possible"])
            d.verify_group(out, "solo")

    def test_mixed_changes_and_multiple_future_arrivals(self):
        for delay, qty, mode in product(
            range(1, 7), range(1, 5), ("extend", "cancel", "inflow")
        ):
            watches = [
                d.prepare(40, ((40 + delay, 1), (49, 1)), [(42, qty)], 9, 3, mode),
                d.prepare(41, ((47, 1), (50, 2)), [(46, 2)], 9, 4, "cancel"),
                d.prepare(42, ((45, 1), (51, 1)), [(48, 1)], 9, 3, "extend"),
            ]
            row = d.device(watches)
            d.verify_group(row, "four")
            self.assertEqual(row, d.device(list(reversed(watches))))

    def test_admit_one_only_in_broad_control(self):
        events = [(12, 1), (40, 2)]
        self.assertEqual(d.first_hold(events, 10), (12, ((22, 1),)))
        self.assertIsNone(d.base.anchor(events, 10))
        self.assertIsNone(d.first_hold([(12, 5)], 10))

    def test_synthetic_tenfold_claim_depends_on_lateness(self):
        # All watches are registered together. A different product becomes
        # available every second for 64 seconds and all stay available.
        row = d.device([opens(t, stop=100) for t in range(1, 65)])
        self.assertEqual(row["quickFloor"], 13)
        for mode, rounds, quick in (
            ("exact", 64, 64),
            ("slot30", 3, 10),
            ("known4", 13, 64),
        ):
            result = row[mode]
            self.assertEqual(result["hit"], 64)
            self.assertEqual(result["checks"], 64)
            self.assertEqual(result["quick"], quick)
            self.assertEqual(result["rounds"], rounds)
            self.assertEqual(result["wakes"], rounds + 1)

    def test_aggregate_has_no_double_counting(self):
        watches = [opens(10 + i, stop=90) for i in range(65)]
        groups = d.aggregate(watches)
        self.assertEqual(groups["four"]["devices"], 17)
        self.assertEqual(groups["sixtyFour"]["devices"], 2)
        for k, g in groups.items():
            self.assertEqual(g["joined"], 65)
            d.verify_group(g, k)


class Artifact(unittest.TestCase):
    def test_empirical_upper_bounds_for_all_replays(self):
        doc = d.read()
        groups = [
            row
            for store in doc["panels"].values()
            for scenario in store["groups"].values()
            for row in scenario.values()
        ]
        self.assertEqual(len(groups), 60)
        for row in groups:
            exact = row["exact"]
            self.assertLess(exact["rounds"] * 100, row["quickFloor"] * 166)
            self.assertLess(exact["rounds"] * 100, row["anyFloor"] * 319)
            self.assertLess(exact["wakes"] * 100, row["totalFloor"] * 141)

    def test_pinned_report_and_tampering(self):
        doc = d.read()
        case = doc["panels"]["olist"]["groups"]["mixed"]["four"]
        case["exact"]["wakes"] += 1
        with self.assertRaises(ValueError):
            d.verify(doc)


if __name__ == "__main__":
    unittest.main()
