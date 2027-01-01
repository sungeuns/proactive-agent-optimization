"""Round-trip public price refreshes and reject incomplete or stale updates."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.woo_delta import make, packed, restore
from tools.woo_list import Invalid, encode, identifier

ROOT = Path(__file__).resolve().parents[1]
MARKET = "lab-kr"


def snapshot(observed):
    return {
        "format": "ow-lab/1",
        "currency": "KRW",
        "market": MARKET,
        "observed": observed,
        "until": observed + 30,
        "items": [[i, f"P-{i}", 100000 + i, 1] for i in range(1, 101)],
    }


class PriceRefresh(unittest.TestCase):
    def setUp(self):
        self.old = snapshot(100)
        self.new = snapshot(140)
        self.new["items"][0][2] = 90000
        self.new["items"][-1][3] = 0
        self.patch = make(self.old, self.new)

    def test_sparse_updates_bind_both_snapshots(self):
        self.assertEqual(self.patch["mode"], "changes")
        self.assertEqual(self.patch["rows"], [[1, 90000, 1], [100, 100100, 0]])
        self.assertEqual(self.patch["base"], identifier(self.old))
        self.assertEqual(self.patch["target"], identifier(self.new))
        self.assertLess(len(packed(self.patch)), len(packed(self.new)))
        result = restore(self.old, self.patch, MARKET, 140, 20)
        self.assertEqual(result, self.new)
        self.assertEqual(self.old, snapshot(100))

    def test_dense_column_requires_complete_ordered_values(self):
        for row in self.new["items"]:
            row[2:] = [90000 + row[0], 0]
        patch = make(self.old, self.new)
        self.assertEqual(patch["mode"], "values")
        rows = patch["rows"]
        self.assertEqual(rows, [row[2:] for row in self.new["items"]])
        self.assertEqual(restore(self.old, patch, MARKET, 140, 20), self.new)
        for broken in (rows[:-1], rows[::-1], rows + rows[:1], rows[:-1] + [[1]]):
            with self.assertRaises(Invalid):
                restore(self.old, patch | {"rows": broken}, MARKET, 140, 20)
        self.assertEqual(self.old, snapshot(100))

    def test_empty_changes_advance_observation_and_require_exact_base(self):
        fresh = snapshot(140)
        patch = make(self.old, fresh)
        self.assertEqual(patch["rows"], [])
        self.assertEqual(restore(self.old, patch, MARKET, 145, 20), fresh)
        later = snapshot(150)
        later["items"][1][2] -= 100
        update = make(fresh, later)
        self.assertEqual(restore(fresh, update, MARKET, 150, 20), later)
        # The skipped observation had the same product values as the old one.
        for base in (None, self.old, later):
            with self.assertRaises(Invalid):
                restore(base, update, MARKET, 150, 20)
        self.assertEqual(restore(self.old, later, MARKET, 150, 20), later)

    def test_withdrawals_reference_the_original_positions(self):
        for dense in (True, False):
            rows = deepcopy(self.new["items"])
            if dense:
                for row in rows:
                    row[2] += 200
            current = self.new | {"items": rows[1:3] + rows[4:-1]}
            patch = make(self.old, current)
            self.assertEqual(patch["remove"], [1, 4, 100])
            self.assertEqual(patch["mode"], "values" if dense else "changes")
            self.assertEqual(restore(self.old, patch, MARKET, 140, 10), current)
            for bad in (
                None,
                [],
                [0],
                [101],
                [True, 4, 100],
                [1, 4, 4],
                [1, 3, 100],
                [4, 1, 100],
                [1, 4],
            ):
                with self.assertRaises(Invalid):
                    restore(self.old, patch | {"remove": bad}, MARKET, 140, 10)
        self.assertEqual(self.old, snapshot(100))

    def test_additions_or_identity_changes_and_tiny_lists_use_full_snapshot(self):
        rows = self.new["items"]
        for items in (
            rows + [[101, "NEW", 80000, 1]],
            rows[:-1] + [[101, "P-100", 100100, 1]],
            rows[:-1] + [[100, "REPLACEMENT", 100100, 1]],
        ):
            current = self.new | {"items": items}
            self.assertEqual(make(self.old, current), current)
            self.assertEqual(restore(None, current, MARKET, 140, 10), current)
        small = self.new | {"items": rows[:1]}
        self.assertEqual(
            make(self.old | {"items": self.old["items"][:1]}, small), small
        )

    def test_market_and_time_bounds_apply_to_both_message_types(self):
        for message in (self.new, self.patch):
            self.assertEqual(restore(self.old, message, MARKET, 159, 20), self.new)
            self.assertEqual(restore(self.old, message, MARKET, 169, 60), self.new)
            for now, budget in ((139, 20), (160, 20), (170, 60), (140, True), (140, 0)):
                with self.assertRaises(Invalid):
                    restore(self.old, message, MARKET, now, budget)
            with self.assertRaises(Invalid):
                restore(self.old, message, "other", 140, 20)
        for invalid in (snapshot(99), snapshot(100), self.new | {"market": "other"}):
            with self.assertRaises(Invalid):
                make(self.old, invalid)
            with self.assertRaises(Invalid):
                restore(
                    self.old,
                    invalid,
                    invalid["market"],
                    invalid["observed"],
                    30,
                )

    def test_wrong_changed_or_unordered_base_is_rejected(self):
        rows = self.old["items"]
        for base in (
            self.old | {"items": rows[::-1]},
            self.old | {"items": rows[:-1]},
            self.old | {"items": [[1, "P-1", 90000, 1], *rows[1:]]},
            self.old | {"market": "other"},
        ):
            with self.assertRaises(Invalid):
                restore(base, self.patch, MARKET, 140, 20)
        with self.assertRaises(Invalid):
            make(self.old, self.new | {"items": self.new["items"][::-1]})

    def test_malformed_messages_leave_base_and_message_untouched(self):
        first, last = self.patch["rows"]
        for changes in (
            {"mode": "other"},
            {"extra": 0},
            {"target": "0" * 64},
            {"until": 190},
            {"rows": None},
            {"rows": [first]},
            {"rows": [last, first]},
            {"rows": [first, first, last]},
            {"rows": [first, [101, 100100, 0]]},
            {"rows": [first, [100, 100100]]},
            {"rows": [[True, 90000, 1], last]},
            {"rows": [first, [100, 100100, False]]},
            {"rows": [first, [100, 0, 0]]},
            {"rows": [first, [100, 100101, 0]]},
        ):
            message = self.patch | changes
            original = deepcopy(message)
            with self.subTest(changes=changes), self.assertRaises(Invalid):
                restore(self.old, message, MARKET, 140, 20)
            self.assertEqual(message, original)
            self.assertEqual(self.old, snapshot(100))

    def test_cli_roundtrip_and_damaged_files(self):
        command = [sys.executable, "-B", "-m", "tools.woo_delta"]
        with TemporaryDirectory() as folder:
            base, current, change = (
                Path(folder) / name for name in ("old", "new", "patch")
            )
            base.write_text(encode(self.old), encoding="ascii")
            current.write_text(encode(self.new), encoding="ascii")
            patch = subprocess.check_output([*command, "make", base, current], cwd=ROOT)
            self.assertEqual(json.loads(patch), self.patch)
            args = [
                *command,
                "restore",
                change,
                "--base",
                base,
                "--market",
                MARKET,
                "--at",
                "140",
                "--max-age",
                "20",
            ]
            change.write_bytes(patch)
            self.assertEqual(
                json.loads(subprocess.check_output(args, cwd=ROOT)), self.new
            )
            for damaged in (patch[:-2], b'{"rows":"hidden-text","rows":[]}'):
                change.write_bytes(damaged)
                result = subprocess.run(
                    args, cwd=ROOT, capture_output=True, check=False
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"hidden-text", result.stderr)
            self.assertEqual(base.read_text(encoding="ascii"), encode(self.old))
