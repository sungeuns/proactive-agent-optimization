"""Exhaustive tiny timelines and independent withdrawal/expiry checks."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import product

from optional import catch_renew_cartbell_data as d


class WithdrawalTests(unittest.TestCase):
    def test_all_delay_clamps_by_explicit_enumeration(self):
        lags = [0, 1, 249, 250, 250, 251, 999, 1000, 1001, 5000, 7412]
        dist = d.Distribution(lags)
        for horizon, change, hold in product(
            [1, 2, 501, 9000], [1, 249, 250, 999, 1001, 6000, d.NEVER], [2, 1000, 5000]
        ):
            header = d.blank()["allDelays"]
            c = d.Card(horizon, change, "over", change, change, 0, False)
            dist.apply(header, c, hold)
            end = min(horizon, hold)
            for key, out in header.items():
                stops = [min(end, max(0, change - int(key) + lag)) for lag in lags]
                old = sum(max(0, s - change) for s in stops)
                lost = sum(max(0, min(end, change) - s) for s in stops)
                self.assertEqual(
                    out,
                    {
                        "old": sum(s > change for s in stops),
                        "oldMs": old,
                        "lostMs": lost,
                        "overMs": old,
                        "unknownMs": 0,
                    },
                )

    def test_stale_and_normal_ms_at_integer_boundaries(self):
        for horizon, c, lag in product(
            (1, 6, 9), (1, 3, 4, 5, 6, 7, 8, 10), (0, 1, 249, 250, 251, 1000)
        ):
            card = d.Card(horizon, c, "unknown", c, c, lag, True)
            out = d.blank()
            d.tally(out, card, 6, tuple(d.policies(card)))
            expected = min(6, horizon)
            slots = range(expected)
            for policy, finish in (
                ("post", c + lag),
                ("early250", c - 250 + lag),
                ("missing", c + lag),
                ("timed1000", max(c, c + lag - 1000)),
            ):
                expected_old = sum(c <= i < finish for i in slots)
                expected_lost = sum(finish <= i < c for i in slots)
                result = out["arms"][policy]
                self.assertEqual(result["oldMs"], expected_old)
                self.assertEqual(result["unknownMs"], expected_old)
                self.assertEqual(result["lostMs"], expected_lost)
                self.assertEqual(result["blocked"], int(finish <= 0))
            starts = range(min(c, horizon))
            self.assertEqual(
                out["window"]["lateStarts"],
                sum(c < min(start + 6, horizon) for start in starts),
            )

    def test_false_signal_midpoint_short_and_recoverable(self):
        card = d.Card(20000, d.NEVER, "censored", 1300, d.NEVER, 50, False)
        out = d.blank()
        d.tally(out, card, 10000, tuple(d.policies(card)))
        self.assertEqual(out["window"]["falseMs"], 5000)
        self.assertEqual(out["window"]["restoreMs"], 1000)
        self.assertEqual(out["arms"]["board"]["lostMs"], 9650)
        self.assertEqual(out["arms"]["riskBoard"]["lostMs"], 0)
        self.assertEqual(out["arms"]["board"]["readable"], 0)

    def test_crossing_reset_and_current_amount(self):
        # Unknown price does not carry old evidence. Check latest valid amount.
        rows = [
            (0, 100),
            (50, None),
            (100, 90),
            (200, 102),
            (300, 85),
            (1300, 92),
            (1700, 90),
            (1800, 105),
            (2000, 80),
            (3000, None),
            (4000, 120),
            (4200, 77),
        ]
        audit = Counter()
        cards = list(d.cards([rows], ["one"], 5200, [100], audit))
        self.assertEqual(audit["entries"], 3)
        self.assertEqual(audit["earlyExit"], 1)
        self.assertEqual(audit["truncated"], 1)
        self.assertEqual(len(cards), 1)
        self.assertEqual((cards[0].change, cards[0].kind), (400, "lower"))
        self.assertEqual(cards[0].risk, 500)

    def test_precise_scope_and_collateral_damage(self):
        rows = [[(0, 100), (2000, 80), (5000, 91), (7500, None)]]
        rows.extend([[(0, 100)] for _ in range(16)])
        rows[4].append((2000, 130))
        rows[16].append((3100, None))
        audit = Counter()
        (card,) = d.cards(rows, list(range(17)), 9000, [500], audit)
        self.assertEqual(card.kind, "higher")
        self.assertEqual([audit[f"riskAtValid{k}"] for k in d.PARTS], [0, 0, 1])
        self.assertEqual(card.peers, (2000, 2000, 2000))
        self.assertEqual(card.risk, 100)
        self.assertEqual(dict(d.policies(card))["riskBoard"], -400)

    def test_missing_falls_back_to_post_and_cutoff_can_follow_expiry(self):
        card = d.Card(4000, 2500, "over", 2500, 2500, 100, True)
        out = d.blank()
        d.tally(out, card, 2000, tuple(d.policies(card)))
        self.assertEqual(out["arms"]["missing"], out["arms"]["post"])
        self.assertEqual(out["arms"]["early1000"]["lostMs"], 400)
        self.assertEqual(out["arms"]["timed1000"]["lostMs"], 0)
        self.assertEqual(out["arms"]["early5000"]["blocked"], 1)
        self.assertEqual(out["window"]["possibleMs"], 0)

    def test_pins_and_tampered_aggregate(self):
        doc = d.read()
        bad = deepcopy(doc)
        g = bad["markets"]["steam"]["groups"]["steam"]
        g["windows"]["2000"]["arms"]["post"]["lostMs"] = 10
        with self.assertRaises(ValueError):
            d.verify(bad)


class SellerPairingTests(unittest.TestCase):
    def test_actual_board_arbiter_loses_previous_evidence(self):
        from unittest.mock import patch

        from tools import offerwatch_renew_cartbell as seller
        from tools import offerwatch_renew_quietbell_gate as gate

        market = {
            "shop": "public",
            "zone": "test",
            "block": "g1",
            "codes": ["a", "b"],
            "until": 10000,
        }
        for withdraw in (False, True):
            writer = seller.Publisher(**market)
            listener = gate.Gate(market, [["a", 99], ["b", 99]])
            series = [[100, 100], [90, 100]] + ([None] if withdraw else []) + [[90, 95]]
            with (
                patch.object(gate.fg, "clock") as clock,
                patch.object(gate, "us") as us,
            ):
                for n, values in enumerate(series, 1):
                    stamp = n * 100
                    clock.return_value = stamp
                    us.return_value = stamp * 1000
                    frame = writer.issue(
                        n,
                        stamp,
                        "withdraw" if values is None else "check",
                        values or [],
                        now=stamp,
                    )
                    listener.ingest(frame)
                    stop, requests = listener.step(stamp * 1000)
                    if n == 2:
                        self.assertEqual(requests, [[0, 2]])
                        self.assertEqual(listener.snapshot(0, 2, True)[2], 90)
                    if values is None:
                        self.assertEqual(stop, [[0, 2]])
                self.assertEqual(requests, [] if withdraw else [[1, 3]])
