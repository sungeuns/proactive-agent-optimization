"""Check recorded Chromium HTTP reads without starting a browser."""

import hashlib
import json
import unittest

from optional.boundary_chromium import REPORT, audit, expected, summary


class ChromiumBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(REPORT.read_bytes())
        cls.primary = audit(cls.raw["primary"])
        cls.phase = audit(cls.raw["phase"], phase=True)
        cls.repair = audit(cls.raw["repair"], repair=True)

    def test_snapshots_before_followups(self):
        traces = self.raw
        first = traces["primary"]
        both = {"primary": first, "phase": traces["phase"]}
        for obj, digest in (
            (first, "1410a3902f5e517b222f9b95177118468637d5fccd048ec261b9fd22c98c4b7c"),
            (both, "a1cb7ef3ff72cd296dff854ab4c189bfe349533388b90d2dc7fbcba995539ac1"),
            (
                traces,
                "f46a9850969d1e3d7a608ea8bcde1adf0d042f617da59f426193d2fd9f695d0b",
            ),
        ):
            binary = (json.dumps(obj, separators=(",", ":")) + "\n").encode()
            self.assertEqual(hashlib.sha256(binary).hexdigest(), digest)

    def test_all_paired_outcomes(self):
        for scores, n, reads in (
            (self.primary, 8064, 1804),
            (self.phase, 4032, 980),
            (self.repair, 4032, 1004),
        ):
            self.assertEqual(sum(c["queries"] for c in scores), n)
            self.assertEqual(sum(c["requests"] for c in scores), reads)
            self.assertEqual(sum(c["premature"] for c in scores), 0)
            for html, markup in zip(scores[::2], scores[1::2], strict=True):
                self.assertEqual(dict(html, body=0), dict(markup, body=0))
                self.assertEqual(html["body"] * 266, markup["body"] * 91)

    def test_published_tables(self):
        report = REPORT.parents[1] / "research/boundary-chromium.ko.md"
        rows = []
        for line in report.read_text(encoding="utf-8").splitlines():
            if line.startswith("| "):
                cells = line.strip("|").split("|")
                if cells[0].strip() != "정책":
                    rows.append([int(v.replace(",", "")) for v in cells[1:]])
        metrics = (
            "found",
            "accurate",
            "missed",
            "stale",
            "requests",
            "not_modified",
            "body",
        )
        measured = []
        for scores, policies, count in (
            (
                summary(self.primary, range(4)),
                "fixed120 fixed16 fixed6 validate cap120 cap16 cap6",
                7,
            ),
            (
                summary(self.primary, range(4, 12)),
                "fixed120 fixed6 cap120 cap6 validate",
                5,
            ),
            (
                summary(self.repair, range(12), repair=True),
                "fixed120 mark120 cap120 cap6 pulse late validate",
                7,
            ),
        ):
            for name in policies.split():
                measured.append([scores[name][key] for key in metrics[:count]])
        self.assertEqual(rows, measured)

    def test_same_request_budget(self):
        result = summary(self.primary, range(4))
        fixed, cap, always = result["fixed16"], result["cap120"], result["validate"]
        self.assertEqual(
            (fixed["requests"], cap["requests"], always["requests"]), (12, 12, 192)
        )
        self.assertEqual((fixed["found"], fixed["missed"], fixed["stale"]), (2, 15, 23))
        for row in (cap, always):
            self.assertEqual((row["accurate"], row["hits"], row["body"]), (4, 24, 1092))

    def test_original_plan_known_but_edit_hidden(self):
        # Case 5, HTML cap120. First campaign starts at 24. At t=4 it moves to t=8.
        key = 14 * 5 + 8
        self.assertEqual(expected(key, 3), (0, "public, max-age=21"))
        self.assertEqual(expected(key, 4), (0, "public, max-age=4"))
        self.assertEqual(expected(key, 8), (2, "public, max-age=6"))
        self.assertEqual(expected(key, 14), (0, "public, max-age=120"))
        self.assertEqual(self.primary[key]["missed"], 6)
        self.assertEqual(summary(self.primary, [7])["cap120"]["found"], 0)
        self.assertEqual(summary(self.primary, [8])["cap120"]["stale"], 16)
        self.assertEqual(summary(self.primary, [10, 11])["cap120"]["eligible"], 0)

    def test_posthoc_phase_shift(self):
        self.assertEqual(summary(self.primary, range(4, 12))["cap6"]["accurate"], 8)
        self.assertEqual(summary(self.phase, range(6))["cap6"]["found"], 4)
        self.assertEqual(summary(self.phase, range(6, 12))["cap6"]["stale"], 15)
        initial = summary(self.phase, range(12))
        altered = summary(self.repair, range(12), repair=True)
        for k in initial.keys() & altered.keys():
            self.assertEqual(initial[k], altered[k])
        self.assertEqual(
            (altered["mark120"]["missed"], altered["mark120"]["stale"]), (62, 78)
        )
        self.assertEqual((altered["late"]["missed"], altered["late"]["stale"]), (1, 1))
        signal = altered["pulse"]
        self.assertEqual(
            (signal["requests"], signal["not_modified"], signal["accurate"]),
            (46, 10, 12),
        )
        self.assertEqual(signal["body"], altered["validate"]["body"])

    def test_304_refreshes_next_transition_even_on_unchanged_body(self):
        # Edited at t=7, now starts at t=9. Price is unchanged on edit.
        key = 2 * 14 + 10
        records = [
            r for g in self.raw["repair"]["rounds"] for r in g["origin"] if r[0] == key
        ]
        self.assertEqual([r[1] // 1000 for r in records], [0, 7, 9, 13])
        self.assertEqual(records[1][2:], [0, 0, 304, "public, max-age=2", 0])

    def test_reject_broken_trace(self):
        for field, idx, offset, corrupt in (
            ("origin", 0, 5, "public, max-age=42"),
            ("origin", 0, 3, 2),
            ("origin", 0, 6, -1),
            ("reads", 0, 4, 99),
            ("reads", 0, 2, 1000),
            ("reads", 0, 6, True),
        ):
            data = json.loads(REPORT.read_bytes())["repair"]
            data["rounds"][0][field][idx][offset] = corrupt
            with self.assertRaises(ValueError):
                audit(data, repair=True)
        data = json.loads(REPORT.read_bytes())["repair"]
        data["received"][0][0] = 9000
        with self.assertRaisesRegex(ValueError, "Wrong edit"):
            audit(data, repair=True)
