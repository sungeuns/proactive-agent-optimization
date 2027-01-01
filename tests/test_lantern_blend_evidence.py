"""Independently rank the stored 2+1 choices and test the matched screen traces."""

import sys
import unittest
from copy import deepcopy
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_blend as replay

MODES = ("scope", "html", "json", "live", "data")
BUDGETS = (
    310000,
    298000,
    302700,
    300000,
    297700,
    298600,
    297700,
    299500,
    302700,
    302700,
    310000,
    302700,
    310000,
    310000,
    310000,
    297699,
    297700,
    297700,
    297700,
)


def selection(offer, budget):
    options = {
        int(sku[4:]): price
        for pid, sku, price in offer["items"]
        if pid in offer["members"]
    }
    discount = 5000 * (offer["limit"] or 3)
    possible = {
        (a, b): 2 * p + q
        for a, p in options.items()
        for b, q in options.items()
        if a != b and 2 * p + q - discount <= budget
    }
    if not possible:
        return None, None
    key = max(possible)
    base = possible[key]
    return key, {
        "sku": " + ".join(f"TEA-{n}×{2 if n == key[0] else 1}" for n in sorted(key)),
        "krw": base - discount,
        "without": base,
        "coupon": offer["code"],
        "until": offer["end"] * 1000,
    }


class BlendEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.rows = cls.doc["rows"]
        cls.results = replay.check(cls.doc)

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

    def test_ranked_winners_first_better_and_silent_controls(self):
        for i, (row, budget, result) in enumerate(
            zip(self.rows, BUDGETS, self.results, strict=True)
        ):
            prior, _ = selection(row["before"], budget)
            key, candidate = selection(row["after"], budget)
            if i < 8:
                self.assertIsNone(prior)
                self.assertIsNotNone(key)
            elif i < 12:
                self.assertGreater(key, prior)
            if i < 12:
                self.assertEqual(row["actual"]["after"]["totals"][-1], candidate["krw"])
                self.assertEqual(result["expected"], candidate)
            else:
                self.assertIsNone(result["expected"])
            for mode in MODES:
                arm = result["arms"][mode]
                hit = i < 12 and (mode != "scope" or i in (0, 1, 3, 7, 10, 11))
                stale = i == 18 and mode == "scope"
                self.assertEqual(arm["candidate"], candidate if hit or stale else None)
                self.assertEqual((arm["success"], arm["stale"]), (hit, stale))
                lane = row["lanes"][mode]
                times = [t for t, tag in lane.get("samples", []) if tag == "ok"]
                if hit or stale:
                    self.assertEqual(times[-1] - times[0], arm["ms"])
                    self.assertGreaterEqual(arm["ms"], 500)
                    self.assertTrue(all(0 <= b - a <= 100 for a, b in pairwise(times)))
                    self.assertLess(times[-1], candidate["until"])
                else:
                    self.assertFalse(times)
        self.assertEqual(self.results[2]["arms"]["scope"]["status"], "over_budget")
        self.assertEqual(
            self.rows[15]["actual"]["after"]["totals"][-1], BUDGETS[15] + 1
        )
        self.assertEqual(self.results[18]["arms"]["scope"]["ms"], 686)
        self.assertEqual(self.rows[18]["final"]["after"]["totals"][-1], 302700)

    def test_references_and_all_guest_allocations(self):
        bills = []
        for r in self.rows:
            for tag in ("initial", "actual", "final"):
                if r[tag]:
                    bills.append(r[tag])
        self.assertEqual(len(bills), 39)
        bills.extend(
            b for r in self.rows for arm in r["arms"].values() for b in arm["carts"]
        )
        self.assertEqual(len(bills), 104)
        refused = 0
        for bill in bills:
            lines = bill["before"]["lines"]
            self.assertEqual(sorted(x[2] for x in lines), [1, 2])
            base = sum(x[2] * (104200 + 100 * (int(x[1][4:]) - 51)) for x in lines)
            self.assertEqual(bill["before"]["totals"], [base, 0, 0, base])
            if bill["after"] is None:
                refused += 1
                self.assertEqual(bill["error"], "woocommerce_rest_cart_coupon_error")
                self.assertEqual(bill["http"], [200, 201, 201, 400])
                continue
            full, cut, shipping, net = bill["after"]["totals"]
            self.assertEqual((full, shipping, net), (base, 0, base - cut))
            self.assertIn(cut, (10000, 15000))
            for row in bill["after"]["lines"]:
                skipped = int(cut == 10000 and row[3] == min(l[3] for l in lines))
                self.assertEqual(row[-2] - row[-1], (row[2] - skipped) * 5000)
        self.assertEqual(refused, 10)

    def test_exclusive_grants_consent_and_restart(self):
        reads = carts = grants = 0
        for i, row in enumerate(self.rows):
            for mode in MODES:
                enroll, quiet, arm, retry = [
                    row[key][mode] for key in ("baseline", "quiet", "arms", "repeat")
                ]
                grants += 1
                self.assertEqual(
                    (enroll["status"], quiet["status"]), ("enrolled", "unchanged")
                )
                for stage, log in enumerate((enroll, quiet)):
                    self.assertEqual(log["state"][:2], [1, stage])
                    self.assertEqual(log["consent"], [True] * 4)
                    self.assertEqual(log["carts"], [])
                if i in (16, 17):
                    self.assertEqual(
                        arm["consent"], [True] * (5 if i == 17 else 0) + [False]
                    )
                    self.assertEqual(len(arm["carts"]), i - 16)
                expected = (
                    "spent"
                    if arm["candidate"]
                    else "revoked"
                    if i in (16, 17)
                    else "closed"
                )
                self.assertEqual(retry["status"], expected)
                self.assertEqual(retry["state"], arm["state"])
                self.assertEqual(
                    [
                        retry[k]
                        for k in ("reads", "carts", "saves", "consent", "candidate")
                    ],
                    [[], [], [], [], None],
                )
                self.assertLessEqual(len(arm["carts"]), 1)
                carts += len(arm["carts"])
                reads += sum(len(l["reads"]) for l in (enroll, quiet, arm))
        self.assertEqual((grants, carts, reads), (95, 65, 339))
        self.assertEqual(
            (self.doc["guests"], self.doc["requests"], self.doc["orders"]),
            (104, 3 + reads + 2 * (39 + carts), 0),
        )

    def test_archive_boundaries_and_catalog(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()
        self.reject(
            (("writer",), "blend-scale"),
            (("sources", replay.exp.PLAN), "changed"),
            (("pages", 1, "slug"), "ow-copy"),
            (("catalog", "pairs", 0, 1), "TEA-70"),
            (("requests",), 549),
            (("guests",), 105),
            (("orders",), 1),
            (("rows",), self.rows[:-1]),
            (("rows", 0, "order"), self.rows[1]["order"]),
            (("rows", 0, "before", "items", 1, 2), 104200),
            (("rows", 0, "after", "members"), self.rows[0]["before"]["members"]),
            (("rows", 1, "before", "code"), self.rows[0]["before"]["code"]),
            (("rows", 0, "after", "end"), self.rows[0]["before"]["end"] + 1),
        )

    def test_declined_reference_and_misallocated_discount(self):
        row = self.rows[0]
        lines = deepcopy(row["actual"]["after"]["lines"])
        lines[0][-1] -= 5000
        lines[1][-1] += 5000
        self.assertEqual(sum(x[-1] for x in lines), 302800)
        self.reject(
            (("rows", 0, "initial", "error"), None),
            (("rows", 0, "initial", "http", -1), 200),
            (("rows", 0, "initial", "after"), row["actual"]["after"]),
            (("rows", 0, "initial", "before", "lines", 0, 2), 1),
            (("rows", 0, "actual", "after", "lines"), lines),
            (("rows", 0, "actual", "after", "totals", 3), 302799),
            (("rows", 0, "arms", "live", "carts", 0, "after", "lines"), lines),
            (("rows", 2, "arms", "scope", "status"), "ready"),
            (("rows", 4, "arms", "scope", "carts"), row["arms"]["data"]["carts"]),
        )

    def test_sources_permissions_and_state_transitions(self):
        arm = self.rows[0]["arms"]["live"]
        path = ("rows", 0, "arms", "live")
        self.reject(
            (("rows", 0, "baseline", "scope", "saves"), []),
            (("rows", 0, "quiet", "html", "status"), "ready"),
            (
                ("rows", 0, "quiet", "json", "reads", 0, "data", "content", "rendered"),
                "",
            ),
            (path + ("reads", 0, "cache"), None),
            (path + ("reads", 0, "path"), "/wrong"),
            (path + ("reads",), arm["reads"][:1]),
            (path + ("carts",), arm["carts"] * 2),
            (path + ("consent", -1), False),
            (path + ("state", 2), arm["reads"][1]["finish"] - 1),
            (path + ("candidate", "krw"), 302799),
            (path + ("candidate", "sku"), "TEA-51×3"),
            (("rows", 0, "repeat", "live", "state", 3), "active"),
            (("rows", 0, "repeat", "live", "candidate"), arm["candidate"]),
            (("rows", 16, "arms", "data", "consent"), [True]),
            (("rows", 17, "arms", "live", "consent", -1), True),
            (("rows", 17, "arms", "json", "carts"), []),
        )

    def test_frames_race_and_reversion(self):
        row = self.rows[0]
        race = self.rows[18]
        self.reject(
            (("rows", 0, "lanes", "data", "send"), row["after"]["end"] * 1000 - 599),
            (
                ("rows", 0, "lanes", "data", "samples", 0, 0),
                row["lanes"]["live"]["samples"][0][0] - 1,
            ),
            (("rows", 0, "lanes", "json", "samples", 20, 1), "blank"),
            (("rows", 0, "lanes", "live", "ms"), 499),
            (("rows", 0, "closed"), row["lanes"]["scope"]["first"]),
            (("rows", 18, "restored"), race["restored"][:-1]),
            (("rows", 18, "restored", 0, "limit"), 2),
            (("rows", 18, "arms", "data", "change", "limit"), 0),
            (("rows", 18, "arms", "html", "saves"), race["arms"]["html"]["saves"][:1]),
            (
                ("rows", 18, "arms", "json", "reads", 1, "data"),
                race["arms"]["json"]["reads"][0]["data"],
            ),
            (("rows", 18, "final"), None),
            (("rows", 18, "lanes", "scope", "ms"), 0),
            (("rows", 18, "drop", "op"), "vary"),
        )


if __name__ == "__main__":
    unittest.main()
