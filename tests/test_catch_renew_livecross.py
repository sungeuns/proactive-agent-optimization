import base64
import csv
import gzip
import io
import json
import re
import unittest
import zipfile
from itertools import product
from unittest.mock import patch

from optional import catch_renew_livecross as study
from optional import catch_renew_livecross_card as cards
from optional import catch_renew_livecross_kit as kit
from optional import catch_renew_livecross_store as store
from tools import offerwatch_renew_livecross_card as card
from tools import offerwatch_renew_livecross_replay as replay
from tools import offerwatch_renew_livecross_window as window

ROOT = kit.ROOT
SAMPLE = ROOT / "examples/renew-livecross/sample.csv"


class Archive(unittest.TestCase):
    def setUp(self):
        self.scope = {
            "shop": "demo",
            "block": "delivery",
            "zone": "A",
            "codes": ["A", "B"],
            "until": 200000000,
        }
        self.rows = [
            [2, 1, [120000, 1]],
            [3, 11, [100000, None]],
            [4, 5001, [90000, 1]],
        ]
        self.raw = window.seal(self.scope, self.rows, now=5100)

    def receive(self, packet, now=5100):
        return window.restore(self.scope, self.rows[0], packet, now=now)

    def test_older_prices_are_not_current(self):
        self.assertEqual(self.receive(self.raw, 8000), self.rows[1:])
        for now in (5000, 8001):
            with self.assertRaises(ValueError):
                self.receive(self.raw, now)
        with self.assertRaises(ValueError):
            window.seal(self.scope, self.rows[:2], now=5100)

    def test_age_and_length(self):
        rows = [self.rows[0], [3, 86400001, [2, 2]]]
        packet = window.seal(self.scope, rows, now=86400001)
        with self.assertRaises(ValueError):
            self.receive(packet, 86400002)
        rows = [[i + 1, i + 1, [1, 2]] for i in range(130)]
        self.assertTrue(window.seal(self.scope, rows[:-1], now=130))
        with self.assertRaises(ValueError):
            window.seal(self.scope, rows, now=130)

    def test_bad_anchors_and_markets(self):
        for alt in (
            {"zone": "B"},
            {"until": 7000},
            {"codes": ["B", "A"]},
            {"block": "other"},
            {"shop": "demo2"},
        ):
            with self.assertRaises(ValueError):
                window.restore(self.scope | alt, self.rows[0], self.raw, now=5100)
        for prior in (None, self.rows[1], [2, 1, [119999, 1]], [2, 1, [120000, True]]):
            with self.assertRaises(ValueError):
                window.restore(self.scope, prior, self.raw, now=5100)

    def test_dropped_out_of_order_and_duplicates(self):
        for row in (
            [4, 11, [1, 2]],
            [2, 11, [1, 2]],
            [3, 1, [1, 2]],
            [3, 3, [True, 2]],
            [3, 10, [0, 2]],
        ):
            data = json.loads(gzip.decompress(self.raw))
            data[3][1] = row
            with self.assertRaises(ValueError):
                self.receive(window.fg.pack(data))

    def test_invalid_stream(self):
        for raw in (
            self.raw[:-2],
            self.raw + b"x",
            self.raw + self.raw,
            b"a" * 65537,
            gzip.compress(b"0" * 120000),
        ):
            with self.assertRaises(ValueError):
                self.receive(raw)

    def test_process(self):
        line = json.dumps({"market": self.scope, "rows": self.rows}).encode() + b"\n"
        out = io.BytesIO()
        with patch.object(window.fg, "clock", return_value=5100):
            window.serve(io.BytesIO(line), out)
            for bad in (
                line[:-1],
                line.replace(b'"market"', b'"private":0,"market"'),
                line.replace(b'"rows"', b'"rows":[],"rows"'),
            ):
                with self.assertRaises(ValueError):
                    window.serve(io.BytesIO(bad), out)
        self.assertEqual(out.getvalue(), base64.b64encode(self.raw) + b"\n")

    def test_live_sse_does_not_relax_time(self):
        m = window.market(self.scope)
        prev = window.fg.Quote(m, 2, 1, (120000, 1))
        old = window.fg.Quote(m, 3, 11, (100000, None))
        tip = window.fg.Quote(m, 4, 5001, (90000, 1))
        raw = (
            window.cast.event(old, prev)
            + window.cast.PING
            + window.cast.event(tip, old)
        )
        with patch.object(window.fg, "clock", return_value=5100):
            data = [self.scope, "stream", self.rows[0], None, base64.b64encode(raw)]
            with self.assertRaises(ValueError):
                window.decode(window.cast, data)
            data[1] = "window"
            data[4] = base64.b64encode(self.raw)
            self.assertEqual(window.decode(window.cast, data), self.rows[1:])


class Seller(unittest.TestCase):
    def test_all_thresholds(self):
        for seq in product((None, 1, 2, 3), repeat=6):
            item = card.evidence(47, seq)
            for cap in (1, 2, 3):
                self.assertEqual(card.lookup(item, cap), cards.decision(seq, 47, cap))

    def test_equal_high_points_and_unknown(self):
        self.assertEqual(
            card.evidence(2, [9, 8, None, 7, 7, 3, 2]), [2, [[7, 3], [6, 7]]]
        )
        self.assertEqual(card.evidence(2, [9, 8, None, 7, None]), [None, []])

    def test_no_wake_leak(self):
        raw = SAMPLE.read_bytes()
        for kind in ("html", "json"):
            a = card.example(raw, 1, 19, kind)
            self.assertEqual(
                card.example(raw.replace(b",0\n", b",1\n"), 1, 19, kind), a
            )
            self.assertNotIn(b"wake", a)
            self.assertEqual(
                card.local_roundtrip(a, kind), card.make(1, card.columns(raw))
            )

    def test_prices(self):
        doc = cards.compute()
        self.assertEqual(doc, json.loads(cards.OUT.read_bytes()))
        self.assertEqual(sum(g["comparisons"] for g in doc["cases"].values()), 29274)
        for k in ("sparse", "fall"):
            costs = doc["sizes"][k]
            self.assertGreater(
                costs["card"][1], min(costs["full"][1], costs["edits"][1])
            )

    def test_csv(self):
        raw = SAMPLE.read_bytes()
        baseline = replay.compare(raw, 100000)
        self.assertEqual(
            [w["entry"] for w in baseline["windows"] if w["entry"]], [2, 6, 15, 19]
        )
        self.assertEqual(baseline["methods"]["endpoints"]["false"], 1)
        self.assertEqual(
            replay.compare(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"), 100000),
            baseline,
        )
        for s in (
            b"",
            raw + b"\n",
            raw.replace(b"124000", b"0124000"),
            raw.replace(b"82000", b"-1"),
            raw.replace(b"\n2,", b"\n3,"),
            raw[:-2] + b"0\n",
            raw.replace(b"watched", b"sku"),
            raw.replace(b"124000", b"=1+2"),
        ):
            with self.assertRaises((ValueError, csv.Error)):
                replay.parse(s)
        for cap in (0, True, 1.0, 3000000001):
            with self.assertRaises(ValueError):
                replay.compare(raw, cap)

    def test_match_carts(self):
        session = store.read()["sessions"][0]
        for zone in ("04524", "63122"):
            self.assertEqual(
                store.table(session, zone),
                (SAMPLE.parent / f"store-{zone}.csv").read_bytes(),
            )


class Trials(unittest.TestCase):
    def test_results(self):
        r = study.compute()
        self.assertEqual(r, json.loads(study.OUT.read_bytes()))
        self.assertEqual([r[k]["validTimely"] for k in study.ARMS], [8, 18, 44, 44])
        self.assertEqual(r["endpoints"]["falseVisible"], 6)
        self.assertEqual(r["over3s"]["validTimely"], 8)
        self.assertEqual(r["history"]["bytes"], r["adjacent"]["bytes"])

    def test_refuse_changed_evidence(self):
        for which in ("entry", "duplicate", "missing", "order", "operation", "times"):
            doc = study.load("first")
            row = doc["runs"][2]["rows"][1]
            r = row["results"][0]
            if which == "entry":
                r["entry"] += 1
            elif which == "duplicate":
                r["repeat"] = "won"
            elif which == "missing":
                row["capture"]["events"].pop("1")
            elif which == "order":
                row["capture"]["frames"][1][1][0] = 0
            elif which == "operation":
                r["events"].pop()
            else:
                row["times"][-1] = row["times"][0]
            with self.assertRaises((ValueError, RuntimeError, AssertionError)):
                list(study.inspect(doc, "first"))

    def test_unknown_breaks_span(self):
        row = study.load("first")["runs"][2]["rows"][1]
        for i, sample in enumerate(row["capture"]["frames"]):
            if i % 15 == 0:
                sample[0][-1] = "unknown"
        self.assertFalse(next(study.pixels(row))["timely"])

    def test_kit(self):
        raw = kit.bundle()
        self.assertEqual(
            raw,
            kit.KIT.read_bytes()
            if kit.KIT.exists()
            else (ROOT / kit.KIT.name).read_bytes(),
        )
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            html = z.read("실습.html")
            data = base64.b64decode(
                re.search(rb'const kit =\s*"([^"]+)"', html)[1], validate=True
            )
            with zipfile.ZipFile(io.BytesIO(data)) as embedded:
                self.assertEqual(
                    set(z.namelist()) - {"실습.html"}, set(embedded.namelist())
                )
                for name in embedded.namelist():
                    self.assertEqual(embedded.read(name), z.read(name))
