"""Test the portable archive from a cold directory, with no active installation."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_relay_kit as kit


class RelayKit(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.z = self.cwd / "실습 파일.zip"
        self.z.write_bytes(kit.package())

    def execute(self, *args, data=b"", status=0):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", self.z, *args],
            cwd=self.cwd,
            input=data,
            capture_output=True,
            timeout=7,
            check=False,
        )
        self.assertEqual(proc.returncode, status, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(list(self.cwd.iterdir()), [self.z])
        return json.loads(proc.stdout)

    def test_repeatable_and_context_free(self):
        self.assertEqual(self.z.read_bytes(), kit.package())
        self.assertEqual(self.execute("demo"), kit.check(self.z.read_bytes())["demo"])
        for fields in ({"extra.csv": b"oops"}, {"__main__.py": b""}):
            with self.assertRaises(ValueError):
                kit.check(kit._zip(kit.files() | fields))

    def test_private_example_and_duplicate_keys(self):
        sample = b"sku,from_ms,to_ms,regular,unit\nBOX,2000,2010,120000,120000\nBOX,3000,3010,120000,95000\n"
        paper = self.execute("publish", "shop", data=sample)
        self.assertEqual(
            paper,
            [
                "active-1",
                "shop",
                3000,
                3010,
                [["BOX", 120000, 95000, 2000, 2010, 120000]],
            ],
        )
        value = [
            paper,
            [3000, 3010, [["BOX", 120000, 95000]]],
            {"BOX": [1000, 100000]},
            3050,
            5000,
            True,
            4,
        ]
        private = json.dumps(value).encode()
        result = self.execute("review", "shop", data=private)
        self.assertEqual(
            result, {"check": ["BOX"], "deferred": [], "sent": 0, "orders": 0}
        )
        for invalid in (
            private.replace(b'"BOX":', b'"BOX": [], "BOX":'),
            private.replace(b"true", b"false"),
            b"null",
            b"[" * 10000,
            b" " * 524289,
        ):
            self.assertEqual(
                self.execute("review", "shop", data=invalid, status=2),
                {"status": "hold"},
            )
        self.assertEqual(
            self.execute("review", "wrong", data=private, status=2), {"status": "hold"}
        )

    def test_simple_and_last_transition(self):
        sample = (kit.ROOT / "examples/renew-calendar/shift.csv").read_bytes()
        event = self.execute("compare-last", "shop", data=sample)
        self.assertEqual(event[0], "latest-1")
        self.assertEqual([x[0] for x in event[-1]], ["BOX"])
        self.assertEqual(
            self.execute(
                "publish", "shop", data=sample.rsplit(b"BOX,", 1)[0], status=2
            ),
            {"status": "hold"},
        )

    def test_offline_seller_page_and_budget_examples(self):
        source = (kit.ROOT / "examples/renew-calendar/shift.csv").read_bytes()
        expected = (kit.ROOT / "examples/renew-relay/shop.ko.html").read_bytes()
        page = subprocess.check_output(
            [sys.executable, "-I", "-B", self.z, "page", "shop"],
            cwd=self.cwd,
            input=source,
            timeout=8,
        )
        self.assertEqual(page, expected)
        self.assertEqual(
            self.execute("read-page", "shop", data=page),
            self.execute("publish", "shop", data=source),
        )
        card = subprocess.check_output(
            [sys.executable, "-I", "-B", self.z, "page", "shop", "--sku", "PEN"],
            cwd=self.cwd,
            input=source,
            timeout=8,
        )
        sample = [1768089600000, 1768089600100, [["PEN", 120000, 95000]]]
        values = [
            card.decode(),
            sample,
            {"PEN": [1767225600100, 100000]},
            1768089600100,
            1768089610100,
            True,
            1,
        ]
        self.assertEqual(
            self.execute("review-page", "shop", data=json.dumps(values).encode())[
                "check"
            ],
            ["PEN"],
        )
        guide = (kit.ROOT / "pilot/renew-relay.ko.md").read_text()
        cmd = "review-cart shop <<'EXAMPLE'\n"
        payload = guide.split(cmd, 1)[1].split("\nEXAMPLE", 1)[0].encode()
        self.assertEqual(
            self.execute("review-cart", "shop", data=payload),
            {
                "check": ["B"],
                "deferred": ["C"],
                "above_cap": ["A"],
                "sent": 0,
                "orders": 0,
            },
        )

    def test_detached_reservation_example(self):
        self.assertEqual(
            self.execute("reserve", data=b"[7,6,25,6,15,13,0,[13,14]]"),
            {"slot": 20, "action": "early", "next": None},
        )
        self.assertEqual(
            self.execute("reserve", data=b"[7,6,25,4,15,13,0,[13,14]]"),
            {"slot": 20, "action": "wait", "next": 20},
        )
        self.assertEqual(
            self.execute("reserve", data=b"[7,6,25,4,20,13,0,null]"),
            {"slot": 20, "action": "planned", "next": None},
        )
        for bad in (
            b"[]",
            b"[7,6,25,4,15,13,0,[13,19]]",
            b"[7,6,25,4,15,13,true,null]",
        ):
            self.assertEqual(
                self.execute("reserve", data=bad, status=2), {"status": "hold"}
            )

    def test_shared_read_with_unshared_costs(self):
        measured = self.execute("plan-cost", "0")["scenarios"]
        self.assertEqual(
            [
                (
                    r["agents"],
                    r["candidate_occurrences"],
                    r["revalidated_plus_private"],
                    r["shared_plus_private"],
                    r["max_bytes_each_for_10x"],
                )
                for r in measured
            ],
            [
                (1, 36, 18474, 18474, None),
                (10, 66, 44799, 18474, None),
                (100, 519, 308049, 18474, 26),
            ],
        )
        for value in (26, 27, 512, 4096, 999999999):
            doc = self.execute("plan-cost", str(value))
            self.assertEqual(doc["assumed_bytes_per_occurrence"], value)
            row = doc["scenarios"][-1]
            self.assertEqual(row["factor"] >= 10, value <= 26)
            self.assertEqual(row["shared_plus_private"], 18474 + 519 * value)
            self.assertEqual(row["revalidated_plus_private"], 308049 + 519 * value)
        for arg in ("-1", "1.1", "", "١", "1000000000"):
            self.assertEqual(
                self.execute("plan-cost", arg, status=2), {"status": "hold"}
            )
