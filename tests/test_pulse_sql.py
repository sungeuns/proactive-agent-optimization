"""Verify the before/after Pulse ZIPs and each measured SQL stage."""

import hashlib
import io
import json
import unittest
import zipfile

from optional.pulse_sql import REPORT, grade
from tools import pack_woo


class PulseSQL(unittest.TestCase):
    def setUp(self):
        self.new = json.loads(REPORT.read_bytes())
        self.old = json.loads(REPORT.with_name("pulse-sql-before.json").read_bytes())

    def test_single_line_delta_reproduces_the_baseline_archive(self):
        raw = pack_woo.pulse_package()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), self.new["sha256"])
        stream = io.BytesIO()
        line = b"    _prime_post_caches( array_keys( $items ), false, false );\n"
        with (
            zipfile.ZipFile(io.BytesIO(raw)) as src,
            zipfile.ZipFile(stream, "w") as dest,
        ):
            for entry in src.infolist():
                dest.writestr(entry, src.read(entry).replace(line, b""))
        self.assertEqual(
            hashlib.sha256(stream.getvalue()).hexdigest(), self.old["sha256"]
        )
        self.assertNotEqual(self.old["sha256"], self.new["sha256"])

    def test_one_extra_boot_query_per_read(self):
        before, after = grade(self.old), grade(self.new)
        self.assertEqual(before["get"], after["get"])
        for item in after["get"].values():
            self.assertEqual(item["pulse"] - item["off"], 1)
        for row in self.new["rows"]:
            if row["action"] == "get":
                self.assertEqual(row["sql"]["boot"], 37 + int(row["arm"] != "off"))
                self.assertEqual(row["sql"]["shutdown"], 1)

    def test_smaller_write_overhead_with_same_results_as_the_control(self):
        before, after = grade(self.old)["save"], grade(self.new)["save"]
        for width, trial in after.items():
            self.assertEqual(trial["off"], before[width]["off"])
            self.assertEqual(trial["pulse"], before[width]["prime"])
            self.assertEqual(trial["pulse"] - trial["off"], 1 if width == "100" else 3)
        self.assertEqual(before["0"]["pulse"] - before["0"]["off"], 102)
        self.assertEqual(before["1"]["pulse"] - before["1"]["off"], 101)

    def test_missing_shutdown_queries_rejected(self):
        self.new["rows"][0]["sql"]["shutdown"] = 0
        with self.assertRaises(ValueError):
            grade(self.new)

    def test_different_response_rejected(self):
        self.new["rows"][0]["fingerprint"] = "changed"
        with self.assertRaises(ValueError):
            grade(self.new)
