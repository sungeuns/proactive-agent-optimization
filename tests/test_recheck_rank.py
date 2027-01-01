import base64
import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import recheck_rank as rr
from tools import bookmark_page, coverage_plugin


class Rank(unittest.TestCase):
    def setUp(self):
        self.data = rr.load()
        self.rows = {x["name"]: x for x in self.data["trials"]}

    def test_cost_and_display(self):
        summary = rr.check(self.data)
        self.assertEqual(sum(m["carts"] for m in summary.values()), 118)
        self.assertEqual(sum(len(t["reference"]) for t in self.rows.values()), 168)
        self.assertEqual(
            summary["late"],
            {"right": 11, "wrong": 0, "miss": 0, "reads": 14, "carts": 11},
        )
        self.assertEqual(self.rows["both"]["modes"]["cart"]["shown"], [12, 99000])
        self.assertEqual(self.rows["both"]["truth"], [6, 94200])

    def test_not_eligible_is_distinct_from_unknown(self):
        self.assertEqual(self.rows["restricted"]["coverage"], [None] * 12)
        self.rows["restricted"]["coverage"] = [False] * 12
        with self.assertRaises(ValueError):
            rr.check(self.data)

    def test_no_reuse_after_change(self):
        self.rows["last"]["modes"]["reuse"]["carts"] = 1
        with self.assertRaises(ValueError):
            rr.check(self.data)

    def test_wrong_reference(self):
        self.rows["rise"]["reference"][5][-1] -= 1
        with self.assertRaises(ValueError):
            rr.check(self.data)

    def test_stale_display(self):
        self.rows["same"]["modes"]["fresh"]["visible"] = 499
        with self.assertRaises(ValueError):
            rr.check(self.data)

    def test_revocation_stops_reads(self):
        self.rows["revoked"]["modes"]["late"]["reads"] = 1
        with self.assertRaises(ValueError):
            rr.check(self.data)

    def test_permissions(self):
        self.data["controls"]["optout"] = 1
        with self.assertRaises(ValueError):
            rr.check(self.data)

    def test_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "sample.sqlite"
            rr.save(db, {"x": 1})
            self.assertEqual(rr.read(db), {"x": 1})
            rr.save(db, {"x": 2})
            self.assertEqual(rr.read(db), {"x": 2})

    def test_pack(self):
        payload = base64.b64decode(
            re.search(b'data-coverage="([^"]+)', bookmark_page.render())[1],
            validate=True,
        )
        self.assertEqual(payload, coverage_plugin.package())
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), set(coverage_plugin.FILES))
            for filename in coverage_plugin.FILES:
                self.assertEqual(
                    z.read(filename), (rr.ROOT / "woocommerce" / filename).read_bytes()
                )
