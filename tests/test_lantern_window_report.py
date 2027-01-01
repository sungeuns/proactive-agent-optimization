"""Recompute price, page budgets, deadlines and relative visibility on five fixtures."""

import io
import unittest
import zipfile
from contextlib import contextmanager

from optional import lantern_window as v
from tools import roster_kit


class Measured(unittest.TestCase):
    @contextmanager
    def invalid(self, key):
        doc = v.load(key)
        yield doc["rows"]
        with self.assertRaises((ValueError, RuntimeError)):
            v.check(key, doc)

    def test_burst(self):
        rows = []
        requests = 0
        for key in v.m.RANK:
            d = v.load(key)
            v.check(key, d)
            rows.extend(d["rows"])
            requests += d["requests"]
        self.assertEqual(requests, 331)
        data = v.totals(rows)
        self.assertEqual(
            [data[k]["success"] for k in v.w.MODES], [6, 10, 14, 24, 20, 24, 24, 0]
        )
        self.assertEqual(
            [data[k]["reads"] for k in v.w.MODES], [24, 24, 24, 72, 35, 24, 24, 24]
        )
        self.assertEqual(
            sum(r["lanes"]["tagged"]["ms"] >= 500 for r in rows if not r["size"]), 0
        )
        self.assertTrue(
            all(r["lanes"]["tag"]["ms"] >= 500 for r in rows if 0 < r["size"] <= 100)
        )

    def test_moving(self):
        data = v.check("race", v.load("race"))
        self.assertEqual(
            [data[k]["success"] for k in v.race.tail.POLICIES], [1, 2, 5, 5]
        )
        self.assertEqual(data["tail"]["reads"], 12)
        self.assertEqual(data["page"]["reads"], 12)

    def test_source_and_carts(self):
        with self.invalid("last") as rows:
            rows[2]["seller"]["stored"] += "x"
        with self.invalid("early") as rows:
            rows[1]["quote"]["total"] += 100
        with self.invalid("first") as rows:
            rows[3]["initial"]["sku"] = "EXT-22"
        with self.invalid("late") as rows:
            rows[-1]["lanes"]["one"]["ms"] += 30000

    def test_order(self):
        with self.invalid("race") as rows:
            rows[2]["reads"][1]["ids"].reverse()
        with self.invalid("early") as rows:
            rows[0]["lanes"]["pages"]["reads"].pop()
        with self.invalid("first") as rows:
            rows[1]["reads"][0]["path"] += "&include=10"
        with self.invalid("last") as rows:
            rows[2]["lanes"]["tagged"]["state"] = "partial"
        with self.invalid("race") as rows:
            rows[-1]["swapped"] -= 10000

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(roster_kit.package())) as pack:
            for name in (
                "docs/lantern-window.ko.html",
                "pilot/lantern-window.ko.md",
                "tools/lantern_window.js",
                "examples/lantern/window.py",
            ):
                self.assertEqual(
                    pack.read(roster_kit.NAME + "/" + name),
                    (v.lab.ROOT / name).read_bytes(),
                )


if __name__ == "__main__":
    unittest.main()
