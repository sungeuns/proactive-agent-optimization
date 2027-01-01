"""Triplet integrity, complete acknowledgments and the wait-vs-cost decision."""

import unittest
from copy import deepcopy
from decimal import Decimal
from itertools import product

from optional import catch_network as c


def record(i, delta):
    return {
        "Interface": f"op{i}",
        "experiment": "trial",
        "protocol": "HTTPS",
        "Timestamp": f"2026-01-01 00:00:00.{delta:06d}",
        "diff": "10",
        "Status": "5685",
        "TransactionTime": f"0.{i + 1}",
    }


class Network(unittest.TestCase):
    def test_timestamp_alignment_is_separate_from_identity(self):
        rows = [record(2, 0), record(0, 10000), record(1, 4000)]
        self.assertEqual(list(c.triples(rows[::-1])), [("HTTPS", 0, (100, 200, 300))])
        for key, value in [
            ("Interface", "op1"),
            ("experiment", "elsewhere"),
            ("diff", "9.999"),
            ("protocol", "UDP"),
            ("Timestamp", "2026-01-01 00:00:00.010001"),
        ]:
            bad = deepcopy(rows)
            bad[1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                list(c.triples(bad))
        with self.assertRaises(ValueError):
            list(c.triples(rows[:-1]))

    def test_partial_and_uncertain_acknowledgments(self):
        rows = [record(0, 0), record(1, 2000), record(2, 10000)]
        rows[0]["Status"] = "4661"
        rows[1]["TransactionTime"] = ""
        self.assertEqual(list(c.triples(rows)), [("HTTPS", 1, (None, None, 300))])
        for status in ("timeout", "senderror", "failed", "5686", "5684"):
            self.assertIsNone(c.sample(rows[2] | {"Status": status}))
        for bad in ("-0.5", "0", "NaN", "Infinity"):
            with self.assertRaises(ValueError):
                c.sample(rows[2] | {"TransactionTime": bad})
        panel = c.panel([(1, (None, None, 300)), (0, (None, 100, 10))])
        self.assertEqual(panel["1000"]["timed"]["pooled"]["primary"], 6)
        self.assertEqual(panel["1000"]["all"]["pooled"]["primary"], 12)

    def test_direct_timer_matches_integer_bins(self):
        for deadline in c.DEADLINES:
            times = [None, 1]
            for q in range(1, 5):
                t = deadline * q // 4
                times.extend((t, Decimal(t) + Decimal(".00001")))
            for a, b in product(times, repeat=2):
                data = c.score({c.bins([a, b, None], deadline): 1}, [(0, 1)])
                for key, delay in (
                    ("single", None),
                    ("dual", 0),
                    ("quarter", deadline // 4),
                    ("half", deadline // 2),
                    ("three_quarters", deadline * 3 // 4),
                ):
                    early = a is not None and a <= deadline
                    send = delay is not None and (a is None or a > delay)
                    rescue = (
                        send and b is not None and b + delay <= deadline and not early
                    )
                    self.assertEqual(
                        data[key],
                        {
                            "backup": int(send),
                            "recovered": int(rescue),
                            "on_time": int(early or rescue),
                            "misses": int(not early and not rescue),
                        },
                    )

    def test_gates_require_positive_recovery(self):
        ordered = [(0, 1)]
        self.assertEqual(c.score({"111": 100}, ordered)["passed"]["10"], [])
        expected = ["quarter", "half", "three_quarters"]
        self.assertEqual(
            c.score({"111": 99, "511": 1}, ordered)["passed"]["100"], expected
        )
        self.assertEqual(c.score({"111": 98, "511": 2}, ordered)["passed"]["100"], [])
        self.assertEqual(
            c.score({"111": 90, "511": 10}, ordered)["passed"]["10"], expected
        )
        self.assertEqual(c.score({"111": 89, "511": 11}, ordered)["passed"]["10"], [])
        self.assertEqual(
            c.score({"111": 180, "511": 19, "541": 1}, ordered)["passed"]["10"],
            expected,
        )
        self.assertEqual(
            c.score({"111": 180, "511": 18, "541": 2}, ordered)["passed"]["10"], []
        )

    def test_pooled_counts_and_tampering(self):
        doc = c.read()
        for panel in doc["panels"].values():
            for deadline in ("200", "1000"):
                arms = panel[deadline]["all"]
                for metric in ("backup", "misses", "recovered", "on_time"):
                    for name in c.ARMS:
                        self.assertEqual(
                            arms["pooled"][name][metric],
                            sum(
                                pair[name][metric] for pair in arms["ordered"].values()
                            ),
                        )
        for path in (
            ("missing_times",),
            ("200", "all", "pooled", "half", "on_time"),
            ("1000", "timed", "ordered", "op0_op1", "dual", "backup"),
        ):
            bad = deepcopy(doc)
            obj = bad["panels"]["HTTPS"]
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] += 1
            with self.assertRaises(ValueError):
                c.check(bad)
