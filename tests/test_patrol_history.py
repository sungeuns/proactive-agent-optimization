"""Cent precision, matched dates and conservative treatment of missing data."""

import unittest
from itertools import product

from optional import patrol_history as p


class PatrolHistory(unittest.TestCase):
    def test_reference_prices_unavailable_or_free(self):
        self.assertEqual(p.cents(b"12.2"), 1220)
        self.assertIsNone(p.cents(b"1.001"))
        self.assertEqual(p.decode((b"0.0", b"0", b"yes", b"no")), "noPrice")
        self.assertEqual(p.decode((b"1.2", b"-1", b"yes", b"no")), "noFee")
        self.assertEqual(p.decode((b"1.2", b"0", b"yes", b"no")), (120, 0, True, False))
        self.assertEqual(p.decode((b"1", b"0", b"-", b"no")), "noFlags")

    def test_first_observation_conflict_and_repeated_rows(self):
        def offer(at, seller, fee):
            return (b"1", b"1", b"0", at, seller, b"1", fee, b"no", b"no")

        rows = [
            offer(b"100", b"a", b"1"),
            offer(b"99", b"b", b"2"),
            offer(b"99", b"b", b"3"),
            offer(b"99", b"c", b"0"),
            offer(b"99", b"c", b"0"),
        ]
        d = p.parse(rows)
        self.assertEqual(
            d[0], [99, {b"b": "conflict", b"c": (100, 0, False, False)}, 4]
        )
        out = p.summary()
        p.score(d, out)
        self.assertEqual(out["sizes"]["conflict"], 1)
        self.assertEqual(out["sizes"]["valid"], 1)

    def test_gap_or_changed_fulfilment_breaks_tracking(self):
        for blank, flag in ((1, False), (0, True)):
            out = p.summary()
            p.accumulate(
                [
                    (0, (100, 20, False, True)),
                    (1 + blank, (100, 0, flag, True)),
                    (2 + blank, (95, 0, flag, True)),
                ],
                out,
            )
            self.assertEqual(out["targets"]["5"]["all"]["visits"], 0)
            self.assertEqual(out["sizes"]["gaps"], blank)
            self.assertEqual(out["edges"]["fixed"]["pairs"], 1)

    def test_inclusive_budget_and_first_hit(self):
        for p1, f1, p2, f2 in product(
            (89, 90, 95, 100), (0, 5, 10), (89, 90, 95, 100), (0, 5, 10)
        ):
            rows = [(90, 10), (p1, f1), (p2, f2)]
            out = p.empty()
            p.monitor(rows, 5, out)
            step = next((i for i, (v, f) in enumerate(rows) if v + f <= 95), None)
            self.assertEqual(out["hits"], int(step is not None))
            self.assertEqual(out["visits"], step or 2)
            if step:
                fee_only = rows[step - 1][0] == rows[step][0]
                self.assertEqual(out["feeOnly"], fee_only)
                self.assertEqual(out["found"]["changedUnit"], not fee_only)

    def test_fourteen_followups_not_fifteen(self):
        out = p.summary()
        p.accumulate(
            [(i, (100, 10 if i < 15 else 0, False, False)) for i in range(16)], out
        )
        self.assertEqual(out["sizes"]["complete"], 1)
        self.assertEqual(out["targets"]["5"]["all"]["visits"], 14)
        self.assertEqual(out["targets"]["5"]["all"]["hits"], 0)

    def test_aggregate_date_ranges_and_shipping_only(self):
        doc = p.verified()
        expected = {
            "1": (2530009, 4245, 336),
            "2": (436268, 1220, 44),
        }
        for run, panel in doc["panels"].items():
            # Separately reproduced with SQL over the first daily observations.
            primary = panel["paper"]["targets"]["5"]["all"]
            self.assertEqual(
                (panel["paper"]["sizes"]["valid"], primary["hits"], primary["feeOnly"]),
                expected[run],
            )
            for key in ("paper", "archive"):
                table = panel[key]
                a = table["targets"]["5"]["all"]
                self.assertLessEqual(a["feeOnly"], table["edges"]["fixed"]["lower"])
                self.assertLessEqual(a["found"]["yesterday"], a["hits"] - a["feeOnly"])
                self.assertEqual(a["found"]["unit"], a["hits"])
