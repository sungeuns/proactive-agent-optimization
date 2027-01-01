"""Check pair loss independently, including a same-size partner exchange."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import combinations, product

from optional import lantern_duet_shift as s


class DuetShift(unittest.TestCase):
    def test_exhaustive_partner_sets_and_same_count_exchanges(self):
        original = {"a", "b", "c"}
        for k in range(6):
            for now in combinations("abcde", k):
                for stable in (False, True):
                    removed = original - set(now)
                    changed = original != set(now)
                    count = len(now) != len(original)
                    trial = {
                        "units": [2],
                        "full": 5,
                        "next": [
                            1,
                            int(changed),
                            int(count),
                            2,
                            2,
                            2,
                            2,
                            2 if stable else 0,
                            len(removed),
                            len(set(now) - original),
                        ],
                    }
                    block = s.membership([trial])
                    for policy in s.POLICIES:
                        tally = Counter()
                        for _, partner in product(("A", "B"), original):
                            lost = partner not in now
                            held = {
                                "original": False,
                                "count": count,
                                "selected": lost,
                                "catalog": changed,
                                "catalog_strict": changed or not stable,
                            }[policy]
                            tally[
                                {
                                    (True, True): "detected",
                                    (True, False): "missed",
                                    (False, True): "unnecessary_for_membership",
                                    (False, False): "retained",
                                }[lost, held]
                            ] += 1
                        self.assertEqual(
                            [tally[k] for k in s.FATES],
                            [block["policies"][policy][k] for k in s.FATES],
                        )

    def test_censored_or_changed_focal_groups_do_not_enter(self):
        rows = [
            {"units": [2], "full": 4, "next": day}
            for day in (
                [],
                [1, 0, 0, 2, 1, 1, 1, 1, 0, 0],
                [1, 1, 0, 2, 2, 2, 2, 2, 1, 1],
            )
        ]
        block = s.membership(rows)
        self.assertEqual(block["cohort"]["groups"], 1)
        self.assertEqual(block["cohort"]["lost"], 2)
        self.assertEqual(block["policies"]["count"]["missed"], 2)

    def test_each_cart_is_already_approved_and_consumed(self):
        for scenario, mode in product(s.CASES, s.agent.MODES):
            result = s.run_case(scenario, mode)
            self.assertIn(result["attempt"], (None, "AA", "AB"))
            if result["state"] == "ready":
                self.assertEqual(result["shown"], result["attempt"])
                self.assertEqual(result["repeat"], "spent")
                self.assertEqual(result["page_reads"], 3)
            else:
                self.assertIsNone(result["shown"])
                self.assertEqual(result["repeat"], "closed")

    def test_frozen_totals_and_reader_results(self):
        doc = s.load()
        historical = doc["historical"]["combined"]
        self.assertEqual(
            historical["cohort"],
            {
                "groups": 332,
                "with_partners": 233,
                "affected": 52,
                "unchanged_count_loss": 8,
                "pairs": 5791,
                "lost": 154,
            },
        )
        for name, expected in (
            ("original", (0, 154, 0, 5637)),
            ("count", (134, 20, 2547, 3090)),
            ("selected", (154, 0, 0, 5637)),
            ("catalog", (154, 0, 2872, 2765)),
            ("catalog_strict", (154, 0, 2896, 2741)),
        ):
            self.assertEqual(
                tuple(historical["policies"][name][k] for k in s.FATES), expected
            )
        expected = {
            "new_pair": "ready",
            "new_aa": "ready",
            "unchanged": "no_candidate",
            "partner_swapped_before": "no_candidate",
            "partner_removed_before": "no_candidate",
            "omitted_before": "unverified",
            "remapped_before": "unverified",
            "scope_change_only": "no_candidate",
            "swapped_during": "changed",
            "removed_during": "changed",
            "remapped_during": "unverified",
            "omitted_during": "unverified",
            "unrelated_during": "changed",
            "unauthorized_partner_in_cart": "unverified",
        }
        cases = doc["synthetic"]
        self.assertEqual(len(cases), 17)
        for mode in s.agent.MODES:
            for name, state in expected.items():
                self.assertEqual(cases[name][mode]["state"], state)
            self.assertEqual(cases["new_pair"][mode]["shown"], "AB")
            self.assertEqual(cases["new_aa"][mode]["shown"], "AA")
            self.assertEqual(
                cases["new_same_only"][mode]["shown"], None if mode == "brief" else "AA"
            )
            self.assertEqual(
                cases["scope_during"][mode]["state"],
                "ready" if mode == "brief" else "changed",
            )
            self.assertEqual(
                cases["cap_during"][mode]["state"],
                "ready" if mode in ("brief", "scope") else "changed",
            )
        self.assertEqual(
            [(k, m) for k, b in cases.items() for m, r in b.items() if r["stale"]],
            [("scope_during", "brief")],
        )
        altered = deepcopy(doc)
        altered["synthetic"]["swapped_during"]["json"]["state"] = "ready"
        with self.assertRaises(ValueError):
            s.check(altered)


if __name__ == "__main__":
    unittest.main()
