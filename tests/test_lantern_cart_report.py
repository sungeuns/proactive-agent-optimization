"""Re-score native cart observations, including the ineffective first approach."""

import io
import unittest
import zipfile
from contextlib import contextmanager

from optional import lantern_cart as c
from tools import roster_kit


class Observations(unittest.TestCase):
    def test_panels(self):
        stats = c.check("cart", c.load("cart"))
        self.assertEqual(
            [(r["hit"], r["wrong"], r["miss"]) for r in stats.values()],
            [(18, 42, 0), (2, 2, 16), (6, 6, 12), (6, 6, 12), (18, 0, 0), (18, 0, 0)],
        )
        self.assertEqual(
            [stats[k]["requests"] for k in ("filter", "fresh")], [132, 120]
        )

    def test_distinct_rechecks(self):
        for key, count, hits in (
            ("session", 240, 5),
            ("detach", 240, 72),
            ("transfer", 200, 43),
        ):
            r = c.check(key, c.load(key))
            self.assertEqual([r[m]["sessions"] for m in ["new", "one"]], [count, 2])
            self.assertEqual(
                [r[m]["requests"] for m in ["new", "one"]], [2 * count, count + 2]
            )
            self.assertEqual((r["one"]["hit"], r["one"]["wrong"]), (hits, 0))
            self.assertEqual(r["one"]["matches"], 90 if key == "session" else count)
        self.assertEqual(r["one"]["suberrors"], 56)
        self.assertGreater(r["one"]["calls"], r["new"]["calls"])

    def test_changes_fail(self):
        @contextmanager
        def trial(key):
            doc = c.load(key)
            yield doc
            with self.assertRaises((RuntimeError, ValueError)):
                c.check(key, doc)

        with trial("cart") as doc:
            doc["stores"][0]["rows"][0]["zones"]["KR"]["visible"]["fresh"] = 499
        with trial("cart") as doc:
            doc["stores"][1]["rows"][1]["offers"]["retry"]["meter"]["replayed"] = False
        with trial("cart") as doc:
            doc["stores"][0]["rows"][10]["offers"]["put"]["warnings"] = []
        with trial("session") as doc:
            doc["measurement"]["trials"][0]["rows"][1]["one"]["total"] = 94200
        with trial("detach") as doc:
            doc["measurement"]["trials"][0]["rows"][1]["one"]["status"].pop()
        with trial("transfer") as doc:
            doc["measurement"]["trials"][0]["runs"]["one"]["meters"][-1]["sessions"] = 0
        with trial("transfer") as doc:
            doc["measurement"]["trials"][20]["price"] += 1
        with trial("transfer") as doc:
            doc["measurement"]["trials"][1]["runs"]["new"]["total"] = 94200
        with trial("transfer") as doc:
            doc["measurement"]["trials"].pop()

    def test_minimal_kit(self):
        with zipfile.ZipFile(io.BytesIO(roster_kit.package())) as z:
            for name in (
                "tools/lantern_cart.py",
                "examples/lantern/cart.py",
                "tests/test_lantern_cart.py",
                "pilot/lantern-cart.ko.md",
                "research/lantern-cart.ko.md",
                "docs/cart.ko.html",
            ):
                self.assertEqual(
                    z.read(roster_kit.NAME + "/" + name), (c.ROOT / name).read_bytes()
                )
            self.assertFalse(
                any("results/" in f or "optional/" in f for f in z.namelist())
            )
