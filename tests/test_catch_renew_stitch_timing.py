import random
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_stitch_timing as study


def oracle(tape, index):
    """Try both extremes before looking at any neighboring hours."""
    prior = [tape.get(i * 24) for i in range(7)]
    yesterday = index == 6
    real = prior[index]
    now = tape[168]
    initial = prior[0]
    threshold = now + (initial * 5 + 99) // 100
    limit = initial * 95 // 100

    def accept(amount):
        values = prior.copy()
        values[index] = amount
        return values[6] > limit and sorted(values)[2] >= threshold

    prefix = "y" if yesterday else "e"
    if real is None:
        prefix = prefix.upper()
    low, high = accept(1), accept(999999)
    if low == high:
        return prefix + ("p" if low else "n")
    key = prefix + ("?" if real is None else str(int(accept(real))))
    for offsets in ((1,), (6,), (12,), (23,), (1, 2), (-1, 1), (-2, -1, 1, 2)):
        prices = {tape.get(index * 24 + h) for h in offsets}
        if None in prices:
            key += "-"
        elif len(prices) != 1:
            key += "!"
        elif real in prices:
            key += "="
        else:
            key += str(int(accept(prices.pop())))
    return key


def synthetic():
    """Produce fake seller histories, including flags, stale rows and conflicts."""
    rng = random.Random(811)
    stream = []
    counts = Counter()
    choices = (9500, 9501, 9999, 10000, 10001)
    for number in range(256):
        product = f"item{number}"

        def emit(hour, cents, *, second=0, flag="yes", product=product):
            stamp = (16329 * 24 + hour) * 3600 + second
            unit = cents - 125
            row = [
                product,
                str(stamp),
                "dealer",
                f"{unit // 100}.{unit % 100:02d}",
                "a",
                "b",
                "c",
                "1.25",
                "d",
                "e",
                "f",
                "g",
                "no",
                flag,
            ]
            stream.append("\t".join(row))

        initial = rng.choice((10000, 10001))
        now = rng.choice((9000, 9400, 9500))
        tape = {0: initial, 168: now}
        lost = rng.choice((None, None, None, 1, 2, 3, 4, 5, 6))
        for i in range(1, 7):
            if i != lost:
                tape[i * 24] = rng.choice(choices)
        for i in range(-2, 168):
            if i % 24 == 0:
                continue
            if rng.random() < 0.15:
                continue
            tape[i] = rng.choice(choices) if rng.random() < 0.4 else 10000
        for i in range(-2, 169):
            if i in tape:
                emit(i, tape[i])
                # Later repetitions within the product-hour must be ignored.
                emit(i, 9500, second=1)
            elif i % 3 == 0:
                # Neither changed flags nor a disagreeing duplicate can fill a gap.
                emit(i, 10000, flag="no")
            elif i % 3 == 1:
                emit(i, 10000)
                emit(i, 9500)
        for j in range(7) if lost is None else [lost]:
            if j == 6 or tape[144] > initial * 95 // 100:
                counts[oracle(tape, j)] += 1
    # Exercise both source shapes and the fixed paper date boundaries.
    for year, first, last, extra in (("a", 16328, 16412, 0), ("b", 16658, 16699, 2)):
        for day in (first, last):
            stream.append(
                "\t".join(
                    [
                        year,
                        str(day * 86400),
                        "one",
                        "1",
                        "x",
                        "x",
                        "x",
                        "1",
                        "x",
                        "x",
                        "x",
                        "x",
                        "yes",
                        "no",
                    ]
                    + ["x"] * extra
                )
            )
    return ("\n".join(stream) + "\n").encode(), counts


class Timing(unittest.TestCase):
    def test_counts(self):
        result = study.read()
        c = [p["counts"] for p in result["panels"].values()]
        self.assertEqual(sum(x["complete"] for x in c), 1550900)
        self.assertEqual(sum(x["qualified"] for x in c), 5550)
        self.assertEqual(sum(x["entered"] for x in c), 7820)
        self.assertEqual(sum(x["within"] for x in c), 139901)

    def test_paired_errors(self):
        both = study.read()["summary"].values()
        for name, wanted, unexpected, plus, four in (
            ("earlier", 1587, 1129, (1499, 108, 82, 1013), (1249, 9, 17, 776)),
            ("yesterday", 5550, 17227, (5264, 85, 230, 16996), (4599, 11, 10, 15131)),
        ):
            rows = [r[name] for r in both]
            self.assertEqual(sum(r["wanted"] for r in rows), wanted)
            self.assertEqual(sum(r["unwanted"] for r in rows), unexpected)
            for m, target in (("plus1", plus), ("four", four)):
                self.assertEqual(
                    tuple(
                        sum(r["methods"][m][key] for r in rows)
                        for key in ("tp", "fp", "fn", "tn")
                    ),
                    target,
                )

    def test_real_gaps_do_not_have_ground_truth(self):
        both = study.read()["summary"].values()
        for name, total, missing in (
            ("gapEarlier", 61, 47),
            ("gapYesterday", 653, 498),
        ):
            self.assertEqual(sum(r[name]["unresolved"] for r in both), total)
            self.assertEqual(
                sum(r[name]["methods"]["plus1"]["missing"] for r in both), missing
            )
            for panel in both:
                self.assertNotIn("tp", panel[name]["methods"]["plus1"])

    def test_equal_is_not_just_same_decision(self):
        row = study.summarize(
            {"1=======": 2, "11111111": 5, "0=======": 7, "01111111": 3},
            actual=False,
            last=False,
        )
        result = row["methods"]["plus1"]
        self.assertEqual((result["tp"], result["tn"], result["fp"]), (7, 7, 3))
        self.assertEqual((result["equalYes"], result["equalNo"]), (2, 7))

    def test_partial_consensus(self):
        row = study.summarize({"?1---!--": 2, "?0---0!-": 3}, actual=True, last=True)
        self.assertEqual(row["methods"]["plus1and2"]["conflict"], 2)
        self.assertEqual(row["methods"]["eitherSide"]["conflict"], 3)
        self.assertEqual(row["methods"]["four"]["missing"], 5)

    def test_reject_cross_method_inconsistency(self):
        for tag in (
            "0-===1--",
            "1!===" + "---",
            "0====1--",
            "00000!00",
            "1=----==",
            "1====??=",
            "p",
        ):
            with self.assertRaises(ValueError, msg=tag):
                study.summarize({tag: 1}, actual=False, last=True)

    def test_reject_imputed_truth(self):
        for tag in ("?=======", "1-------", "?11-"):
            with self.assertRaises(ValueError):
                study.summarize({tag: 1}, actual=True, last=False)

    def test_reject_bad_weights(self):
        for n in (True, 0, -1, 1.5):
            with self.assertRaises(ValueError):
                study.summarize({"n": n}, actual=True, last=True)

    def test_changed_denominator(self):
        data = study.read()["panels"]
        for k in study.KEYS:
            bad = deepcopy(data)
            bad["2"]["counts"][k] += 1
            with self.assertRaises(ValueError):
                study.build(bad)

    def test_reject_malformed_input(self):
        for raw in (
            b"",
            b"S 1 188916712 1180 0",
            b"1 ep 20",
            b"S 2 0 987 1 2 3 4 5 6 7 8",
        ):
            with self.assertRaises(ValueError):
                study.parse(raw)

    @unittest.skipUnless(shutil.which("g++"), "C++17 reducer needs g++")
    def test_fixture_against_separate_oracle(self):
        table, expected = synthetic()
        with tempfile.TemporaryDirectory() as home:
            binary = Path(home) / "stitch"
            study.compile_reducer(binary)
            lines = (
                subprocess.check_output([binary], input=table, text=False)
                .decode()
                .splitlines()
            )
        actual = {}
        for line in lines:
            if line.startswith("S "):
                continue
            group, tag, n = line.split()
            self.assertEqual(group, "1")
            self.assertNotIn(tag, actual)
            actual[tag] = int(n)
        self.assertEqual(actual, expected)
