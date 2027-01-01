"""Replay the archived evidence only. No GUI, signals or external services."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_guard_live_audit as study

lab = study.lab


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.results = study.verify()

    def test_assignment_and_wait_status(self):
        self.assertEqual(
            self.results["signals"], {"killed": 126, "stopped": 42, "resumed": 42}
        )
        self.assertEqual(self.results["overall"]["n"], 147)
        for p in lab.POLICIES:
            self.assertEqual(self.results["by_policy"][p]["n"], 21)
            for scene in lab.SCENES:
                self.assertEqual(self.results["by_scene"][scene][p]["n"], 7)

    def test_late_count_directly_from_frames(self):
        total = late = 0
        for b in self.doc["blocks"]:
            for i, r in enumerate(b["rows"]):
                total += sum(len(ts) for _, ts in r["frames"])
                late += any(
                    max(ts) >= 1600 and self.doc["templates"][i].get(h) == "exact"
                    for h, ts in r["frames"]
                )
        self.assertEqual(self.results["overall"]["frames"], total)
        self.assertEqual(self.results["overall"]["post"], late)

    def test_audit_rejects_fault_and_transfer_tampering(self):
        fixtures = [
            ("owner", lambda r: r["logs"]["guard"][-1].__setitem__(-1, 0)),
            ("lost", lambda r: r["exit"].__setitem__("guard", 0)),
            ("alone", lambda r: r["fault"][0].__setitem__(3, 0)),
            ("freeze", lambda r: r["recover"].pop()),
            ("freeze", lambda r: r["logs"]["guard"][-1].__setitem__(1, 1450)),
            ("pass", lambda r: r["logs"]["guard"][0].__setitem__(-1, 0)),
            ("gap", lambda r: r["logs"]["guard"].clear()),
            ("alive", lambda r: r["logs"]["agent"][0].__setitem__(-1, 1501)),
            ("alive", lambda r: r["queue"][4].__setitem__(1, 1)),
            ("owner", lambda r: r["frames"][0][1].append(0)),
        ]
        for p, mutate in fixtures:
            row = deepcopy(self.doc["blocks"][0]["rows"][lab.POLICIES.index(p)])
            mutate(row)
            with self.subTest(p=p), self.assertRaises(ValueError):
                study.audit_row(
                    row, "free", self.doc["templates"][lab.POLICIES.index(p)]
                )

    def test_no_credit_on_unknown_frame(self):
        r = deepcopy(self.doc["blocks"][0]["rows"][0])
        r["frames"][1][0] = "0" * 64
        stats = study.audit_row(r, "free", self.doc["templates"][0])
        self.assertEqual(stats["state"], "invalid")

    def test_reject_rotation_and_source_changes(self):
        for mutate in [
            lambda d: d["blocks"][0]["rows"].reverse(),
            lambda d: d["pins"].clear(),
            lambda d: d["blocks"].pop(),
        ]:
            doc = deepcopy(self.doc)
            mutate(doc)
            with self.assertRaises(ValueError):
                study.audit(doc)

    def test_guard_owns_the_lifecycle(self):
        data = self.results["by_policy"]
        self.assertEqual(data["owner"]["counts"], {"clean": 14, "missing": 7})
        self.assertEqual(data["owner"]["early_close"], 21)
        self.assertEqual(
            data["pass"]["counts"], {"clean": 13, "invalid": 1, "missing": 7}
        )
        for label in ("alive", "owner", "pass"):
            self.assertEqual(data[label]["queued"], 0)
            self.assertEqual(data[label]["post"], 0)
        self.assertEqual(data["freeze"]["early_close"], 0)
        self.assertEqual(data["freeze"]["called"], 21)
        self.assertEqual(data["lost"]["called"], 0)

    def test_marked_blank_to_late_return(self):
        for b in self.doc["blocks"]:
            if b["scene"] != "return":
                continue
            for lane, r in enumerate(b["rows"]):
                hits = [
                    t
                    for h, times in r["frames"]
                    if self.doc["templates"][lane].get(h) == "exact"
                    for t in times
                ]
                blanks = [
                    t
                    for h, times in r["frames"]
                    if self.doc["templates"][lane].get(h) == "blank"
                    for t in times
                ]
                self.assertTrue(hits[0] < r["pause"][0])
                self.assertTrue(any(r["pause"][1] < x < 1600 for x in blanks))
                self.assertEqual(r["queue"][3][1:4], [1, 0, 1])
                late = r["policy"] in ("freeze", "lost", "alone", "gap")
                self.assertEqual(r["queue"][4][1:4], [1, 0, int(late)])
                self.assertEqual(hits[-1] >= 1600, late)

    def test_late_first_display_and_return_are_distinct(self):
        for label in ("alone", "gap", "freeze", "lost"):
            self.assertEqual(
                self.results["by_scene"]["late"][label]["counts"], {"first_late": 7}
            )
            self.assertEqual(
                self.results["by_scene"]["return"][label]["counts"], {"reappeared": 7}
            )
        self.assertEqual(self.results["overall"]["unknown"], 1)
        self.assertEqual(self.results["overall"]["wrong"], 0)
        self.assertEqual(self.results["overall"]["counts"]["boundary"], 22)

    def test_withdrawal_needs_queue_evidence(self):
        self.assertEqual(self.results["overall"]["withdrawn"], 42)
        self.assertEqual(self.results["overall"]["canceled_unseen"], 21)
        owner = self.results["by_policy"]["owner"]
        self.assertEqual(owner["withdrawn"], 14)
        self.assertEqual(owner["canceled_unseen"], 7)
        self.assertGreaterEqual(self.results["overall"]["close_to_blank"][0], 0)
        late = self.doc["blocks"][1]
        lane = lab.POLICIES.index("owner")
        row = deepcopy(late["rows"][lane])
        self.assertTrue(
            study.audit_row(row, "late", self.doc["templates"][lane])["withdrawn"]
        )
        row["queue"][4][3] = 1
        stats = study.audit_row(row, "late", self.doc["templates"][lane])
        self.assertEqual(stats["state"], "missing")
        self.assertFalse(stats["withdrawn"])
        self.assertFalse(stats["canceled_unseen"])

    def test_resumption_shortened_the_observed_late_interval(self):
        for scene in ("late", "return"):
            sub = self.results["by_scene"][scene]
            self.assertLess(sub["freeze"]["post_span"][1], sub["lost"]["post_span"][0])
            self.assertEqual(sub["freeze"]["post"], sub["lost"]["post"])
            self.assertEqual(sub["freeze"]["withdrawn"], 0)
