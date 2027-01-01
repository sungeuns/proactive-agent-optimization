"""A seller publishes identical amounts to independently budgeted watches."""

import itertools
import json
import unittest
from unittest.mock import Mock

from optional import lantern_bell_witness as w


def stream(values, mode="two"):
    p = w.Publisher("shop", mode)
    return [p.publish(i, {"A": [x, 0]} if x else {}) for i, x in enumerate(values, 1)]


def reader(budget=10):
    return w.Watch("shop", {"A": budget})


def current(body):
    items = json.loads(body)["items"]
    data = json.dumps({"v": 1, "items": items}, separators=(",", ":")).encode()
    return data, w.agent.etag(data)


class Evidence(unittest.TestCase):
    def test_no_crossing_when_expired(self):
        for mode in w.MODES:
            views = stream([16, 8, 15], mode)
            r = reader()
            self.assertEqual(r.observe(views[0], 1), [])
            self.assertEqual(r.observe(views[2], 3), [])

    def test_multiple_private_budgets(self):
        views = stream([8, 15, 8])
        for budget, expected in [(7, []), (8, ["A"]), (10, ["A"]), (15, [])]:
            r = reader(budget)
            self.assertEqual(r.observe(views[0], 1), [])
            self.assertEqual(r.observe(views[2], 3), expected)

    def test_gap_limits(self):
        out = w.counterexamples()
        self.assertEqual(
            {
                k: [m for m, picks in v["candidates"].items() if picks]
                for k, v in out.items()
            },
            {
                "unchanged_tail": ["carry", "two"],
                "deeper_cut": ["two"],
                "longer": [],
                "expired": [],
                "unknown": [],
            },
        )

    def test_withdrawn_and_missing(self):
        a, b, c = stream([11, None, 8])
        r = reader()
        self.assertEqual(
            [r.observe(x, t) for t, x in enumerate((a, b, c), 1)], [[], [], []]
        )
        r = reader()
        r.observe(a, 1)
        with self.assertRaises(ValueError):
            r.withdraw("a")
        r.withdraw("A")
        self.assertEqual(r.observe(c, 3), [])

    def test_missing_is_not_an_exit(self):
        r = reader()
        a, b, c = stream([8, None, 8])
        r.observe(a, 1)
        self.assertEqual(r.observe(b, 2), [])
        self.assertEqual(r.unknown, ["A"])
        self.assertEqual(r.observe(c, 3), [])
        self.assertEqual(r.unknown, [])

    def test_contradictory_intermediate(self):
        views = stream([8, 15, 15, 8])
        r = reader()
        r.observe(views[1], 2)
        changed = json.loads(views[3])
        changed["prior"]["A"][-1][1] = 20
        with self.assertRaises(ValueError):
            r.observe(w.encode(changed), 4)
        self.assertEqual(r.rev, 2)

    def test_out_of_order(self):
        seller = w.Publisher("shop", "two")
        a = seller.publish(1, {"A": [15, 0]})
        for seq in (1, 0, 3, True):
            with self.assertRaises(ValueError):
                seller.publish(seq, {"A": [1, 1]})
        r = reader()
        r.observe(a, 1)
        for seq in (1, 2, True):
            with self.assertRaises(ValueError):
                r.observe(a, seq)
        self.assertEqual(r.rev, 1)

    def test_malformed_prior(self):
        a, _, c = stream([8, 15, 8])
        r = reader()
        r.observe(a, 1)
        obj = json.loads(c)
        for entries in (
            [[3, 14, 0]],
            [[1, 12, 0]],
            [[2, 15, 0], [1, 8, 0]],
            [[2, 15, 0], [2, 8, 0]],
            [[True, 15, 0]],
            [[2, 8, 0]],
            [[2, 0, 0]],
            [[2, 15, -1]],
            [],
        ):
            with self.assertRaises(ValueError):
                r.observe(w.encode({**obj, "prior": {"A": entries}}), 3)
        self.assertEqual(r.observe(c, 3), ["A"])

    def test_stale_same_event(self):
        a, _, c, d = stream([8, 15, 8, 8])
        r = reader()
        r.observe(a, 1)
        self.assertEqual(r.observe(c, 3), ["A"])
        self.assertEqual(r.observe(d, 4), [])

    def test_lookup_only_when_needed(self):
        a, b, _, d = stream([8, 8, 8, 8])
        r = reader()
        seek = Mock(return_value=d)
        r.poll(*current(a), 1, seek)
        r.poll(*current(b), 2, seek)
        seek.assert_not_called()
        self.assertEqual(r.poll(*current(d), 4, seek), [])
        seek.assert_called_once_with()

    def test_delayed_secondary(self):
        a, b, c = stream([8, 15, 8])
        r = reader()
        r.observe(a, 1)
        for invalid in (b, stream([8, 15, 7])[2], b"", c.replace(b"shop", b"fake")):
            with self.assertRaises(ValueError):
                r.poll(*current(c), 3, Mock(return_value=invalid))
            self.assertEqual(r.rev, 1)
        self.assertEqual(r.poll(*current(c), 3, Mock(return_value=c)), ["A"])

    def test_exhaustive_bound(self):
        # Four dates suffice to test whether two prior changes retain the last exit.
        for values in itertools.product((8, 9, 15), repeat=4):
            actual = values[-1] <= 10 and max(values[:-1]) > 10
            results = []
            for mode in w.MODES:
                messages = stream(values, mode)
                r = reader()
                r.observe(messages[0], 1)
                results.append(bool(r.observe(messages[-1], 4)))
            self.assertTrue(not any(results) or actual)
            self.assertEqual(results, sorted(results))
            self.assertEqual(results[-1], actual)

    def test_observed(self):
        doc = w.verify()
        self.assertEqual(len(doc["windows"]), 756)
        c = doc["totals"]["all"]
        self.assertEqual(c["current"]["candidates"], 4930)
        self.assertEqual(c["prior"]["candidates"], 5004)
        self.assertEqual(c["on_demand"]["candidates"], 5004)
        self.assertEqual(c["on_demand"]["extra"], 74)
        self.assertEqual(c["legacy"]["not_modified"], c["on_demand"]["not_modified"])
        self.assertLess(c["on_demand"]["gzip"], c["prior"]["gzip"])


if __name__ == "__main__":
    unittest.main()
