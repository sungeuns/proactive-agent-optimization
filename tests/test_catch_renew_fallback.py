"""Independent schedule oracle. No catalogue, clock, network or production helpers."""

import itertools
import unittest

from optional import catch_renew_fallback as fallback

METHODS = ("periodic", "signal", "hybrid", "unbounded")


def reference(values, horizon, period, phase, delays, method):
    """Enumerate qualifying dates by regular-price interval, then assign whole slots."""
    end = values.index(0) if 0 in values else len(values)
    normals = [i for i in range(1, end) if values[i] < 0]
    evidence = {}
    messages = []
    for proof, stop in zip(normals, normals[1:] + [end]):
        dates = [d for d in range(proof + 1, stop) if values[d] < -values[proof]]
        evidence.update(dict.fromkeys(dates, proof))
        if dates:
            messages.append((dates[0], proof))

    inbox = {}
    for (issued, proof), delay in zip(messages, itertools.cycle(delays)):
        if delay is not None and issued + delay < end:
            # In increasing issue order a later assignment wins any arrival tie.
            inbox[issued + delay] = (issued, proof)

    slots = range(phase, horizon + 1, period)
    if method == "signal":
        visits = sorted(inbox)[: len(slots)]
        selected = tuple(t for t in visits if evidence.get(t) == inbox[t][1])
        return tuple(visits), (), selected

    checks, moved, selected = [], [], []
    last = 0
    for due in slots:
        when = due
        if method != "periodic":
            # A reservation owns the entire interval ending on its original due
            # date. Even a very early visit cannot make the next slot available.
            candidates = (
                t
                for t, (issued, proof) in inbox.items()
                if due - period < t < due
                and proof > last
                and (method == "unbounded" or t - issued <= 2)
            )
            when = min(candidates, default=due)
        if when >= end:
            break
        checks.append(when)
        if when < due:
            moved.append(when)
        if evidence.get(when, 0) > last:
            last = evidence[when]
            selected.append(when)
    return tuple(checks), tuple(moved), tuple(selected)


class HandChecked(unittest.TestCase):
    def test_one_gain_and_one_loss_can_belong_to_a_single_watch(self):
        # Synthetic intervals. The check pulled into the first interval uses
        # the only slot that would otherwise have caught the second interval.
        args = ((5, -8, 4, 4, -9, 3, 3, -8, 0), 8, 7, 6, (1, 4, None, 0))
        regular = fallback.simulate(*args, "periodic")
        hybrid = fallback.simulate(*args, "hybrid")
        self.assertEqual(regular, ((6,), (), (6,)))
        self.assertEqual(hybrid, ((3,), (3,), (3,)))
        self.assertEqual(len(regular[2]), len(hybrid[2]))
        self.assertTrue(set(regular[2]).isdisjoint(hybrid[2]))

    def test_latest_normal_strict_inequality_and_unfinished_final_discount(self):
        # Not below the most recent normal until plate 5. Do not discard the
        # final unclosed episode when deciding which checks to issue.
        path = (4, -10, -6, 8, 6, 5, -8, 7)
        self.assertEqual(
            fallback.simulate(path, 7, 3, 1, (0,), "signal"),
            ((5, 7), (), (5, 7)),
        )
        self.assertEqual(
            fallback.simulate(path, 7, 3, 1, (0,), "hybrid"),
            ((1, 4, 5), (5,), (5,)),
        )

    def test_one_move_per_original_slot_and_no_spending_after_last_due(self):
        path = (3, -9, 5, -10, 4, 3, 2, -8, 5, 4, 3)
        expected = {
            "periodic": ((4, 8), (), (4, 8)),
            "hybrid": ((2, 8), (2,), (2, 8)),
            "unbounded": ((2, 8), (2,), (2, 8)),
            "signal": ((2, 4), (), (2, 4)),
        }
        for method, trace in expected.items():
            self.assertEqual(fallback.simulate(path, 10, 4, 4, (0,), method), trace)
        for method in METHODS:
            self.assertEqual(
                fallback.simulate(path[:4], 3, 4, 4, (0,), method), ((), (), ())
            )

    def test_two_plate_age_inclusive_and_unbounded_control(self):
        path = (4, -10, 5, 5, 5, 5, 5, -12)
        self.assertEqual(
            fallback.simulate(path, 7, 7, 7, (2,), "hybrid"), ((4,), (4,), (4,))
        )
        self.assertEqual(
            fallback.simulate(path, 7, 7, 7, (3,), "hybrid"), ((7,), (), ())
        )
        self.assertEqual(
            fallback.simulate(path, 7, 7, 7, (3,), "unbounded"), ((5,), (5,), (5,))
        )

    def test_old_signal_can_trigger_a_hybrid_check_of_a_newer_proof(self):
        path = (4, -10, 5, -9, 6, 6, 6)
        # Proof 1 arrives at 4. The public evidence now says proof 3.
        args = (path, 6, 3, 3, (2, None))
        self.assertEqual(fallback.simulate(*args, "signal"), ((4,), (), ()))
        self.assertEqual(fallback.simulate(*args, "hybrid"), ((3, 4), (4,), (4,)))

    def test_newest_message_wins_collision_and_stale_checks_can_consume_budget(self):
        path = (4, -10, 4, -9, 6, 6, 6, -8, 5)
        args = (path, 8, 4, 4)
        self.assertEqual(
            fallback.simulate(*args, (2, 0, 0), "signal"), ((4, 8), (), (4, 8))
        )
        # With the delayed older message arriving at 6, signal spends its
        # second check there. Hybrid already selected proof 3 and waits for 8.
        self.assertEqual(
            fallback.simulate(*args, (4, 0, 0), "signal"), ((4, 6), (), (4,))
        )
        for mode in ("hybrid", "unbounded"):
            self.assertEqual(
                fallback.simulate(*args, (4, 0, 0), mode), ((4, 8), (), (4, 8))
            )

    def test_late_arrival_of_already_selected_proof_cannot_advance_next_slot(self):
        path = (5, -10, 4, 4, -8, 5, 5, -7, 4, 4, 4)
        self.assertEqual(
            fallback.simulate(path, 10, 3, 3, (2, 1, 0), "hybrid"),
            ((3, 6, 8), (8,), (3, 6, 8)),
        )

    def test_gap_cannot_cancel_an_earlier_move_retroactively(self):
        path = (3, -9, 4, 0)
        for mode in ("signal", "hybrid", "unbounded"):
            self.assertEqual(
                fallback.simulate(path, 7, 7, 7, (0,), mode),
                ((2,), () if mode == "signal" else (2,), (2,)),
            )
            self.assertEqual(fallback.simulate(path, 7, 7, 7, (1,), mode), ((), (), ()))
        self.assertEqual(
            fallback.simulate(path, 7, 7, 7, (0,), "periodic"), ((), (), ())
        )


class ShortTraceOracle(unittest.TestCase):
    def test_all_short_price_paths_with_and_without_a_gap(self):
        # 243 paths × 2 endings × 9 reservations × 4 delay cycles × 4 rules.
        delays = ((0,), (2, 0), (None, 1, 4), (3, 1, None, 0))
        for prices in itertools.product((-10, 6, 11), repeat=5):
            observed = (5, *prices)
            for values, horizon in ((observed, 5), (observed + (0,), 9)):
                for period in (2, 3, 4):
                    for phase in range(1, period + 1):
                        for cycle, method in itertools.product(delays, METHODS):
                            args = (values, horizon, period, phase, cycle, method)
                            expected = reference(*args)
                            actual = fallback.simulate(*args)
                            if actual != expected:
                                self.fail(f"{args}: got {actual}, expected {expected}")

    def test_longer_periods_all_offsets_and_mixed_fault_rotations(self):
        observed = (4,) + (-12, 6, 13, 5, -11, 4, 3, -8, 5, 6) * 4
        faults = (0, 1, 4, None)
        for period in (7, 14):
            for phase in range(1, period + 1):
                fixed = fallback.simulate(
                    observed, 40, period, phase, (None,), "periodic"
                )
                for delay in (None, 3, 4):
                    self.assertEqual(
                        fallback.simulate(
                            observed, 40, period, phase, (delay,), "hybrid"
                        ),
                        fixed,
                    )
                for start in range(4):
                    cycle = faults[start:] + faults[:start]
                    for mode in METHODS:
                        args = (observed, 40, period, phase, cycle, mode)
                        checks, moved, chosen = fallback.simulate(*args)
                        self.assertEqual((checks, moved, chosen), reference(*args))
                        self.assertTrue(set(chosen) <= set(checks))
                        self.assertTrue(set(moved) <= set(checks))
                        self.assertLessEqual(len(checks), len(fixed[0]))
                        # With the same known horizon the later end of a path
                        # cannot affect decisions through the observed prefix.
                        for cut in (3, 11, 22):
                            prefix = observed[:cut] + (0,)
                            self.assertEqual(
                                fallback.simulate(
                                    prefix, 40, period, phase, cycle, mode
                                ),
                                tuple(
                                    tuple(i for i in seq if i < cut)
                                    for seq in (checks, moved, chosen)
                                ),
                            )


class FrozenEvidence(unittest.TestCase):
    def test_pinned_record_retains_losses_and_isolates_the_earlier_period(self):
        doc = fallback.verify()
        self.assertEqual(len(doc["schedule"]), 36)
        earlier = doc["groups"]["earlier"]["7"]
        mixed = earlier["cases"]["mixed"]
        hybrid = mixed["hybrid"]
        self.assertEqual((hybrid["gain"], hybrid["loss"]), (21576, 1))
        self.assertEqual(hybrid["hit"] - mixed["periodic"]["hit"], 21575)
        self.assertGreater(hybrid["checks"], mixed["periodic"]["checks"])
        self.assertLessEqual(hybrid["checks"], 4 * earlier["allocated"])
