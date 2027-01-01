"""Independent checks against the earlier carts and entry-point-dependent fees."""

import copy
import unittest

from optional import booth, gauge_store

CALLS = {"single": 1, "address": 2, "read": 2, "full": 3}
EVENTS = {
    "single": [96, 97, 96, 96],
    "address": [96, 193, 96, 192],
    "read": [96, 98, 96, 97],
    "full": [96, 194, 96, 193],
}
POSTCODES = ("04524", "63122")
SKUS = tuple(f"X{i:02}" for i in range(48))


def hazards(swap, postcode, sku):
    """List the four independent (shipping, packing) pairs in CALLS order."""
    standard = (301, 0)
    bag = (301, 1)
    exceptional = bag if sku == ("X24" if swap else "X23") else standard
    discounted = (241, 0) if sku in SKUS[3::4] else standard
    joint = (256, 0) if postcode == "63122" else standard
    return {
        "address": [standard, bag, standard, bag],
        "exception": [standard, exceptional, standard, exceptional],
        "read": [standard, standard, discounted, discounted],
        "joint": [standard, standard, standard, joint],
        "cancel": [standard, bag, (300, 0), (300, 1)],
    }


class GuestCarts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = booth.load()
        cls.archive = gauge_store.load()

    def test_thirteen_scenes_against_recorded_carts(self):
        for site, earlier in zip(
            self.data["shops"], self.archive["shops"], strict=True
        ):
            self.assertEqual(site["versions"], earlier["versions"])
            self.assertIs(site["swap"], earlier["swap"])
            self.assertEqual(len(earlier["cases"]), 13)
            cases = {case["scene"]: case["runs"] for case in site["cases"]}
            self.assertEqual(len(cases), 18)
            for name, old in earlier["cases"].items():
                self.assertEqual(booth.approved(name), "single")
                for mode in CALLS:
                    self.assertEqual(
                        cases[name][mode]["rows"], old["api"]["rows"], (name, mode)
                    )

    def test_five_entry_dependencies_and_component_preservation(self):
        for site in self.data["shops"]:
            cases = {c["scene"]: c["runs"] for c in site["cases"]}
            counts = {
                "address": 96,
                "exception": 2,
                "read": 24,
                "joint": 48,
                "cancel": 96,
            }
            for name, expected in counts.items():
                runs = cases[name]
                different = 0
                for zone in POSTCODES:
                    for i, sku in enumerate(SKUS):
                        values = hazards(site["swap"], zone, sku)[name]
                        for mode, (shipping, packing) in zip(
                            CALLS, values, strict=True
                        ):
                            self.assertEqual(
                                runs[mode]["rows"][zone][sku],
                                [shipping, packing, 9700 + i + shipping + packing],
                                (name, zone, sku, mode),
                            )
                        full = runs["full"]["rows"][zone][sku]
                        single = runs["single"]["rows"][zone][sku]
                        different += full != single
                        if name == "cancel":
                            self.assertNotEqual(single[:2], full[:2])
                            self.assertEqual(single[2], full[2])
                self.assertEqual(different, expected)
                identical = [
                    mode for mode in CALLS if runs[mode]["rows"] == runs["full"]["rows"]
                ]
                self.assertEqual(min(identical, key=CALLS.get), booth.approved(name))

    def test_clock_units_and_callbacks(self):
        for site in self.data["shops"]:
            for case in site["cases"]:
                self.assertEqual(set(case["runs"]), set(CALLS))
                for mode, run in case["runs"].items():
                    n = run["n"]
                    self.assertEqual(n, 96)
                    self.assertEqual(run["calls"], n * CALLS[mode])
                    self.assertEqual(run["signals"], EVENTS[mode])
                    self.assertEqual(len(run["spans"]), n)
                    self.assertGreater(min(run["spans"]), 0)
                    self.assertLessEqual(sum(run["spans"]), run["elapsed"])
                    # Wall timestamps are integer milliseconds, PHP hrtime uses nanoseconds.
                    self.assertLess(run["elapsed"] // 1000000, run["wall"] + 1)
                    self.assertGreater(
                        min(run[key] for key in ("bytes", "writes", "reads")), 0
                    )
                    self.assertEqual(tuple(run["rows"]), POSTCODES)
                    self.assertTrue(
                        all(tuple(rows) == SKUS for rows in run["rows"].values())
                    )

    def test_selection_and_budget_crossings(self):
        metrics = booth.totals(self.data)
        expectations = {
            "full": (10368, 0, 0, 0, 0),
            "single": (3456, 532, 340, 0, 138),
            "address": (6912, 336, 336, 0, 138),
            "read": (6912, 484, 484, 4, 90),
            "policy": (4800, 0, 0, 0, 0),
        }
        keys = ("calls", "different", "amount", "extra", "lost")
        for mode, expected in expectations.items():
            self.assertEqual(metrics[mode]["n"], 3456)
            self.assertEqual(tuple(metrics[mode][key] for key in keys), expected)
        self.assertEqual(
            booth.totals(self.data, ["cancel"])["single"]["different"], 192
        )
        self.assertEqual(booth.totals(self.data, ["cancel"])["single"]["amount"], 0)

    def test_reject_corrupted_signals_and_equal_total_with_wrong_components(self):
        for index in range(4):
            altered = copy.deepcopy(self.data)
            run = altered["shops"][0]["cases"][0]["runs"]["single"]
            run["signals"][index] += 1
            with self.assertRaises(ValueError):
                booth.check(altered)
        changed = copy.deepcopy(self.data)
        case = next(c for c in changed["shops"][0]["cases"] if c["scene"] == "cancel")
        case["runs"]["single"]["rows"]["04524"]["X00"] = [300, 1, 10001]
        with self.assertRaises(ValueError):
            booth.check(changed)

    def test_reject_numerically_equal_but_invalid_json_types(self):
        for key in ("n", "calls", "signals", "rows"):
            altered = copy.deepcopy(self.data)
            case = next(c for c in altered["shops"][0]["cases"] if c["scene"] == "same")
            run = case["runs"]["single"]
            if key == "signals":
                run[key][0] = 96.0
            elif key == "rows":
                run[key]["04524"]["X00"][1] = False
            else:
                run[key] = float(run[key])
            with self.subTest(key=key), self.assertRaises(ValueError):
                booth.check(altered)


if __name__ == "__main__":
    unittest.main()
