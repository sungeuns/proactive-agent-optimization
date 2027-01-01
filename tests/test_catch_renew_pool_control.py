import json
import unittest
from itertools import product
from unittest.mock import patch

from optional import catch_renew_pool as pool
from optional import catch_renew_pool_control as control
from optional import catch_renew_pool_http as http


class EqualPollingControl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(http, "live", side_effect=AssertionError),
            patch("socket.create_connection", side_effect=AssertionError),
        ):
            cls.data = control.compute()
        cls.primary = json.loads(pool.OUT.read_bytes())
        cls.rows = {
            (r["scenario"], r["format"], r["route"]): r for r in cls.data["rows"]
        }

    def test_replay_matches_frozen_fast_receipts_and_timing(self):
        self.assertEqual(json.loads(control.OUT.read_bytes()), self.data)
        self.assertEqual(self.data["kind"], "post-plan offline replay")
        self.assertEqual((http.INTERVAL, self.data["intervalMs"]), (500, 50))
        for key in ("httpSha256", "agentSha256"):
            self.assertEqual(self.data[key], self.primary[key])
        self.assertEqual(len(self.rows), 12)
        fast = [r for r in self.primary["summary"]["rows"] if r["route"] == "fast"]
        self.assertEqual([r for r in self.data["rows"] if r["route"] == "fast"], fast)
        for replay, original in zip(
            self.data["trials"], self.primary["trials"], strict=True
        ):
            self.assertEqual(replay["mode"], original["mode"])
            self.assertEqual(len(replay["exchangeSha256"]), 12)
            for scene in http.SCENARIOS:
                self.assertEqual(
                    replay["salesFound"][scene], original["salesFound"][scene + "-50"]
                )

    def test_equal_speed_changes_bytes_and_requests_only(self):
        for scene, fmt in product(http.SCENARIOS, http.FORMATS):
            sku, full, delta = (self.rows[scene, fmt, k] for k in control.ROUTES)
            self.assertEqual([r["gets"] for r in (sku, full, delta)], [4800, 400, 400])
            for row in (sku, full, delta):
                self.assertEqual(row["incorrect"], 0)
                self.assertEqual(row["shortEligible"], 720)
                self.assertEqual(row["shortHits"], 720 if scene == "clean" else 600)
                self.assertEqual(row["hits"], 1200 if scene == "clean" else 1080)
            self.assertLess(delta["bodyBytes"], full["bodyBytes"])
            self.assertLess(delta["wireBytes"], full["wireBytes"])
            self.assertLess(delta["wireBytes"], sku["wireBytes"])
            self.assertGreater(delta["downstreamBytes"], sku["downstreamBytes"])

    def test_altered_fast_exchange_rejected_and_normal_interval_restored(self):
        trace = next(r for r in pool.audit() if r["route"] == "fast")
        with (
            patch.object(pool, "audit", return_value=[trace | {"wireBytes": 0}]),
            self.assertRaises(ValueError),
        ):
            control.compute()
        self.assertEqual(http.INTERVAL, 500)
