import unittest
from itertools import product

from optional import lantern_wait as lab


def table(*changes, end=50000):
    cells = lab.empty()
    times, prices = zip((0, 1220), *changes, strict=True)
    lab.contribute(cells, times, prices, 1000, end)
    return cells


class LanternWait(unittest.TestCase):
    def test_immediate_not_at_trigger(self):
        row = table((10, 1000), (25, 1001), (26, 998))["near"]["fixed900"]
        self.assertEqual(
            (row["now"], row["valid"], row["returned"], row["gained"]), (0, 1, 1, 1)
        )
        self.assertEqual(row["better"], 0)
        self.assertEqual(row["lower_half"], 0)

    def test_first_interval_can_end_and_return(self):
        row = table((20, 999), (55, None), (65, 970))["near"]["fixed3600"]
        self.assertEqual((row["returned"], row["better"], row["lower_half"]), (1, 1, 1))

    def test_lower_half_and_band_ties(self):
        self.assertEqual(lab.band(995, 1000), "room")
        self.assertEqual(lab.band(996, 1000), "near")
        for p in (995, 996):
            row = table((400, 1000), (4015, p))["near"]["fixed3600"]
            self.assertEqual(row["better"], 1)
            self.assertEqual(row["lower_half"], int(p == 995))

    def test_deadline_is_exclusive(self):
        tab = table((100, 970), end=3715)["room"]
        self.assertEqual(tab["fixed3600"]["deadline"], 1)
        self.assertEqual(tab["guard3600"]["equal"], 1)
        self.assertEqual(tab["guard3600"]["waited"], 0)
        self.assertEqual(tab["guard900"]["waited"], 1)
        too_late = table((100, 970), end=115)["room"]
        for row in too_late.values():
            self.assertEqual((row["deadline"], row["neither"]), (1, 1))

    def test_no_crossing(self):
        for tab in (table((40, None), (900, 1001)), table()):
            self.assertTrue(
                all(row["n"] == 0 for r in tab.values() for row in r.values())
            )

    def test_all_pair_outcomes(self):
        for a, b in product([None, 1020, 1000, 982, 975], repeat=2):
            with self.subTest(first=a, second=b):
                row = table((1, 970), (16, a), (916, b))["room"]["fixed900"]
                lab.verify_counts(row)
                expected = (
                    "neither"
                    if (a or 1020) > 1000 and (b or 1020) > 1000
                    else "gained"
                    if (a or 1020) > 1000
                    else "lost"
                    if (b or 1020) > 1000
                    else "better"
                    if a > b
                    else "worse"
                    if a < b
                    else "equal"
                )
                self.assertEqual(row[expected], 1)
                self.assertEqual(row["over"], int(b == 1020))
                self.assertEqual(row["masked"], int(b is None))

    def test_rule_only_uses_training_and_known_deadline(self):
        good = table((100, 970), (500, 940))
        worse = table((100, 970), (500, 990))
        bad = table((100, 970), (500, 1020))
        self.assertEqual(lab.train([good] * 99)["room"], 0)
        self.assertEqual(lab.train([good] * 50 + [worse] * 50)["room"], 0)
        policy = lab.train([good] * 99 + [bad])
        self.assertEqual(policy, {"near": 0, "room": 900})
        self.assertEqual(lab.train([good] * 98 + [bad] * 2)["room"], 0)
        self.assertEqual(lab.outcome(bad, policy)["lost"], 1)
        self.assertEqual(lab.outcome(good, policy)["better"], 1)
        self.assertEqual(lab.outcome(table((100, 970), end=1015), policy)["equal"], 1)

    def test_report(self):
        report = lab.load()
        for k, periods in lab.PANELS.items():
            block = report["panels"][k]
            self.assertEqual(set(block["periods"]), set(periods))
        spot = report["panels"]["spot"]["periods"]["2024-06"]
        self.assertEqual(sum(x["fixed0"]["n"] for x in spot["bands"].values()), 42344)
        fuel = report["panels"]["fuel"]["periods"]
        self.assertEqual(sum(x["watches"] for x in fuel.values()), 67377)
        damaged = spot["evaluation"]
        damaged["valid"] += 1
        with self.assertRaises(ValueError):
            lab.check(report)

    def test_held_out_observations(self):
        report = lab.load()["panels"]
        for market, expected in [
            ("spot", (107069, 3681, 0, 0, 0, 0, 0, 0, 0)),
            ("fuel", (7141, 20, 18, 19, 1, 169, 103, 27, 78)),
        ]:
            periods = lab.PANELS[market][2:]
            held = [report[market]["periods"][p] for p in periods]

            def sum_arm(name, observed=held):
                return lab.total(
                    c[name] for row in observed for c in row["bands"].values()
                )

            late = sum_arm("fixed3600")
            guarded = sum_arm("guard3600")
            policy = lab.total(row["evaluation"] for row in held)
            self.assertEqual(
                (
                    late["now"],
                    late["lost"],
                    guarded["lost"],
                    guarded["better"],
                    guarded["returned"],
                    policy["lost"],
                    policy["better"],
                    policy["worse"],
                    policy["lower_half"],
                ),
                expected,
            )

    def test_wrong_policy_is_rejected(self):
        report = lab.load()
        report["panels"]["fuel"]["chosen_seconds"]["room"] = 1
        with self.assertRaises(ValueError):
            lab.check(report)
