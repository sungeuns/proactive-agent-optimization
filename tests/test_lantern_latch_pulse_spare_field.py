"""Offline second-route checks against independently constructed intervals."""

import unittest
from copy import deepcopy
from itertools import combinations, pairwise
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_spare_field as field
from tools import lantern_latch_pulse_spare as schedule
from tools import lantern_latch_pulse_spare_policy as policy

CAPS = (100,) * 10
PRIMARY = (7, 17, 18, 22, 25)
OPTIONAL = tuple(t for t in range(6, 26) if t not in PRIMARY)


def prices(*runs):
    rows = [[110] * 10 for _ in range(25)]
    for sku, start, end in runs:
        for t in range(start, end):
            rows[t - 1][sku] = 100
    return rows


def truth(runs, attempts, blocked):
    visits = sorted(set(PRIMARY).union(set(attempts) - set(blocked)))
    delays = []
    for _, start, end in runs:
        first = next((t for t in visits if start <= t < end), None)
        if first is not None:
            delays.append(first - start)
    return {
        "found": len(delays),
        "missed": len(runs) - len(delays),
        "early": delays.count(0),
        "delay_sum": sum(delays),
        "attempts": len(attempts),
        "failures": len(set(attempts).intersection(blocked)),
    }


class SecondaryChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = schedule.train(
            [
                (prices((0, 6, 7), (1, 8, 11), (2, 11, 13)), CAPS),
                (prices((0, 23, 25), (1, 23, 25), (2, 23, 25)), CAPS),
            ]
        )

    def test_learned_schedule_cannot_see_later_prices_or_future_outages(self):
        initial = ((0, 6, 7), (1, 8, 10), (2, 8, 10), (3, 9, 12))
        a = policy.Catalog(prices(*initial), CAPS)
        b = policy.Catalog(
            prices(*initial, (4, 12, 13), (5, 19, 25), (6, 23, 24)), CAPS
        )
        frozen = deepcopy(self.model)
        for budget in (1, 2, 4, 15):
            first = a.trace("learned", self.model, budget, ())
            changed = b.trace("learned", self.model, budget, (6, 8, 9, 12))
            self.assertEqual(first, tuple(t for t in changed if t < 12))
            self.assertTrue(set(changed) <= {6, 8, 9, 12, 19, 23})
        self.assertEqual(first, (6, 8, 9))
        self.assertEqual(frozen, self.model)
        for arm in ("bell", "first", "learned", "fixed", "spread"):
            self.assertEqual(
                b.trace(arm, self.model, 4, OPTIONAL), b.trace(arm, self.model, 4, ())
            )

    def test_retry_and_cursor_after_one_failed_request(self):
        catalog = policy.Catalog(prices((0, 8, 10)), CAPS)
        attempts = catalog.trace("retry", self.model, 2, (8,))
        self.assertEqual(attempts, (8, 9))
        meter = field.Meter(catalog)
        with patch.object(meter, "reply", wraps=meter.reply) as observed:
            result = meter.cost(attempts, (8,))
        self.assertEqual(
            [call.args for call in observed.call_args_list],
            [(7, 5), (9, 7), (17, 9), (18, 17), (22, 18), (25, 22)],
        )
        self.assertEqual(
            (result["found"], result["early"], result["delay_sum"]), (1, 0, 1)
        )
        self.assertEqual((result["attempts"], result["failures"]), (2, 1))
        self.assertEqual(meter.cost((8,), (8,))["found"], 0)
        self.assertEqual(meter.reply(9, 7)[1], 1)
        self.assertEqual(meter.reply(9, 8)[1], 0)
        # All prices here fit one octet. Each success has a 16-byte envelope
        # and a five-byte reply header. The single peak costs five more.
        self.assertEqual(result["bytes"], 7 + 6 * 21 + 5)
        self.assertEqual(result["with64"], result["bytes"] + 7 * 64)

    def test_retry_cancels_at_primary_and_can_waste_the_last_activation(self):
        catalog = policy.Catalog(prices((0, 6, 7), (1, 8, 9)), CAPS)
        self.assertEqual(catalog.trace("retry", self.model, 5, (6, 8, 9)), (6, 8, 9))
        at_six = policy.Catalog(prices((0, 6, 7)), CAPS)
        self.assertEqual(at_six.trace("retry", self.model, 5, (6,)), (6,))
        overlapping = policy.Catalog(prices((1, 8, 10), (2, 9, 11)), CAPS)
        self.assertEqual(overlapping.trace("retry", self.model, 5, (8, 9)), (8, 9, 10))
        rows = prices((0, 8, 9), (1, 10, 11), (2, 10, 11))
        result = policy.compare(rows, CAPS, self.model, 2, (8,))["arms"]
        self.assertEqual(result["first"]["trials"], [8, 10])
        self.assertEqual(result["retry"]["trials"], [8, 9])
        self.assertEqual((result["first"]["found"], result["retry"]["found"]), (2, 0))

    def test_replayed_counts_and_offline_oracle_under_shared_masks(self):
        runs = (
            (0, 6, 7),
            (1, 8, 10),
            (2, 9, 17),
            (3, 12, 19),
            (4, 19, 22),
            (4, 23, 25),
            (5, 24, 26),
            (6, 13, 14),
            (7, 9, 17),
        )
        rows = prices(*runs, (6, 1, 10))
        rows[7][8] = (
            109  # Above-cap decline, broadcast even though nobody crosses on this SKU.
        )
        drops = [
            sum(b < a for a, b in zip(old, new, strict=True))
            for old, new in pairwise(rows[4:])
        ]
        signals = sum(n > 0 for n in drops)
        costs = sum(19 + 3 * n for n in drops if n)
        results = {
            name: {str(b): field.blank(b) for b in range(16)} for name in field.MASKS
        }
        field.replay(results, rows, CAPS, self.model)
        for name, blocked in field.MASKS.items():
            available = [t for t in OPTIONAL if t not in blocked]
            for budget in (0, 1, 2, 4, 15):
                measured = results[name][str(budget)]
                self.assertEqual(measured["episodes"], len(runs))
                self.assertEqual(measured["signals"], signals)
                self.assertEqual(measured["full_bytes"], 20 * (16 + 2 + 10))
                self.assertEqual(measured["drop_bytes"], costs)
                bound = max(
                    truth(runs, t, ())["found"]
                    for t in combinations(available, min(budget, len(available)))
                )
                self.assertEqual(measured["oracle_found"], bound)
                choices = policy.compare(rows, CAPS, self.model, budget, blocked)[
                    "arms"
                ]
                for arm, row in measured["arms"].items():
                    visits = choices[arm]["trials"]
                    self.assertEqual(visits, sorted(set(visits)))
                    self.assertLessEqual(len(visits), budget)
                    self.assertTrue(set(visits) <= set(OPTIONAL))
                    expected = truth(runs, visits, blocked)
                    with self.subTest(name=name, budget=budget, arm=arm):
                        self.assertEqual({k: row[k] for k in expected}, expected)
                        listens = arm in ("bell", "first", "learned", "retry")
                        charge = (
                            17 * signals if arm == "bell" else costs if listens else 0
                        )
                        self.assertEqual(row["signal_bytes"], charge)
                        self.assertEqual(
                            row["with64"] - row["bytes"],
                            64 * (5 + len(visits) + signals * listens),
                        )
                        for ref in ("first", "fixed"):
                            if ref in measured["arms"]:
                                other = truth(runs, choices[ref]["trials"], blocked)[
                                    "found"
                                ]
                                self.assertEqual(
                                    row[f"vs_{ref}_wins"],
                                    int(expected["found"] > other),
                                )
                                self.assertEqual(
                                    row[f"vs_{ref}_losses"],
                                    int(expected["found"] < other),
                                )

    def test_zero_crossings_and_invalid_outage_masks(self):
        rows = prices()
        rows[5][3] = 109
        stats = policy.compare(rows, CAPS, self.model, 4)
        self.assertEqual(stats["episodes"], 0)
        self.assertEqual(stats["arms"]["bell"]["trials"], [6])
        self.assertEqual(stats["arms"]["learned"]["trials"], [])
        for blocked in ((7,), (5,), (8, 8), (8.0,), (True,)):
            with self.assertRaises(ValueError):
                policy.compare(rows, CAPS, self.model, 4, blocked)
        for budget in (-1, 16, True, 4.0):
            with self.assertRaises(ValueError):
                policy.compare(rows, CAPS, self.model, budget)


class PinnedSpareResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(field, "blocks", side_effect=AssertionError):
            cls.doc = field.read()

    def test_months_budget_and_same_cost_controls(self):
        self.assertEqual(self.doc["model"]["fixed"][4], [10, 12, 14, 24])
        for month, expected in {
            "jun25": (2330, 8926, 8881, 2294, 215),
            "sep25": (1752, 9274, 9173, 3113, 432),
        }.items():
            data = field.totals(self.doc, keys=(month,))
            self.assertEqual(
                (
                    data["groups"],
                    data["episodes"],
                    data["oracle_found"],
                    data["arms"]["primary"]["missed"],
                    data["arms"]["learned"]["missed"],
                ),
                expected,
            )
        data = field.totals(self.doc)
        self.assertEqual(
            tuple(data[k] for k in field.COUNTS),
            (4082, 18200, 18054, 3097876, 782504, 29004),
        )
        learned = data["arms"]["learned"]
        self.assertEqual(
            [
                learned[k]
                for k in (
                    "attempts",
                    "early",
                    "found",
                    "missed",
                    "bytes",
                    "with64",
                    "vs_fixed_wins",
                    "vs_fixed_losses",
                )
            ],
            [9487, 16428, 17553, 647, 1694205, 5463869, 969, 61],
        )
        self.assertIsNone(field.matched(self.doc, 0))
        for metric, expected in (
            ("bytes", (767, 1626339, 10, "spread")),
            ("with64", (948, 5190570, 9, "fixed")),
        ):
            candidates = []
            for b in range(16):
                for name in ("fixed", "spread"):
                    rows = [
                        p["results"]["open"][str(b)]["arms"][name]
                        for p in self.doc["panels"].values()
                    ]
                    spent = sum(r[metric] for r in rows)
                    if spent <= learned[metric]:
                        candidates.append(
                            (sum(r["missed"] for r in rows), spent, b, name)
                        )
            self.assertEqual(min(candidates), expected)
            self.assertEqual(field.matched(self.doc, learned[metric], metric), expected)

    def test_failures_reverse_retry_benefit(self):
        for name, expected in {
            "open": (18054, 5407, 2384, 2035, 1561, 676, 647, 676),
            "third": (17408, 5407, 4085, 3092, 2281, 1781, 1759, 1471),
            "burst": (16017, 5407, 4085, 5020, 3654, 3044, 3031, 3317),
            "gap": (14172, 5407, 5009, 5020, 4986, 4538, 4479, 4841),
            "closed": (12793, 5407, 5407, 5407, 5407, 5407, 5407, 5407),
        }.items():
            data = field.totals(self.doc, name)
            self.assertEqual(
                (
                    data["oracle_found"],
                    *(data["arms"][a]["missed"] for a in policy.ARMS),
                ),
                expected,
            )

    def test_modified_measurements_and_model_pin_rejected(self):
        for key, value in (
            ("attempts", 10**9),
            ("failures", 1),
            ("signal_bytes", 0),
            ("missed", 0),
            ("with64", 0),
            ("found", False),
            ("vs_first_wins", 99999),
        ):
            changed = deepcopy(self.doc)
            changed["panels"]["jun25"]["results"]["open"]["4"]["arms"]["learned"][
                key
            ] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                field.check(changed)
        altered = deepcopy(self.doc)
        altered["model"]["thresholds"][0][1] += 1
        for raw in (
            field.q.canonical(altered),
            field.FILE.read_bytes() + b" ",
            b'{"model":{},"model":{}}',
        ):
            source = Mock()
            source.read_bytes.return_value = raw
            with patch.object(field, "FILE", source), self.assertRaises(ValueError):
                field.read()
