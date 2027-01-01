"""Replay the archived guest batches, approved baskets and display samples offline."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_duet as replay

MODES = ("brief", "scope", "html", "json")
WINNERS = (
    "AB",
    "BBB",
    "AAA",
    "AAA",
    "AA",
    "ABB",
    "BBB",
    "AAA",
    "AB",
    "BBB",
    "BBB",
    "AAA",
    "AA",
    "ABB",
    "AAA",
    "AAB",
)


def label(combo):
    return " + ".join(
        f"TEA-{i}×{combo.count(s)}" for i, s in ((51, "A"), (52, "B")) if s in combo
    )


class DuetEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.runs = replay.check(cls.doc)

    def reject(self, *changes):
        for path, value in changes:
            with self.subTest(path=path):
                data = deepcopy(self.doc)
                obj = data
                for k in path[:-1]:
                    obj = obj[k]
                obj[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(data)

    def test_pinned_canonical_measures_and_sources(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()
        self.reject(
            (("writer",), "tide"),
            (("sources", replay.exp.PLAN), "different"),
            (("sources", replay.exp.PHP), "different"),
            (("sources", "tools/lantern_duet.py"), "different"),
            (("sources", "tools/lantern_duet_cart.py"), "different"),
            (("sources", "optional/lantern_duet_shop.py"), "different"),
            (("versions", "timezone"), "UTC"),
            (("orders",), False),
            (("requests",), 688),
            (("guests",), 222),
        )

    def test_all_56_guest_configurations_and_unit_allocations(self):
        grid = self.doc["grid"]
        self.assertEqual(
            [(r["offer"]["scope"], r["offer"]["limit"]) for r in grid],
            [("pool", 2), ("same", 0), ("pool", 0), ("same", 2)],
        )
        configs = [(a, n - a) for n in range(1, 5) for a in range(n + 1)]
        seen = set()
        accepted = 0
        for group in grid:
            scope, limit = group["offer"]["scope"], group["offer"]["limit"]
            for (a, b), bill in zip(configs, group["bills"], strict=True):
                seen.add((scope, limit, a, b))
                quantities = [n for n in (a, b) if n]
                lines = bill["before"]["lines"]
                self.assertEqual([line[2] for line in lines], quantities)
                self.assertEqual(
                    [line[1] for line in lines],
                    [sku for sku, n in (("TEA-51", a), ("TEA-52", b)) if n],
                )
                base = (a + b) * 104200
                self.assertEqual(bill["before"]["totals"], [base, 0, 0, base])
                eligible = a + b >= 2 and (scope == "pool" or a * b == 0)
                self.assertEqual(
                    bill["http"],
                    [200] + [201] * len(lines) + [200 if eligible else 400],
                )
                if not eligible:
                    self.assertIsNone(bill["after"])
                    self.assertEqual(
                        bill["error"], "woocommerce_rest_cart_coupon_error"
                    )
                    continue
                accepted += 1
                left = min(a + b, limit or a + b)
                discount = left * 5000
                self.assertEqual(
                    bill["after"]["totals"], [base, discount, 0, base - discount]
                )
                for n, row in zip(quantities, bill["after"]["lines"], strict=True):
                    used = min(n, left)
                    self.assertEqual(row[-2] - row[-1], 5000 * used)
                    left -= used
                self.assertEqual(left, 0)
        self.assertEqual((len(seen), accepted), (56, 36))

    def test_sixteen_first_eligible_baskets_match_independent_totals(self):
        self.assertEqual(len(self.runs), 24)
        self.assertEqual(
            [r["kind"] for r in self.runs[:16]], ["pair", "triple", "cap", "both"] * 4
        )
        for i, combo in enumerate(WINNERS):
            result = self.runs[i]
            row = self.doc["rows"][i]
            base = len(combo) * 104200
            units = min(len(combo), row["limit"] or len(combo))
            target = {
                "sku": label(combo),
                "without": base,
                "krw": base - 5000 * units,
                "coupon": row["create"]["code"],
                "until": row["create"]["end"] * 1000,
            }
            self.assertEqual(result["expected"], target)
            for mode in MODES:
                arm = result["arms"][mode]
                missed = (mode == "brief" and i in (1, 3, 4, 9, 11, 12)) or (
                    mode in ("brief", "scope") and i in (6, 7, 10)
                )
                self.assertEqual(arm["candidate"], None if missed else target)
                self.assertEqual(arm["carts"], 1)
                self.assertEqual(arm["requests"], 3 if missed else 4)
                self.assertIs(arm["success"], not missed)
                self.assertFalse(arm["stale"])

    def test_screen_metrics_costs_and_other_frame(self):
        for mode, hits, requests, wire in (
            ("brief", 7, 55, 105814),
            ("scope", 13, 61, 111821),
            ("html", 16, 64, 115475),
            ("json", 16, 64, 114380),
        ):
            arms = [r["arms"][mode] for r in self.runs[:16]]
            self.assertEqual(
                tuple(sum(a[k] for a in arms) for k in ("success", "requests", "wire")),
                (hits, requests, wire),
            )
            self.assertEqual(
                sum(a["success"] and not a["different"] for a in arms),
                hits - int(mode == "json"),
            )
        anomalies = [
            (i, m, lane["ms"])
            for i, r in enumerate(self.doc["rows"])
            for m, lane in r["lanes"].items()
            for _, tag in lane.get("samples", [])
            if tag == "other"
        ]
        self.assertEqual(anomalies, [(3, "json", 674)])
        self.assertTrue(self.runs[3]["arms"]["json"]["different"])

    def test_controls_and_one_shot_guest_limits(self):
        controls = self.runs[16:]
        self.assertEqual(
            [r["kind"] for r in controls],
            ["one", "mixed", "over", "none", "prior", "withdraw", "during", "race"],
        )
        for i, result in enumerate(controls[:-1]):
            self.assertIsNone(result["expected"])
            for mode, arm in result["arms"].items():
                charged = (
                    i == 6
                    or (i == 1 and mode == "brief")
                    or (i == 2 and mode in ("brief", "scope"))
                )
                self.assertEqual(arm["carts"], int(charged))
                self.assertEqual(arm["requests"], int(i != 5) + 2 * int(charged))
                self.assertFalse(arm["stale"] or arm["success"] or arm["ms"])
                if i in (5, 6):
                    self.assertEqual(arm["status"], "revoked")
        self.assertEqual(56 + sum(row["carts"] for row in self.runs), 221)
        self.assertEqual(3 + 2 * 56 + sum(row["requests"] for row in self.runs), 689)
        self.assertEqual(self.doc["orders"], 0)
        for row in self.doc["rows"]:
            for arm in row["arms"].values():
                self.assertLessEqual(len(arm["carts"]), 1)
                state = {"ready": "spent", "revoked": "revoked"}.get(
                    arm["status"], "closed"
                )
                self.assertEqual(arm["repeat"], [state, None])

    def test_same_total_but_wrong_composition_is_stale_for_688_ms(self):
        race = self.runs[-1]
        brief = race["arms"]["brief"]
        self.assertEqual(brief["candidate"]["sku"], label("AB"))
        self.assertEqual(race["expected"]["sku"], label("AA"))
        self.assertEqual(brief["candidate"]["krw"], race["expected"]["krw"])
        self.assertEqual(brief["ms"], 688)
        self.assertTrue(brief["stale"])
        self.assertFalse(brief["success"])
        self.assertIsNone(self.doc["rows"][-1]["final"][0]["after"])
        for mode in ("scope", "html", "json"):
            lane = race["arms"][mode]
            self.assertEqual(
                (lane["status"], lane["ms"], lane["stale"]), ("changed", 0, False)
            )
            self.assertIsNone(lane["candidate"])

    def test_screen_duration_threshold_gap_and_expiry(self):
        def score(times, end=3000):
            start = times[0]
            duration = times[-1] - start
            lane = {
                "send": 1000,
                "samples": [[ms, "ok"] for ms in times],
                "first": start,
                "ms": duration,
                "different": False,
            }
            return replay.display(lane, 999, end, 3100, {"sku": "approved"}, True)

        self.assertTrue(score([1000, 1100, 1200, 1300, 1400, 1500])["success"])
        self.assertFalse(score([1000, 1100, 1200, 1300, 1400, 1499])["success"])
        with self.assertRaises(RuntimeError):
            score([1000, 1100, 1201, 1300, 1400, 1500])
        with self.assertRaises(RuntimeError):
            score([1100, 1200, 1300, 1400, 1500, 1600], end=1600)
        with self.assertRaises(RuntimeError):
            score([1000, 1100, 1200, 1300, 1400, 1500], end=1599)

    def test_catalog_scope_unique_code_and_native_limit(self):
        grid = self.doc["grid"]
        self.reject(
            (("catalog", "pairs", 1, 1), "TEA-51"),
            (("page", "slug"), "wrong"),
            (("grid",), grid[:-1]),
            (("grid", 0, "create", "members"), grid[0]["offer"]["members"]),
            (("grid", 0, "offer", "items", 2, 2), 104201),
            (("grid", 0, "offer", "limit"), 0),
            (("grid", 0, "offer", "end"), grid[0]["offer"]["end"] + 1),
            (("grid", 1, "create", "code"), grid[0]["create"]["code"]),
            (("grid", 0, "bills"), grid[0]["bills"][:-1]),
            (("grid", 0, "bills", 3), grid[0]["bills"][2]),
        )

    def test_line_discounts_totals_and_refusal_evidence(self):
        path = ("grid", 0, "bills", 6)
        lines = deepcopy(self.doc["grid"][0]["bills"][6]["after"]["lines"])
        lines[0][-1] -= 1
        lines[1][-1] += 1
        self.reject(
            (path + ("after", "lines"), lines),
            (path + ("after", "totals", 1), 15000),
            (path + ("after", "lines", 0, 2), True),
            (path + ("before", "lines", 1, 2), 2.0),
            (path + ("before", "totals", 2), 1),
            (path + ("http", 2), 400),
            (path + ("Cart-Token",), "unexpected"),
            (("grid", 1, "bills", 3, "error"), None),
            (("grid", 2, "bills", 13, "after", "totals", 1), 10000),
        )

    def test_reallocated_full_units_even_when_total_matches(self):
        # The capped 1+2 fixture assigns one discount to each line. Putting both
        # discounts on the second product preserves the total and unit counts.
        path = ("grid", 0, "bills", 6, "after", "lines")
        original = self.doc["grid"][0]["bills"][6]["after"]["lines"]
        lines = deepcopy(original)
        lines[0][-1] += 5000
        lines[1][-1] -= 5000
        self.assertEqual([x[-2] - x[-1] for x in lines], [0, 10000])
        self.assertEqual(sum(x[-1] for x in lines), sum(x[-1] for x in original))
        self.reject((path, lines))

    def test_whole_pages_static_destinations_and_verification_reads(self):
        row = self.doc["rows"][0]
        for phase in ("baseline", "arms"):
            for mode in MODES:
                for index, record in enumerate(row[phase][mode]["reads"]):
                    raw = record["data"]["content"]["rendered"]
                    base = ("rows", 0, phase, mode, "reads", index)
                    self.reject(
                        (
                            base + ("data", "content", "rendered"),
                            raw.replace("104200", "104201", 1),
                        ),
                        (base + ("data", "content", "rendered"), raw[:-1]),
                    )
        self.reject(
            (
                ("rows", 0, "baseline", "brief", "saves", 0, "page"),
                self.doc["page"]["page"] + 1,
            ),
            (("rows", 0, "arms", "html", "reads", 1, "path"), "/wrong"),
            (
                ("rows", 0, "arms", "json", "reads", 0, "data", "content", "protected"),
                True,
            ),
            (("rows", 0, "arms", "scope", "reads"), row["arms"]["scope"]["reads"][:1]),
            (("rows", 0, "arms", "brief", "reads", 0, "cache"), "public"),
        )

    def test_wrong_trial_binding_capped_returns_and_reopens(self):
        row = self.doc["rows"][0]
        arm = row["arms"]["html"]
        path = ("rows", 0, "arms", "html")
        self.reject(
            (("rows",), self.doc["rows"][:-1]),
            (("rows", 0, "order"), self.doc["rows"][1]["order"]),
            (("rows", 0, "scope"), "same"),
            (("rows", 0, "limit"), 0),
            (("rows", 0, "after", "members"), row["before"]["members"]),
            (("rows", 0, "reference", "error"), None),
            (("rows", 0, "truth"), row["truth"][1:]),
            (("rows", 0, "baseline", "brief", "carts"), ""),
            (("rows", 0, "restored"), {}),
            (("rows", 0, "final"), ""),
            (path + ("carts",), arm["carts"] * 2),
            (path + ("carts", 0, "code"), self.doc["rows"][1]["create"]["code"]),
            (path + ("candidate", "sku"), label("AA")),
            (path + ("candidate", "krw"), 198400.0),
            (path + ("candidate", "until"), arm["candidate"]["until"] - 1),
            (path + ("candidate", "without"), 198400),
            (path + ("repeat",), ["ready", arm["candidate"]]),
            (("rows", 21, "arms", "html", "reads"), arm["reads"][:1]),
            (("rows", 22, "arms", "scope", "carts"), []),
        )

    def test_dispatch_and_sample_order_are_reconciled_across_lanes(self):
        row = self.doc["rows"][0]
        lane = row["lanes"]["json"]
        path = ("rows", 0, "lanes", "json")
        self.reject(
            (path + ("first",), float(lane["first"])),
            (path + ("send",), row["lanes"]["scope"]["send"]),
            (path + ("send",), row["after"]["end"] * 1000 - 599),
            (path + ("samples",), lane["samples"][1:]),
            (path + ("samples", 0, 0), row["lanes"]["html"]["samples"][0][0] - 1),
            (path + ("samples", 2, 1), "blank"),
            (path + ("samples", 3, 1), "invalid"),
            (path + ("ms",), 500),
            (path + ("different",), 0),
            (("rows", 3, "lanes", "json", "different"), False),
            (("rows", 21, "lanes", "html", "ms"), 500),
        )

    def test_race_requires_one_restore_between_each_mode_and_a_final_reference(self):
        race = self.doc["rows"][23]
        arm = race["arms"]["html"]
        self.reject(
            (("rows", 23, "restored"), race["restored"][:2]),
            (("rows", 23, "restored", 1, "scope"), "same"),
            (("rows", 23, "final"), []),
            (("rows", 23, "final", 0, "error"), None),
            (("rows", 23, "arms", "brief", "change", "scope"), "pool"),
            (("rows", 23, "arms", "scope", "status"), "no_candidate"),
            (("rows", 23, "arms", "html", "reads", 1, "data"), arm["reads"][0]["data"]),
            (("rows", 23, "arms", "json", "saves"), arm["saves"][:1]),
            (("rows", 23, "arms", "brief", "candidate", "sku"), label("AA")),
        )


if __name__ == "__main__":
    unittest.main()
