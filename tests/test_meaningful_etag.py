"""Offline change-key and private-decision controls."""

import json
import unittest
from copy import deepcopy

from optional import meaningful_etag as study


class MeaningfulTag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(study.REPORT.read_bytes())
        cls.rows = [
            t
            for t in json.loads(study.SOURCE.read_bytes())["trials"]
            if t["spec"][1] == "current_data"
        ]

    def test_actual_conditions_and_body_tags(self):
        self.assertEqual(self.report, study.run())
        for row in self.rows:
            record, events = study.observed(row)
            self.assertEqual(
                record["statuses"], [200, 200, 200 if record["case"] == "flip" else 304]
            )
            self.assertEqual(record["remaining_ms"], 4850)
            self.assertEqual(record["advance_ms"], 4000)
            self.assertEqual(record["eligible"], record["confirmed"])
            self.assertFalse(events[0].buyers)
            self.assertEqual(len(events[1].buyers), 16)
            last = row["decision"]["reads"]["public"]
            self.assertEqual(events[1].after.validator("body"), last["tag"])
            self.assertEqual(events[1].before.validator("body"), last["prior"])
        self.assertEqual(self.report["simulated_remaining_ms_if_unrevised"], [850] * 3)
        replay = self.report["replay"]
        self.assertEqual(
            replay["price"]["hidden_changes"],
            ["stable_start", "flip_start", "flip_final", "sparse_start"],
        )
        self.assertEqual(replay["schedule"]["hidden_changes"], ["flip_final"])
        self.assertEqual(replay["body"]["hidden_changes"], [])
        self.assertEqual(
            replay["body"]["invalidated"], replay["shipping"]["invalidated"]
        )

    def test_altered_cache_or_consent_evidence_fails(self):
        for path, value in (
            (("decision", "reads", "public", "status"), 200),
            (("decision", "reads", "public", "bytes"), 1),
            (("decision", "reads", "public", "prior"), None),
            (("reviewed", "reads", "public", "tag"), "wrong"),
            (("reviewed", "reads", "public", "view", "terms", "price"), 99999),
            (("reviewed", "due"), 0),
            (("oracle", "JP.one", "cart", "total"), 1),
            (("audit", "P14", 0), "active"),
        ):
            changed = deepcopy(self.rows[0])
            target = changed
            for field in path[:-1]:
                target = target[field]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.observed(changed)

    def test_shipping_misses_and_revoked_controls(self):
        misses = []
        for row in self.rows:
            _, (_, event) = study.observed(row)
            for buyer in event.buyers:
                baseline, _ = study.decide(buyer, True, "check_selected")
                if study.classify(buyer, baseline) == "miss":
                    misses.append((row["spec"][0], buyer.name))
                updated, cart = study.decide(buyer, not event.changed, "check_selected")
                self.assertEqual(
                    updated, row["applied"].get(buyer.name, {}).get("delivered")
                )
                self.assertEqual(cart, int(buyer.name in row["applied"]))
        self.assertEqual(misses, [("flip", "P04"), ("flip", "P12"), ("flip", "P15")])
        body = self.report["replay"]["body"]["simulated"]
        self.assertEqual(body["trust_304"]["revoked_proposals"], 4)
        self.assertEqual(body["stop_304"]["miss"], 8)
        self.assertEqual(body["check_selected"]["private_checks"], 19)

    def test_key_dependencies_and_copy_only_change(self):
        report = self.report["synthetic"]["by_key"]
        previous = set()
        for key, expected in (
            ("price", {"price_cut", "price_rise"}),
            ("schedule", {"start_earlier", "end_extended", "end_reached"}),
            ("stock", {"restocked", "sold_out"}),
            ("identity", {"sku_corrected", "other_variant", "other_seller"}),
            ("shipping", {"delivery_free", "delivery_rise"}),
            ("coupon", {"coupon_added", "coupon_removed"}),
            ("body", {"copy"}),
        ):
            changed = set(report[key]["invalidated"])
            self.assertEqual(changed, previous | expected)
            self.assertEqual(
                report[key]["irrelevant_invalidations"],
                ["copy"] if key == "body" else [],
            )
            self.assertEqual(
                len(report[key]["hidden_changes"]), 14 - len(changed - {"copy"})
            )
            previous = changed

    def test_private_credit_and_unknown_availability(self):
        events = {e.label: e for e in study.stress_cases()}
        credit = events["private_credit"]
        self.assertEqual(
            credit.before.validator("body"), credit.after.validator("body")
        )
        people = {b.name: b for b in credit.buyers}
        self.assertEqual(
            study.decide(people["68000"], True, "check_selected"), (None, 0)
        )
        self.assertEqual(study.decide(people["68000"], True, "check_all"), (68000, 1))
        self.assertEqual(
            study.decide(people["withdrawn"], True, "check_all"), (None, 0)
        )
        self.assertEqual(study.decide(people["inflight"], True, "check_all"), (None, 1))
        invalid = events["private_unavailable"]
        for buyer in invalid.buyers:
            self.assertIsNone(study.decide(buyer, True, "check_selected")[0])
        scores = self.report["synthetic"]["by_key"]["coupon"]["simulated"]
        self.assertEqual(scores["check_selected"]["miss"], 2)
        self.assertEqual(scores["trust_304"]["wrong_amount"], 6)
        self.assertEqual(scores["trust_304"]["false_positive"], 16)
        self.assertEqual(scores["trust_304"]["revoked_proposals"], 10)

    def test_disjoint_grades_and_no_duplicate_opportunities(self):
        for report, yes, no in (
            (self.report["replay"], 16, 32),
            (self.report["synthetic"]["by_key"], 51, 120),
        ):
            for arm in report.values():
                for policy, counts in arm["simulated"].items():
                    self.assertEqual(
                        counts["correct"] + counts["miss"] + counts["wrong_amount"], yes
                    )
                    self.assertEqual(counts["false_positive"] + counts["quiet"], no)
                    self.assertLessEqual(
                        counts["revoked_proposals"], counts["false_positive"]
                    )
                    if policy != "trust_304":
                        self.assertEqual(counts["false_positive"], 0)
                        self.assertEqual(counts["wrong_amount"], 0)
                    if policy == "check_all":
                        self.assertEqual(counts["correct"], yes)
