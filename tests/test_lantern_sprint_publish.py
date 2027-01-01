"""Replay a three-zone price drop through the publisher without a running shop."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, call, patch

from optional import lantern_sprint_run as sprint

A, B, C = (ch * 32 for ch in "abc")


class SprintPublish(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "local.db"
        self.shop = Mock(pid=10, sku="LOC01")
        rows = sprint.baseline.load()["record"]["rows"]
        before, after = (r["full"][1][0] for r in rows[13:15])
        self.snapshot = dict(before["state"], signal=["", A], until=20, queries=40)
        _, meta = self.publish([])
        self.assertEqual(meta, {"queries": [40], "checks": [], "until": 20})
        self.initial = self.saved()
        self.snapshot.update(after["state"], signal=[A, B])
        # Replace the original parallel timings and costs with one sequential cart.
        self.proofs = [
            dict(
                r,
                at=1100 + i * 100,
                end=1110 + i * 100,
                series="ShopTrial",
                queries=47 if not i else i,
                adds=int(not i),
                sizes=[10, 20, 30] if not i else [31],
            )
            for i, r in enumerate(after["receipts"])
        ]

    def saved(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT token, record FROM sprint").fetchall()

    def publish(self, proofs, *, finish=1400, signal=None, confirm=None):
        self.shop.call.reset_mock()
        self.shop.call.side_effect = [
            self.snapshot if signal is None else dict(self.snapshot, signal=signal),
            dict(self.snapshot, queries=41) | (confirm or {}),
        ]
        self.shop.carts.return_value = proofs
        with patch.object(sprint.route, "now", side_effect=[1000, finish]):
            return sprint.publish(self.shop, self.path, self.shop)

    def reject(self, proofs, **options):
        with self.assertRaises(ValueError):
            self.publish(proofs, **options)
        self.assertEqual(self.saved(), self.initial)

    def test_first_receipt_limits_entire_batch_and_shared_boot_counts_once(self):
        expiry = self.proofs[0]["at"] + sprint.route.MAX_AGE
        self.reject(self.proofs, finish=expiry)
        self.shop.reset_mock()
        packet, meta = self.publish(self.proofs, finish=expiry - 1)
        self.assertEqual((packet["seq"], packet["expires"]), (2, expiry))
        self.assertEqual(self.saved(), [(B, sprint.route.encode(packet))])
        self.assertEqual(self.shop.call.call_args_list, [call(quote=True), call()])
        self.shop.carts.assert_called_once_with(["63000", "63120", "63122"])
        self.assertEqual(meta["queries"], [40, 41])
        self.assertEqual([x["queries"] for x in meta["checks"]], [7, 1, 2])
        self.assertEqual([x["adds"] for x in meta["checks"]], [1, 0, 0])
        self.assertEqual([len(x["sizes"]) for x in meta["checks"]], [3, 1, 1])

    def test_wrong_second_receipt_missing_or_reordered(self):
        proofs = deepcopy(self.proofs)
        proofs[1]["cart"]["totals"]["total_price"] = "1"
        self.reject(proofs)
        self.reject(self.proofs[:-1])
        first, second, third = self.proofs
        self.reject([first, third, second])

    def test_duplicate_or_skipped_edit_and_confirmation_drift(self):
        self.shop.reset_mock()
        for signal in (["", A], [B, C]):
            self.reject(self.proofs, signal=signal)
        self.shop.carts.assert_not_called()
        for change in ({"signal": [A, C]}, {"until": 19}, {"unit": 94999}):
            with self.subTest(change=change):
                self.reject(self.proofs, confirm=change)

    def test_costs_reject_invalid_shared_query_counts_and_overlapping_receipts(self):
        for index, field, value in (
            (0, "queries", 40),
            (1, "queries", 0),
            (1, "at", 1109),
            (1, "adds", 1),
            (1, "adds", False),
            (1, "sizes", [10, 20, 30]),
            (1, "sizes", [0]),
            (1, "series", "OtherTrial"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                proofs = deepcopy(self.proofs)
                proofs[index][field] = value
                sprint.verify_costs(proofs, self.snapshot, 1000, 40)

    def test_write_failure_rolls_back_replacement(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "CREATE TRIGGER fail AFTER INSERT ON sprint BEGIN SELECT RAISE(FAIL,'stop'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.publish(self.proofs)
        self.assertEqual(self.saved(), self.initial)
