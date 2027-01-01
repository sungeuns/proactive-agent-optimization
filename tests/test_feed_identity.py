"""Score saved Newsboat and SimplePie observations without third-party tools."""

import hashlib
import json
import unittest
from xml.etree import ElementTree

from optional import feed_identity as lab


class FeedIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.observations = json.loads(lab.REPORT.read_bytes())["observations"]
        cls.rows = {
            (r["format"], r["changes"], r["pending"]): r for r in cls.observations
        }

    def test_input_matrix(self):
        self.assertEqual(len(self.rows), 35)
        self.assertEqual(sum(len(r["steps"]) for r in self.observations), 198)
        for data, (fmt, case, steps, xml) in zip(
            self.observations, lab.scenarios(), strict=True
        ):
            self.assertEqual((data["format"], data["changes"]), (fmt, case))
            self.assertEqual(data["steps"], list(steps))
            self.assertEqual(
                data["input_sha256"],
                hashlib.sha256(json.dumps(xml).encode()).hexdigest(),
            )
            for step, doc in zip(steps, xml, strict=True):
                root = ElementTree.fromstring(doc)
                path = (
                    "channel/item"
                    if fmt == "rss"
                    else "{http://www.w3.org/2005/Atom}entry"
                )
                entries = root.findall(path)
                self.assertEqual(len(entries), 1 if step is None else 2)
                if step is None:
                    continue
                article = entries[1]
                id_present = (
                    article.find("guid" if fmt == "rss" else "{*}id") is not None
                )
                self.assertEqual(id_present, not case.startswith("omit_"))
                is_sale = "body" in case and step in (1, 3)
                self.assertEqual(
                    article.findtext("description" if fmt == "rss" else "{*}content"),
                    "KRW 90000" if is_sale else "KRW 105000",
                )

    def test_single_changes(self):
        expected = {
            # Newsboat, Newsboat reset, SimplePie, SimplePie forced content
            "same": "0000",
            "id": "1110",
            "link": "0001",
            "title": "0001",
            "date": "0000",
            "body": "0101",
            "omit_same": "0000",
            "omit_link": "1111",
            "omit_date": "1100",
            "omit_title": "0011",
            "omit_body": "0111",
        }
        for case, pattern in expected.items():
            record = self.rows["rss", case, False]
            results = [
                record["newsboat"]["unread"],
                record["reset"]["unread"],
                record["simplepie"],
                record["simplepie_content"],
            ]
            self.assertEqual(results, [[1, int(code)] for code in pattern], case)

    def test_shared_inputs_match_across_formats(self):
        for (fmt, case, pending), left in self.rows.items():
            if fmt == "atom":
                right = self.rows["rss", case, pending]
                for field in ("newsboat", "reset", "simplepie", "simplepie_content"):
                    self.assertEqual(left[field], right[field])

    def test_rollback_and_second_opening(self):
        for fmt in ("rss", "atom"):
            for suffix in ("", "_link", "_id", "_id_link"):
                r = self.rows[fmt, "body_date" + suffix, False]
                event = "id" in suffix
                self.assertEqual(r["steps"], [0, 1, 1, None, 1, 0, 1, 2, 3, 3])
                first_seen = [1, 1, 0, 0, 0, 0, 0, 1, 1, 0] if event else [1] + [0] * 9
                self.assertEqual(r["newsboat"]["unread"], first_seen)
                self.assertEqual(r["simplepie"], first_seen)
                self.assertEqual(
                    r["reset"]["unread"],
                    first_seen if event else [1, 1, 0, 0, 0, 1, 1, 1, 1, 0],
                )
                self.assertEqual(
                    r["newsboat"]["stored"],
                    [1, 2, 2, 2, 2, 2, 2, 3, 4, 4] if event else [1] * 10,
                )
                self.assertEqual(
                    r["newsboat"]["sale_unread"],
                    [0, 1, 0, 0, 0, 0, 0, 0, 1, 0] if event else [0] * 10,
                )
                self.assertEqual(r["simplepie_content"][8], int("link" in suffix))
        for suffix in ("", "_link"):
            r = self.rows["rss", "omit_body_date" + suffix, False]
            self.assertEqual(r["newsboat"]["unread"], [1, 1, 0, 0, 0, 0, 0, 1, 1, 0])
            self.assertEqual(r["simplepie"], r["simplepie_content"])

    def test_unacknowledged_late_discount_survives_removal_and_close(self):
        for fmt in ("rss", "atom"):
            for suffix in ("", "_link", "_id", "_id_link"):
                r = self.rows[fmt, "body_date" + suffix, True]
                self.assertEqual(r["steps"], [0, 2, 1, None, 2, None, 3, 3])
                if "id" in suffix:
                    for reader in ("newsboat", "reset"):
                        self.assertEqual(r[reader]["unread"], [1, 1, 2, 2, 2, 2, 3, 3])
                        self.assertEqual(
                            r[reader]["sale_unread"], [0, 0, 1, 1, 1, 1, 2, 2]
                        )
                    self.assertEqual(r["simplepie"], [1, 1, 1, 0, 0, 0, 1, 0])
                else:
                    self.assertEqual(r["newsboat"]["unread"], [1] + [0] * 7)
                    self.assertEqual(
                        r["reset"]["sale_unread"], [0, 0, 1, 1, 0, 0, 1, 1]
                    )
