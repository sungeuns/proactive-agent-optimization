"""Recompute the capped and uncapped schedules from archived guest carts."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_blend_scale as replay


class Scale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.result = replay.check(cls.doc)
        cls.stages = cls.doc["stages"]

    def reject(self, *edits):
        for path, change in edits:
            with self.subTest(path=path):
                altered = self.doc.copy()
                node = altered
                for key in path[:-1]:
                    node[key] = node[key].copy()
                    node = node[key]
                self.assertNotEqual(node[path[-1]], change)
                node[path[-1]] = change
                with self.assertRaises(RuntimeError):
                    replay.check(altered)

    def test_all_760_guest_quotes_and_the_expensive_units_first(self):
        for stage in (0, 2):
            grid = self.stages[stage]["grid"]
            observed = set()
            eligible = []
            for bill in grid:
                lines = bill["after"]["lines"]
                quantities = {int(sku[4:]): n for _, sku, n, *_ in lines}
                primary, secondary = sorted(
                    quantities, key=quantities.get, reverse=True
                )
                self.assertEqual((quantities[primary], quantities[secondary]), (2, 1))
                observed.add((primary, secondary))
                base = 3 * 104200 + (2 * primary + secondary - 153) * 100
                cut = 15000 if stage else 10000
                self.assertEqual(bill["before"]["totals"], [base, 0, 0, base])
                self.assertEqual(bill["after"]["totals"], [base, cut, 0, base - cut])
                for _, sku, n, price, extended, net in lines:
                    free_of_discount = int(
                        stage == 0 and int(sku[4:]) == min(quantities)
                    )
                    self.assertEqual(extended, price * n)
                    self.assertEqual(extended - net, (n - free_of_discount) * 5000)
                if base - cut <= 297700:
                    eligible.append((primary, secondary))
            self.assertEqual(len(grid), 380)
            self.assertEqual(
                observed,
                {(a, b) for a in range(51, 71) for b in range(51, 71) if a != b},
            )
            self.assertEqual(eligible, [(51, 52)] if stage else [])
        self.assertEqual(self.stages[1]["grid"], [])

    def test_accounting_and_selection_without_display(self):
        self.assertEqual(
            (self.result["requests"], self.result["guests"], self.doc["orders"]),
            (2741, 764, 0),
        )
        control = self.result["reference"]
        self.assertEqual((control["carts"], control["requests"]), (760, 1520))
        self.assertEqual(
            control["wire"], sum(b["wire"] for s in self.stages for b in s["grid"])
        )
        catalog = self.doc["catalog"]
        for mode, n in (("pairs", 380), ("primary", 20), ("all", 1), ("linear", 1)):
            arm = self.result["arms"][mode]
            logs = [s["arms"][mode] for s in self.stages]
            self.assertEqual([len(s["reads"]) for s in logs], [n, n, n + 1])
            self.assertEqual([len(s["carts"]) for s in logs], [0, 0, 1])
            self.assertEqual(
                [s["candidate"] for s in logs], [None, None, arm["candidate"]]
            )
            self.assertEqual(
                arm["candidate"],
                {
                    "sku": "TEA-51×2 + TEA-52×1",
                    "krw": 297700,
                    "without": 312700,
                    "coupon": self.doc["create"]["code"],
                    "until": self.doc["create"]["end"] * 1000,
                },
            )
            self.assertEqual(arm["requests"], 3 * n + 3)
            self.assertEqual(arm["with_catalog_requests"], 3 * n + 4)
            wire = sum(q["wire"] for log in logs for q in log["reads"] + log["carts"])
            elapsed = sum(log["finish"] - log["start"] for log in logs)
            self.assertEqual((arm["wire"], arm["ms"]), (wire, elapsed))
            self.assertEqual(arm["with_catalog_wire"], wire + catalog["wire"])
            self.assertEqual(
                arm["with_catalog_ms"], elapsed + catalog["finish"] - catalog["start"]
            )
            self.assertNotIn("success", arm)

    def test_pins_catalog_coupon_scope_and_order(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()
        self.reject(
            (("writer",), "blend"),
            (("sources", replay.exp.PLAN), "changed"),
            (("sources", "tools/lantern_blend.py"), "changed"),
            (("versions", "timezone"), "UTC"),
            (("pages", 1, "slug"), "ow-copy"),
            (("setup", "pid"), 1),
            (("vary", "op"), "drop"),
            (("catalog", "pairs", 0, 1), "TEA-52"),
            (("catalog", "wire"), 0),
            (("create", "items", 3, 2), 104501),
            (("create", "members"), self.doc["create"]["members"][:-1]),
            (("create", "end"), self.doc["create"]["end"] + 60),
            (("create", "discount"), 4999),
            (("stages",), self.stages[:2]),
            (("stages", 0, "order"), self.stages[1]["order"]),
            (("stages", 0, "current", "limit"), 0),
            (("stages", 2, "current", "limit"), 2),
            (("stages", 2, "current", "code"), "INVALID"),
        )

    def test_reallocated_discounts_even_if_the_total_matches(self):
        first = self.stages[0]["grid"][0]
        lines = deepcopy(first["after"]["lines"])
        lines[0][-1] -= 5000
        lines[1][-1] += 5000
        self.assertEqual(sum(v[-1] for v in lines), first["after"]["totals"][-1])
        grid = ("stages", 0, "grid")
        self.reject(
            (grid + (0, "after", "lines"), lines),
            (grid + (0, "before", "totals", 2), 1),
            (grid + (0, "after", "totals", 3), 297700),
            (grid + (0, "http", 1), 400),
            (grid + (0, "wire"), 0),
            (grid + (0, "error"), "unknown"),
            (grid + (0,), self.stages[0]["grid"][1]),
            (grid, self.stages[0]["grid"][:-1]),
            (("stages", 1, "grid"), [first]),
        )

    def test_positive_transfer_drift(self):
        self.reject(
            (("catalog", "wire"), self.doc["catalog"]["wire"] + 1),
            (("stages", 0, "grid", 20, "wire"), self.stages[0]["grid"][20]["wire"] + 1),
            (("stages", 1, "arms", "primary", "reads", 12, "wire"), 1341),
            (("stages", 2, "arms", "linear", "carts", 0, "wire"), 5142),
        )

    def test_public_body_cache_reads_and_clock(self):
        log = self.stages[0]["arms"]["pairs"]
        path = ("stages", 0, "arms", "pairs")
        html = log["data"]["content"]["rendered"]
        self.reject(
            (path + ("data", "content", "rendered"), html.replace("104200", "104201")),
            (path + ("data", "content", "protected"), True),
            (path + ("data", "id"), self.doc["pages"][2]["page"]),
            (path + ("reads",), log["reads"][:-1]),
            (path + ("reads", 0, "cache"), None),
            (path + ("reads", 0, "wire"), 0),
            (path + ("reads", 0, "n"), 2),
            (path + ("reads", 0, "us"), 999999999),
            (path + ("reads", 0, "path"), "/wrong"),
            (path + ("reads", 1, "start"), log["reads"][0]["start"] - 1),
            (path + ("finish",), log["reads"][-1]["finish"] - 1),
            (path + ("candidate",), self.stages[2]["arms"]["pairs"]["candidate"]),
        )

    def test_final_quote_recheck_candidate_and_teardown(self):
        arm = self.stages[2]["arms"]["linear"]
        path = ("stages", 2, "arms", "linear")
        self.reject(
            (path + ("carts",), arm["carts"] * 2),
            (path + ("carts", 0, "after", "totals", 1), 10000),
            (path + ("reads",), arm["reads"][:1]),
            (path + ("reads", 1, "start"), arm["carts"][0]["start"] - 1),
            (path + ("candidate", "sku"), "TEA-51×1 + TEA-52×2"),
            (path + ("candidate", "krw"), 297701),
            (path + ("candidate", "until"), self.doc["create"]["end"]),
            (("drop", "op"), "vary"),
            (("drop", "finish"), self.doc["create"]["end"] * 1000),
            (("guests",), 763),
            (("requests",), 2740),
            (("orders",), 1),
        )


if __name__ == "__main__":
    unittest.main()
