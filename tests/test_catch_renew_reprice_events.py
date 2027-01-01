"""The fee event is a public scope hint, not an assumed checkout result."""

import unittest
from copy import deepcopy

from optional import catch_renew_reprice_events as lab


class RepriceEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.read()
        cls.rows = lab.validate(cls.data)
        cls.steps = {r["step"]: r for r in cls.rows}

    def test_previous_changes(self):
        for method, hits in (("old", 16), ("scoped", 20), ("rules", 21)):
            data = lab.score(self.rows, method, lab.prior.STEPS)
            self.assertEqual((data["changes"], data["complete"]), (21, hits))
        misses = lab.score(self.rows, "scoped", lab.prior.STEPS)["missed"]
        self.assertEqual(misses, {"helperPaid": [2, 3]})

    def test_rearm(self):
        rows = [self.steps[k] for k in ["base", *lab.prior.STEPS]]
        for mode, misses in (
            ("old", ["hide", "removeExtra"]),
            ("scoped", ["hide"]),
            ("rules", []),
        ):
            replay = lab.replay(rows, mode)
            self.assertEqual(replay["misses"], misses)
            self.assertEqual(len(replay["hits"]) + len(misses), 7)
            self.assertFalse(replay["late"])

        for mode, misses in (
            ("scoped", ["ext_silentClear", "ext_restore"]),
            ("changedAreas", ["ext_silentClear"]),
            ("always", []),
        ):
            watch = lab.replay(self.rows, mode, "04524", "D", 105900)
            self.assertEqual(watch["misses"], misses)
            self.assertEqual(len(watch["hits"]) + len(misses), 3)
            self.assertFalse(watch["late"])

    def test_helper_and_flush(self):
        self.assertFalse(self.steps["helperPaid"]["reasons"])
        for step in lab.SHIPPING:
            self.assertEqual(self.steps[step]["prior"], [])
            self.assertEqual(self.steps[step]["reasons"], ["shippingVersion"])
            self.assertEqual(self.steps[step]["scopes"], lab.STAR)
        self.assertNotEqual(
            self.steps["helperFreeFlush"]["carts"],
            self.steps["helperPaidFlush"]["carts"],
        )
        self.assertEqual(
            self.steps["flush"]["carts"], self.steps["helperPaidFlush"]["carts"]
        )

    def test_held_out_case(self):
        broad = lab.score(self.rows, "broad", lab.FEES)
        scoped = lab.score(self.rows, "scoped", lab.FEES)
        area = lab.score(self.rows, "area", lab.FEES)
        self.assertEqual(
            scoped["missed"],
            {"ext_hidden": [3], "ext_silentClear": [3], "ext_tooNarrow": [1, 2, 3]},
        )
        self.assertEqual(broad["missed"], {"ext_hidden": [3], "ext_silentClear": [3]})
        self.assertEqual(broad["missed"], area["missed"])
        self.assertLess(scoped["checks"], area["checks"])
        self.assertLess(area["checks"], broad["checks"])
        self.assertEqual(lab.score(self.rows, "rules", lab.FEES), scoped)

    def test_rule_moves_notify_both_sides(self):
        row = self.steps["ext_move"]
        self.assertEqual(row["scopes"], [["RS-A", "04524"], ["RS-C", "63122"]])
        self.assertEqual(lab.selects(self.steps["ext_repeat"], row, "scoped"), {0, 6})
        self.assertEqual(lab.changes(self.steps["ext_repeat"], row), {0, 6})

    def test_fallback(self):
        self.assertEqual(self.steps["ext_bad"]["reasons"], ["fee", "unknownScope"])
        self.assertEqual(self.steps["ext_bad"]["scopes"], lab.STAR)
        self.assertEqual(lab.matches(["RS-D", "*"]), {3, 7})
        self.assertEqual(lab.matches(["RS-B", "63122"]), {5})
        with self.assertRaises(ValueError):
            lab.selects(self.rows[0], self.rows[1], "bad")

    def test_no_checkout_lookahead(self):
        for mode in lab.MODES:
            for i in range(1, len(self.rows)):
                a, b = self.rows[i - 1 : i + 1]
                key = lab.selects(a, b, mode)

                def metadata(row):
                    return {
                        name: row[name]
                        for name in ("rules", "events", "scopes", "reasons")
                        if name in row
                    }

                self.assertEqual(lab.selects(metadata(a), metadata(b), mode), key)

    def test_area_policy_without_cart_values(self):
        baseline = lab.score(self.rows, "changedAreas", lab.prior.STEPS)
        self.assertEqual(
            (baseline["checks"], baseline["covered"], baseline["complete"]),
            (104, 57, 21),
        )
        result = lab.score(self.rows, "changedAreas")
        self.assertEqual(
            (result["checks"], result["covered"], result["complete"]), (172, 83, 32)
        )
        self.assertEqual(result["missed"], {"ext_hidden": [3], "ext_silentClear": [3]})
        self.assertEqual(lab.score(self.rows, "always")["checks"], 344)

    def test_effective_zone_order(self):
        new = self.steps["countryFirst"]
        old = self.steps["hide"]
        self.assertEqual(lab.affected(old, new), {0, 1, 2, 3})
        self.assertEqual(lab.affected(new, old), {0, 1, 2, 3})
        self.assertEqual(
            lab.affected(self.steps["helperPaidFlush"], self.steps["flush"]), set()
        )
        self.assertEqual(
            lab.affected(self.steps["shipping"], self.steps["unit"]), lab.ALL
        )
        self.assertEqual(
            lab.affected(self.steps["ext_bad"], self.steps["ext_badClear"]), lab.ALL
        )
        a = self.steps["ext_first"]
        self.assertEqual(
            lab.affected(a, {**a, "reasons": ["fee", "shippingVersion"]}), lab.ALL
        )

    def test_reject_changes_in_both_runs(self):
        for key, val in (
            ("scopes", []),
            ("events", ["other"]),
            ("reasons", ["cache"]),
            ("read", 1),
            ("setup", 2),
            ("status", 999),
            ("prior", []),
            ("rules", {}),
            ("carts", []),
        ):
            c = deepcopy(self.data)
            for r in c["runs"]:
                row = next(x for x in r["rows"] if x["step"] == "ext_bad")
                row[key] = val
            with self.subTest(field=key), self.assertRaises(ValueError):
                lab.validate(c)


if __name__ == "__main__":
    unittest.main()
