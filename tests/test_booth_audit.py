"""Cross-check path equivalence with independent budget and quote witnesses."""

import unittest
from collections import Counter
from itertools import product

from optional import booth_audit as audit


def affordable(values, budget):
    return [i for i, x in enumerate(values) if x <= budget][:2]


def union(values, cap):
    # The first two hits change only when another observed price becomes affordable.
    return {
        i: values[i]
        for budget in set(values)
        if budget <= cap
        for i in affordable(values, budget)
    }


class TestBoothAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = audit.load()
        cls.data = audit.sieve.load()
        cls.rows = audit.observations(cls.data)

    def test_check_all_merchant_and_buyer_opportunities(self):
        for condition in ("same", "get", "address", "both"):
            result = Counter()
            for shop in self.data["shops"]:
                for i, k in enumerate(audit.sieve.KEYS):
                    cases = shop["cases"]
                    actual = [c["seller"]["full"][2][k][2] for c in cases]
                    adjusted = actual.copy()
                    if condition in ("get", "both") and i in range(3, 48, 4):
                        adjusted = [x + 60 for x in adjusted]
                    if condition in ("address", "both"):
                        adjusted = [x - 1 for x in adjusted]
                    before = {
                        j: dict(c["issued"])[k]
                        for j, c in enumerate(cases)
                        if k in dict(c["issued"])
                    }
                    after = union(adjusted, 10000 + i)
                    result["changed"] += sum(
                        before.get(j) != after.get(j) for j in range(len(cases))
                    )
                    for rank, (key, lane) in enumerate(
                        [("json", "first"), ("retry", "second")]
                    ):
                        times = [
                            j
                            for j, c in enumerate(cases)
                            if key in c["buyer"] and k in c["buyer"][key][2]
                        ]
                        expected = times[0] if times else None
                        candidates = affordable(adjusted, 10000)
                        observed = candidates[rank] if rank < len(candidates) else None
                        if expected is not None:
                            result[lane + "_quiet"] += expected != observed
                            result[lane + "_no_offer"] += (
                                expected not in after or after[expected] > 10000
                            )
                        if observed is not None:
                            result[lane + "_checks"] += 1
                            result[lane + "_rejected"] += (
                                adjusted[observed] != actual[observed]
                            )
                            result[lane + "_exact"] += (
                                expected == observed
                                and adjusted[observed] == actual[observed]
                            )
            arm = self.results["blind"][condition]
            for key, value in result.items():
                self.assertEqual(arm[key], value, (condition, key))
            for lane in audit.LANES:
                self.assertEqual(
                    arm[lane + "_target"],
                    sum(
                        arm[lane + "_" + s]
                        for s in ("exact", "quiet", "rejected_target")
                    ),
                )

    def test_single_product_and_version_samples(self):
        for per_scene, delta in product((False, True), (-1, 60)):
            name = ("sku_scene" if per_scene else "sku") + str(delta)
            result = self.results["hidden"][name]
            findings = Counter()
            for shop in self.data["shops"]:
                cases = shop["cases"]
                for i, k in enumerate(audit.sieve.KEYS):
                    values = [c["seller"]["full"][2][k][2] for c in cases]
                    original = union(values, 10000 + i)
                    for scene in {c["scene"] if per_scene else None for c in cases}:
                        prices = values.copy()
                        for j, c in enumerate(cases):
                            if scene in (None, c["scene"]):
                                prices[j] += delta
                        if union(prices, 10000 + i) == original:
                            continue
                        findings["public"] += 1
                        findings["initial_miss_public"] += not (
                            i == 0 and prices[0] != values[0]
                        )
                        findings["each_version_miss_public"] += i != 0
            for key, value in findings.items():
                self.assertEqual(result[key], value, (name, key))

    def test_one_pair_per_known_type_and_site(self):
        for kind in audit.GROUPS:
            offsets = {}
            raw = []
            for row in self.rows:
                key = row.group(kind)
                offsets.setdefault(key, len(offsets) * 3 - 7)
                raw.append(row.value + offsets[key])
            expected = [row.value for row in self.rows]
            self.assertEqual(audit.paired(self.rows, raw, kind), expected)
            self.assertEqual(
                len(offsets), self.results["costs"]["full"]["groups"][kind][0]
            )
        # If the second group has no paired observation, the same fast value
        # and the same first control allow two different publication sets.
        self.assertEqual(union([10000], 10000), {0: 10000})
        self.assertEqual(union([10001], 10000), {})
        self.assertEqual(10000 + 0, 10001 - 1)

    def test_buyer_control_does_not_rescue_a_missing_signal(self):
        e = audit.compare([9999, 9998], [10010, 9998], 10000)
        self.assertEqual(e["first_quiet"], 1)
        self.assertEqual(e["first_no_offer"], 1)
        self.assertEqual(e["first_off_time"], 1)
        self.assertEqual(e["first_rejected"], 0)
        e = audit.compare([9999], [9998], 10000)
        self.assertEqual(e["first_rejected_target"], 1)
        self.assertEqual(e["first_quiet"], 0)
        self.assertEqual(e["first_over"], 0)

    def test_triage_and_budget(self):
        d = self.results
        alarm = d["alarms"]
        self.assertEqual(alarm["get"]["X00"], [0, 1542, 129])
        self.assertEqual(alarm["get"]["X00_X03"], [2, 4612, 0])
        self.assertEqual(
            alarm["X00_only_A"], {"before": 5, "naive_site": 227, "X00": [1, 3076, 0]}
        )
        for mode, cost in d["costs"].items():
            selected = [r for r in self.rows if mode in r.paid]
            self.assertEqual(cost["sellers"], len(selected))
            for kind, (groups, paid, best) in cost["groups"].items():
                counts = Counter(r.group(kind) for r in selected)
                self.assertEqual(groups, len(counts))
                self.assertEqual(paid, sum(n + 3 for n in counts.values()))
                self.assertEqual(best, sum(min(3 * n, n + 3) for n in counts.values()))
            self.assertEqual(cost["full_with_first"] <= d["limit"], mode == "shared")
