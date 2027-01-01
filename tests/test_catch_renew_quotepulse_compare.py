"""Independent checks for frozen QuotePulse comparisons. Never runs a shop."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy

from optional import catch_renew_quotepulse_compare as comp


class Compare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = comp.plugin.frozen()
        cls.output = comp.report()

    def test_observation_contract(self):
        model = comp.validate(self.raw)
        self.assertEqual(model["entries"], [2, 6, 8, 10, 13, 15])
        for store in self.raw["shops"]:
            step = store["rows"][8]
            self.assertEqual(
                [cart["total"] for cart in step["carts"]], [289000, 289000, 186280]
            )
            self.assertEqual(step["carts"][2]["lines"][0], [1, 89280, 89280])
        self.assertEqual(self.output["amounts"], model["basketMinor"])

    def test_mutations(self):
        base = ("shops", 0, "rows", 8)
        changes = [
            (("zip",), "changed"),
            (("shops", 0, "versions", 2), "unknown"),
            (("plan", 8, 1), 2),
            (("shops", 1, "tables"), 1),
            (base + ("carts", 0, "total"), 289000.0),
            (base + ("carts", 1, "steps", 0), 192000),
            (base + ("carts", 1, "raw", 0, 0), 5),
            (base + ("carts", 2, "lines", 0, 1), 96000),
            (base + ("events", "rule"), True),
            (base + ("events", "product"), 1),
            (base + ("units", 0), 89280),
            (base + ("html", 0), ""),
            (base + ("surface",), "unexpected"),
            (("shops", 1, "rows", 8, "table"), ""),
            (("shops", 1, "rows", 8, "surface"), ""),
        ]
        for path, bad in changes:
            with self.subTest(path=path):
                root = deepcopy(self.raw)
                here = root
                for key in path[:-1]:
                    here = here[key]
                here[path[-1]] = bad
                with self.assertRaises(ValueError):
                    comp.validate(root)

    def test_precision(self):
        self.assertEqual(comp.entries([5, 4, 4, 6, 4], 4), {2, 5})
        self.assertFalse(comp.entries([4, 4, 3], 4))
        # Wrong amount at the correct step. Later read catches the amount,
        # but there is no new price crossing.
        row = comp.score([5, 4, 4], [5, 3, 4], 4, 3)
        self.assertEqual(
            [
                row[k]
                for k in ("wrongAmount", "wrongTiming", "exact", "missed", "staleSum")
            ],
            [1, 0, 0, 1, 1],
        )
        row = comp.score([5, 4, 4], [5, 5, 4], 4, 2)
        self.assertEqual(
            [
                row[k]
                for k in ("wrongAmount", "wrongTiming", "exact", "late", "falseHigh")
            ],
            [0, 1, 0, 1, 1],
        )

    def test_triggers(self):
        for name, shop in self.output["stores"].items():
            base = shop["byCap"]["280000"]
            self.assertEqual(shop["checks"]["html"], [1, 9, 10])
            self.assertEqual(shop["checks"]["product"], [1])
            self.assertEqual(
                base["surface"], base["html" if name == "hidden" else "rule"]
            )
            self.assertEqual(base["rule"], base["both"])
            for policy, reads, hits, stale, error in [
                ("unit", 0, 0, 12, 186240),
                ("product", 1, 0, 12, 186240),
                ("html", 3, 1, 11, 161280),
                ("rule", 13, 6, 0, 0),
                ("every", 16, 6, 0, 0),
            ]:
                with self.subTest(policy=policy, name=name):
                    r = base[policy]
                    self.assertEqual(
                        (r["queries"], r["exact"], r["stale"], r["staleSum"]),
                        (reads, hits, stale, error),
                    )
            self.assertEqual(base["html"]["falseLow"], 2)
            self.assertEqual(base["html"]["falseHigh"], 5)

    def test_loss(self):
        for shop in self.output["stores"].values():
            base = shop["byCap"]["280000"]
            for i in [2, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15]:
                key = f"drop{i:02d}"
                self.assertEqual(
                    set(shop["checks"]["rule"]) - set(shop["checks"][key]), {i}
                )
                self.assertEqual(base[key]["late"], int(i == 2))
            loss = base["dropAll"]
            self.assertEqual(
                [
                    loss[k]
                    for k in (
                        "trials",
                        "queries",
                        "opportunities",
                        "exact",
                        "missed",
                        "wrongTiming",
                        "stale",
                        "staleSum",
                    )
                ],
                [12, 144, 72, 61, 11, 1, 15, 224640],
            )

    def test_boundaries(self):
        prices = self.output["amounts"]
        caps = {value + offset for value in prices for offset in [-1, 0, 1]} | {280000}
        self.assertEqual(self.output["caps"], sorted(caps))
        for shop in self.output["stores"].values():
            total = shop["allCaps"]
            self.assertEqual(total["html"]["exact"], 22)
            self.assertEqual(total["every"]["exact"], 96)
            self.assertEqual(total["dropAll"]["exact"], 1000)
            self.assertEqual(total["dropAll"]["wrongTiming"], 22)
            for cap in caps:
                rows = shop["byCap"][str(cap)]
                expected = sum(prices[i] <= cap < prices[i - 1] for i in range(1, 16))
                self.assertEqual(rows["rule"]["exact"], expected)
                self.assertEqual(rows["every"]["exact"], expected)
                for r in rows.values():
                    self.assertEqual(r["wrongAmount"], 0)
                    self.assertEqual(r["exact"] + r["wrongTiming"], r["signals"])
                    self.assertEqual(r["exact"] + r["missed"], expected * r["trials"])

    def test_cli(self):
        args = [sys.executable, "-B", "-S", "-m", comp.__name__]
        summary = json.loads(subprocess.check_output(args, cwd=comp.plugin.ROOT))
        for name, shop in self.output["stores"].items():
            self.assertEqual(
                summary["stores"][name]["280000"]["dropAll"],
                shop["byCap"]["280000"]["dropAll"],
            )
        out = json.loads(
            subprocess.check_output([*args, "--json"], cwd=comp.plugin.ROOT)
        )
        self.assertEqual(out, self.output)
