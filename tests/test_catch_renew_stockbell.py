"""Evidence, consent, input boundaries and repeatable comparisons for StockBell."""

import io
import json
import unittest
import zipfile
from copy import deepcopy

from optional import catch_renew_stockbell as study
from optional import catch_renew_stockbell_kit as kit
from tools import offerwatch_renew_stockbell as wire
from tools import offerwatch_renew_stockbell_compare as replay

MARKET = {
    "shop": "seller",
    "zone": "north",
    "block": "fixed",
    "codes": ["OW-A"],
    "until": 300000,
}


class Wire(unittest.TestCase):
    def test_no_guess_in_kit(self):
        with self.assertRaises(ValueError):
            wire.Gate(MARKET, [["OW-A", 99000]], "guess")
        with self.assertRaises(ValueError):
            wire.Publisher(MARKET | {"cap": 80000}, "json")
        with self.assertRaises(ValueError):
            wire.Publisher(MARKET | {"codes": ["OW-A", "OW-B"]}, "html")

    def test_status_and_value(self):
        for fmt in wire.FORMATS:
            for invalid in (
                (True, "ready"),
                (None, "ready"),
                (0, "ready"),
                (3000000001, "ready"),
                (1, "held"),
                (44, "unknown"),
                (None, "preorder"),
            ):
                w = wire.Publisher(MARKET, fmt)
                with self.assertRaises(ValueError):
                    w.issue(1, 10, *invalid, now=10)
                with self.assertRaises(ValueError):
                    w.issue(1, 10, 1, "ready", now=10)

    def test_canonical_only(self):
        for fmt, raw in (
            ("html", b'<data value="42" data-status="ready">41</data>'),
            ("html", b'<data value="01" data-status="ready">01</data>'),
            ("html", b'<data value="" data-status="held"></data> '),
            ("json", b'{"total":1,"total":2,"status":"ready"}'),
            ("json", b'{"total":null,"status":"held","customer":42}'),
            ("json", b'{"status":"ready","total":100000}'),
        ):
            with self.assertRaises(ValueError):
                wire.parse(fmt, raw)

    def test_wrong_market_or_replay(self):
        for fmt in wire.FORMATS:
            w = wire.Publisher(MARKET, fmt)
            frame = w.issue(1, 100, 100000, "ready", now=200)
            self.assertEqual(wire.decode(w.market, frame, fmt, 1)[1], "ready")
            other = wire.Publisher(MARKET | {"zone": "south"}, fmt)
            for m, data, v in [
                (other.market, frame, 1),
                (w.market, frame, 2),
                (w.market, frame + frame, 1),
            ]:
                with self.assertRaises(ValueError):
                    wire.decode(m, data, fmt, v)


class Lab(unittest.TestCase):
    def test_observation_error_and_threshold(self):
        from optional import catch_renew_stockbell_bounds as bounds

        result = bounds.audit()
        self.assertEqual(result, json.loads(bounds.OUT.read_bytes()))
        self.assertEqual(result["thresholds"]["returns"]["800"], [5, 13, 13, 13])
        for case in result["intervals"]["lost"]:
            self.assertLess(case["minimumHundredths"], 100)
            self.assertGreater(case["maximumHundredths"], 100)
        self.assertLess(result["intervals"]["all"][1]["maximumHundredths"], 400)

    @classmethod
    def setUpClass(cls):
        cls.d = study.load("fast")

    def reject(self, edit):
        d = deepcopy(self.d)
        edit(d)
        with self.assertRaises((ValueError, KeyError)):
            study.inspect(d)

    def test_replay(self):
        report = study.report()
        self.assertEqual(report, json.loads(study.OUT.read_bytes()))
        a = report["returns"]
        self.assertEqual(
            (a["opportunities"], a["returns"], a["longEnough"]), (20, 14, 19)
        )
        self.assertEqual([t["timely"] for t in a["totals"]], [5, 19, 19, 19])
        self.assertEqual(a["unsupported"], [0, 6, 0, 0])
        s = report["speed"]
        self.assertEqual([t["timely"] for t in s["totals"]], [26] * 4)
        g = s["withdrawal"]
        for i, stats in enumerate(g["all"]["lanes"]):
            for k, v in stats["totals"].items():
                self.assertEqual(
                    v, sum(g[t]["lanes"][i]["totals"][k] for t in ("received", "lost"))
                )
            self.assertLess(stats["totals"]["lastUs"], stats["totals"]["blankUs"])
        self.assertEqual(
            [g[t]["count"] for t in ("all", "received", "lost", "local")],
            [24, 20, 4, 10],
        )

    def test_reservation_evidence(self):
        self.reject(lambda d: d["rows"][2]["pulse"].update(state="free"))
        self.reject(lambda d: d["rows"][2]["store"].update(held=False))
        self.reject(lambda d: d["rows"][2]["store"].update(heldEnd=1))
        self.reject(lambda d: d["rows"][2]["basket"].update(cart=100000))
        self.reject(lambda d: d["close"].update(counts=[0, 1, 0]))

    def test_transport(self):
        self.reject(lambda d: d["rows"][2]["packets"][0].update(urgent=False))
        self.reject(lambda d: d["rows"][2]["packets"][0].update(action="ready"))
        self.reject(lambda d: d["rows"][2]["packets"][4].update(delay=0))
        self.reject(lambda d: d["rows"][1]["packets"][1].update(sent=0))
        self.reject(lambda d: d["trial"]["stream"]["accepted"].append([0, 1, 2, 3]))

    def test_private_ledger_and_screen(self):
        self.reject(
            lambda d: d["trial"]["stream"]["reviews"][0].update(reason="return")
        )
        self.reject(lambda d: d["trial"]["stream"]["reviews"][0]["events"].pop())
        self.reject(lambda d: d["trial"]["stream"]["capture"]["events"].pop())
        self.reject(
            lambda d: d["trial"]["stream"]["capture"]["frames"][0][0].__setitem__(
                -1, "wrong"
            )
        )

    def test_gap_is_not_release(self):
        d = study.load("first")
        d["rows"][4]["packets"][2]["action"] = "held"
        with self.assertRaises(ValueError):
            study.packets(d)


class Local(unittest.TestCase):
    def test_archive_and_measured_stream(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("stream.csv"), kit.trace())
            self.assertEqual(z.read("실습.html"), kit.source(kit.PAGE))
            self.assertNotIn(b"allow_guess = True", z.read("gate.py"))
            self.assertNotIn(b"simulate = true", z.read("stock.cjs"))

    def test_missed_real_return(self):
        rows = replay.parse(kit.trace())
        for gap, count in [(0, 10), (1200, 9)]:
            m = replay.compare(rows, 100000, 100, gap)["methods"]
            self.assertEqual([x["timely"] for x in m.values()], [3, count, 10])
            self.assertEqual([x["unsupported"] for x in m.values()], [0, 3, 0])

    def test_expiry_and_boundaries(self):
        rows = replay.parse(b"ms,total,state\n0,,held\n1,1,ready\n602,,end\n")
        for lag, flag in [(101, "timely"), (102, "short"), (601, "late")]:
            r = replay.compare(rows, 1, lag, 0)["methods"]["confirmed"]
            self.assertEqual(r[flag], 1)
        with self.assertRaises(ValueError):
            replay.compare(rows, True, 1, 0)

    def test_trace_rejected(self):
        for text in [
            "0,,end",
            "0,3,ready\n1,,held",
            "0,,unknown\n0,,end",
            "1,,held\n2,,end",
            "0,,end\n1,,end",
            "0,1,held\n1,,end",
            "0,,ready\n1,,end",
            "0,,held\n86400001,,end",
        ]:
            with self.assertRaises(ValueError):
                replay.parse(("ms,total,state\n" + text + "\n").encode())
