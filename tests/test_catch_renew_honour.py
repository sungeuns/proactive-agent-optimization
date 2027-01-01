"""Reconstruct matched device and single-item cart evidence, reject corrupt input."""

import io
import json
import unittest
import zipfile

from optional import catch_renew_honour as lab
from optional import catch_renew_honour_kit as kit
from optional import catch_renew_honour_notice as notice
from optional import catch_renew_honour_retry as retry
from optional import catch_renew_honour_single as single


class Honour(unittest.TestCase):
    def test_factorial(self):
        data = lab.stats(lab.verified())
        self.assertEqual(
            [v["success"] for v in data.values()], [4, 4, 8, 8, 16, 16, 16, 16]
        )
        for prefix in ("now", "past", "cap"):
            self.assertEqual(data[prefix + "-html"], data[prefix + "-json"])
        self.assertEqual(data["linked"], data["cap-json"])
        self.assertEqual(data["last"]["unsafe"], 8)
        self.assertEqual(data["last"]["failed"], 0)
        self.assertEqual(data["last"]["exact"], 12)

    def test_evidence(self):
        for change in [
            lambda t: t["actual"]["base"]["bill"].update(total=100001),
            lambda t: t["initial"].update(qty=2),
            lambda t: t["wire"][0].update(sha="other"),
            lambda t: t["terms"].update(end=t["page"]["start"]),
            lambda t: t["page"].update(blank=False),
            lambda t: t["page"]["requested"].pop(),
            lambda t: t["checks"][0].update(status="empty"),
            lambda t: t["page"]["rows"][1]["seen"][0].__setitem__(1, "100001"),
            lambda t: t["page"]["rows"][3].update(index=0),
        ]:
            d = json.loads(lab.PATH.read_bytes())
            change(d["runs"][0]["trials"][0])
            with self.assertRaises(ValueError):
                lab.validate(d)

    def test_dropped_notice(self):
        stats = notice.stats(notice.verified())
        self.assertEqual(stats["ttl200"]["badFrames"], 37)
        self.assertEqual(stats["ttl125"]["seen"], 0)
        for module in [notice, retry, single]:
            d = json.loads(module.PATH.read_bytes())
            d["runs"][0]["trials"][0]["wire"][0].update(event="before")
            with self.assertRaises(ValueError):
                module.validate(d)
            d = json.loads(module.PATH.read_bytes())
            d["runs"][1]["trials"][0]["actual"]["cap"].update(zone="00000")
            with self.assertRaises(ValueError):
                module.validate(d)

    def test_missed_renewal(self):
        early, late = retry.summary(retry.verified())
        self.assertEqual(early["reopen"]["success"], 8)
        self.assertEqual(early["reopen"]["twice"], 4)
        self.assertEqual(early["late"]["stale"], 0)
        self.assertEqual(late["late"]["stale"], 4)
        self.assertEqual(late["reopen"]["attempt"], 0)
        all_cases, old, _, extra = single.summary(single.verified())
        self.assertEqual(old["fallback"]["success"], 8)
        self.assertEqual(extra["fallback"]["failed"], 2)
        self.assertEqual(all_cases["strict"]["failed"], 0)

    def test_bundle(self):
        data = kit.evidence()
        blob = kit.bundle(data)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("carts.csv"), kit.ledger().encode())
            self.assertNotIn(b"href=", z.read("실습.html"))
            self.assertEqual(len(z.read("carts.csv").splitlines()), 113)
            self.assertEqual(
                z.read("offerwatch_renew_honour.js"),
                kit.source("tools/offerwatch_renew_honour.js"),
            )
        self.assertEqual(kit.WEB.read_bytes(), kit.screen(data, blob))
