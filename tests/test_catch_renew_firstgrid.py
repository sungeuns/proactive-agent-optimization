import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

from optional import catch_renew_firstgrid as trials
from optional import catch_renew_firstgrid_latest as recent
from tools import offerwatch_renew_firstgrid_split as split

arms = trials.arms
reader = arms.reader
sell = reader.sell
latest = recent.latest
NOW = recent.AT


def goods(i, price=118000):
    return {
        "id": i,
        "sku": f"OW-{i:02}",
        "price": price,
        "name": "여행 가방",
        "stock": True,
        "start": NOW,
        "stop": NOW + 3600,
    }


class Paired(unittest.TestCase):
    def test_names(self):
        rows = [goods(i) for i in range(1, 101)]
        rows[9]["name"] = '</script><script>alert(1)</script> & "시작"'
        docs = arms.snapshot(rows, "")
        self.assertEqual(docs["graph"].count("<script"), 1)
        for mode in ("plain", "linked", "both"):
            self.assertEqual(reader.read(docs["graph"], mode), rows)
        self.assertEqual(reader.read(docs["html"], "plain"), rows)
        self.assertEqual(reader.read(docs["reflow"], "plain"), rows)

    def test_duplicate(self):
        for item in (goods(1), goods(2) | {"sku": "OW-01"}):
            with self.assertRaises(ValueError):
                sell.render([goods(1), item], "linked")

    def test_bad_rows(self):
        for bad in (
            {"id": True},
            {"stock": 1},
            {"price": 0},
            {"price": 1.1},
            {"start": NOW + 3600},
            {"name": "x\u202ey"},
            {"sku": "../OW"},
            {"extra": "bad"},
        ):
            with self.assertRaises(ValueError):
                sell.render([goods(1) | bad], "plain")

    def test_disagreement(self):
        doc = sell.render([goods(1)], "linked")
        for s in [
            doc.replace("118,000", "105,000"),
            doc.replace("InStock", "OutOfStock"),
            doc.replace("KRW", "USD"),
            doc.replace("OW-01", "OW-02", 1),
            doc[:-16],
            doc.replace("118000", '118000","price":"118000'),
        ]:
            with self.assertRaises(ValueError):
                reader.read(s)

    def test_unknown(self):
        with self.assertRaises(ValueError):
            reader.read(sell.render([goods(1)], "plain"), "linked")

    def test_hold(self):
        before = [goods(1)]
        now = [goods(1, 105000)]
        watch = arms.watches(before, "sale")
        self.assertEqual(reader.candidates(now, watch, NOW), [1])
        for moment in (NOW - 1, NOW + 3600):
            self.assertFalse(reader.candidates(now, watch, moment))
        self.assertFalse(reader.candidates(now, arms.watches(before, "off"), NOW))
        with self.assertRaises(ValueError):
            reader.candidates([now[0] | {"sku": "OTHER"}], watch, NOW)


class Private(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "watch.sqlite"
        self.doc = {
            "store": "local",
            "asof": NOW,
            "public": [goods(i) for i in range(1, 101)],
        }
        self.watch = {
            "store": "local",
            "items": [{"id": 1, "sku": "OW-01", "enabled": True, "cap": 110000}],
        }

    def make(self, dt, price=118000):
        self.doc["asof"] = NOW + dt
        self.doc["public"][0]["price"] = price
        path = self.root / f"p{dt}"
        split.publish(self.doc, path)
        return path

    def run_read(self, path, sec=60):
        return split.visit(path, self.watch, self.db, NOW + sec)

    def test_revisit(self):
        self.assertFalse(self.run_read(self.make(0))["check_cart"])
        sale = self.make(10, 105000)
        self.assertEqual(self.run_read(sale)["check_cart"][0]["sku"], "OW-01")
        self.assertFalse(self.run_read(sale)["check_cart"])
        self.run_read(self.make(20))
        self.assertTrue(self.run_read(self.make(30, 105000))["check_cart"])

    def test_together(self):
        self.run_read(self.make(0))
        sale = self.make(10, 105000)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.run_read, [sale] * 4))
        self.assertEqual(sum(len(r["check_cart"]) for r in results), 1)

    def test_downgrade(self):
        prior = self.make(0)
        self.run_read(self.make(10))
        with self.assertRaises(ValueError):
            self.run_read(prior)
        self.assertTrue(self.run_read(self.make(12, 100000))["check_cart"])

    def test_no_lookahead(self):
        path = self.make(5)
        for dt in (0, 306):
            with self.assertRaises(ValueError):
                self.run_read(path, dt)

    def test_tamper(self):
        p = self.make(10)
        part = p / f"sku-{split.bucket('OW-01', 32):02}.html"
        part.write_bytes(part.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.run_read(p)

    def test_aggregate(self):
        self.watch["items"].append(
            {"id": 2, "sku": "OW-02", "cap": 110000, "enabled": True}
        )
        self.assertEqual(self.run_read(self.make(1))["pages"], ["all.html"])

    def test_stop(self):
        self.run_read(self.make(0))
        self.watch["items"][0]["enabled"] = False
        self.assertFalse(self.run_read(self.root / "absent")["pages"])
        self.watch["items"][0]["enabled"] = True
        self.assertFalse(self.run_read(self.make(25, 105000))["check_cart"])

    def test_cross_day(self):
        self.doc["public"][0]["stop"] += 86400
        rows = split.pages(self.doc)
        key = split.bucket("OW-01", 32)
        self.assertNotIn(f"text-{key:02}.html", rows)
        self.assertIn(f"sku-{key:02}.html", rows)

    def offer(self):
        return {
            "store": "local",
            "id": 1,
            "sku": "OW-01",
            "quantity": 1,
            "stock": True,
            "currency": "KRW",
            "price": 105000,
            "fee": 5000,
            "total": 110000,
            "at": NOW + 36,
            "stop": NOW + 3600,
        }

    def test_recover(self):
        self.run_read(self.make(0))
        path = self.make(10, 105000)
        self.run_read(path)
        args = (path, self.watch, self.db)
        self.assertEqual(
            split.visit(*args, NOW + 60, include_pending=True)["check_cart"][0]["id"], 1
        )
        over = self.offer() | {"fee": 5001, "total": 110001}
        self.assertEqual(split.review(*args, over, NOW + 60)["action"], "over")
        self.assertEqual(
            split.review(*args, self.offer(), NOW + 60)["action"], "eligible"
        )
        with self.assertRaises(ValueError):
            split.review(*args, self.offer(), NOW + 60)
        self.assertFalse(
            split.visit(*args, NOW + 60, include_pending=True)["check_cart"]
        )

    def test_preview_rejects(self):
        self.run_read(self.make(0))
        path = self.make(10, 105000)
        self.run_read(path)
        args = (path, self.watch, self.db)
        for other in (
            {"sku": "OW-02"},
            {"store": "another"},
            {"quantity": True},
            {"quantity": 2},
            {"total": 109999},
            {"stock": False},
            {"at": NOW + 29},
            {"at": NOW + 61},
            {"stop": NOW + 3601},
            {"currency": "JPY"},
            {"price": 104999, "total": 109999},
        ):
            with self.assertRaises((ValueError, KeyError)):
                split.review(*args, self.offer() | other, NOW + 60)
        self.watch["items"][0]["enabled"] = False
        with self.assertRaises(ValueError):
            split.review(*args, self.offer(), NOW + 60)

    def test_changed_store(self):
        self.watch["store"] = "somewhere"
        with self.assertRaises(ValueError):
            self.run_read(self.make(0))

    def test_missing(self):
        self.doc["public"].pop(0)
        with self.assertRaises((KeyError, ValueError)):
            self.run_read(self.make(0))


class Latest(unittest.TestCase):
    def test_budget(self):
        self.assertEqual([d["products"] for d in latest.demo()], [100, 200, 253])
        self.assertEqual(
            [d["reachedFirst"] for d in latest.demo()], [False, False, True]
        )

    def test_latest(self):
        raw = latest.publish(recent.synthetic(101, True))
        read = Mock(side_effect=raw.__getitem__)
        d = latest.collect(read, recent.OLD, NOW + 100, 2)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(len(d["rows"]), 101)
        self.assertEqual(d["rows"][0]["price"], 106099)
        self.assertEqual(d["checkpoint"]["end"], 1401)

    def test_partial(self):
        data = latest.publish(recent.synthetic(101))
        p = latest.collect(data.get, recent.OLD, NOW + 100, 1)
        self.assertIsNone(p["checkpoint"])
        self.assertEqual(p["action"], "partial")

    def test_rollback_stale_and_reset(self):
        data = latest.publish(recent.synthetic(100))
        for prev, tick in (
            ({"run": "other", "end": 12}, NOW + 61),
            ({"run": "grid", "end": 1301}, NOW + 61),
            (recent.OLD, NOW + 361),
        ):
            self.assertEqual(latest.safe(data.get, prev, tick)["action"], "refresh_all")

    def test_lost(self):
        data = latest.publish(recent.synthetic(120))
        other = latest.publish(recent.synthetic(122))
        key = "grid-1320-1.html"
        for val in (None, "truncated", other["grid-1322-1.html"]):
            got = latest.safe((data | {key: val}).get, recent.OLD, NOW + 61, 3)
            self.assertEqual(got["action"], "refresh_all")
            self.assertFalse(got["rows"])

    def test_corrupt(self):
        data = latest.publish(recent.synthetic(120))
        data["latest.html"] = data["latest.html"].replace("1320,1319", "1320,1320")
        self.assertEqual(
            latest.safe(data.get, recent.OLD, NOW + 61, 3)["action"], "refresh_all"
        )


class Timed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stores = json.loads(trials.RAW.read_bytes())["stores"]

    def test_pinned(self):
        self.assertEqual(trials.check()["totals"]["graph"]["display"], 24)

    def test_reject_edits(self):
        shop = self.stores[0]
        for field in ("time", "price", "budget", "false", "clock", "order"):
            v = deepcopy(shop["trials"][0])
            if field == "time":
                v["screen"][0]["shown"] = v["stop"]
            if field == "price":
                v["decisions"]["html"]["quote"]["result"]["items"] += 1
            if field == "budget":
                v["hits"].append(v["hits"][0])
            if field == "false":
                v["screen"].append(v["screen"][0])
            if field == "clock":
                v["start"] = v["stop"] + 1
            if field == "order":
                v["closed"]["orders"] = 1
            with self.assertRaises(ValueError):
                trials.validate(v, shop["ids"])
