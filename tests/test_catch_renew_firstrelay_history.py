"""Public edition replay, retained positions and shared operating costs."""

from itertools import product
from unittest import TestCase

from optional import catch_renew_firstrelay_history as trial

sim, positions = trial.sim, trial.pos
data = sim.data
BASE = (data.ON, 100)
HIGH = (data.ON, 101)
OFF = (data.OFF, 300)
UNKNOWN = (data.MAYBE, 300)
FREE = (data.ON, 0)


class History(TestCase):
    def test_tombstones_and_changes(self):
        first = {"a": 0, "b": -1, "c": 1, "d": 2}
        latest = {"b": -1, "c": 0, "d": 1, "e": -1}
        edits = sim.delta(first, latest)
        self.assertEqual(edits, {"a": -2, "c": 0, "d": 1, "e": -1})
        self.assertEqual(sim.apply(first, edits), latest)
        self.assertEqual(sim.apply(latest, sim.delta(latest, first)), first)
        self.assertEqual(sim.delta(latest, latest), {})
        with self.assertRaises(ValueError):
            sim.apply(first, {"missing": data.GAP})
        with self.assertRaises(ValueError):
            sim.apply(latest, {"e": -1})

    def test_reassemble_and_reject_missing_reordered_pages(self):
        rows = {f"{i:016x}": i for i in range(201)}
        packets = sim.pages(2, "delta", 1, rows)
        self.assertEqual(len(packets), 3)
        self.assertEqual(sim.receive(packets, 2, "delta", 1), rows)
        for bad in (packets[:-1], packets[::-1], [packets[0]] * 3, []):
            with self.assertRaises(ValueError):
                sim.receive(bad, 2, "delta", 1)
        for args in [(1, "delta", 1), (2, "delta", 0), (2, "full", 1)]:
            with self.assertRaises(ValueError):
                sim.receive(packets, *args)
        self.assertEqual(len(sim.pages(1, "full", 0, {})), 1)
        self.assertEqual(len(sim.pages(1, "get", 0, {})), 0)

    def test_fixed_index_recovery_and_incorrect_anchor(self):
        before = [0, 31, None, 100, -1, 55]
        current = [0, -1, None, 100, 20, 0, 50]
        diff = positions.encode_changes(before, current)
        self.assertEqual(diff, [[2, -1, 3, 20, 1, 0], [50]])
        original = list("abcdef")
        patch = [7, "diff", 3, ["g"], diff]
        for i in (4, 5, 6):
            self.assertEqual(
                positions.unpack([i, "blank", 0, [], []], original, 3, before),
                (original, [-1] * 6),
            )
        self.assertEqual(
            positions.unpack(patch, original, 3, before), (list("abcdefg"), current)
        )
        for packet in (
            patch[:2] + [2] + patch[3:],
            patch[:3] + [["e"], diff],
            patch[:-1] + [[[0, 33], [50]]],
            patch[:-1] + [[[7, 33], [50]]],
            patch[:-1] + [[[1, 33], []]],
        ):
            with self.assertRaises(ValueError):
                positions.unpack(packet, original, 3, before)
        self.assertEqual(before, [0, 31, None, 100, -1, 55])

    def test_exhaustive_late_arrival_and_evidence(self):
        for a, b, c in product([BASE, HIGH, OFF, UNKNOWN, FREE, None], repeat=3):
            with self.subTest(a=a, b=b, c=c):
                seq = [BASE, a, b, c, BASE, BASE, BASE, BASE, BASE]
                tables = [{"neighbor": UNKNOWN}] + [
                    {} if x is None else {"item": x} for x in seq
                ]
                # One watch begins in the second edition. One other row only appears at startup.
                expected = int(HIGH in seq) + 2 * int(OFF in seq)
                normal = sim.analyze(tables)
                packed = positions.analyze(tables)
                result = normal["labels"]["100"]
                self.assertEqual(result["reasons"][expected], 1)
                self.assertEqual(sum(result["reasons"]), 1)
                self.assertEqual(result["reasons"], packed["reasons"])
                self.assertEqual(result["discovered"], 2)
                self.assertEqual(result["registered"], 1)
                self.assertEqual(normal["plates"][1]["new"]["rows"], 1)
                self.assertEqual(
                    normal["plates"][1]["watch"]["100"]["prior"]["rows"], 1
                )
                self.assertEqual(normal["plates"][-1]["new"]["rows"], 0)
                self.assertEqual(packed["plates"][-1]["keys"], 2)

    def test_empty_and_resume_not_all_products_return(self):
        first = {f"p{i}": BASE for i in range(305)}
        changed = first | {"p1": HIGH, "p2": UNKNOWN, "p3": OFF, "new": BASE}
        del changed["p5"]
        seq = [{}, first, {}, {}, changed]
        plain = sim.analyze(seq)
        packed = positions.analyze(seq)
        zero, initial, lost, still, resume = plain["plates"]
        self.assertEqual(zero["choice"]["requests"], 1)
        self.assertEqual(initial["choice"]["requests"], 4)
        self.assertEqual(lost["delta"]["requests"], 4)
        self.assertEqual(lost["choice"]["requests"], 1)
        self.assertTrue(still["reset"])
        self.assertEqual(resume["delta"]["requests"], 4)
        self.assertEqual(resume["choice"]["rows"], 5)
        self.assertEqual(resume["new"]["rows"], 1)
        self.assertEqual(packed["plates"][-1]["base"], 2)
        self.assertEqual(packed["plates"][-1]["edits"], 5)
        self.assertEqual(packed["plates"][-1]["keys"], 306)

    def test_no_peeking(self):
        prefix = [{"i": OFF}, {"a": BASE, "i": UNKNOWN}, {}, {"b": HIGH}]
        for module in (sim, positions):
            now = module.analyze(prefix)["plates"]
            future = module.analyze(prefix + [{"i": BASE, "b": OFF}, {"c": BASE}])[
                "plates"
            ]
            self.assertEqual(now, future[: len(now)])

    def test_equal_request_cost_and_break_even(self):
        self.assertTrue(
            sim.cheaper({"requests": 1, "gzip": 99}, {"requests": 2, "gzip": 80})
        )
        self.assertFalse(
            sim.cheaper({"requests": 1, "gzip": 99}, {"requests": 1, "gzip": 80})
        )
        m = trial.economics({"requests": 10, "gzip": 30}, {"requests": 9, "gzip": 31})
        self.assertEqual(m["requests"]["minimumSubscribers"], 11)
        self.assertEqual(m["requests"]["charged"]["10"]["ratio"], 1)
        self.assertIsNone(m["gzip"]["minimumSubscribers"])

    def test_restoration_charges_initial_mapping_after_state_loss(self):
        def record(n):
            return {key: {"requests": 1, "gzip": n} for key in positions.MODES}

        packets = [record(i + 1) for i in range(17)]
        for i, count in [(8, 8), (9, 17), (16, 24), (17, 41)]:
            r = trial.restore(packets[:i])["smaller"]
            self.assertEqual(r["requests"], count)
        self.assertEqual(trial.restore(packets)["smaller"]["gzip"], 153 + 36 + 136)

    def test_frozen_and_tamper(self):
        result = trial.check()
        self.assertEqual(result["sourceRows"], 4710986)
        self.assertEqual(result["positions"]["cost"]["full"]["requests"], 3032)
        self.assertEqual(result["aggregate"]["full"]["requests"], 42749)
        self.assertEqual(result["aggregate"]["newAndKnown1"]["requests"], 2738)
        g = result["groups"]["wool-1003"]
        self.assertEqual(g["interest"]["1"]["reasons"], [1947, 145, 120, 15])
        self.assertEqual(g["cost"]["newAndKnown1"]["requests"], 582)
        self.assertEqual(g["interest"]["1"]["knownAtFirstReady"]["requests"], 62)
        self.assertEqual(g["positions"]["cost"]["smaller"]["gzip"], 653574)
        before, after = trial.frozen()
        before["markets"]["wool"]["stores"]["1003"]["labels"]["1"]["reasons"][1] += 1
        with self.assertRaises(ValueError):
            trial.summarize(before, after)
        before, after = trial.frozen()
        after["markets"]["wool"]["1003"]["plates"][1]["base"] = 0
        with self.assertRaises(ValueError):
            trial.summarize(before, after)
