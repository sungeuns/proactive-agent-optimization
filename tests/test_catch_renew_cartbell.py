"""Public events, UI evidence and adversarial checks against the paired study."""

import io
import json
import unittest
import zipfile
from copy import deepcopy

from optional import catch_renew_cartbell as study
from optional import catch_renew_cartbell_duration_report as ttl
from optional import catch_renew_cartbell_kit as kit
from optional.catch_renew_cartbell_score import score
from tools import offerwatch_renew_cartbell as c
from tools.offerwatch_renew_cartbell_timing import schedule


class PublicTest(unittest.TestCase):
    def fresh(self):
        return c.Publisher("demo", "04524", "queen", ["Q", "S"], 10000)

    def test_round_trip_including_unavailable(self):
        writer = self.fresh()
        last = None
        for n, (action, data) in enumerate(
            [
                ("check", [101000, 99000]),
                ("withdraw", []),
                ("check", [None, 120000]),
                ("check", [100000, 99999]),
            ],
            1,
        ):
            packet = writer.issue(n, n * 1000, action, data, now=n * 1000)
            last = c.cast.receive(writer.market, packet, last, now=n * 1000)
            self.assertEqual(list(last.totals), data or [None, None])
            self.assertNotIn(b"cap", packet)

    def test_abort_on_bad_source(self):
        for args in [
            (2, 3, "check", [2, True]),
            (2, 3, "check", [1]),
            (2, 3, "withdraw", ["Q"]),
            (2, 3, "check", [0, 10]),
            (3, 3, "check", [1, 2]),
            (2, 2, "withdraw", []),
            (2, 3, "unknown", []),
            (2, 3, "check", ["124", 2]),
        ]:
            with self.subTest(args=args):
                w = self.fresh()
                w.issue(1, 2, "check", [1, 2], now=3)
                with self.assertRaises(ValueError):
                    w.issue(*args, now=3)
                with self.assertRaises(ValueError):
                    w.issue(2, 3, "check", [3, 4], now=3)

    def test_no_first_or_repeated_withdrawal(self):
        w = self.fresh()
        with self.assertRaises(ValueError):
            w.issue(1, 2, "withdraw", [], now=2)
        w = self.fresh()
        w.issue(1, 3, "check", [1, 2], now=3)
        w.issue(2, 4, "withdraw", [], now=4)
        with self.assertRaises(ValueError):
            w.issue(3, 5, "withdraw", [], now=5)

    def test_strict_deadlines(self):
        for t, n in [(1, 3001), (3, 2), (9999, 10000)]:
            with self.assertRaises(ValueError):
                self.fresh().issue(1, t, "check", [1, 2], now=n)
        self.fresh().issue(1, 1, "check", [1, 2], now=3000)

    def test_bad_line(self):
        config = b'["demo","zone","size",["sku"],9000]\n'
        for bad in [
            b"",
            b"\n",
            b"[]\n",
            b'[1,1,"check",[9]]',
            b" " * 8192 + b"\n",
            b"null\n",
            b"{}\n",
        ]:
            with self.assertRaises(ValueError):
                c.serve(io.BytesIO(config + bad), io.BytesIO())

    def test_timer(self):
        for kind in ["unrelated", "decrease", "unknown"]:
            self.assertIsNone(schedule(kind, 1234, 1, 1))
        self.assertEqual(schedule("increase", 1200000, 180, 40), 980000)
        self.assertEqual(schedule("withdrawal", 120000, 180, 40), 0)
        for kind, lag in [("increase", False), ("increase", -2), ("not-a-change", 1)]:
            with self.assertRaises(ValueError):
                schedule(kind, 100, lag, 5)


class Samples(unittest.TestCase):
    def test_isolated_sample_counts_as_residue(self):
        self.assertEqual(
            score([(500, 600, "exact")], 100, 200, 300, 700),
            {"first": 0, "valid": 0, "stale": 0, "late": 0},
        )

    def test_no_coverage_during_write(self):
        self.assertEqual(
            score(
                [
                    (150, 190, "exact"),
                    (330, 340, "exact"),
                    (350, 365, "exact"),
                    (395, 405, "exact"),
                ],
                100,
                300,
                400,
                600,
            )["stale"],
            0,
        )

    def test_unknown_and_holes_break_continuity(self):
        frames = [[n * 50000, n * 50000 + 1, "exact"] for n in range(13)]
        self.assertEqual(score(frames, 0, 650000, 650010, 900000)["valid"], 599)
        frames[6][2] = "unknown"
        self.assertEqual(score(frames, 0, 650000, 650010, 900000)["valid"], 249)
        del frames[6]
        self.assertEqual(score(frames, 0, 650000, 650010, 900000)["valid"], 249)

    def test_repeated_segments_count_only_positive_spans(self):
        a = [
            (i * 10000, i * 10000 + 20, "blank" if i == 4 else "exact")
            for i in range(9)
        ]
        self.assertEqual(
            score(a, 0, 11000, 20000, 90000),
            {"first": 0, "valid": 9, "late": 60, "stale": 39},
        )


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = study.load(study.directed, "first")

    def reject(self, fn):
        doc = deepcopy(self.sample)
        fn(doc)
        with self.assertRaises((ValueError, KeyError, StopIteration)):
            study.inspect(doc, study.directed)

    def test_real_replay(self):
        self.assertEqual(study.report(), json.loads(study.OUT.read_bytes()))
        self.assertEqual(ttl.run(), json.loads(ttl.OUT.read_bytes()))

    def test_cart_check(self):
        self.reject(lambda d: d["rows"][1]["basket"].update(cart=100001))
        self.reject(lambda d: d["rows"][1]["store"].update(refresh=False))
        self.reject(lambda d: d["close"].update(counts=[0, 1, 0]))

    def test_unverified_timing(self):
        self.reject(lambda d: d["rows"][2]["packets"][0].update(sent=0))
        self.reject(lambda d: d["rows"][1]["packets"][1].update(data=[100001]))
        self.reject(lambda d: d["rows"][1]["store"].update(after=0))

    def test_wake_evidence(self):
        self.reject(lambda d: d["trial"]["stream"]["reviews"][0]["events"].pop())
        self.reject(lambda d: d["trial"]["stream"]["capture"]["events"].pop())
        self.reject(lambda d: d["trial"]["stream"]["batches"].pop())
        self.reject(lambda d: d["trial"]["stream"]["stats"][1].__setitem__(1, 0))

    def test_display_mismatch(self):
        self.reject(
            lambda d: d["trial"]["stream"]["capture"]["frames"][0][0].__setitem__(
                -1, "wrong"
            )
        )

    def test_separate_channels(self):
        self.reject(lambda d: d["trial"].update(interfaces=["lo", "extra"]))
        self.reject(lambda d: d["market"].update(zone="another"))
        self.reject(lambda d: d["trial"].update(model_calls=1))

    def test_kit_previews(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(bundle.read("readings.jsonl"), kit.readings())
            self.assertEqual(bundle.read("실습.html"), kit.source(kit.PAGE))
            self.assertNotIn("private", bundle.namelist())
        with self.assertRaises(ValueError):
            kit.attach(b"const observed = [];")


class ConservativeTiming(unittest.TestCase):
    def test_bounds_and_outward_rounding(self):
        from optional.catch_renew_cartbell_bounds import compare

        report = compare([(5, 7, False, False)], [(3, 6, False, False)])
        self.assertEqual(report["minimumHundredths"], 83)
        self.assertEqual(report["maximumHundredths"], 234)
        self.assertIsNone(
            compare([(5, 6, False, False)], [(0, 2, False, False)])["maximumHundredths"]
        )

    def test_require_continuous_and_visible_early(self):
        from optional.catch_renew_cartbell_bounds import compare

        for bad in [
            None,
            (1, 2, True, False),
            (1, 2, False, True),
            (3, 2, False, False),
        ]:
            with self.assertRaises(ValueError):
                compare([bad], [(1, 4, False, False)])

    def test_advance_benefit_only_on_planned_events(self):
        from optional.catch_renew_cartbell_bounds import audit

        for module in [study.directed, study.duration]:
            result = audit(module)
            self.assertGreater(result["planned"]["minimumHundredths"], 1000)
            self.assertLess(result["all"]["maximumHundredths"], 1000)
            self.assertLessEqual(result["surprise"]["minimumHundredths"], 100)
            self.assertGreaterEqual(result["surprise"]["maximumHundredths"], 100)
