"""Check the public high-price filter, quote trigger and subscription costs independently."""

import hashlib
import itertools
import json
import unittest
from collections import Counter

from optional import relay_cost as c

BASE_DIGEST = "d840f9c2910f27eff945e638af18a0e5271f8a77e52f8d6339a46e390b5cae2b"
FINAL_DIGEST = "fd438f592a704674c6bf2fb7adea5e36581154858384e9934245425703793b21"


def frame(prices):
    return c.history([{4: ({3: p} if p else {})} for p in prices], {4: (3,)})


def run_trace(frames, mode):
    return c.replay(frames, c.labels(frames), [[(4, 3)]], mode)


class RelayEconomics(unittest.TestCase):
    def test_primary_preserved(self):
        raw = c.RESULT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), FINAL_DIGEST)
        data = c.audit(json.loads(raw))
        for panel in data["sources"]:
            for group in data[panel]["comparisons"].values():
                group["methods"].pop("peak")
                group["methods"].pop("adjacent")
        self.assertEqual(hashlib.sha256(c.pack(data)).hexdigest(), BASE_DIGEST)

    def test_equal_registration_pairs(self):
        offers = {s: {i: 100 for i in range(10)} for s in range(18)}
        offers[20] = {1: 100}
        sample = c.assign(offers)
        self.assertEqual(len(sample), 16)
        pairs = {(s, i) for s, items in sample.items() for i in items}
        self.assertEqual(len(pairs), 128)
        for shape in c.SHAPES:
            groups = c.portfolios(sample, shape)
            self.assertEqual(Counter(p for g in groups for p in g), Counter(pairs))
            for g in groups:
                self.assertEqual(len(g), 1 if shape == "one" else 8)
                self.assertEqual(len({s for s, _ in g}), 8 if shape == "spread" else 1)

    def test_all_late_joins(self):
        valid = Counter()
        for trail in itertools.product((0, 80, 85, 90, 95, 100), repeat=5):
            charts = frame(trail)
            for join, anchor in enumerate(trail):
                if not anchor:
                    continue
                for pct in (10, 15, 20):
                    first = next(
                        (
                            t
                            for t in range(join + 1, len(trail))
                            if 0 < trail[t] * 100 <= (100 - pct) * anchor
                        ),
                        None,
                    )
                    if first is not None:
                        valid[pct] += 1
                        self.assertIn(3, charts[first][1][4][3]["peak"][1])
        self.assertEqual(valid, {10: 8902, 15: 4933, 20: 1829})
        self.assertNotIn(3, frame([100, 95])[1][1][4][3]["peak"][1])

    def test_gap_and_gradual(self):
        for values in ([100, 95, 90], [100, 0, 90]):
            frames = frame(values)
            self.assertEqual(run_trace(frames, "adjacent")["missed"], 1)
            self.assertEqual(run_trace(frames, "peak")["timely"], 1)
        self.assertEqual(run_trace(frame([100, 95, 0]), "peak")["quotes"], 0)

    def test_independent_loss_schedule(self):
        # Shop 4 loses its first event. Nothing is published for an unchanged price.
        frames = frame([100, 89, 89, 89, 89])
        self.assertEqual(run_trace(frames, "silent")["missed"], 1)
        self.assertEqual(run_trace(frames, "rescue4")["later"], 1)
        self.assertEqual(run_trace(frames, "prices")["timely"], 1)
        frames = frame([100, 89, 100, 100, 100])
        self.assertEqual(run_trace(frames, "rescue4")["missed"], 1)

    def test_wire_accounting_and_quiet_time(self):
        frames = frame([100, 100, 99, 90, 89])
        prices = run_trace(frames, "prices")
        self.assertEqual(
            prices["event_bytes"],
            len(b"id:2\ndata:[[3,99]]\n\nid:3\ndata:[[3,90]]\n\n"),
        )
        self.assertEqual(prices["reply"], len(b"[[4,3,100]]"))
        self.assertEqual(
            (prices["streams"], prices["periods"], prices["quotes"]), (1, 3, 1)
        )
        r, body, pings = c.cost(prices, 60, buyers=8, registration=1)
        self.assertEqual(r, 18)
        self.assertEqual(
            body, prices["event_bytes"] + prices["reply"] + 18 * 192 + 16 * 512
        )
        self.assertEqual(pings - body, 3 * 4 * 3)
        self.assertEqual(c.cost(run_trace(frames, "lookup"), 60, buyers=8)[0], 12)
        self.assertEqual(c.cost(run_trace(frames, "quote"), 60, buyers=8)[0], 18)
        self.assertEqual(c.cost(run_trace(frames, "store"), 60, buyers=8)[0], 12)

    def test_conclusions_from_public_data(self):
        data = json.loads(c.RESULT.read_bytes())
        for k, eligible, adjacent in [
            ("appliances", 72, 38),
            ("2025-10", 3071, 2431),
            ("2026-10", 3126, 2627),
        ]:
            for shape in c.SHAPES:
                m = data[k]["comparisons"][shape]["methods"]
                self.assertEqual(m["peak"]["timely"], eligible)
                self.assertEqual(m["adjacent"]["timely"], adjacent)
                self.assertLess(m["peak"]["event_bytes"], m["prices"]["event_bytes"])
                self.assertLess(m["rescue4"]["missed"], m["silent"]["missed"])
                self.assertGreater(
                    c.cost(m["peak"], data[k]["seconds"])[2],
                    c.cost(m["store"], data[k]["seconds"])[2],
                )
        methods = data["appliances"]["comparisons"]["same"]["methods"]
        self.assertEqual(c.cost(methods["peak"], 21600), (200, 114028, 29973868))
        self.assertEqual(c.break_even(methods["store"], methods["peak"], 21600), 292)
        methods["peak"]["timely"] -= 1
        with self.assertRaises(ValueError):
            c.audit(data)
