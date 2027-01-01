"""Replay public digest delivery and failure cases without a mail server."""

import json
import unittest
from copy import deepcopy

from optional import digest_delivery as d


class DigestDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(d.REPORT.read_bytes())
        cls.stats = d.verify(cls.raw)

    def test_coverage_and_overhead(self):
        self.assertEqual(
            sum(g[name][0] for g in self.stats.values() for name in d.NAMES), 174
        )
        for w, one, pages, all_in, selected, prefix in (
            (384, 453, 28, 481668, 32648, 1817),
            (80, 89, 134, 521178, 7302, 362),
        ):
            group = self.stats[w]
            self.assertEqual(group["one"][3], one)
            self.assertEqual(group["all"][0], pages)
            self.assertEqual(group["all"][2:4], [all_in, d.N])
            self.assertEqual(group["both"][2], selected)
            self.assertEqual(group["catalog"][4], prefix)

    def test_known_candidates(self):
        for v in self.raw["rows"]:
            self.assertEqual(v["one"]["observed"], [["SKU-00030", 100030]])
            self.assertEqual(
                v["both"]["observed"], [["SKU-00030", 100030], ["SKU-10708", 110708]]
            )
            self.assertEqual(v["all"]["raw_pick"], "rejected")
            self.assertEqual(
                v["early"]["observed"] + v["late"]["observed"], v["all"]["observed"]
            )

    def test_catalog_changes_and_holes(self):
        for group in self.stats.values():
            self.assertEqual(
                group["faults"],
                {
                    "reordered": "rejected",
                    "changed": "reconfirm",
                    "missing": "rejected",
                    "subset": "rejected",
                    "recounted": ["SKU-10708"],
                },
            )

    def test_only_known_separator_restored(self):
        self.assertEqual(d.endline("x</table>"), "x</table>\r\n")
        for body in ("x</table>\r\n", "x</table", "x</tr>", ""):
            self.assertEqual(d.endline(body), body)

    def test_wrong_observation_rejected(self):
        altered = deepcopy(self.raw)
        altered["rows"][0]["one"]["messages"][0][1] += 1
        with self.assertRaises(ValueError):
            d.verify(altered)
