"""Cart semantics, moving free-shipping boundary, and evidence-preserving reduction."""

from itertools import pairwise, product
from unittest import TestCase

from optional import catch_renew_firstbasket_history_source as sim


def padded(start, middle, last):
    return [start] + [middle] * 7 + [last]


def classify(series):
    book = sim.box()
    sim.measure(book, series, False)
    truth = book["truth"].index(1)
    return truth, {m: matrix[truth].index(1) for m, matrix in book["matrix"].items()}


class Basket(TestCase):
    def test_full_status_precedence(self):
        self.assertEqual(
            sim.full([(100, 2), (0, -1), (-2, 0), (-1, -2), (2, 1)]),
            [102, -1, 0, -1, 3],
        )

    def test_free_boundary(self):
        self.assertEqual(sim.shipping(4999, 5000), 5699)
        self.assertEqual(sim.shipping(5000, 5000), 5000)
        self.assertEqual(sim.shipping(5001, 0), 5701)
        truth, methods = classify(padded((2500, 2500), (2499, 2500), (2500, 2500)))
        self.assertEqual(truth, 1)
        self.assertEqual(methods["fixedFee"], 0)
        self.assertEqual(methods["single"], 0)
        self.assertEqual(methods["changed"], 1)

    def test_hidden_cart_discount(self):
        true, m = classify(padded((2500, 2500), (2501, 2500), (2501, 2499)))
        self.assertEqual((true, m["singleChecked"], m["fixedFee"]), (1, 0, 1))

    def test_wrong_single(self):
        true, m = classify(padded((2500, 2500), (2501, 2499), (2500, 2500)))
        self.assertEqual((true, m["singleChecked"], m["fixedFee"]), (0, 1, 0))
        true, m = classify(padded((2500, 2500), (-1, 2500), (2499, 2500)))
        self.assertEqual((true, m["single"], m["singleChecked"]), (0, 2, 0))

    def test_held_final(self):
        for last in ((2500, -1), (0, 2500), (-2, 2500), (2500, 2501)):
            true, m = classify(padded((2500, 2500), (2500, -1), last))
            self.assertEqual(
                (true, m["changed"], m["singleChecked"], m["fixedChecked"]),
                (0, 0, 0, 0),
            )

    def test_partial_unknown(self):
        for unknown in (-2, 0):
            true, m = classify(padded((2500, 2500), (unknown, 6000), (2500, 2500)))
            self.assertEqual((true, m["anyGap"], m["singleChecked"]), (0, 2, 1))
            true, m = classify(padded((2500, 2500), (unknown, -1), (2500, 2500)))
            self.assertEqual((true, m["anyGap"], m["singleChecked"]), (2, 2, 2))

    def test_both(self):
        start = (2500, 2500)
        seq = [start, (2501, 2500), (-1, 2500)] + [start] * 6
        true, m = classify(seq)
        self.assertEqual((true, m["stride2"], m["stride4"], m["ends"]), (3, 2, 0, 0))

    def test_all_small_windows(self):
        # Explicit Cartesian product of six item states at two middle observations.
        options = (-2, -1, 0, 2499, 2500, 2501)
        choices = list(product(options, repeat=2))
        edge = (2500, 2500)
        for one, two, last in product(choices, repeat=3):
            data = [edge, one, two, last]
            actual, events = sim.changed(data)
            self.assertEqual(
                events,
                sum(
                    x != y
                    for prev, nxt in pairwise(data)
                    for x, y in zip(prev, nxt, strict=True)
                ),
            )
            self.assertEqual(actual, sim.full(data))
            qualifies = all(p > 0 for p in last) and sum(last) == 5000
            over = any(min(row) > 0 and sum(row) != 5000 for row in (one, two))
            unavailable = -1 in one or -1 in two
            expected = int(over) + 2 * int(unavailable) if qualifies else 0
            self.assertEqual(expected, sim.direct(actual, sim.LIMIT))
            self.assertEqual(expected, sim.folded(actual))

    def test_project_identity(self):
        sample = [{"x": (1, 1), "z": (-1, 30)}, {"x": (1, 0), "a": (1, 5)}]
        self.assertCountEqual(sim.project(sample), [[1, 0], [-1, -2], [-2, 5]])

    def test_empty_channel_is_unknown(self):
        tables = [{k: (1, 999) for k in range(10)}] * 9
        tables[3] = {}
        stats = sim.analyze(tables)
        for w in sim.WIDTHS:
            r = stats["sizes"][str(w)]
            self.assertEqual(r["counts"]["starts"], 10 // w)
            self.assertEqual(r["unknown"]["empty"], [10 // w, 0, 0, 0])
            self.assertEqual(r["matrix"]["anyGap"][0][2], 10 // w)
            self.assertEqual(r["changedRows"], (10 // w) * w * 2)


class Bounds(TestCase):
    def test_range(self):
        from optional import catch_renew_firstbasket_history_bounds as bounds

        for lo, hi in (
            (100, 5000),
            (4500, 5100),
            (3800, 6200),
            (5000, 5000),
            (4999, 5000),
            (300, 800),
            (6000, 6400),
        ):
            expected = [sim.shipping(x, sim.LIMIT) for x in range(lo, hi + 1)]
            self.assertEqual(bounds.cost_range(lo, hi), (min(expected), max(expected)))

    def test_shifted_peaks(self):
        from optional import catch_renew_firstbasket_history_bounds as bounds

        record = bounds.box()
        start = (2500, 2500)
        bounds.evaluate(
            record, [start, (2500, 2500), (2501, 2499), (2499, 2501), start]
        )
        self.assertEqual(record["matrix"]["itemMax"][0][1], 1)
        self.assertEqual(record["counts"]["replay"], 1)
        self.assertEqual(record["matrix"]["certified"][0][0], 1)

    def test_true_condition_when_maxima_land_in_free_band(self):
        from optional import catch_renew_firstbasket_history_bounds as bounds

        record = bounds.box()
        bounds.evaluate(
            record, [(2500, 2500), (2500, 2499), (2500, 2500), (2500, 2500)]
        )
        self.assertEqual(record["matrix"]["itemMax"][1][0], 1)
        self.assertEqual(record["counts"]["oneOver"], 1)

    def test_bounds_independent_oracle(self):
        from optional import catch_renew_firstbasket_history_bounds as bounds

        options = (-2, -1, 0, 2400, 2499, 2500, 2600, 3000)
        choices = list(product(options, repeat=2))
        found = set()
        for one, two in product(choices, repeat=2):
            info = bounds.summary([one, two])
            for limit in (4800, 5000, 5500, 5699, 6000):
                tag, flag = bounds.bound(info, 2, limit)
                found.add(tag)
                if flag is None:
                    self.assertEqual(tag, "replay")
                else:
                    self.assertEqual(
                        flag,
                        any(
                            min(row) > 0
                            and sum(row) + (700 if sum(row) < 5000 else 0) > limit
                            for row in (one, two)
                        ),
                    )
        self.assertEqual(found, set(bounds.FATES))


class TimeSymbols(TestCase):
    def test_exact_when_peaks_do_not_coincide(self):
        from optional import catch_renew_firstbasket_history_mask as mask

        rows = [(2499, 2501), (2501, 2499)]
        items = mask.prior.summary(rows)
        marks = mask.symbols(rows, items)
        self.assertEqual(marks, [[1, 2], [2, 1]])
        self.assertIsNone(mask.assess(items, marks, 5000, "peak"))
        self.assertFalse(mask.assess(items, marks, 5000, "edges"))

    def test_indistinguishable_intermediate_prices(self):
        from optional import catch_renew_firstbasket_history_mask as mask

        rows = [(2000, 3000), (3000, 2000), (2500, 2500)]
        other = [*rows[:-1], (2499, 2500)]
        items = mask.prior.summary(rows)
        marks = mask.symbols(rows, items)
        self.assertEqual(mask.prior.summary(other), items)
        self.assertEqual(mask.symbols(other, items), marks)
        self.assertIsNone(mask.assess(items, marks, 5000, "edges"))
        for group, answer in ((rows, 0), (other, 1)):
            self.assertEqual(sim.direct([5000, *sim.full(group), 5000], 5000), answer)

    def test_exhaustive_timing(self):
        from optional import catch_renew_firstbasket_history_mask as mask

        options = (-2, -1, 0, 2499, 2500, 2501)
        windows = product(tuple(product(options, repeat=2)), repeat=3)
        for rows in windows:
            expected = any(min(row) > 0 and sum(row) != 5000 for row in rows)
            items = mask.prior.summary(rows)
            marks = mask.symbols(rows, items)
            known = False
            for method in mask.MODES:
                outcome = mask.assess(items, marks, 5000, method)
                if known or method == "edges":
                    self.assertIsNotNone(outcome)
                if outcome is not None:
                    self.assertEqual(outcome, expected)
                    known = True

    def test_frozen_summary(self):
        from optional import catch_renew_firstbasket_history as study

        summary = study.check()
        self.assertEqual(summary["overall"]["timing"]["edgesReplay"], 8149)
        raw, extra, timing, costs = study.frozen()
        timing["markets"]["wool"]["1002"]["2"]["eligible"] += 1
        with self.assertRaises(ValueError):
            study.summarize(raw, extra, timing, costs)


class Transfer(TestCase):
    def test_serialized_symbols(self):
        from optional import catch_renew_firstbasket_history_transfer as wire

        for row in product((-1, 0, 1, 2, 3), repeat=7):
            packet = wire.symbols((400, *row, 500))
            facts, tags = wire.read(packet)
            numbers = [p for p in row if p > 0]
            self.assertEqual(
                (
                    min(numbers, default=0),
                    max(numbers, default=0),
                    len(numbers),
                    -1 in row,
                ),
                facts,
            )
            self.assertEqual(
                [
                    0
                    if v <= 0
                    else 1
                    if v == min(numbers)
                    else 2
                    if v == max(numbers)
                    else 3
                    for v in row
                ],
                tags,
            )

    def test_delta(self):
        from optional import catch_renew_firstbasket_history_transfer as wire

        a, b = [10, 20, 30, -1], [10, 0, 35, 30]
        packet = wire.edits(a, b)
        self.assertEqual(wire.restore(a, packet), b)
        self.assertEqual(packet, [2, 0, 1, 35, 1, 30])
