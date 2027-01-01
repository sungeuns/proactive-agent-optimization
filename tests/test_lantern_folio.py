"""Reject partial catalogs and mismatched interests. Never treat silence as expiry."""

import json
import tempfile
import unittest
from pathlib import Path

from optional import lantern_folio_cost as cost
from optional import lantern_folio_trial as trial
from tools import lantern_folio as feed
from tools import lantern_folio_local as local


def items(n):
    return [{"id": i, "sku": f"SKU{i}", "on_sale": True} for i in range(1, n + 1)]


def make(n):
    return feed.generate("demo", 500, items(n), approved=True)


def read(pages, **kw):
    return feed.collect(pages, **({"shop": "demo", "now": 505, "age": 10} | kw))


class Reader(unittest.TestCase):
    def test_boundaries(self):
        for n in (0, 1, 99, 100, 101, 199, 200, 201, 10000):
            pages = make(n)
            self.assertEqual(len(pages), max(1, (n + 99) // 100))
            self.assertEqual(read(pages), items(n))
        with self.assertRaises(ValueError):
            make(10001)

    def test_no_mixing_or_reordering(self):
        p = make(250)
        other = items(250)
        other[102]["sku"] = "CHANGED"
        new = feed.generate("demo", 500, other, approved=True)
        for bad in (
            [],
            p[:-1],
            p[::-1],
            p + p[:1],
            [p[0], new[1], p[2]],
            [p[0], p[0], p[2]],
            [p[0], p[1], p[2].replace(b"SKU205", b"SKU000")],
            [b"null"],
            [b"[" * 9900],
            [b"{}"],
        ):
            with self.assertRaises(ValueError):
                read(bad)

    def test_binding_and_time(self):
        p = make(200)
        for bad in (
            {"shop": "DEMO"},
            {"now": 511},
            {"now": 499},
            {"age": True},
            {"latest": 500},
            {"latest": 520},
        ):
            with self.assertRaises(ValueError):
                read(p, **bad)
        self.assertEqual(read(p, now=510, latest=499), items(200))
        for bad in (True, -1, None, 2**53):
            with self.assertRaises(ValueError):
                feed.generate("demo", bad, [], approved=True)
        with self.assertRaises(ValueError):
            feed.generate("demo", 500, [])

    def test_source(self):
        for key, value in (
            ("id", True),
            ("id", 0),
            ("id", 2),
            ("sku", "SKU2"),
            ("sku", "/abc"),
            ("on_sale", 1),
            ("on_sale", False),
            ("user", "1"),
        ):
            rows = items(3)
            rows[0][key] = value
            with self.assertRaises(ValueError):
                feed.generate("demo", 500, rows, approved=True)

    def test_ranges(self):
        for n in (1, 100, 101, 200, 201, 2097):
            group = feed.requests_for({n: "A"}, blocks=True)
            self.assertEqual(len(group[0]), 100)
            self.assertIn(n, group[0])
        self.assertEqual(
            feed.requests_for({101: "A", 200: "B"}, blocks=True),
            [list(range(101, 201))],
        )
        self.assertEqual(
            feed.requests_for({100: "A", 101: "B"}, blocks=False), [[100, 101]]
        )
        self.assertEqual(feed.requests_for({}, blocks=False), [])
        self.assertEqual(
            feed.requests_for({2**53 - 1: "A"}, blocks=True)[0][-1], 2**53 - 1
        )
        with self.assertRaises(ValueError):
            feed.requests_for({1: "A", 2: "A"}, blocks=False)

    def test_native_shapes(self):
        def choose(data, count=2, pages=1):
            return feed.bound(
                data, [1, 2], {1: "SKU1", 2: "OTHER"}, total=count, pages=pages
            )

        self.assertEqual(choose(json.dumps(items(2)).encode()), ["SKU1"])
        self.assertEqual(choose(b"[]", 0, 0), [])
        self.assertEqual(choose(b"[]", 0, 1), [])
        for raw, n, p in [
            (b"[]", 1, 1),
            (feed.encode(items(2)), 2, 2),
            (feed.encode(items(2)), 1, 1),
            (feed.encode(items(3)), 3, 1),
            (b'[{"id":1,"id":1,"sku":"SKU1","on_sale":true}]', 1, 1),
        ]:
            with self.assertRaises(ValueError):
                choose(raw, n, p)

    def test_export(self):
        sample = (local.EXAMPLES / "folio-sale.csv").read_bytes()
        watches = (local.EXAMPLES / "folio-watched.csv").read_bytes()
        files = local.files(sample, shop="demo", stamp=10, approved=True, total=180)
        self.assertEqual(len(files), 3)
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "draft"
            local.create(dest, files)
            with self.assertRaises(FileExistsError):
                local.create(dest, files)
            answer = local.inspect(dest, watches, shop="demo", now=11, age=3)
            self.assertEqual(
                answer, {"stamp": 10, "pages": 2, "total": 180, "check": ["LOC15"]}
            )
            page = next((dest / "offers").glob("*/2"))
            page.write_bytes(page.read_bytes().replace(b"LOC15", b"LOC16"))
            with self.assertRaises(ValueError):
                local.inspect(dest, watches, shop="demo", now=11, age=3)
        for bad in (
            sample.replace(b"LOC15", b"@id"),
            sample.splitlines()[0],
            sample.replace(b"id,sku", b"id,sku,private"),
            sample.replace(b"Z001", b"Z002"),
        ):
            with self.assertRaises(ValueError):
                local.files(bad, shop="demo", stamp=10, approved=True, total=180)


class Lab(unittest.TestCase):
    def test_full_run(self):
        doc = trial.load()
        scores = trial.verify(doc)
        self.assertEqual(
            [s["shown"] for s in scores.values()], [10, 10, 18, 22, 22, 22]
        )
        self.assertEqual(
            [s["boards"] for s in scores.values()], [52, 52, 52, 52, 26, 26]
        )
        self.assertEqual([s["db"] for s in scores.values()], [10, 10, 19, 23, 23, 23])
        for score in scores.values():
            for sku, t in score["traces"].items():
                if t.get("shown"):
                    self.assertEqual(t["total"], 100000)
                    self.assertGreater(int(sku[-2:]), 4)
                    self.assertGreaterEqual(t["visible"], 500)
                    self.assertLess(t["cleared"], 7000)
                self.assertNotEqual(sku, "LOC04")
        repaired = trial.transitions(doc)
        self.assertEqual(sum(x["retry"] for x in repaired), 5)
        self.assertEqual(sum(x["missRepaired"] for x in repaired), 0)
        self.assertEqual(sum(x["missing"] for x in repaired), 144)
        silent = [
            i + 1
            for i, x in enumerate(repaired)
            if i >= 14 and x["same"] and not x["repeat"]
        ]
        self.assertEqual(silent, [15, 16])

    def test_known_blind_spot(self):
        s = trial.load()["cases"][0]["stages"][14]
        pages = s["catalog"][1]
        a, b = pages["one"], pages["two"]
        for k in ("pages", "total", "modified"):
            self.assertEqual(a[k], b[k])
        merged = a["rows"] + b["rows"]
        self.assertEqual(len({r["id"] for r in merged}), 180)
        self.assertNotIn("LOC15", [r["sku"] for r in merged])
        self.assertEqual(pages["fixed"]["rows"][0]["sku"], "LOC15")
        self.assertEqual(pages["check"]["rows"][-1]["sku"], "LOC15")

    def test_mutation(self):
        doc = trial.load()
        c = doc["cases"][0]
        stage = c["stages"][14]
        a = stage["catalog"][1]
        record = next(x for x in c["reads"][15]["users"] if "screen" in x)
        for obj, key, bad in (
            (a["two"], "total", 181),
            (a["one"]["rows"][0], "id", 100),
            (stage["receipts"]["html"][1][0], "digest", "other"),
            (a["direct"], "path", "/elsewhere"),
            (record["cart"][1], "total", 100001),
            (record["db"], "price", 97501),
            (record["screen"], 0, stage["epoch"] + 7100),
        ):
            old = obj[key]
            obj[key] = bad
            with self.assertRaises(ValueError):
                trial.verify(doc)
            obj[key] = old

    def test_occupancy(self):
        self.assertEqual(cost.groups(300, 1), 1)
        self.assertEqual(cost.groups(300, 300), 3)
        self.assertEqual(float(cost.groups(200, 2)), 1 + 100 / 199)
        expected = cost.estimate(10000, 25, 500)
        self.assertEqual(
            expected, {"public": 5, "direct": 1, "max": 25, "average": 22.241}
        )
        with self.assertRaises(ValueError):
            cost.estimate(100, 101, 1)
