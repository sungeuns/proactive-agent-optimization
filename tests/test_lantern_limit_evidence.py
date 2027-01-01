"""Check independent truth, publisher and screen traces of the matched study."""

import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_limit as v
from optional import lantern_limit_audit as audit
from optional import lantern_limit_reverse as reverse


class LimitEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = v.load()
        cls.rows = v.check(cls.doc)

    def reject(self, path, value):
        node = altered = self.doc.copy()
        for k in path[:-1]:
            node[k] = node[k].copy()
            node = node[k]
        self.assertNotEqual(value, node[path[-1]])
        node[path[-1]] = value
        with self.assertRaises(RuntimeError):
            v.check(altered)

    def test_prior_misconfigured_stress_case_is_preserved_and_separate(self):
        pilot = v.load(pilot=True)
        self.assertEqual(len(v.check(pilot, pilot=True)), 43)
        with self.assertRaises(RuntimeError):
            v.check(pilot)
        early, current = [d["rows"][39] for d in (pilot, self.doc)]
        self.assertEqual(early["baseline"]["marker"]["caps"], [0])
        self.assertEqual(current["baseline"]["marker"]["caps"], [2])
        self.assertEqual(early["arms"]["marker"]["carts"], [])
        self.assertEqual(len(current["arms"]["marker"]["carts"]), 1)
        for x in (early, current):
            self.assertEqual(x["kind"], "oldtag")
            self.assertEqual(x["before"]["limit"], 2)

    def test_visible_copy_and_caps(self):
        for i, row in enumerate(self.doc["rows"][:36]):
            for stage in ("baseline", "arms"):
                with self.subTest(i=i, stage=stage):
                    read = row[stage]

                    def raw(k, read=read):
                        return read[k]["reads"][0]["data"]["content"]["rendered"]

                    actual = row["before" if stage == "baseline" else "after"]["limit"]
                    tag = f' data-ow-limit="{actual}"'
                    self.assertEqual(raw("marker").count(tag), 1)
                    self.assertEqual(len(tag.encode()), 18)
                    for k in ("model", "rules", "hybrid"):
                        if read[k]["status"] != "inactive":
                            self.assertEqual(raw(k), raw("marker").replace(tag, ""))
                    self.assertEqual(raw("fixed"), raw("live"))

    def test_opportunities_and_false_positives(self):
        for i, out in enumerate(self.rows):
            if i < 16:
                self.assertEqual(out["expected"]["krw"], 302700 if i % 2 else 297700)
                self.assertEqual(
                    out["expected"]["sku"],
                    "TEA-64×1 + TEA-70×2" if i % 2 else "TEA-51×2 + TEA-52×1",
                )
            else:
                self.assertIsNone(out["expected"])
        for k, hits in zip(v.MODES, [11, 0, 12, 16, 16, 16], strict=True):
            self.assertEqual(sum(a["arms"][k]["success"] for a in self.rows), hits)
            self.assertFalse(any(a["arms"][k]["stale"] for a in self.rows[16:36]))
        for k, wrong in (("marker", [37, 38, 41]), ("fixed", [38, 41]), ("live", [])):
            self.assertEqual(
                [i + 1 for i, r in enumerate(self.rows) if r["arms"][k]["stale"]], wrong
            )

    def test_consents_once_and_no_attempt_after_withdrawal(self):
        for row in self.doc["rows"]:
            for arm in row["arms"].values():
                self.assertLessEqual(len(arm["carts"]), 1)
                if arm["state"]:
                    self.assertEqual(arm["repeat"], arm["state"][-1])
        for k in v.MODES:
            first, last = (r["arms"][k] for r in self.doc["rows"][-2:])
            self.assertEqual([first["reads"], first["carts"]], [[], []])
            self.assertIsNone(last["candidate"])
            if last["carts"]:
                self.assertEqual(last["status"], "revoked")
                self.assertEqual(len(last["reads"]), 1)

    def test_model_and_observation_evidence(self):
        release = self.doc["rows"][:16]
        calls = [
            call[0]
            for row in release
            for stage in ("baseline", "arms")
            for call in row[stage]["model"]["model"]
        ]
        self.assertEqual(Counter(calls), {"two": 32})
        for row in self.doc["rows"]:
            for k, lane in row["lanes"].items():
                if not lane["send"]:
                    self.assertIsNone(row["arms"][k]["candidate"])
                    continue
                self.assertGreaterEqual(lane["ms"], 500)
                self.assertFalse(lane["different"])
                self.assertLess(lane["first"] + lane["ms"], row["before"]["end"] * 1000)

    def test_audit_counts_preserve_stale_attribute_and_detect_stale_page(self):
        marker, details = audit.review(self.doc, self.rows, "marker")
        self.assertEqual([record[0] for record in details], [37, 38, 40, 41])
        self.assertEqual(details[2][2], [("arms", 2, "attribute")])
        self.assertEqual(details[3][2], [("arms", 2, "both")])
        self.assertEqual(marker["observed_false"], 3)
        self.assertEqual((marker["retained_true"], marker["retained_false"]), (16, 0))
        fixed, alerts = audit.review(self.doc, self.rows, "fixed")
        self.assertEqual([record[0] for record in alerts], [38, 41])
        self.assertEqual((fixed["retained_true"], fixed["retained_false"]), (16, 0))

    def test_independent_corruption_checks(self):
        for path, new in [
            (("requests",), 0),
            (("guests",), 0),
            (("orders",), 1),
            (("rows", 0, "before", "limit"), 0),
            (("rows", 1, "actual", "after", "totals", 3), 1),
            (("rows", 0, "arms", "marker", "candidate", "krw"), 297701),
            (("rows", 0, "arms", "model", "model", 0, 0), "all"),
            (
                (
                    "rows",
                    0,
                    "arms",
                    "marker",
                    "reads",
                    1,
                    "data",
                    "content",
                    "rendered",
                ),
                "<p></p>",
            ),
            (("rows", 1, "baseline", "rules", "status"), "enrolled"),
            (("rows", 1, "lanes", "marker", "samples", 0, 0), 0),
            (("rows", 1, "lanes", "live", "ms"), 1),
            (("rows", 1, "arms", "marker", "repeat"), "active"),
            (("rows", 0, "arms", "hybrid", "model", 0, 1), 50000),
        ]:
            with self.subTest(path=path):
                self.reject(path, new)

    def test_reversed_wording_uses_new_pages_and_invoices(self):
        d = reverse.load()
        rows = reverse.check(d)
        self.assertEqual(len(rows), 16)
        for i, row in enumerate(d["rows"]):
            original = self.doc["rows"][16 + i]
            for a, b in (("baseline", "arms"), ("arms", "baseline")):

                def text(item, stage):
                    page = item[stage]["marker"]["reads"][0]
                    return page["data"]["content"]["rendered"].splitlines()[4]

                self.assertEqual(text(row, a), text(original, b))
            self.assertEqual(row["before"]["limit"], row["after"]["limit"])
            self.assertIsNone(rows[i]["expected"])
        for k in v.MODES:
            self.assertEqual(
                [i for i, r in enumerate(rows) if r["arms"][k]["stale"]],
                [2, 5] if k == "hybrid" else [],
            )
        d["rows"][0]["before"]["limit"] = 2
        with self.assertRaises(RuntimeError):
            reverse.check(d)


if __name__ == "__main__":
    unittest.main()
