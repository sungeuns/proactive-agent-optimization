"""Independent checks for arbitrary thresholds and compact history sizes."""

import unittest
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random
from struct import iter_unpack
from unittest.mock import patch

from optional import catch_renew_keepsake_data as d
from tools import offerwatch_renew_keepsake as ledger


def direct(values, joined, cap):
    if not 0 < values[-1] <= cap:
        return 0
    # Direct search of raw purchases, no summary, price sorting or bisection.
    for i in range(len(values) - 1, joined - 1, -1):
        value = values[i - 1]
        if not value:
            return 0
        if value > cap:
            return i
    return 0


def integers(data):
    value = bits = 0
    for octet in data:
        value |= (octet & 127) << bits
        if octet >= 128:
            bits += 7
        else:
            yield value
            value = bits = 0
    if bits:
        raise ValueError("incomplete integer")


def unzig(number):
    return (number >> 1) ^ -(number & 1)


def read_variable(blobs):
    full, runs, compact = blobs
    prices = []
    price = 0
    for delta in integers(full):
        price += unzig(delta)
        prices.append(price)
    repeated = []
    price = 0
    it = integers(runs)
    for length in it:
        price += unzig(next(it))
        repeated.extend([price] * length)
    it = integers(compact)
    stop = next(it)
    index, price = stop, 0
    points = []
    for _ in range(next(it)):
        index += next(it)
        price += unzig(next(it))
        points.append((index, price))
    if list(it):
        raise ValueError("trailing point")
    return prices, repeated, (stop, points)


class ArbitraryQueries(unittest.TestCase):
    def test_all_prices_joins_and_interruptions(self):
        count = 0
        for values in product((0, 1, 2, 4), repeat=6):
            wall, points = d.summarize(values)
            d.check_intervals(values, wall, points)
            for joined, cap in product(range(1, 7), range(1, 6)):
                expected = direct(values, joined, cap)
                self.assertEqual(d.witness(points, joined, cap), expected)
                count += 1
        self.assertEqual(count, 122880)

    def test_newer_tie_dominates_and_interruption_ends_prior_run(self):
        self.assertEqual(
            d.summarize([600, 100, 600, 101, 100]), (0, [(3, 600), (4, 101), (5, 100)])
        )
        self.assertEqual(
            d.summarize([800, 0, 600, 600, 500]), (2, [(4, 600), (5, 500)])
        )
        self.assertEqual(d.summarize([300, 200, 0]), (3, []))
        self.assertEqual(d.summarize([0, 0, 2]), (2, [(3, 2)]))
        self.assertEqual(d.witness([(2, 100), (3, 90)], 2, 90), 2)
        self.assertEqual(d.witness([(2, 100), (3, 90)], 3, 90), 0)
        self.assertEqual(d.witness([(2, 100), (3, 90)], 2, 100), 0)
        with self.assertRaises(ValueError):
            d.check_intervals([200, 150, 100], 0, [(1, 200), (3, 100)])

    def test_same_first_price_flag_different_new_decisions(self):
        for before, after, cap, bit in (
            ([100, 101, 100], [100, 110, 100], 105, True),
            ([100, 0, 90, 90], [100, 0, 98, 90], 95, False),
        ):
            for values in (before, after):
                self.assertEqual(bool(direct(values, 1, 100)), bit)
            self.assertFalse(direct(before, 1, cap))
            self.assertTrue(direct(after, 1, cap))
        self.assertEqual(direct([100, 120, 110, 100], 1, 100), 3)
        self.assertEqual(direct([100, 120, 110, 100], 1, 110), 2)

    def test_budget_outcomes_match_raw_reference(self):
        self.assertEqual(d.caps(101, True), (101, 95, 107, 51))
        self.assertEqual(d.caps(1, False), (1, 1, 2))
        for values in product((0, 1, 100, 103, 110), repeat=4):
            result = d.observe(values, True)
            for scope in ("all", "first"):
                for j, rate in enumerate(d.RATES):
                    expected = Counter()
                    for join, p in enumerate(values[:-1], 1):
                        if not p or scope == "first" and join != 1:
                            continue
                        cap = d.caps(p, True)[j]
                        old = direct(values, join, p)
                        now = direct(values, join, cap)
                        expected["queries"] += 1
                        expected["eligible"] += 0 < values[-1] <= cap
                        expected["yes"] += bool(now)
                        expected["atRegistration"] += now == join
                        expected["age"] += len(values) - now if now else 0
                        expected["lost"] += bool(old and not now)
                        expected["gained"] += bool(now and not old)
                        expected["differentWitness"] += bool(now and old and now != old)
                        if scope == "first":
                            expected["bitSupported"] += p == cap
                            expected["bitSupportedYes"] += bool(p == cap and now)
                    actual = result[scope][rate]
                    self.assertTrue(
                        all(actual[key] == expected[key] for key in d.METRICS)
                    )
                    if scope == "first":
                        for key in ("bitSupported", "bitSupportedYes"):
                            self.assertEqual(actual[key], expected[key])

    def test_merely_reusing_old_bit_is_unsafe(self):
        high = d.observe([100, 101, 100], False)["first"]["plus5pct"]
        low = d.observe([100, 0, 98, 90], False)["first"]["minus5pct"]
        self.assertEqual(high["bitFalsePositive"], 1)
        self.assertEqual(low["bitFalseNegative"], 1)
        self.assertEqual(high["bitSupported"] + low["bitSupported"], 0)


class Storage(unittest.TestCase):
    def test_serialized_payload_matches_seller_ledger(self):
        for values in product((0, 100, 200), repeat=5):
            state = {}
            for j, p in enumerate(values, 1):
                item = [p or 100, 0, 0, 1, int(not p)]
                state = ledger.step(state, j, {"A": item})
            summary = d.summarize(values)
            self.assertEqual(state, {"A": summary})
            original, packet = d.payloads(values, *summary)
            self.assertEqual(packet, ledger.pack(state))
            self.assertEqual(ledger.unpack(packet, ["A"], len(values)), state)
            self.assertEqual(tuple(k for (k,) in iter_unpack(">I", original)), values)
            runs = d.run_payload(values)
            decoded = []
            for i, p in iter_unpack(">II", runs[4:]):
                decoded.extend([p] * (i - len(decoded)))
            self.assertEqual(tuple(decoded), values)

    def test_signed_deltas_and_long_runs_round_trip(self):
        for values in (
            [0] * 129,
            [2] * 250 + [1] * 4,
            [999999999, 1, 0, 2, 2, 1000000],
            [40, 0, 0, 80, 40],
            *product((0, 1, 127, 128), repeat=4),
        ):
            summary = d.summarize(values)
            encoded = d.variable(values, *summary)
            self.assertEqual(
                read_variable(encoded), (list(values), list(values), summary)
            )
        for number, code in (
            (0, b"\0"),
            (127, b"\x7f"),
            (128, b"\x80\x01"),
            (16384, b"\x80\x80\x01"),
        ):
            blob = bytearray()
            d.emit(blob, number)
            self.assertEqual(blob, code)
        with self.assertRaises(ValueError):
            d.emit(bytearray(), -1)

    def test_shrinking_and_expanding_payloads(self):
        descending = d.observe(list(range(256, 0, -1)), False)["summary"]
        self.assertEqual(
            (descending["fullBytes"], descending["compactBytes"]), (1024, 2056)
        )
        self.assertEqual(descending["largerVsDelta"], 1)
        stable = d.observe([100] * 256, False)["summary"]
        self.assertEqual((stable["compactBytes"], stable["runsBytes"]), (16, 12))
        self.assertEqual((stable["deltaSummary"], stable["deltaRuns"]), (6, 4))
        self.assertEqual(stable["tenfold"], 1)
        self.assertEqual(stable["tenfoldVsSmaller"], 0)

    def test_long_irregular_price_paths_round_trip_every_codec(self):
        rng = Random(314)
        for length in (64, 127, 128, 255, 256, 1024):
            for _ in range(12):
                values = []
                for i in range(length):
                    price = rng.choice(
                        (
                            100,
                            100,
                            127,
                            128,
                            65535,
                            999999999,
                            rng.randint(1, 999999999),
                        )
                    )
                    values.append(0 if rng.randrange(128) == 0 else price)
                summary = d.summarize(values)
                d.check_intervals(values, *summary)
                self.assertEqual(
                    read_variable(d.variable(values, *summary)),
                    (values, values, summary),
                )
                _, packet = d.payloads(values, *summary)
                self.assertEqual(ledger.unpack(packet, ["A"], length)["A"], summary)
                for _ in range(16):
                    joined = rng.randint(1, length)
                    cap = rng.choice(
                        (
                            1,
                            127,
                            999999999,
                            max(1, values[joined - 1]),
                            rng.randint(1, 999999999),
                        )
                    )
                    self.assertEqual(
                        d.witness(summary[1], joined, cap), direct(values, joined, cap)
                    )

    def test_every_strictly_falling_price_can_be_the_latest_witness(self):
        values = list(range(256, 0, -1))
        _, points = d.summarize(values)
        self.assertEqual(len(points), len(values))
        for i, cap in enumerate(values[1:], 1):
            self.assertEqual(d.witness(points, 1, cap), i)
            self.assertEqual(d.witness(points, i + 1, cap), 0)

    def test_missing_public_price_excludes_whole_series(self):
        scans = [{0: -100, 8: 100} for _ in range(140)]
        del scans[68][8]
        with (
            patch.object(d.digital, "metadata", return_value=list(range(140))),
            patch.object(d.digital, "read", side_effect=scans),
            patch.object(d.digital, "MARKETS", ("us",)),
        ):
            result = d.digital_file(Path("."))
        self.assertEqual(
            result["stats"], {"accepted": 1, "incomplete": 1, "initial": 2}
        )
        self.assertEqual(result["groups"]["all"]["summary"]["rows"], 140)

    def test_pinned_summary_and_invalid_record(self):
        doc = d.read()
        doc["diesel"]["groups"]["all"]["summary"]["rows"] += 1
        with self.assertRaises(ValueError):
            d.verify(doc)
        for sample in ((0,), [1, -1], [1, True]):
            with self.assertRaises(ValueError):
                d.observe(sample, False)


if __name__ == "__main__":
    unittest.main()
