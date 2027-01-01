"""Offline snapshots cannot confer alert permission or turn a stale price into a sale."""

import json
import subprocess
import sys
import unittest
import zlib
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.woo import list_replay as lab
from tools.woo_list import Invalid, build, combine, encode, review, split, unpack
from tools.woo_watch import load, shortlist

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
M = lab.MARKET
T = lab.START


class PublicList(unittest.TestCase):
    def setUp(self):
        self.raw = load(EX / "woo-response.json")
        self.private = load(EX / "woo-watch.json")
        self.doc = load(EX / "woo-list.json")

    def test_only_public_quote_fields(self):
        decorated = [r | {"private": "hidden", "customer": "ignored"} for r in self.raw]
        document = build([decorated], M, T, T + 120)
        self.assertEqual(document, self.doc)
        self.assertNotIn("hidden", encode(document))
        for name in ("limit_krw", "max_discount_krw", "customer", "coupon", "private"):
            self.assertNotIn(name, encode(document))
        self.assertEqual(
            review(document, self.private, M, T, 60),
            shortlist(self.private, [self.raw]),
        )
        self.assertEqual(
            review(document, self.private, M, T + 59, 60)["confirm_cart"], [10, 11]
        )

    def test_scope_and_cutoffs(self):
        for market, now, budget in (
            (M, T - 1, 60),
            (M, T + 60, 60),
            (M, T + 120, 600),
            (M, T, True),
            ("other", T, 60),
        ):
            with self.assertRaises(Invalid):
                review(self.doc, self.private, market, now, budget)
        missing = self.doc | {"items": self.doc["items"][1:]}
        self.assertEqual(review(missing, self.private, M, T, 60)["unknown"], [10])
        changed = deepcopy(self.private)
        changed[0]["sku"] = "ANOTHER"
        self.assertEqual(review(self.doc, changed, M, T, 60)["unknown"], [10])

    def test_chunk_combination(self):
        a, b = split(self.doc, 2)
        self.assertEqual(combine([a, b]), self.doc)
        self.assertEqual(combine([b, a]), self.doc)
        with self.assertRaises(Invalid):
            review(a, self.private, M, T, 60)
        mixed = deepcopy(b)
        mixed["items"][0][2] += 1
        for invalid in (
            [],
            [a, a],
            [a],
            [a, mixed],
            [a, b | {"part": [True, 2, a["part"][2]]}],
            [self.doc, a],
            [a, b | {"until": T + 90}],
            [a, b | {"market": "other"}],
            [b, a | {"observed": T - 1}],
        ):
            with self.assertRaises(Invalid):
                combine(invalid)
        for size in (0, False, 10001):
            with self.assertRaises(Invalid):
                split(self.doc, size)

    def test_reject_unbound_or_unsupported_items(self):
        for bad in (
            {"id": True},
            {"sku": "=X"},
            {"type": "variable"},
            {"prices": {}},
            {"is_purchasable": 1},
        ):
            with self.assertRaises(Invalid):
                build([[self.raw[0] | bad]], M, T, T + 10)
        for patch in (
            {"note": "free text"},
            {"currency": "USD"},
            {"observed": True},
            {"until": T},
            {"items": []},
            {"items": [[10, "A", 1, 2]]},
            {"items": [[10, "A", True, 1]]},
            {"items": [[10, "A", 1, True]]},
            {"items": [[10, "A", 1, 0], [11, "a", 2, 1]]},
        ):
            with self.assertRaises(Invalid):
                unpack(self.doc | patch)

    def test_cli_roundtrip_and_bad_input(self):
        cmd = [sys.executable, "-B", "-m", "tools.woo_list"]
        output = subprocess.check_output(
            [
                *cmd,
                "build",
                EX / "woo-response.json",
                "--market",
                M,
                "--observed",
                str(T),
                "--until",
                str(T + 120),
                "--page-size",
                "2",
            ],
            cwd=ROOT,
        )
        with TemporaryDirectory() as temp:
            p = Path(temp) / "snapshot.json"
            p.write_bytes(output)
            args = [
                *cmd,
                "review",
                EX / "woo-watch.json",
                p,
                "--market",
                M,
                "--at",
                str(T),
                "--max-age",
                "60",
            ]
            self.assertEqual(
                json.loads(subprocess.check_output(args, cwd=ROOT)),
                shortlist(self.private, [self.raw]),
            )
            for damaged in (output[:-2], b'{"items":"test-personal","items":[]}'):
                p.write_bytes(damaged)
                result = subprocess.run(
                    args, cwd=ROOT, capture_output=True, check=False
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"test-personal", result.stderr)


class PublicReplay(unittest.TestCase):
    def test_sizes_and_replayed_reads(self):
        report = load(lab.REPORT)
        actual = lab.score(report["evidence"])
        expected = report["scores"]
        if zlib.ZLIB_RUNTIME_VERSION != "1.3.2":
            for key in ("one", "split"):
                actual[key].pop("gzip_bytes")
                expected[key].pop("gzip_bytes")
        self.assertEqual(actual, expected)
        self.assertEqual(actual["one"]["body_bytes"], 5427)
        self.assertEqual(actual["split"]["body_bytes"], 6442)
        self.assertEqual(len(actual["added"]), 6)
        self.assertEqual(len(actual["removed"]), 6)
        self.assertFalse(set(actual["added"]) & set(actual["removed"]))
        for key, rows in actual["observations"].items():
            self.assertEqual(
                [r["qualified_for_cart"] for r in rows["default"]], [89, None, None]
            )
            self.assertEqual(
                [r["qualified_for_cart"] for r in rows["off"]], [89, 89, 89]
            )
            self.assertEqual(
                [r["qualified_for_cart"] for r in rows["short"]],
                [None if key == "one" else 89] * 3,
            )
            self.assertEqual(rows["default"][1]["expired"], 1 if key == "one" else 6)
            self.assertEqual(rows["short"][1]["truncated"], 1 if key == "one" else 0)
            self.assertEqual(rows["off"][0]["bytes"], actual[key]["body_bytes"])
        for group in report["evidence"].values():
            self.assertEqual(group["openclaw"], "2026.12.12")
            for name, readings in group["lanes"].items():
                self.assertEqual(len(readings), 3)
                self.assertEqual(
                    [r["cached"] for r in readings],
                    [False, name == "default", name == "default"],
                )

    def test_reject_unknown_snapshot_hash(self):
        report = load(lab.REPORT)["evidence"]
        report["all"]["lanes"]["off"][0]["hash"] = "invalid"
        with self.assertRaises(ValueError):
            lab.score(report)
