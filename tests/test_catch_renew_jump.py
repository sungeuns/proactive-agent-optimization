"""Independent catalogue oracle, interruptions, replay, and cold cost accounting."""

import unittest
from copy import deepcopy
from itertools import pairwise, product

from optional import catch_renew_jump as jump

wire = jump.wire
MARKET = wire.tag(b"same store, ordered dictionary")


def witness(history):
    """Look backwards until the last normal price or the first gap."""
    if history[-1] > 0:
        for i in range(len(history) - 2, -1, -1):
            if history[i] == 0:
                break
            if history[i] < 0:
                return (i + 1, -history[i])
    return (0, 0)


def example():
    panels = [
        {"a": 100, "b": -100, "c": -200, "d": 200},
        {"a": -150, "b": -100, "c": 150, "d": 200},
        {"a": 100, "b": 70, "d": -180},
        {"a": 100, "b": 70, "c": 150, "d": 120},
    ]
    return wire.states(panels, list("abcd"), MARKET)


def send(prices):
    first, last = prices[0], prices[-1]
    steps = [wire.step(a, b) for a, b in pairwise(prices)]
    data, counts = wire.payloads(first, last, steps)
    messages = [
        wire.packet(k, first, last, body)
        for k, body in zip(wire.KINDS, data, strict=True)
    ]
    return messages, counts


class Catalogue(unittest.TestCase):
    def test_all_four_plate_patterns_include_gaps_and_price_moves(self):
        histories = list(product([0, -100, -200, 90, 120], repeat=4))
        keys = range(len(histories))
        panels = [{k: h[i] for k, h in enumerate(histories) if h[i]} for i in range(4)]
        prices = wire.states(panels, keys, MARKET)
        for i, state in enumerate(prices):
            self.assertEqual(state.proof, tuple(witness(h[: i + 1]) for h in histories))
        for first in range(3):
            for last in range(first + 1, 4):
                packets, ops = send(prices[first : last + 1])
                if first + 1 == last:
                    self.assertEqual(ops[1:], [0, 0, 0])
                for k, packet in enumerate(packets):
                    values, proof = wire.restore(packet, prices[first])
                    self.assertEqual(values, prices[last].values)
                    self.assertEqual(proof, prices[last].proof if k >= 2 else None)

    def test_identical_endpoints_need_hidden_witness_edits(self):
        prices = example()[:3]
        messages, _ = send(prices)
        result = wire.restore(messages[4], prices[0])
        self.assertEqual(result[1][0], (2, 150))
        self.assertEqual(result[1][1], (2, 100))
        self.assertEqual(wire.restore(messages[1], prices[0])[0][0], 100)
        self.assertIsNone(wire.restore(messages[1], prices[0])[1])
        self.assertEqual(jump.observed(prices), [1, 0, 1, 1, 1, 0, 0, 0, 0])

    def test_missing_observation_resets_even_for_same_visible_price(self):
        prices = example()[1:]
        self.assertEqual(prices[0].proof[2], (1, 200))
        packets, ops = send(prices)
        self.assertEqual(ops[2], 1)
        self.assertEqual(wire.restore(packets[4], prices[0])[1][2], wire.EMPTY)
        self.assertEqual(jump.observed(prices)[:4], [2, 1, 1, 1])

    def test_stale_baseline_modified_market_and_truncation_rejected(self):
        states = example()
        packets, _ = send(states)
        first = states[0]
        other = wire.State(
            first.tick, first.values, first.proof, wire.tag(b"wrong market")
        )
        for k, p in enumerate(packets):
            with self.subTest(k=k):
                with self.assertRaises(ValueError):
                    wire.restore(p, other)
                with self.assertRaises(ValueError):
                    wire.restore(p[:-1], first)
                with self.assertRaises(ValueError):
                    wire.restore(p[:29] + bytes([p[29] ^ 1]) + p[30:], first)
                if k not in (0, 2):
                    with self.assertRaises(ValueError):
                        wire.restore(p, states[1])

    def test_incorrect_same_price_witness_cache_rejected(self):
        states = example()[1:]
        packets, _ = send(states)
        base = states[0]
        missing = wire.State(
            base.tick, base.values, (wire.EMPTY,) * len(base.values), base.market
        )
        self.assertNotEqual(base.proof, missing.proof)
        for k in (3, 4, 5):
            with self.assertRaises(ValueError):
                wire.restore(packets[k], missing)
        self.assertEqual(wire.restore(packets[2], missing)[1], states[-1].proof)

    def test_varint_limits_and_trailing_bytes(self):
        for data in (b"", b"\x80", b"\x80\x00", b"\xff" * 6):
            with self.assertRaises(ValueError):
                wire.Reader(data).uint()
        for value in (0, 1, 127, 128, 129, 100000, 2**31 - 1):
            buf = bytearray()
            wire.put(buf, value)
            self.assertEqual(wire.Reader(buf).uint(), value)
        p = example()
        packets, _ = send(p)
        for raw in packets:
            with self.assertRaises(ValueError):
                wire.restore(raw + b"\x01", p[0])


class Archived(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trial = jump.verify()

    def test_windows_and_consecutive_no_overhead(self):
        self.assertEqual(sum(g["plates"] for g in self.trial["groups"].values()), 86)
        for g in self.trial["groups"].values():
            for key, rows in g["windows"].items():
                self.assertEqual(len(rows), max(0, g["plates"] - int(key)))
            self.assertEqual(g["summary"]["1"]["operations"]["patch_bytes"], 0)
            for r in g["windows"]["1"]:
                self.assertEqual(r["sizes"][1][0], r["sizes"][4][0])
                self.assertEqual(r["operations"][1:], [0, 0, 0])

    def test_independent_cost_accounting(self):
        for group in self.trial["groups"].values():
            for key, rows in group["windows"].items():
                if not rows:
                    self.assertEqual(group["summary"][key]["bytes"], {})
                    continue
                for c, codec in enumerate(wire.CODECS):
                    summary = group["summary"][key]["bytes"][codec]
                    setup = len(rows) * group["dictionary"][c] + sum(
                        group["snapshot"][i][1][c] for i in range(len(rows))
                    )
                    self.assertEqual(summary["setup"], setup)
                    self.assertEqual(
                        summary["previous"],
                        sum(min(v[c] for v in r["sizes"][2:4]) for r in rows),
                    )
                    self.assertEqual(
                        summary["best"],
                        sum(min(v[c] for v in r["sizes"][2:]) for r in rows),
                    )
                    self.assertEqual(
                        summary["current"],
                        sum(min(v[c] for v in r["sizes"][:2]) for r in rows),
                    )
                    self.assertEqual(summary["cold_best"], setup + summary["best"])
                    self.assertEqual(
                        summary["best_plus_512"], len(rows) * 512 + summary["best"]
                    )

    def test_mutated_results_rejected(self):
        for field in ("status", "operations", "sizes", "summary"):
            copy = deepcopy(self.trial)
            group = copy["groups"]["earlier"]
            r = group["windows"]["7"][0]
            if field == "sizes":
                r[field][4][0] += 1
            elif field == "summary":
                group[field]["7"]["bytes"]["br"]["previous"] += 1
            else:
                r[field][0] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                jump.validate(copy)


class Ambiguity(unittest.TestCase):
    def test_same_sku_and_both_prices_can_disagree(self):
        from optional import catch_renew_jump_ambiguity as more

        panels = [{"x": p} for p in (10, -20, 10, 10, 10)]
        result = more.matched(panels, [0, 1, 2, 3, 4], 2)
        self.assertEqual(
            result["price"],
            {
                "keys": 1,
                "rows": 2,
                "eligible": 1,
                "conflicting_keys": 1,
                "minimum_errors": 1,
                "lost_if_no_outside": 1,
                "outside_if_no_loss": 1,
            },
        )
        self.assertEqual(result["weekday"]["minimum_errors"], 0)
        tied = more.matched(panels, [0] * 5, 2)
        self.assertEqual(tied["price"], tied["weekday"])

    def test_gaps_and_zero_opportunity_windows_are_not_labels(self):
        from optional import catch_renew_jump_ambiguity as more

        result = more.matched([{"x": 10}, {}, {"x": 10}], [0, 1, 2], 2)
        self.assertEqual(result["price"]["rows"], 0)

    def test_every_count_matches_primary_evidence(self):
        from optional import catch_renew_jump_ambiguity as more

        record = more.verify()
        self.assertEqual(len(record["groups"]), 4)
        for group in record["groups"].values():
            for criterion in group.values():
                for key in (
                    "minimum_errors",
                    "lost_if_no_outside",
                    "outside_if_no_loss",
                ):
                    self.assertLessEqual(
                        criterion["weekday"][key], criterion["price"][key]
                    )
