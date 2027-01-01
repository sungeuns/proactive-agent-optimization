"""Offline regression and exhaustive Boolean checks of the LotSync pairing."""

import unittest
from itertools import product

from optional import catch_renew_lotsync_coverage as audit


def answers(index):
    return frozenset(code for i, code in enumerate(audit.CODES) if index & (1 << i))


class Methods(unittest.TestCase):
    def test_all_four_answer_tables(self):
        for x, y in product(range(16), repeat=2):
            a, b = answers(x), answers(y)
            modes = audit.compare(audit.Sample(a, a), audit.Sample(b, b))
            self.assertEqual(modes["reuse"], (a, set()))
            self.assertEqual(modes["previousOnly"], (answers(x & y), a))
            self.assertEqual(modes["changed"], (b, answers(x ^ y)))
            self.assertEqual(modes["recheckGains"], (b, answers(y & ~x)))
            self.assertEqual(modes["every"], (b, audit.ALL))

    def test_missing_and_empty_have_different_effects(self):
        a, b = answers(1), answers(0)
        no = audit.Sample(b, b)
        known = audit.Sample(a, a)
        result = audit.compare(known, no)
        self.assertEqual(result["recheckGains"], (b, set()))
        for old, new in ((audit.Sample(a, None), no), (known, audit.Sample(b, None))):
            result = audit.compare(old, new)
            for name in ("changed", "recheckGains"):
                self.assertEqual(result[name], (b, audit.ALL))

    def test_incomplete_change_list_is_not_safe(self):
        a, b = answers(1), answers(2)
        # The seller silently republishes yesterday's answer. Rechecking only
        # reported changes cannot detect either a new opening or a withdrawal.
        modes = audit.compare(audit.Sample(a, a), audit.Sample(b, a))
        for name in ("changed", "recheckGains"):
            self.assertEqual(modes[name], (a, set()))
            self.assertNotEqual(modes[name][0], b)

    def test_every_three_observation_history(self):
        for x, y, z in product(range(16), repeat=3):
            r = audit.histories(answers(x), answers(y), answers(z))
            events = [(x >> n & 1, y >> n & 1, z >> n & 1) for n in range(4)]
            self.assertEqual(r["onlyAtMiddle"], events.count((0, 1, 0)))
            self.assertEqual(r["interruptedThenBack"], events.count((1, 0, 1)))
            self.assertEqual(r["lastOnlyFalseAllowed"], events.count((1, 0, 0)))
            self.assertEqual(r["lastOnlyMissed"], events.count((0, 1, 1)))
            self.assertEqual(r["endpointChanges"], sum(a != c for a, b, c in events))
            self.assertEqual(r["touched"], sum(not a == b == c for a, b, c in events))

    def test_cart_only_clears_a_warning_with_a_valid_complete_basket(self):
        c = {
            "qty": [2, 1],
            "steps": [
                {"sku": "OW-Q", "status": 201, "error": "lotbell_quantity"},
                {"sku": "OW-S", "status": 201, "error": None},
            ],
            "actual": [2, 1],
            "errors": [],
            "shipping": 4000,
            "total": 292000,
            "valid": True,
            "cart": 292000,
        }
        self.assertTrue(audit.final_cart(c, "21", False))
        failed = c | {"errors": ["lotbell_quantity"], "valid": False, "cart": None}
        self.assertFalse(audit.final_cart(failed, "21", False))
        with self.assertRaises(AssertionError):
            audit.final_cart(failed | {"cart": 292000}, "21", False)
        with self.assertRaises(AssertionError):
            audit.final_cart(c, "21", True)


class RecordedTransitions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = audit.run()
        cls.groups = cls.result["groups"]

    def test_reproduction(self):
        self.assertEqual(audit.encode(self.result).encode(), audit.OUT.read_bytes())
        self.assertEqual(self.result["casesPerInstallation"], 1278)
        self.assertEqual(self.result["pairedInstallations"], 2)

    def test_only_one_input_changed(self):
        records = audit.load("grid")
        directed = set()
        for names, a, b in audit.scenarios(records):
            self.assertNotIn((a, b), directed)
            directed.add((a, b))
            diffs = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
            self.assertEqual(len(diffs), 1)
            self.assertEqual(
                names[0],
                {
                    1: "stock",
                    2: "hold",
                    3: "hold",
                    4: "unsupportedNext" if b.rule == "other" else "rule",
                }[diffs[0]],
            )
            if diffs[0] < 4:
                self.assertEqual(
                    abs(a[diffs[0]] - b[diffs[0]]) == 1, names[0] + "OneUnit" in names
                )
        self.assertEqual(len(directed), 7952 + 1968 + 6560 + 1136)
        self.assertTrue(
            all((b, a) in directed for a, b in directed if b.rule != "other")
        )

    def test_current_attempts_and_rechecks(self):
        for name, orders, prior, changed in (
            ("rule", 31808, 5439, 2963),
            ("stock", 7872, 1869, 1053),
            ("hold", 26240, 5344, 2392),
            ("stockOneUnit", 4928, 1083, 455),
            ("stockShared", 1984, 219, 163),
            ("stockSharedOneUnit", 1216, 101, 53),
            ("holdOneUnit", 12800, 2482, 626),
            ("holdQ", 13120, 2672, 1196),
            ("holdS", 13120, 2672, 1196),
        ):
            with self.subTest(group=name):
                row = self.groups[name]
                self.assertEqual(row["transitions"]["pairs"], orders)
                for key, checks, false, missed in (
                    ("every", orders, 0, 0),
                    ("reuse", 0, changed, changed),
                    ("previousOnly", prior, 0, changed),
                    ("changed", changed * 2, 0, 0),
                    ("recheckGains", changed, 0, 0),
                ):
                    self.assertEqual(
                        row["methods"][key],
                        {"checks": checks, "falseAllowed": false, "missed": missed},
                    )
                returns = row["returnToStart"]
                self.assertEqual(returns["onlyAtMiddle"], changed)
                self.assertEqual(returns["interruptedThenBack"], changed)
                self.assertEqual(returns["endpointChanges"], 0)
        fallback = self.groups["unsupportedNext"]["methods"]
        self.assertEqual(fallback["changed"], fallback["every"])
        self.assertEqual(fallback["recheckGains"]["checks"], 4544)

    def test_individual_pairs_and_examples(self):
        rules = self.result["byRuleTransition"]
        self.assertEqual(len(rules), 56)
        for entry, values in rules.items():
            a, b = entry.split(">")
            self.assertNotEqual(a, b)
            self.assertEqual(rules[b + ">" + a], values[::-1])
        self.assertEqual(rules["cap3>four"], [158, 29])
        self.assertEqual(rules["min3>each1"], [117, 70])
        self.assertEqual(rules["even>triple"], [99, 88])
        self.assertEqual(rules["four>each2"], [0, 0])
        self.assertEqual(
            self.result["rulePerOrder"]["21"],
            {"deny": 6016, "gained": 704, "keep": 528, "lost": 704},
        )

    def test_coalescing_across_different_and_repeated_endpoints(self):
        r = self.result["twoRuleChangesIncludingReturns"]
        self.assertEqual(r["orders"], 142 * 8 * 7 * 7 * 4)
        self.assertEqual(r["newAtMiddle"], 20741)
        self.assertEqual(r["stillOpenAtEnd"], 9324)
        self.assertEqual(r["onlyAtMiddle"], 11417)
        self.assertEqual(r["interruptedThenBack"], 12287)
        self.assertEqual(r["touched"] - r["endpointChanges"], 11417 + 12287)
        self.assertEqual((r["lastOnlyFalseAllowed"], r["lastOnlyMissed"]), (8454, 9324))


if __name__ == "__main__":
    unittest.main()
