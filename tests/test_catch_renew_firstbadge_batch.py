import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_firstbadge_batch as batch


class Catalogue(unittest.TestCase):
    def test_frozen(self):
        doc = batch.frozen()
        report = batch.summarize(doc)
        self.assertEqual(report["extra_bytes"]["full"], {"raw": 3637, "gzip": 911})
        self.assertEqual(report["extra_bytes"]["thin"], {"raw": 3637, "gzip": 869})
        for d, sizes in report["subset_gzip"].items():
            self.assertEqual(sizes["single_sum"] < sizes["all"], int(d) <= 2)
            self.assertLessEqual(sizes["include"], sizes["all"])

    def test_bad_observation(self):
        for group, key, value in [
            ("mixed_full", "history", 24),
            ("enabled_thin", "history", 23),
            ("plain_full", "history", 1),
            ("enabled_6", "calls", 1),
            ("single", "check", 11),
            ("html", "quiet", False),
            ("single_thin", "raw", 0),
            ("enabled_full", "body", "not retained"),
        ]:
            doc = batch.frozen()
            doc["catalog"]["runs"][group][0][key] = value
            with self.assertRaises(ValueError):
                batch.validate(doc)

    def test_aggregates(self):
        doc = batch.frozen()
        doc["subset"]["selected"]["4"][0]["check"] = 0
        with self.assertRaises(ValueError):
            batch.validate(doc)
        doc = batch.frozen()
        doc["subset"]["separate"]["24"]["raw"] = 100
        with self.assertRaises(ValueError):
            batch.validate(doc)
        doc = batch.frozen()
        doc["sources"]["files"]["badge_functions"] = "old"
        with self.assertRaises(ValueError):
            batch.validate(doc)

    def test_matching_sku_price_history(self):
        trial = batch.trial
        records = {}
        rec = trial.stats()
        ids = list(range(1, 25))
        row = {
            "id": 1,
            "sku": "OW-D",
            "prices": {"currency_code": "KRW", "price": "105000"},
            "is_in_stock": True,
            "is_purchasable": True,
            "extensions": {
                trial.auto.NAME: trial.fmt.record("store", "OW-D", 1, trial.PATHS[0])
            },
        }

        def ask(*args, **kwargs):
            return {"body": json.dumps([row])}

        def check():
            trial.response(rec, ask, ids, records, [0], "enabled", thin=True)

        check()
        self.assertEqual(rec["quiet"], 1)
        for key, value in [
            ("id", 2),
            ("is_in_stock", False),
            ("sku", "other"),
            ("extensions", {}),
            ("prices", {"currency_code": "KRW", "price": "100"}),
        ]:
            old = row[key]
            row[key] = value
            with self.assertRaises(ValueError):
                check()
            row[key] = old
        row["extensions"][trial.auto.NAME]["prices"][2] = 125000
        with self.assertRaises(ValueError):
            check()

    def test_prepare(self):
        with TemporaryDirectory() as td:
            batch.extra.selection(Path(td))
            trial = (Path(td) / "batch.php").read_text()
            self.assertIn("$params['include']", trial)
            self.assertIn("prices,is_in_stock,is_purchasable,extensions", trial)
            self.assertIn("batch.php", (Path(td) / "manual.php").read_text())
