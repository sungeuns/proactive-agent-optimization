"""A local agent switches to a trusted history only when a revision was missed."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_hybrid as adapter

SERIES = "SampleShop"
CAPS = {"TEA": 100000, "BOOK": 100000}
TOTALS = [
    (102, 112),
    (99, 112),
    (99, 112),
    (102, 99),
    (98, 112),
    (99, 112),
    (99, 112),
    (103, 112),
]


def export(seq):
    clock = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=seq - 1)
    a, b = TOTALS[(seq - 1) % len(TOTALS)]
    lines = ["id,price,shipping,availability,observed_at"]
    for sku, thousands in (("TEA", a), ("BOOK", b), ("OTHER", b)):
        lines.append(
            f"{sku},95000 KRW,KR:::{thousands * 1000 - 95000} KRW,in_stock,{clock.isoformat()}"
        )
    return ("\n".join(lines) + "\n").encode()


class TrustedUpdates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "device.db"
        self.shop = Path(temp.name) / "shop.db"
        self.snapshots = {}
        for seq in range(1, 9):
            p.publish(self.shop, SERIES, export(seq))
            self.snapshots[seq] = p.fetch(self.shop, 0)
        self.one = self.snapshots[1]
        self.start = adapter.read(self.db, SERIES, CAPS, 1, self.time(1), self.table(1))

    def time(self, n):
        return self.snapshots[n]["head"][1]

    def table(self, n):
        return self.snapshots[n]["prices"]

    def step(self, n, doc):
        return adapter.advance(self.db, SERIES, n, self.time(n), doc)

    def history(self, begin, end, compact):
        doc = p.fetch(self.shop, begin)
        doc["steps"] = doc["steps"][: end - begin]
        return p.wire.pack(doc, self.table(end)) if compact else doc

    def test_bad_enrollment_does_not_reserve_device_name(self):
        device = self.db.with_name("new.db")
        for n, at, table in (
            (False, self.time(1), self.table(1)),
            (1, True, self.table(1)),
            (1, self.time(1), {"TEA": 99000}),
            (1, self.time(1), None),
            (1, self.time(1), self.one),
        ):
            with self.assertRaises(ValueError):
                adapter.read(device, SERIES, CAPS, n, at, table)
            self.assertFalse(device.exists())
        # "steps" is a legal SKU in a plain price map.
        prices = {"base": 1, "steps": 3, "v": 4, "series": 5}
        start = adapter.read(device, SERIES, {"steps": 3}, 7, self.time(7), prices)
        self.assertEqual(start["pending"], {})
        replay = adapter.advance(device, SERIES, 7, self.time(7), prices)
        self.assertEqual(replay["status"], "unchanged")

    def test_current_then_304_then_gap_then_current_followup(self):
        self.assertEqual(
            self.start,
            {"status": "enrolled", "through": 1, "pending": {}, "may_display": False},
        )
        self.assertEqual(
            adapter.plan(self.db, 2), {"mode": "current", "after": 1, "through": 2}
        )
        expected = {"TEA": {"origin": 2, "total": 99000, "through": 2}}
        self.assertEqual(self.step(2, self.table(2))["pending"], expected)
        self.assertEqual(self.step(2, self.table(2))["status"], "unchanged")
        self.assertEqual(
            self.step(3, None)["pending"]["TEA"], expected["TEA"] | {"through": 3}
        )
        p.ack(self.db, 3)
        self.assertEqual(
            adapter.plan(self.db, 6), {"mode": "changes", "after": 3, "through": 6}
        )
        patch_doc = self.history(3, 6, True)
        result = self.step(6, patch_doc)
        self.assertEqual(
            result["pending"], {"TEA": {"origin": 5, "through": 6, "total": 99000}}
        )
        self.assertFalse(result["may_display"])
        self.assertEqual(adapter.plan(self.db, 6)["mode"], "unchanged")
        self.assertEqual(self.step(6, patch_doc)["pending"], result["pending"])
        p.ack(self.db, 6)
        for body in (patch_doc, None, self.table(6)):
            self.assertEqual(self.step(6, body)["pending"], {})
        self.assertEqual(self.step(7, None)["pending"], {})
        self.assertEqual(self.step(8, self.table(8))["pending"], {})
        with p.locked(self.db, "agent") as state:
            self.assertEqual(state["head"], self.snapshots[8]["head"])

    def test_full_merged_seller_response_is_valid_after_confirmed_304(self):
        self.step(2, self.table(2))
        self.step(3, None)
        result = self.step(8, p.fetch(self.shop, 3, compact=True))
        self.assertEqual(result["pending"], {})
        self.assertEqual(result["through"], 8)

    def test_incomplete_or_changed_catalog_never_replaces_baseline(self):
        table = self.table(2)
        for bad in (
            {},
            {"TEA": 99000},
            table | {"NEW": 94000},
            table | {"TEA": True},
            table | {"BOOK": 123.0},
            self.snapshots[2],
            self.history(1, 2, False),
            [],
            "304",
        ):
            with self.subTest(body=bad), self.assertRaises(ValueError):
                self.step(2, bad)
            self.assertEqual(adapter.plan(self.db, 2)["after"], 1)
        self.assertIn("TEA", self.step(2, table)["pending"])

    def test_no_fallback_for_failed_or_mixed_history(self):
        history = self.history(1, 6, False)
        stale = deepcopy(history)
        stale["steps"][-1][-1] = "a" * 64
        switched = deepcopy(history)
        switched["series"] = "Other"
        for bad in (
            None,
            self.table(6),
            self.snapshots[6],
            history | {"v": True},
            stale,
            switched,
            history | {"steps": []},
            self.history(2, 6, True),
        ):
            with self.subTest(doc=bad), self.assertRaises(ValueError):
                self.step(6, bad)
            self.assertEqual(adapter.plan(self.db, 6)["after"], 1)
        with self.assertRaises(ValueError):
            adapter.advance(self.db, SERIES, 6, self.time(6) + 1, history)
        self.assertEqual(self.step(6, history)["pending"]["TEA"]["origin"], 5)
        with self.assertRaises(ValueError):
            self.step(6, stale)
        self.assertEqual(self.step(6, None)["pending"]["TEA"]["origin"], 5)

    def test_unchanged_requires_same_observation(self):
        for bad in (
            self.table(2),
            self.table(1) | {"TEA": 0},
            self.table(1) | {"TEA": 102000.0},
        ):
            with self.assertRaises(ValueError):
                self.step(1, bad)
        for moment in (
            self.time(1) + 1,
            self.time(1) - 1,
            0,
            -1,
            True,
            None,
            253402300800000,
        ):
            with self.assertRaises(ValueError):
                adapter.advance(self.db, SERIES, 1, moment, None)
        for moment in (self.time(1), self.time(1) - 1, False, float(self.time(2))):
            with self.assertRaises(ValueError):
                adapter.advance(self.db, SERIES, 2, moment, self.table(2))
        for wrong in ("Other", "", None):
            with self.assertRaises(ValueError):
                adapter.advance(self.db, wrong, 2, self.time(2), self.table(2))
        self.assertEqual(self.step(1, None)["status"], "unchanged")

    def test_strict_sequence_bounds_and_full_window(self):
        for wrong in (True, None, 1.0, 0, -1, 34, 10**12):
            with self.assertRaises(ValueError):
                adapter.plan(self.db, wrong)
            with self.assertRaises(ValueError):
                adapter.advance(self.db, SERIES, wrong, self.time(2), None)
        for seq in range(9, 34):
            p.publish(self.shop, SERIES, export(seq))
        self.assertEqual(adapter.plan(self.db, 33)["mode"], "changes")
        doc = p.fetch(self.shop, 1, compact=True)
        self.assertEqual(doc["v"], 2)
        at = doc["steps"][-1][1]
        reply = adapter.advance(self.db, SERIES, 33, at, doc)
        self.assertEqual(reply["through"], 33)
        with self.assertRaises(ValueError):
            adapter.plan(self.db, 32)
        with self.assertRaises(ValueError):
            self.step(8, None)

    def test_single_update_race_does_not_reopen_acked_work(self):
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: self.step(2, self.table(2)), range(10)))
        self.assertEqual(sum(r["status"] == "updated" for r in results), 1)
        self.assertTrue(all(r["pending"]["TEA"]["origin"] == 2 for r in results))
        p.ack(self.db, 2)
        self.assertEqual(self.step(2, self.table(2))["pending"], {})

    def test_conflicting_concurrent_step_is_rejected_under_sync_lock(self):
        original = p.sync

        def competing(db, doc, n):
            original(db, self.history(1, 2, False), 2)
            return original(db, doc, n)

        with patch.object(p, "sync", competing), self.assertRaises(ValueError):
            self.step(2, None)
        self.assertEqual(self.step(2, None)["pending"]["TEA"]["total"], 99000)

    def test_rollback_on_withdrawal_including_race(self):
        sync = p.sync

        def removed(path, doc, n):
            p.withdraw(path)
            return sync(path, doc, n)

        with patch.object(p, "sync", removed):
            self.assertEqual(self.step(2, self.table(2))["status"], "withdrawn")
        self.assertEqual(
            adapter.plan(self.db, 6), {"after": 1, "through": 6, "mode": "withdrawn"}
        )
        self.assertEqual(self.step(6, None)["pending"], {})
        with p.locked(self.db, "agent") as state:
            self.assertEqual(state, {"closed": True, "head": [1]})
        with self.assertRaises(FileExistsError):
            adapter.read(self.db, SERIES, CAPS, 1, self.time(1), self.table(1))

    def test_plan_does_not_identify_products_or_budgets(self):
        self.step(2, self.table(2))
        other = self.db.with_name("private.db")
        adapter.read(other, SERIES, {"OTHER": 1}, 2, self.time(2), self.table(2))
        for n in (2, 3, 4):
            self.assertEqual(adapter.plan(self.db, n), adapter.plan(other, n))
            self.assertEqual(
                set(adapter.plan(self.db, n)), {"mode", "after", "through"}
            )
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
