"""Re-check the actual Woo/GLA paired save records without access to WordPress."""

import json
import unittest
from copy import deepcopy

from optional import shift_woo as study
from optional import shift_woo_paths as paths
from tools import shift
from tools.sale_times import Invalid


class Merchant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.changes = json.loads(study.OUT.read_bytes())
        cls.routes = json.loads(paths.OUT.read_bytes())

    def test_approved_and_withheld(self):
        observed = study.verify(self.changes)
        self.assertEqual(
            (
                observed["samples"],
                observed["changed"],
                observed["withdrawn"],
                observed["pairs"],
            ),
            (143, 98, 26, 40),
        )
        self.assertGreater(observed["on_ms"], 0)
        self.assertGreater(observed["off_ms"], 0)
        self.assertEqual(
            [r["record"]["revision"] for r in self.changes["cases"][0]["rows"]],
            [2, 2, 3, 4, 5, 5, 6],
        )

    def test_device_agrees_with_the_merchant_file(self):
        grant = {"origin": "https://offerwatch.invalid", "item": [11, "LEAD-B", 100000]}
        for case in self.changes["cases"]:
            for row in case["rows"]:
                record = row["record"]
                raw = json.dumps(record, separators=(",", ":")).encode() + b"\n"
                self.assertEqual(len(raw), row["bytes"])
                self.assertEqual(
                    shift.decode(raw, grant, row["ended"]),
                    (record["revision"], record["saved_ms"], record["start"]),
                )

    def test_ignore_changing_identity_or_extra_fields(self):
        for mutation in (
            {"sku": "LEAD-C"},
            {"product": 12},
            {"origin": "https://wrong.invalid"},
            {"price": 97500},
            {"revision": True},
            {"saved_ms": 0},
        ):
            with self.subTest(change=mutation), self.assertRaises(Invalid):
                study.packet(self.changes["initial"] | mutation)

    def test_reject_unconfirmed_records(self):
        for key in (
            "plugin",
            "job",
            "mapping",
            "sku",
            "permission",
            "counter",
            "duplicate",
            "duration",
            "retained",
        ):
            data = deepcopy(self.changes)
            burst, timing, mapper, batch = data["cases"][:4]
            if key == "plugin":
                data["plugin"] = "0" * 64
            if key == "job":
                data["jobs"][0]["record"]["start"] = None
            if key == "mapping":
                mapper["calls"] = 1
            if key == "sku":
                batch["rows"][4]["record"]["sku"] = "LEAD-OTHER"
            if key == "permission":
                timing["rows"][1]["mode"] = 0o644
            if key == "counter":
                burst["rows"][2]["record"]["revision"] -= 1
            if key == "duplicate":
                burst["rows"][1]["record"]["revision"] += 1
            if key == "duration":
                timing["rows"][-1]["elapsed_ns"] += 10**9
            if key == "retained":
                mapper["rows"][1]["record"] = mapper["rows"][0]["record"]
            with self.subTest(case=key), self.assertRaises(Invalid):
                study.verify(data)

    def test_admin_paths(self):
        self.assertEqual(paths.verify(self.routes), {"put": 6, "batch": 6, "csv": 3})
        for key in ("from", "until", "saved", "start", "result", "order", "calls"):
            data = deepcopy(self.routes)
            row = data["rows"][-1]
            if key == "from":
                row["from"] += "Z"
            if key == "until":
                row["until"] += "Z"
            if key == "saved":
                row["saved"][0] += 3600
            if key == "start":
                row["record"]["start"] += 1
            if key == "result":
                row["result"]["failed"] = 1
            if key == "order":
                data["rows"].reverse()
            if key == "calls":
                data["calls"] = 1
            with self.subTest(field=key), self.assertRaises(Invalid):
                paths.verify(data)
