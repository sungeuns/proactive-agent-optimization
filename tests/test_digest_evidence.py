import copy
import json
import unittest

from optional import digest_evidence as e
from optional import digest_page, digest_positions
from optional.digest_panel import BASE, KEYS, PLAN, group, publication
from tools import digest, digest_focus


class DisplayEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(e.RESULT.read_bytes())["rows"]

    def test_rebuild_all(self):
        evidence = e.load()
        self.assertEqual(evidence, json.loads(e.SAMPLE.read_bytes()))
        self.assertEqual(digest_page.page(), digest_page.PAGE.read_text())
        self.assertEqual(len(evidence), 40)
        self.assertEqual(sum(r["eligible"] for r in evidence), 34)
        for r in evidence:
            for t in r["by"].values():
                self.assertFalse(t["incorrect"])
                if not r["eligible"]:
                    self.assertFalse(t["saved"] or t["confirmed"])
        for band, correct in (
            ("normal", [14, 3, 13, 16, 15, 16, 15, 3]),
            ("short", [1, 0, 1, 2, 5, 2, 8, 2]),
        ):
            self.assertEqual(
                [
                    sum(r["by"][k]["confirmed"] for r in evidence if r["band"] == band)
                    for k in KEYS
                ],
                correct,
            )

    def test_inconsistent_trace(self):
        for change in (
            lambda r: r["control"]["quote"].update(shipping=1),
            lambda r: r["receipts"]["html"].clear(),
            lambda r: r["read"]["inline"].update(visible=384),
            lambda r: r["read"]["inline"].update(candidate="XYZ"),
            lambda r: r["unknown"].clear(),
            lambda r: r["sent"]["local"].__setitem__(-1, 500),
            lambda r: r["screens"]["html"]["score"].update(confirmed=False),
            lambda r: r.update(orders=1),
        ):
            r = copy.deepcopy(self.rows[0])
            change(r)
            with self.assertRaises(ValueError):
                e.audit(r, 0)

    def test_complete_local_input(self):
        for n, case in enumerate(BASE):
            doc = publication(case, self.rows[n]["deadline"])
            text = digest.render(doc, "html")
            local = {
                "synthetic_approved": True,
                "at": "2020-01-01T00:00:00Z",
                "watch": group(case)[1],
            }
            focused = digest_focus.focus(local, text.encode(), "html", case[1])
            self.assertEqual(
                dict(focused["hints"]), self.rows[n]["read"]["local"]["terms"]
            )
            self.assertFalse(focused["absent"])

    def test_exhaustive_cases(self):
        positions = json.loads(digest_positions.OUT.read_bytes())
        self.assertEqual(positions, digest_positions.study())
        for size, bands in positions.items():
            for cap, methods in bands.items():
                for v in methods.values():
                    self.assertEqual(v["cases"], int(size) * 4)
                self.assertEqual(methods["local"]["picked"], int(size) * 4)
                self.assertEqual(methods["html"], methods["tail"])
                if cap == "200000":
                    self.assertEqual(methods["inline"]["picked"], int(size) * 4)
        self.assertEqual(len(PLAN), len(self.rows))
