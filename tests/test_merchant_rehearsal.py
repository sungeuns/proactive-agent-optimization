"""Replay the published WooCommerce checks without a store or customer data."""

import hashlib
import json
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from optional.woo.dates import ZONES
from optional.woo.merchant_rehearsal import (
    REPORT,
    SEED,
    csv_control,
    digest,
    inspect_storage,
    read,
    summary,
)
from pilot.merchant_cases import generate
from tools.pack_woo import package
from tools.woo_dates import HEADER


def imported(drafts):
    return {
        item["SKU"]: {
            "dates": [item[k] for k in HEADER[1:]],
            "terms": {
                "sku": item["SKU"],
                "name": item["Name"],
                "status": "draft",
                "regular_price": item["Regular price"],
                "sale_price": item["Sale price"],
            },
        }
        for item in drafts
    }


class MerchantRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(REPORT.read_bytes())
        cls.batches = cls.report["batches"]
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "kit"
        generate(cls.root, SEED)

    def test_pinned_provenance_and_five_stores(self):
        data = self.report
        self.assertEqual(data["scope"], "synthetic_woocommerce_only")
        self.assertEqual(data["merchant_participants"], 0)
        self.assertEqual(data["plugin_sha256"], hashlib.sha256(package()).hexdigest())
        self.assertEqual(data["seed"], SEED)
        tasks = read(self.root / "private/assignments.csv")
        for task, result in zip(tasks, self.batches, strict=True):
            self.assertEqual(task, {k: result[k] for k in task})
            self.assertEqual(result["zone"], ZONES["ABCDE".index(task["team"])])
            self.assertTrue(result["catalog_unchanged"])
            self.assertEqual(result["circular_matches"], 98)
            code = task["batch"]
            self.assertEqual(
                result["plan_sha256"],
                digest(self.root / "merchant" / code / "plan.csv"),
            )
            self.assertEqual(
                result["drafts_sha256"],
                digest(self.root / "private" / code / "import.csv"),
            )

    def test_each_rendered_finding_from_original_csvs(self):
        for result in self.batches:
            code = result["batch"]
            plan = read(self.root / "merchant" / code / "plan.csv")
            drafts = imported(read(self.root / "private" / code / "import.csv"))
            zone = ZoneInfo(result["zone"])
            missing, moved, urgent, duration, local = [], [], [], [], []
            causes = {"start_only": [], "end_only": [], "both": [], "shifted": []}
            for index, row in enumerate(plan, 1):
                sku, start, end = row.values()
                if sku not in drafts:
                    missing.append(index)
                    continue
                a, b, x, y = [
                    datetime.fromisoformat(v.replace("Z", "+00:00"))
                    for v in [start, end, *drafts[sku]["dates"]]
                ]
                if a != x or b != y:
                    moved.append(index)
                    if a == x:
                        cause = "end_only"
                    elif b == y:
                        cause = "start_only"
                    elif b - a == y - x:
                        cause = "shifted"
                    else:
                        cause = "both"
                    causes[cause].append(index)
                if min(b, y) < max(a, x):
                    urgent.append(index)
                if b - a != y - x:
                    duration.append(index)
                if any(
                    p.astimezone(zone).date() != q.astimezone(zone).date()
                    for p, q in ((a, x), (b, y))
                ):
                    local.append(index)
            self.assertEqual(result["different"], moved)
            self.assertEqual(result["unavailable"], missing)
            self.assertEqual(result["priority"], urgent)
            self.assertEqual(
                result["merchant_join"],
                {**causes, "missing": missing, "disjoint": urgent},
            )
            self.assertIn(result["restricted_on_recheck"], urgent)
            self.assertEqual(
                result["controls"],
                {
                    "utc_pair": sorted(moved + missing),
                    "duration": sorted(duration + missing),
                    "local_dates": sorted(local + missing),
                    "disjoint": urgent,
                },
            )

    def test_replay_observer_join_with_reordered_snapshot(self):
        for result in self.batches:
            code = result["batch"]
            path = self.root / "private" / code
            key = read(path / "key.csv")
            drafts = imported(read(path / "import.csv"))
            snapshot = {row["SKU"]: drafts.get(row["SKU"]) for row in key}
            plan = self.root / "merchant" / code / "plan.csv"
            self.assertEqual(
                csv_control(plan.read_text(encoding="ascii"), snapshot, key),
                result["merchant_join"],
            )

    def test_summary_and_negative_controls(self):
        data = self.report["summary"]
        self.assertEqual(summary(self.batches), data)
        self.assertEqual(
            data,
            {
                "rows": 1500,
                "drafts": 1470,
                "circular_matches": 1470,
                "plugin_issues": 300,
                "merchant_join_issues": 300,
                "merchant_join_disjoint": 30,
                "disjoint": 30,
                "schedule_differences": 270,
                "unavailable": 30,
                "restricted_rechecks": 15,
                "local_dates_issues": 58,
                "local_dates_disjoint_hits": 18,
                "duration_issues": 180,
                "duration_disjoint_hits": 0,
                "utc_pair_issues": 300,
                "utc_pair_disjoint_hits": 30,
            },
        )

    def test_storage_drift_must_stop_rehearsal(self):
        result = self.batches[0]
        path = self.root / "private" / result["batch"]
        key = read(path / "key.csv")
        drafts = imported(read(path / "import.csv"))
        snapshot = {row["SKU"]: drafts.get(row["SKU"]) for row in key}
        urgent = inspect_storage(key, snapshot)
        self.assertEqual(len(urgent), 2)
        snapshot[urgent[0]]["dates"] = [
            key[result["priority"][0] - 1][field]
            for field in ("planned_start", "planned_end")
        ]
        with self.assertRaisesRegex(ValueError, "disagrees"):
            inspect_storage(key, snapshot)

    def test_invalid_report_cannot_hide_an_error(self):
        for field, value in (
            ("catalog_unchanged", False),
            ("priority", []),
            ("different", []),
            ("circular_matches", 97),
            ("restricted_on_recheck", 0),
        ):
            batches = deepcopy(self.batches)
            batches[-1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                summary(batches)
        with self.assertRaises(ValueError):
            summary(self.batches[:-1])
