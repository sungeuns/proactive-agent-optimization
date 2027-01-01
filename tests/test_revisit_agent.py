"""Check extracted-text fingerprints, seller exports and repeated-observation accounting offline."""

import json
import unittest
from copy import deepcopy

from optional import revisit_agent as a


class RevisitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(a.REPORT.read_bytes())
        cls.results = cls.saved["results"]
        cls.capture = cls.saved["capture"]

    def test_full_digest_replay_and_totals(self):
        self.assertEqual(a.report(self.capture), self.saved)
        counts = [
            sum(r[key] for r in self.results.values())
            for key in ("visits", "tool", "gets", "unchanged")
        ]
        self.assertEqual(counts, [1164, 987, 882, 117])
        for raw in ("LEAD-A", "offerwatch.invalid", "<table>", "<pre>"):
            self.assertNotIn(raw, a.REPORT.read_text())

    def test_per_process_default_15_minutes_and_no_http_revalidation(self):
        for kind in a.KINDS:
            for arm in ("fixed", "no_store", "revalidate"):
                key = f"{kind}_{arm}"
                trace = self.capture["log"][key]
                self.assertEqual(
                    [i * 60 for i, x in enumerate(trace) if x[0]], [0, 900]
                )
                self.assertFalse(any(x[1] for x in trace))
                self.assertEqual(self.results[key]["found"], 0)
            probe = self.results[kind + "_restart"]
            self.assertEqual(probe["observed"], [1, 1, 1, 3, 1, 6])
            self.assertEqual(probe["expired"], 1)
            self.assertEqual(self.results[kind + "_mixed"]["observed"], [1, 3, 1])

    def test_reentry_and_same_timestamp_separate_from_etag(self):
        for kind in a.KINDS:
            baseline = self.results[kind + "_minute"]
            self.assertEqual(baseline["delays"], [35, 10, 30, 5])
            self.assertEqual(
                [baseline[k] for k in ("found", "blind", "blind_repeat", "same")],
                [4, 12, 8, 6],
            )
            for name in ("off", "ttl1"):
                self.assertEqual(baseline, self.results[kind + "_" + name])
            direct = self.results[kind + "_etag"]
            self.assertEqual(direct["observed"], baseline["observed"])
            self.assertEqual(
                [direct[k] for k in ("tool", "gets", "unchanged")], [0, 21, 14]
            )
            self.assertLess(direct["body"], baseline["body"])

    def test_actual_carts_and_expiration(self):
        frames = a.contents()
        self.assertEqual(
            a.episodes(frames, False),
            [(10, 85, 255), (10, 410, 615), (11, 150, 255), (11, 475, 615)],
        )
        self.assertEqual(frames[a.frame(240, True)]["truth"][11], 102200)
        fee = self.results["html_fee"]
        self.assertEqual((fee["blind_amount"], fee["blind_above"]), (1, 1))
        stalled = self.results["html_stalled"]
        self.assertEqual(
            (stalled["gets"], stalled["found"], stalled["expired"]), (21, 0, 6)
        )
        self.assertEqual(self.results["html_lag"]["unnecessary"], 3)
        late = self.results["html_late"]
        self.assertEqual(
            (late["found"], late["blind_above"], late["blind_amount"]), (1, 8, 5)
        )

    def test_rate_and_offset_sensitivity(self):
        self.assertEqual(self.results["html_short"]["delays"], [5, 40, 30, 20])
        self.assertEqual(self.results["html_five"]["with_60s"], 0)
        self.assertEqual(self.saved["phases"]["45"]["with_60s"], 45)
        self.assertEqual(self.saved["phases"]["60"]["with_60s"], 46)
        self.assertEqual(self.saved["phases"]["300"]["all"], 0)

    def test_evidence_is_checked(self):
        for i, wrong in [
            (0, 200),
            (1, True),
            (2, 10),
            (3, False),
            (4, "json"),
            (5, 1),
            (6, "bad"),
        ]:
            capture = deepcopy(self.capture)
            capture["log"]["table_fixed"][1][i] = wrong
            with self.subTest(column=i), self.assertRaises(ValueError):
                a.report(capture)
