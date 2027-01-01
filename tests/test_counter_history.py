import copy
import json
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from optional import counter_history as c


def cell(values, cap=1100):
    row = Counter()
    c.observe(row, [{1: p} for p in values], 1, cap, range(len(values)))
    return row


class CounterHistoryTest(unittest.TestCase):
    def test_positive_cart_is_not_saved(self):
        a = cell([750, 750], 1100)
        self.assertEqual(a["hits"], 1)
        self.assertEqual(a["reads"], 1)
        self.assertEqual(a["unit"], 0)
        result = c.compare({1: 8}, {}, {1: 5}, {1: a}, 2)
        unit = result["methods"]["unit"]
        self.assertEqual(unit["direct_requests"], 7)
        self.assertEqual(unit["plans"]["pull"]["net_requests"], -3)

    def test_fee_epoch_must_reset(self):
        row = cell([850] * 68)
        self.assertEqual((row["reads"], row["hits"]), (29, 1))
        self.assertEqual((row["shipping"], row["memo"]), (28, 1))
        self.assertEqual(row["hit_mask"], 1 << 28)

    def test_holes_are_not_a_reusable_rejection(self):
        row = cell([0, 900, 0, 900, 880])
        self.assertEqual(row["missing"], 2)
        self.assertEqual(row["unit"], 3)
        self.assertEqual(row["unit_memo"], 2)
        self.assertEqual(row["shipping"], 0)

    def test_no_selection_from_future_counts(self):
        history = {
            1: Counter(unit=68, hits=1),
            2: Counter(unit=136),
            3: Counter(unit=137),
        }
        first = {i: 1 for i in (1, 2, 3)}
        for current in ({}, {1: Counter(unit=999)}):
            stats = c.compare(first, history, first, current, 68)["methods"]["unit"][
                "plans"
            ]
            self.assertEqual(
                [stats[s]["items"] for s in ("trained", "volume", "twice")], [2, 3, 1]
            )

    def test_duplicates_share_only_inside_slot(self):
        a = Counter()
        for start in (0, 0, 1):
            c.observe(a, [{1: 900}, {1: 900}], 1, 1100, [start])
        row = c.compare({}, {}, {1: 2}, {1: a}, 2)["methods"]["unit"]["plans"]["pull"]
        self.assertEqual((row["produced"], row["avoided"]), (2, 3))
        self.assertEqual(row["net_requests"], 3)
        self.assertEqual(row["separate_net"], 0)

    def test_catalog_charges_even_without_watch(self):
        row = c.compare({}, {}, {1: 20, 2: 10}, {}, 68)["methods"]["full"]["plans"][
            "catalog"
        ]
        self.assertEqual(row["empty"], 2)
        self.assertEqual(row["net_requests"], -408)

    def test_ranking_is_earlier_and_limited_to_catalog(self):
        self.assertEqual(c.top({3: 15, 7: 15, 9: 100}, {7, 3, 1}), [3, 7])
        self.assertEqual(len(c.top(dict.fromkeys(range(150), 1), set(range(150)))), 100)

    def test_mutations_and_replay(self):
        data = json.loads(c.OUT.read_bytes())
        c.validate(data)
        for key in ("net_requests", "separate_net", "produced", "avoided"):
            altered = copy.deepcopy(data)
            altered["2019-Nov"]["ten"]["methods"]["unit"]["plans"]["volume"][key] += 1
            with self.assertRaises(ValueError):
                c.validate(altered)
        counts, stats = c.aggregate(data, "ten")
        self.assertEqual(counts["pairs"], 8697)
        self.assertEqual(stats["unit"]["plans"]["twice"]["net_requests"], 8430)
        self.assertEqual(stats["unit"]["plans"]["popular"]["net_requests"], -42021)

    def test_cli(self):
        with (
            patch("sys.argv", ["counter_history"]),
            redirect_stdout(StringIO()) as capture,
        ):
            c.main()
        self.assertIn("ten shipping", capture.getvalue())
