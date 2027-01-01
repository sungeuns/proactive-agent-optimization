"""Check real CLI measurements against the public sample and its exact ZIPs."""

import hashlib
import io
import json
import unittest
import zipfile
from xml.etree import ElementTree

from optional import feed_pack_check as lab
from tools.update_pack import package


class FeedPackCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.SOURCE.read_bytes())
        cls.report = json.loads(lab.REPORT.read_bytes())
        cls.trials = cls.report["trials"]

    def test_archive_bytes_and_ordered_ids(self):
        self.assertEqual(len(self.data["checks"]), 5)
        self.assertEqual(self.report["files"][1], self.report["files"][2])
        self.assertEqual(len(self.report["files"]), 5)
        for i, newest in enumerate((1, 2, 2, 3, 4), 1):
            sample = self.data | {"checks": self.data["checks"][:i]}
            raw = package(sample)
            expected = self.report["files"][i - 1]
            self.assertEqual(hashlib.sha256(raw).hexdigest(), expected["zip"])
            nums = list(range(newest, 0, -1))
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                for fmt in ("rss", "atom"):
                    doc = z.read(fmt + ".xml")
                    self.assertEqual(hashlib.sha256(doc).hexdigest(), expected[fmt])
                    root = ElementTree.fromstring(doc)
                    selector = "channel/item/guid" if fmt == "rss" else "{*}entry/{*}id"
                    self.assertEqual(
                        [e.text for e in root.findall(selector)],
                        [self.data["root"] + f"events/{n}.html" for n in nums],
                    )
                    self.assertEqual(self.report["parsed"][i - 1][fmt], nums)

    def test_newsboat_and_parser(self):
        self.assertEqual(set(self.trials), {"rss", "atom", "rss+atom", "atom+rss"})
        for series in self.trials.values():
            self.assertEqual(set(series), {"connected", "gap", "new"})
            self.assertEqual(series, self.trials["rss"])
            for phase, rows in series.items():
                self.assertEqual(
                    [r["prefix"] for r in rows], list(lab.TIMELINES[phase])
                )
                for r in rows:
                    self.assertEqual(r["newsboat"], r["simplepie_new"])

    def test_repeat_rollback_and_restart(self):
        rows = self.trials["rss"]["connected"]
        self.assertEqual([r["stored"] for r in rows], [1, 2, 2, 3, 4, 4, 4, 4])
        self.assertEqual(
            [r["newsboat"] for r in rows], [[1], [2], [], [3], [4], [], [], []]
        )
        self.assertEqual(
            [r["newsboat"] for r in self.trials["rss"]["gap"]], [[1], [2, 3, 4], []]
        )
        self.assertEqual(
            [r["newsboat"] for r in self.trials["rss"]["new"]], [[1, 2, 3, 4], []]
        )
