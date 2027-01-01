"""A positive stock flag is not evidence of the requested number of units."""

import io
import json
import unittest
import zipfile
from copy import deepcopy
from itertools import pairwise, product
from unittest.mock import patch

from optional import catch_renew_unitbell as live
from optional import catch_renew_unitbell_audit as audit
from optional import catch_renew_unitbell_kit as kit
from tools import offerwatch_renew_unitbell as stream
from tools import offerwatch_renew_unitbell_bands as bands
from tools import offerwatch_renew_unitbell_compare as trace

M = {
    "shop": "seller",
    "zone": "north",
    "block": "fixed",
    "codes": ["OW-Q"],
    "until": 50000,
}


class Public(unittest.TestCase):
    def test_shapes(self):
        for kind, top in (("count", 5), ("flag", 1), ("pair", 2)):
            for fmt in stream.FORMATS:
                for n in range(top + 1):
                    packet = stream.Publisher(M, fmt)
                    body = packet.issue(1, 2, kind, 96000, 4000, n, now=3)
                    self.assertNotIn(b"196000", body)
                    self.assertNotIn(b"qty", body)
                    self.assertEqual(
                        stream.decode(packet.market, body, fmt, 1),
                        (2, (kind, 96000, 4000, n)),
                    )
                    other = stream.Publisher(M | {"zone": "south"}, fmt)
                    for m, v, blob in [
                        (other.market, 1, body),
                        (packet.market, 2, body),
                        (packet.market, 1, body + body),
                    ]:
                        with self.assertRaises(ValueError):
                            stream.decode(m, blob, fmt, v)

    def test_no_optimism(self):
        with self.assertRaises(ValueError):
            stream.Gate(M, [["OW-Q", 1]], ["html", 2, True, True])
        for q in (0, True, 100):
            with self.assertRaises(ValueError):
                stream.Gate(M, [["OW-Q", 1]], ["html", q, True, False])
        self.assertEqual(stream.resolve(2, ("flag", 1, 0, 1)), (None, "unknown"))
        self.assertEqual(stream.resolve(3, ("pair", 1, 0, 2)), (None, "unknown"))
        self.assertEqual(stream.resolve(1, ("pair", 1, 0, 1)), (1, "ready"))
        self.assertEqual(stream.resolve(2, ("count", 1, 0, 1)), (None, "held"))
        self.assertEqual(
            stream.resolve(99, ("count", 30000000, 30000000, 99)), (3000000000, "ready")
        )

    def test_bad_inputs_poison_writer(self):
        for case in (
            ("count", 1, 0, True),
            ("count", 0, 1, 1),
            ("unknown", 0, None, None),
            ("limit", 1, 2, 1),
            ("pair", 1, 0, 3),
            ("flag", 1, 0, 2),
            ("count", 1, 0, -1),
            ("count", 1, 0, 1000000),
            ("hold", None, None, 1),
        ):
            w = stream.Publisher(M, "html")
            with self.assertRaises(ValueError):
                w.issue(1, 2, *case, now=2)
            with self.assertRaises(ValueError):
                w.issue(1, 2, "count", 1, 1, 1, now=2)

    def test_strict_syntax(self):
        for fmt, b in [
            ("html", b'<data value="1" data-shipping="0" data-count="1">2</data>'),
            ("html", b'<data value="01" data-shipping="0" data-pair="2">01</data>'),
            ("json", b'{"unit":1,"shipping":0,"count":1,"count":3}'),
            ("json", b'{"unit":1,"shipping":0,"count":3,"qty":1}'),
            ("json", b'{"unit":true,"shipping":0,"count":3}'),
        ]:
            with self.assertRaises(ValueError):
                stream.parse(fmt, b)

    def test_coincident_limits_do_not_enable_confirmation(self):
        for enabled in [True, False]:
            w = stream.Publisher(M, "json")
            g = stream.Gate(M, [["OW-Q", 196000]], ["json", 2, enabled, False])
            with (
                patch.object(stream.fg, "clock", return_value=1000),
                patch.object(stream.prior, "us", return_value=50),
            ):
                for seq, n in enumerate((1, 1, 3), 1):
                    g.ingest(w.issue(seq, 998, "limit", None, None, n))
                    self.assertEqual(g.step(50), ([], []))
                g.ingest(w.issue(4, 999, "count", 96000, 4000, 3))
                self.assertEqual(
                    g.step(50), ([], [[0, 4, "return"]] if enabled else [])
                )
                with self.assertRaises(ValueError):
                    w.issue(5, 999, "count", 96000, 4000, 3)

    def test_delayed_or_split_confirmation(self):
        for step in (2999, 3000):
            g = stream.Gate(M, [["OW-Q", 196000]], ["html", 2, True, False])
            w = stream.Publisher(M, "html")
            for seq, t, n in [(1, 1, 1), (2, step + 1, 2)]:
                with (
                    patch.object(stream.fg, "clock", return_value=t),
                    patch.object(stream.prior, "us", return_value=1000 * t),
                ):
                    p = w.issue(seq, t, "pair", 96000, 4000, n)
                    g.ingest(p[:-1])
                    self.assertEqual(g.step(t * 1000), ([], []))
                    g.ingest(p[-1:])
                    self.assertEqual(
                        g.step(t * 1000),
                        ([], [[0, 2, "return"]] if step < 3000 and seq == 2 else []),
                    )


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = live.load("fast")

    def reject(self, change):
        d = deepcopy(self.doc)
        change(d)
        with self.assertRaises((ValueError, KeyError)):
            live.inspect(d)

    def test_data_and_pixels(self):
        data = live.report()
        self.assertEqual(data, json.loads(live.OUT.read_bytes()))
        size = data["size"]["totals"]
        self.assertEqual([x["timely"] for x in size["lanes"]], [12, 22, 22, 22])
        self.assertEqual([x["premature"] for x in size["lanes"]], [10, 0, 0, 0])
        self.assertEqual([x["seenInTime"] for x in size["lanes"]], [22] * 4)
        self.assertEqual(data["backup"]["totals"]["count"], 48)
        self.assertEqual(
            [x["timely"] for x in data["backup"]["totals"]["lanes"]], [48] * 4
        )
        self.assertEqual(data["size"]["carts"] + data["backup"]["carts"], 420)

    def test_loss_and_bounds(self):
        v = audit.report()
        self.assertEqual(v, json.loads(audit.OUT.read_bytes()))
        self.assertEqual(v["comparisons"]["oneLost"]["vsDual"][0]["clearlyFaster"], 24)
        for bounds in v["comparisons"]["bothLost"]["vsDual"]:
            self.assertLessEqual(bounds["lowerHundredths"], 100)
            self.assertGreaterEqual(bounds["upperHundredths"], 100)

    def test_consistency(self):
        self.reject(lambda d: d["rows"][2]["witness"].update(free=3))
        self.reject(lambda d: d["rows"][2]["baskets"][1].update(cart=196000))
        self.reject(lambda d: d["rows"][2]["baskets"].reverse())
        self.reject(lambda d: d["rows"][2]["pulse"].update(units=1))
        self.reject(lambda d: d["rows"][2]["store"].update(quoteStart=0))
        self.reject(lambda d: d["close"].update(counts=[1, 0, 0]))

    def test_provenance(self):
        self.reject(lambda d: d["rows"][2]["packets"][0].update(source="quote"))
        self.reject(
            lambda d: d["rows"][2]["packets"][1].update(body=["count", 96000, 4000, 2])
        )
        self.reject(lambda d: d["rows"][2]["packets"][1].update(delay=7777))
        self.reject(lambda d: d["trial"]["stream"]["reviews"][0].update(qty=1))
        self.reject(lambda d: d["trial"]["stream"]["capture"]["events"].pop())
        self.reject(
            lambda d: d["trial"]["stream"]["capture"]["frames"][0][0].__setitem__(
                -1, "wrong"
            )
        )


class Merchant(unittest.TestCase):
    def test_thresholds_retain_target(self):
        for cuts in bands.LEVELS.values():
            for q in cuts:
                for n in range(101):
                    a, b = bands.disclose(n, cuts)
                    self.assertTrue(a <= n <= b)
                    self.assertEqual(a >= q, n >= q)
                    self.assertEqual(b < q, n < q)

    def test_short_histories(self):
        for history in product([0, 1, 2, 3, None], repeat=5):
            rows = [(i * 601, 96000, 4000, x) for i, x in enumerate(history)]
            rows.append((3005, None, None, "end"))
            expected = sum(a in (0, 1) and b in (2, 3) for a, b in pairwise(history))
            d = bands.analyze(rows, 2, 196000)
            self.assertEqual(d["bands"]["pair"]["caught"], expected)
            self.assertEqual(d["bands"]["exact"]["caught"], expected)
            r = trace.compare(rows, 2, 196000, 100, 0)["methods"]["units"]
            self.assertEqual(
                [r["timely"], r["unsupported"], r["stale"]], [expected, 0, 0]
            )

    def test_missing_unknown_and_cost(self):
        rows = trace.parse(kit.trace())
        report = trace.compare(rows, 2, 196000, 100, 0)["methods"]
        self.assertEqual(
            [(d["timely"], d["unsupported"], d["stale"]) for d in report.values()],
            [(6, 5, 6813), (11, 0, 0)],
        )
        simple = trace.compare(rows, 1, 196000, 100, 0)["methods"]
        self.assertEqual(simple["flag"], simple["units"])

    def test_limit_input(self):
        for bad in [
            "0,1,1,2\n0,,,end",
            "0,1,2,-1\n1,,,end",
            "0,1,0,2",
            "0,0,0,1\n1,,,end",
            "0,1,1,?\n1,1,,end",
        ]:
            with self.assertRaises(ValueError):
                trace.parse(("ms,unit,shipping,available\n" + bad + "\n").encode())
        for q in (0, True, 100):
            with self.assertRaises(ValueError):
                trace.compare([], q, 1, 1, 0)

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("stream.csv"), kit.trace())
            self.assertNotIn(b"allow_optimistic = True", z.read("gate.py"))
            self.assertNotIn(b"simulate = true", z.read("unit.cjs"))
            self.assertEqual(z.read("실습.html"), kit.source(kit.PAGE))
