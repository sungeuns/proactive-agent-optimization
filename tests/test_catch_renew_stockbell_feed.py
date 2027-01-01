"""No feed comparison can grant consent, assert current availability or send an alert."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_stockbell_feed as feed

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "examples/renew-stockbell"
PREVIOUS = (FILES / "previous.csv").read_bytes()
CURRENT = (FILES / "current.csv").read_bytes()


def snapshot(revision, rows):
    return (
        "store,market,key,revision,observed_ms\n"
        f"shop,KR-04524,one,{revision},{revision * 1000}\n"
        "id,availability,price\n" + rows
    ).encode()


class FeedTest(unittest.TestCase):
    def test_historical_examples_never_refresh(self):
        earlier = feed.compare(PREVIOUS, CURRENT, now=1735776000000)
        self.assertEqual(feed.compare(PREVIOUS, CURRENT, now=2000000000000), earlier)
        self.assertEqual(
            earlier,
            {
                "use": "recheck-only",
                "scope": {"store": "shop", "market": "KR-04524", "key": "queen-KRW-v1"},
                "revisions": [41, 42],
                "observed_ms": [1735689600000, 1735776000000],
                "candidates": ["OW-A", "OW-B", "OW-C", "OW-O"],
                "first": ["OW-N"],
                "unverified": ["OW-D", "OW-E", "OW-F", "OW-H", "OW-K", "OW-L"],
                "priceOnly": ["OW-G"],
                "missing": ["OW-M"],
                "other": ["OW-I", "OW-J"],
                "missedByPriceDrop": ["OW-A", "OW-B", "OW-O"],
            },
        )

    def test_all_inventory_and_price_transitions(self):
        states = ("in_stock", "out_of_stock", "preorder", "backorder", "unknown", "")
        prices = ("", "1 KRW", "2 KRW", "3000000000 KRW")
        for old, new, was, cost in product(states, states, prices, prices):
            earlier = snapshot(1, f"Q,{old},{was}")
            later = snapshot(2, f"Q,{new},{cost}")
            result = feed.compare(earlier, later, now=2000)
            eligible = old == "out_of_stock" and new == "in_stock" and bool(cost)
            self.assertEqual(result["candidates"], ["Q"] if eligible else [])
            cut = bool(cost and was and int(cost.split()[0]) < int(was.split()[0]))
            self.assertEqual(
                result["missedByPriceDrop"], ["Q"] if eligible and not cut else []
            )
            self.assertEqual(
                sum(
                    len(result[k])
                    for k in (
                        "candidates",
                        "unverified",
                        "first",
                        "missing",
                        "other",
                        "priceOnly",
                    )
                ),
                1,
            )

    def test_csv_variants_ids_and_order(self):
        prior = snapshot(1, "A,out_of_stock,\nB,out_of_stock,\nZ,unknown,\n")
        raw = snapshot(
            2, '"B","in_stock","1 KRW"\nA,in_stock,1 KRW\nX,in_stock,1 KRW\n'
        )
        result = feed.compare(b"\xef\xbb\xbf" + prior, raw.replace(b"\n", b"\r\n"))
        self.assertEqual(result["candidates"], ["A", "B"])
        self.assertEqual(result["first"], ["X"])
        self.assertEqual(result["missing"], ["Z"])

    def test_different_scope_observation_or_order_rejected(self):
        for source, replacement in (
            (b"shop", b"other"),
            (b"KR-04524", b"KR-63122"),
            (b"queen-KRW-v1", b"queen-KRW-v2"),
            (b",42,", b",41,"),
            (b",42,", b",43,"),
            (b",42,", b",042,"),
            (b"1735776000000", b"1735689600000"),
            (b"1735776000000", b"1"),
            (b"1735776000000", b"1735776000001"),
            (b"OW-A,", b"ow-a,"),
        ):
            with self.subTest(change=replacement), self.assertRaises(ValueError):
                feed.compare(
                    PREVIOUS, CURRENT.replace(source, replacement), now=1735776000000
                )
        with self.assertRaises(ValueError):
            feed.compare(CURRENT, PREVIOUS)

    def test_reject_malformed_or_ambiguous_rows(self):
        for row in (
            "",
            "A,in_stock",
            ",in_stock,1 KRW",
            "=SUM,in_stock,1 KRW",
            "A,in_stock,1 KRW\nA,out_of_stock,",
            "a,in_stock,\nA,in_stock,",
            "A ,in_stock,1 KRW",
            "A,in_stock,1 KRW,",
            "A,in_stock,1 KRW\n\n",
            "A,instock,1 KRW",
            "A,in_stock,1 USD",
            "A,in_stock,01 KRW",
            "A,in_stock,-1 KRW",
            "A,in_stock,3000000001 KRW",
            "A,in_stock,1.0 KRW",
            'A,in_stock,"1 KRW',
            "A" * 65 + ",in_stock,1 KRW",
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                feed.compare(snapshot(1, "A,out_of_stock,"), snapshot(2, row))
        for raw in (
            b"\xff",
            CURRENT + b"A" * feed.LIMIT,
            CURRENT.replace(b"id,availability,price", b"id,availability,id"),
        ):
            with self.assertRaises(ValueError):
                feed.compare(PREVIOUS, raw)

    def test_catalog_limit(self):
        text = "".join(f"Q{i},out_of_stock,\n" for i in range(10000))
        later = snapshot(2, text.replace("out_of_stock,", "in_stock,1 KRW"))
        result = feed.compare(snapshot(1, text), later)
        self.assertEqual(len(result["candidates"]), 10000)
        with self.assertRaises(ValueError):
            feed.compare(snapshot(1, text + "Q10000,out_of_stock,"), later)

    def test_standalone_cli_and_no_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            shutil.copyfile(feed.__file__, path / "feed.py")
            (path / "previous.csv").write_bytes(PREVIOUS)
            for final in [CURRENT, CURRENT + b"OW-A,in_stock,1 KRW\n"]:
                (path / "current.csv").write_bytes(final)
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "feed.py",
                        "previous.csv",
                        "current.csv",
                    ],
                    cwd=path,
                    env={},
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                if final == CURRENT:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(
                        json.loads(result.stdout), feed.compare(PREVIOUS, CURRENT)
                    )
                    self.assertEqual(result.stderr, b"")
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, b"")
                    self.assertIn(b"current: row 18", result.stderr)
                    self.assertNotIn(b"OW-A", result.stderr)
                self.assertEqual(
                    {p.name for p in path.iterdir()},
                    {"feed.py", "previous.csv", "current.csv"},
                )


if __name__ == "__main__":
    unittest.main()
