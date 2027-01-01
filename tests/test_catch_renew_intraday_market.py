import random
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_intraday_market as m
from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_intraday_signal as signals


def mask(values):
    return sum(1 << h for h, yes in enumerate(values) if yes)


def oracle(prior, initial, yesterday, prices):
    cap = initial * 95 // 100
    minimum = (initial * 5 + 99) // 100

    def good(x):
        return book.decision(prior, x, cap, minimum) == "candidate"

    hit = mask(map(good, prices))
    if not hit:
        return None
    active = mask(x is not None for x in prices)
    methods = []
    for mode in ("all", "low", "two", "three"):
        pub = signals.Publisher(mode)
        methods.append(mask(pub.step(x)[0] for x in prices))
    before = -1 if yesterday is None else int(good(yesterday))
    return (active, hit, *methods, before, -1)


def fixture():
    """Generate independent toy archives that can only qualify on the last day."""
    rng = random.Random(80971)
    stream = []
    hist = {}
    for cohort, first, last, extra in ((1, 16328, 16412, 0), (2, 16658, 16699, 2)):
        expected = Counter()
        hist[cohort] = expected
        for i in range(240):
            product = f"p{i}"

            def emit(h, total, t=0, flag="yes", key=product, extra=extra, last=last):
                stamp = (last * 24 + h) * 3600 + t
                unit = total - 100
                row = [
                    key,
                    str(stamp),
                    "seller",
                    f"{unit // 100}.{unit % 100:02}",
                    "x",
                    "x",
                    "x",
                    "1.00",
                    "x",
                    "x",
                    "x",
                    "x",
                    "no",
                    flag,
                ] + ["x"] * extra
                stream.append("\t".join(row))

            initial = rng.choice([10000, 10001, 10100])
            emit((first - last) * 24, initial)
            prior = [rng.choice([9500, 9900, 10000, 10500]) for _ in range(7)]
            for j, x in enumerate(prior):
                emit(24 * (j - 7), x)
            previous = rng.choice([None, 9100, 10000])
            if previous:
                emit(-1, previous)
            prices = [
                rng.choice([None, 9000, 9200, 9300, 9400, 9500, 9501, 10000])
                for _ in range(24)
            ]
            prices[-1] = 9500
            for h, x in enumerate(prices):
                if x is not None:
                    emit(h, 7000, t=1)
                    emit(h, x)
                elif h % 3 == 0:
                    emit(h, 9000, flag="no")
                elif h % 3 == 1:
                    emit(h, 8700)
                    emit(h, 8300)
            row = oracle(prior, initial, previous, prices)
            if row:
                expected[row] += 1
    return ("\n".join(stream) + "\n").encode(), hist


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = m.read()

    def test_control(self):
        counts = sum(
            (Counter(p["counts"]) for p in self.data["panels"].values()), Counter()
        )
        self.assertEqual(
            [
                counts[k]
                for k in ("priorAndOpening", "withinOpening", "watch", "opportunities")
            ],
            [1550900, 7820, 1504909, 13619],
        )
        self.assertEqual(
            [counts[k] for k in ("riseOrFall", "lower", "two", "three")],
            [670904, 104081, 189398, 282493],
        )

    def test_recovery(self):
        panels = [x["all"]["methods"] for x in self.data["summary"].values()]

        def metric(method, name):
            return sum(x[method][name] for x in panels)

        self.assertEqual(metric("every24", "sameSlot"), 5550)
        self.assertEqual(metric("every1", "nextSlot"), 11395)
        self.assertEqual(metric("two", "nextSlot") - metric("low", "nextSlot"), 451)
        self.assertEqual(metric("three", "twice") - metric("two", "twice"), 212)

    def test_missing(self):
        self.assertIn("uncertainReturn", m.edges(5, 5, -1, -1))
        self.assertIn("return", m.edges(7, 5, -1, -1))
        self.assertIn("overnight", m.edges(7, 1, 1, -1))
        self.assertIn("nextDay", m.edges(1 << 23, 1 << 23, -1, 1))
        self.assertIn("boundedOne", m.edges(7, 2, -1, -1))

    def test_later_only_by_next_open(self):
        after = Counter()
        for panel in self.data["panels"].values():
            for valid, hit, _, _, _, _, before, nxt, n in panel["patterns"]:
                if not hit & 1:
                    after["dark" if not valid & 1 else "above"] += n
                    after[nxt] += n
                    if valid & 1 and nxt == 0:
                        after["between"] += n
                if hit.bit_count() == 1 and "inside" in m.edges(
                    valid, hit, before, nxt
                ):
                    after["isolated"] += n
        self.assertEqual(
            after,
            {
                "dark": 488,
                "above": 7581,
                -1: 709,
                0: 2320,
                1: 5040,
                "between": 2285,
                "isolated": 1299,
            },
        )

    def test_delay_and_recheck(self):
        steps = [96000, 99000, 99000, 100000, 100000, 100000]
        sequence = [None] * (24 - len(steps)) + steps
        hit = mask(x is not None for x in sequence)
        change = mask(
            x["signal"] for x in signals.replay(sequence, 100000, "all")["rows"]
        )
        result = {}
        for k in signals.MODES:
            trigger = mask(
                x["signal"] for x in signals.replay(sequence, 100000, k)["rows"]
            )
            result[k] = dict(
                zip(m.METRICS, m.measure(hit, hit, change, trigger), strict=True)
            )
        self.assertEqual(result["low"]["refreshed"], 1)
        self.assertEqual(result["low"]["nextSlot"], 0)
        self.assertEqual(result["two"]["nextSlot"], 1)
        self.assertEqual(result["two"]["twice"], 0)
        self.assertEqual(result["three"]["twice"], 1)
        self.assertEqual(result["three"]["secondChecks"], 3)

    def test_only_before_midnight(self):
        x = 1 << 23
        self.assertEqual(m.measure(x, x, x, m.FULL), (1, 1, 0, 0, 0, 0, 0, 0, 0, 0))

    def test_all_phases(self):
        for step in m.INTERVALS:
            self.assertEqual(sum(m.schedule(step, i) for i in range(step)), m.FULL)
            self.assertEqual(m.schedule(step).bit_count(), 24 // step)
        for args in ((0, 0), (3, -1), (6, 6)):
            with self.assertRaises(ValueError):
                m.schedule(*args)

    def test_untrusted_evidence(self):
        data = deepcopy(self.data["panels"])
        data["2"]["counts"]["priorWeek"] += 1
        with self.assertRaises(ValueError):
            m.build(data)
        for raw in (b"", b"S 3 1 1", b"2 123", b"S 1 188916712 1180 2"):
            with self.assertRaises(ValueError):
                m.parse(raw)

    def test_masks(self):
        valid = [7, 2, 7, 3, 7, 7, 0, -1, 1]
        m.validate_row(valid)
        for i, v in (
            (0, 3),
            (1, 0),
            (2, 3),
            (3, 1),
            (4, 3),
            (5, 5),
            (6, 2),
            (7, -2),
            (8, False),
            (8, 0),
        ):
            row = list(valid)
            row[i] = v
            with self.assertRaises(ValueError):
                m.validate_row(row)

    @unittest.skipUnless(shutil.which("g++"), "C++17 required for synthetic raw data")
    def test_cpp_against_python(self):
        data, expected = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "hourly"
            m.compile_reader(binary)
            out = subprocess.check_output([binary], input=data)
        actual = {1: Counter(), 2: Counter()}
        for line in out.decode().splitlines():
            if not line.startswith("S "):
                period, *row, n = map(int, line.split())
                m.validate_row([*row, n])
                actual[period][tuple(row)] += n
        self.assertEqual(expected, actual)
