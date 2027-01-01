"""Public pointer codec, trailer accounting and archive-aligned verification bills."""

import copy
import itertools
import json
import unittest

from optional import catch_renew_ids as study

base = study.base


class Pointers(unittest.TestCase):
    def test_round_trips_with_boundaries_and_empty_plates(self):
        for age in (1, 127, 128, 16384, 2**32):
            ids = [[1, 0], [128, 1], [256, age - 1], [study.LIMIT, age - 1]]
            if age == 1:
                ids[1][1] = 0
            plates = [[1, 2, ids], [3, 4, []]]
            raw = study.pack("us", age, plates)
            self.assertEqual(study.unpack(raw, "us", age, len(plates)), plates)
            self.assertEqual(raw, study.pack("us", age, plates))

    def test_malformed_order_count_market_and_integer(self):
        raw = study.pack("jp", 1, [[10, 11, [[1, 0]]]])
        bad = [raw[:k] for k in range(len(raw))]
        bad.extend(
            [
                raw + b"a",
                raw[:-1] + bytes([0]),
                raw[:-1] + bytes([2]),
                raw[:-2] + bytes([0, 1]),
                raw[:5] + bytes([129, 0]) + raw[6:],
                raw[:5] + bytes([255]) * 9 + raw[6:],
            ]
        )
        for candidate in bad:
            with self.assertRaises(ValueError):
                study.unpack(candidate, "jp", 1, 1)
        for args in (("us", 1, 1), ("jp", 0, 1), ("jp", 1, 2)):
            with self.assertRaises(ValueError):
                study.unpack(raw, *args)
        for items in (
            [[2, 0], [1, 0]],
            [[1, 0], [1, 0]],
            [[1, 1]],
            [[0, 0]],
            [[True, 0]],
            [[1, -1]],
        ):
            with self.assertRaises(ValueError):
                study.pack("us", 1, [[5, 6, items]])
        for bad in (-1, 1.2, True, study.LIMIT + 1):
            with self.assertRaises(ValueError):
                study.number(bad)

    def test_independent_price_machine(self):
        # Enumerate repricing, re-entry, missing and invalid observations.
        for path in itertools.product((None, 0, -8, -4, 5, 6), repeat=5):
            memory = {}
            state = {}
            for i, item in enumerate(path):
                rows = {} if item is None else {91: item}
                state, expected = study.p.emit(state, rows, i)
                self.assertEqual(study.independent(memory, rows, i), expected)
                self.assertEqual(state, memory)

    def test_all_offsets_and_partial_trailers(self):
        for count in range(14, 35):
            for k in base.WAIT:
                expected = []
                for offset in range(k):
                    begin = 0
                    for boundary in range(offset, count, k):
                        expected.append((begin, boundary + 1, False))
                        begin = boundary + 1
                    if begin < count:
                        expected.append((begin, count, True))
                actual = list(study.windows(count, k))
                self.assertEqual(sorted(expected), sorted(actual))
                self.assertEqual(sum(tail for _, _, tail in actual), k - 1)
                self.assertEqual(
                    sum(end - start for start, end, _ in actual), count * k
                )

    def test_empty_publication_is_never_free(self):
        ids = [[2 * i + 1, 2 * i + 2, []] for i in range(17)]
        rich = [[a, b, [["us", []]]] for a, b, _ in ids]
        for k in base.WAIT:
            row = study.measure_windows("us", rich, ids, k)
            self.assertEqual(row["signals"], 0)
            for fmt in study.KINDS:
                self.assertGreater(
                    study.fee({str(k): row}, k, fmt), base.OVERHEAD * (17 + k - 1)
                )
                self.assertEqual(bool(row[fmt]["tail_gzip"]), k > 1)


class FixedCohorts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(study.FILE.read_bytes())
        cls.summary = study.verify()
        cls.old = base.verify()

    def test_same_bills_timing_and_denominators(self):
        for width, profile in self.summary["profiles"].items():
            orig = self.old[width]
            self.assertEqual(profile["grade"], orig["grade"])
            for key in ("pool", "feed_only"):
                for size, modes in profile[key].items():
                    for k, methods in modes.items():
                        earlier = orig[key][size]["e" + k]
                        self.assertEqual(methods["old"]["bytes"], earlier["bytes"])
                        for kind, value in methods.items():
                            self.assertEqual(
                                value["denominator"], earlier["denominator"]
                            )
                            self.assertEqual(
                                value["checks"], base.bill(earlier["checks"])
                            )
                            self.assertEqual(
                                value["bytes"], value["checks"] + value["feed"]
                            )
                            for p in base.PERIOD:
                                periodic = orig[key][size]["p" + str(p)]
                                ratio = (periodic["bytes"] * value["denominator"]) / (
                                    periodic["denominator"] * value["bytes"]
                                )
                                self.assertAlmostEqual(
                                    ratio, value["relative"][str(p)]["ratio"], places=4
                                )
                            if kind == "old":
                                self.assertEqual(
                                    {
                                        name: opts["wins"]
                                        for name, opts in value["relative"].items()
                                    },
                                    earlier["wins"],
                                )

    def test_bytes_are_counted_per_host_but_not_per_person(self):
        for k, entry in self.summary["feeds"].items():
            self.assertEqual(entry["calls"], 206 * 8 + 16 * (int(k) - 1))
            self.assertEqual(entry["trailing_calls"], 16 * (int(k) - 1))
            self.assertEqual(entry["denominator"], 16 * int(k))
            if k != "1":
                self.assertGreater(
                    entry["delta_trailer"], base.OVERHEAD * entry["trailing_calls"]
                )
            for size in base.HOSTS:
                for kind, total in entry["bytes"].items():
                    expected = total * (max(base.HOSTS) // size)
                    for key in ("pool", "feed_only"):
                        for width in base.WATCH:
                            actual = self.summary["profiles"][str(width)][key][
                                str(size)
                            ][k][kind]
                            self.assertEqual(expected, actual["feed"])

    def test_detect_changed_counts_and_reference(self):
        for field in ("signals", "calls", "tails", "plates"):
            bad = copy.deepcopy(self.doc)
            bad["panels"]["summer"]["us"]["7"][field] += 1
            with self.assertRaises(ValueError):
                study.validate(bad)
        bad = copy.deepcopy(self.doc)
        bad["panels"]["autumn"]["gb"]["1"]["rich"]["gzip"] += 1
        with self.assertRaises(ValueError):
            study.validate(bad)
