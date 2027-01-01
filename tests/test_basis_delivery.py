"""Check loss polynomials against explicit recipient state and failed attempts."""

import json
import unittest
from collections import Counter
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
from unittest.mock import patch

from optional import basis_delivery as d

HASH = "b48b8a0179131a682c359ee65731d353009a373bf06c50ec8de39e98005e0875"
TOTALS = {
    "ten": "f62b7d6fa2d82ea18b0d93e92def48edd64404cff9e465971d60160067605e8d",
    "often": "7421a9336a2ca233f9ebc96f9f5cb56622a4449e9849eb252fa57436129f8be5",
}
COLS = ("sent", "ack", "sent_end", "ack_end", "sent_hits", "ack_hits")


def paths(maxlen):
    for n in range(maxlen + 1):
        yield from product((1, 2, 3), repeat=n)


def simulate(sequence, limit, method, keep, retry, failed):
    """Assign losses even to suppressed sends, unused retries and cancelled ticks."""
    first = next((t for t, x in enumerate(sequence) if x <= limit), None)
    minimum = None
    confirmed = None
    attempts = receipts = 0
    for tick, price in enumerate(sequence):
        if confirmed is not None and not keep:
            break
        if minimum is not None and price >= minimum:
            continue
        attempts += 1
        lost = failed[tick]
        if retry != "none" and lost:
            attempts += 1
            if retry == "independent":
                lost = failed[len(sequence) + tick]
        if method == "sent" or not lost:
            minimum = price
        if not lost:
            receipts += 1
            if price <= limit and confirmed is None:
                confirmed = tick
    return (
        int(first is not None and confirmed == first),
        int(confirmed is not None),
        attempts,
        receipts,
    )


def brute(sequence, cap, method, keep, retry, rate):
    count = len(sequence) * (1 + int(retry == "independent"))
    nums = [0] * 4
    den = rate.denominator
    for lost in product((False, True), repeat=count):
        n = sum(lost)
        weight = rate.numerator**n * (den - rate.numerator) ** (count - n)
        trial = simulate(sequence, cap, method, keep, retry, lost)
        for i, x in enumerate(trial):
            nums[i] += weight * x
    return tuple(F(x, den**count) for x in nums)


def summarize(sequences, cap):
    hist = {k: Counter() for k in COLS}
    for seq in sequences:
        d.positions(iter(seq), cap, hist)
    return {
        k: [v[i] for i in range(1 + max(map(len, sequences)))] for k, v in hist.items()
    }


class BasisDelivery(unittest.TestCase):
    def test_all_short_histories_and_loss_masks(self):
        # On every path separately, match counts of attempted bodies, successful
        # first opportunities and eventual checks, including ties and no offers.
        rate = F(2, 5)
        for seq in paths(4):
            for cap in (0, 1, 2, 3):
                hist = summarize([seq], cap)
                for method, keep in product(("sent", "ack"), (False, True)):
                    first, hits, sends, receipts = brute(
                        seq, cap, method, keep, "none", rate
                    )
                    attempts = hist[method + ("_end" if keep else "")]
                    possible = hist[method + "_hits"]
                    self.assertEqual(
                        sends, sum(n * rate**i for i, n in enumerate(attempts))
                    )
                    self.assertEqual(
                        hits, 1 - sum(n * rate**i for i, n in enumerate(possible))
                    )
                    self.assertEqual(first, (1 - rate) * sum(possible[1:]))
                    self.assertEqual(receipts, (1 - rate) * sends)

    def test_retries_and_receipts_pay_only_for_actual_attempts(self):
        seqs = list(paths(3))
        hist = summarize(seqs, 2)
        hits = sum(2 in seq or 1 in seq for seq in seqs)
        counts = {"pairs": len(seqs), "hits": hits, "reads": 97, "learn": 31}
        original = {
            "short": {
                "waiver": {
                    "short": {"counts": counts, "lazy": {}},
                    "full": {"1": [8, 4]},
                }
            }
        }
        direct = 97 + 3 * (len(seqs) + hits + 31)
        with patch.object(d.history, "load", return_value=original):
            for method, keep, retry, rate in product(
                ("sent", "ack"),
                (False, True),
                ("none", "same", "independent"),
                (F(0), F(1, 3), F(1)),
            ):
                forecasts = [brute(seq, 2, method, keep, retry, rate) for seq in seqs]
                first, any_hit, attempts, receipts = map(
                    sum, zip(*forecasts, strict=True)
                )
                for separate in (False, True):
                    cost = (
                        3 * (len(seqs) + 4 + any_hit) + attempts + separate * receipts
                    )
                    self.assertEqual(
                        d.expected(hist, "short", method, rate, retry, keep, separate),
                        (
                            first,
                            any_hit,
                            attempts,
                            cost,
                            direct * first / (hits * cost),
                        ),
                    )

    def test_empty_plateau_and_68_tick_edges(self):
        for seq in ((), (1,) * 68, tuple(range(68, 0, -1)), tuple(range(1, 69))):
            v = summarize([seq], 68)
            records = 68 if seq and seq[0] == 68 else int(bool(seq))
            self.assertEqual(v["sent_hits"][records], 1)
            self.assertEqual(v["ack_hits"][len(seq)], 1)
            self.assertEqual(sum(v["ack"]), len(seq))
            self.assertEqual(sum(v["sent_end"]), records)
            self.assertEqual(sum(v["ack_end"]), len(seq))
        self.assertEqual(
            simulate((2, 2, 3), 2, "sent", False, "none", (True, False, False)),
            (0, 0, 1, 0),
        )
        self.assertEqual(
            simulate((2, 2, 3), 2, "ack", False, "none", (True, False, False)),
            (0, 1, 2, 1),
        )
        self.assertEqual(
            simulate((3, 1), 2, "ack", True, "same", (True, False)), (1, 1, 3, 1)
        )

    def test_months_totals_and_perfect_delivery(self):
        self.assertEqual(sha256(d.OUT.read_bytes()).hexdigest(), HASH)
        raw = d.load()
        self.assertEqual(
            list(raw["months"]), ["2019-Nov", "2019-Dec", "2020-Jan", "2020-Feb"]
        )
        for mode, eligible, posts, poll in (
            ("ten", 1133, 16587, 188313),
            ("often", 1300, 18598, 604768),
        ):
            h = d.aggregate(raw, mode)
            blob = json.dumps(h, sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(sha256(blob).hexdigest(), TOTALS[mode])
            for key in COLS:
                self.assertEqual(
                    h[key],
                    [
                        sum(row[mode][key][i] for row in raw["months"].values())
                        for i in range(69)
                    ],
                )
            for method in ("sent", "ack"):
                cost = 3 * (8697 + 48 + eligible) + posts
                self.assertEqual(
                    d.expected(h, mode, method, 0),
                    (eligible, eligible, posts, cost, F(poll, cost)),
                )
                all_fail = sum(h[method])
                self.assertEqual(
                    d.expected(h, mode, method, 1, receipt=True),
                    (0, 0, all_fail, 3 * (8697 + 48) + all_fail, 0),
                )

    def test_fractional_monthly_costs_and_invalid_inputs(self):
        h = d.aggregate(d.load(), "often")
        sent = d.expected(h, "often", "sent", F(1, 10))
        self.assertEqual(sent[:4], (1170, F("1179.009"), F("18608.01"), F("48380.037")))
        self.assertEqual(sent[4], 604768 * sent[0] / (1300 * sent[3]))
        ack = d.expected(h, "often", "ack", F(3, 10), "independent", True, True)
        self.assertEqual(
            tuple(round(float(v), 6) for v in ack),
            (1183, 1295.093665, 26621.163038, 75376.258158, 7.301223),
        )
        for args in (
            ("bad", 0),
            ("ack", F(-1, 10)),
            ("ack", F(11, 10)),
            ("sent", 0, "bad"),
        ):
            with self.assertRaises(ValueError):
                d.expected(h, "often", *args)
