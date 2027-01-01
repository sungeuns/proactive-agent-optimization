"""Independent price comparisons, process restarts, consent, evidence mutation."""

import itertools
import json
import random
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_circle as lab
from tools import lantern_circle as host

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/lantern/circle.py"


class TestHost(unittest.TestCase):
    def test_oracle(self):
        r = random.Random(14041)
        for _ in range(500):
            prices = [r.randrange(5000, 1000000) for _ in range(r.randrange(2, 25))]
            for limit in (0, 2):
                offer = {
                    "limit": limit,
                    "discount": 5000,
                    "items": [[i, str(i), n, True] for i, n in enumerate(prices)]
                    + [[100, "no", 5000, False]],
                    "scope": "pool",
                    "minimum": 2,
                    "shipping": 0,
                }
                expected = min(
                    2 * a + b for a, b in itertools.permutations(prices, 2)
                ) - 5000 * (limit or 3)
                self.assertEqual(expected, host.floor(offer))
        for k, value in (
            ("scope", "same"),
            ("limit", True),
            ("items", []),
            ("shipping", 1),
        ):
            with self.assertRaises(ValueError):
                host.floor(offer | {k: value})

    def test_streams(self):
        rng = random.Random(15927)
        for _ in range(35):
            budgets = {f"s{i}": rng.randrange(290000, 303001) for i in range(500)}
            events = [
                (rng.randrange(290000, 304000), f"s{rng.randrange(500)}")
                for _ in range(25)
            ]
            for rule in ("local", "exact"):
                pending = {s for s in budgets if budgets[s] < 302700}
                with closing(sqlite3.connect(":memory:")) as db:
                    host.register(
                        db, "shop", rule, budgets.items(), first=302700, at=0, until=26
                    )
                    for t, (n, withdraw) in enumerate(events, 1):
                        pending.discard(withdraw)
                        host.revoke(db, "shop", withdraw)
                        gold = {s for s in pending if budgets[s] >= n}
                        hits, selected = host.select(
                            db,
                            "shop",
                            amount=n,
                            at=t,
                            changed=True,
                            permitted=lambda _: True,
                            accept=lambda s, p, limits=budgets: limits[s] >= p,
                        )
                        self.assertEqual(len(gold), len(selected))
                        self.assertEqual(gold, set(selected))
                        self.assertGreaterEqual(hits, len(selected))
                        pending -= gold

    def test_claim_fences(self):
        with closing(sqlite3.connect(":memory:")) as db:
            host.register(
                db,
                "shop",
                "local",
                [("alice", 900), ("bob", 901)],
                first=1100,
                at=1,
                until=4,
            )

            def take(t=2, key="shop", permit=True, matcher=lambda slot, n: True):
                return host.select(
                    db,
                    key,
                    amount=900,
                    at=t,
                    changed=True,
                    permitted=lambda _: permit,
                    accept=matcher,
                )

            for args in (
                {"t": 1},
                {"t": True},
                {"t": 4},
                {"key": "different"},
                {"matcher": None},
            ):
                with self.assertRaises(ValueError):
                    take(**args)
            with self.assertRaises(ZeroDivisionError):
                take(matcher=lambda slot, n: True if slot == "alice" else 1 / 0)
            self.assertEqual(take(permit=1), (2, ()))
            with self.assertRaises(ValueError):
                take(t=2)
            self.assertEqual(take(t=3), (2, ("alice", "bob")))
            self.assertEqual(
                list(db.execute("SELECT DISTINCT upper_bound FROM watches")), [(999,)]
            )

    def test_subprocess(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp) / "circle"

            def call(msg, valid=True):
                x = subprocess.run(
                    [sys.executable, "-B", "-I", str(SCRIPT), "--state", str(home)],
                    input=msg,
                    check=False,
                    capture_output=True,
                    cwd=tmp,
                )
                if not valid:
                    self.assertEqual(x.returncode, 2)
                    self.assertEqual(x.stdout, b"")
                    return
                self.assertEqual(x.returncode, 0, x.stderr)
                return json.loads(x.stdout)

            lines = SCRIPT.with_suffix(".ndjson").read_bytes().splitlines()
            call(lines[1], False)
            self.assertEqual(call(lines[0]), {"opened": 4})
            call(lines[0], False)
            call(lines[1].replace(b'"tea"', b'"another"'), False)
            call(lines[1].replace(b'"tea"', b'"tea","shop":"tea"'), False)
            self.assertEqual(call(lines[1])["check_privately"], [])
            call(lines[1], False)
            self.assertEqual(call(lines[2]), {"withdrawn": True})
            for line, expected in zip(lines[3:], (["w1"], [], ["w2"]), strict=True):
                self.assertEqual(call(line)["check_privately"], expected)
            with closing(sqlite3.connect(home / "routing.sqlite")) as db:
                self.assertEqual(
                    list(
                        db.execute(
                            "SELECT DISTINCT upper_bound FROM watches ORDER BY 1"
                        )
                    ),
                    [(-1,), (297999,)],
                )


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.load()

    def test_counts(self):
        results = lab.summary(lab.check(self.doc))
        for fmt in ("html", "json"):
            for key, values in zip(
                lab.POLICIES,
                [
                    (6, 1898, 1898, 45),
                    (3, 800, 800, 36),
                    (4, 248, 248, 39),
                    (6, 6, 370, 45),
                    (6, 6, 6, 45),
                ],
                strict=True,
            ):
                self.assertEqual(
                    tuple(
                        results[fmt + "_" + key][k]
                        for k in ("shown", "wakes", "visits", "http")
                    ),
                    values,
                )
        self.assertEqual(
            (self.doc["requests"], self.doc["guests"], self.doc["orders"]), (477, 77, 0)
        )

    def test_tampering(self):
        for name in (
            "budget",
            "source",
            "screen",
            "private",
            "order",
            "timing",
            "calls",
            "total",
            "trace",
        ):
            with self.subTest(name=name):
                doc = deepcopy(self.doc)
                entry = doc["rows"][0]["rounds"][1]
                arm = entry["arms"]["json_local"]
                if name == "budget":
                    arm["price"] -= 1
                if name == "source":
                    entry["edit"]["members"].pop()
                if name == "screen":
                    entry["lanes"]["json_local"]["ms"] += 1
                if name == "private":
                    arm["cart"]["after"]["totals"][-1] += 1
                if name == "order":
                    doc["orders"] = 1
                if name == "timing":
                    arm["at"] = 0
                if name == "calls":
                    arm["calls"][0][0] = "w22"
                if name == "total":
                    doc["requests"] += 2
                if name == "trace":
                    arm["candidate"]["coupon"] = "other"
                with self.assertRaises(RuntimeError):
                    lab.check(doc)
