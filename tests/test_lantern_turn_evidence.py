"""Independent accounting and mutation checks for the five archived readers."""

import sys
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_turn as replay

MODES = ("targets", "static", "manual", "html", "json")
STEPS = ("baseline", "quiet", "arms", "repeat")
WINNERS = ("AB", "ABB", "AAA", "BBBB", "AAB", "ABBB", "AB", "ABB", "AAA", "ABBB")


class TurnEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.rows = cls.doc["rows"]
        cls.results = replay.check(cls.doc)

    def reject(self, *edits):
        for path, value in edits:
            with self.subTest(path=path):
                # Copy only the ancestors of the edited field.
                tree = self.doc.copy()
                node = tree
                for key in path[:-1]:
                    node[key] = node[key].copy()
                    node = node[key]
                self.assertNotEqual(node[path[-1]], value)
                node[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(tree)

    def test_requests_guests_restarts_and_terminal_states(self):
        self.assertEqual(len(self.rows), 18)
        pages = sum(len(c["reads"]) for c in self.doc["probe"]["checks"])
        self.assertEqual(pages, 8)
        guests = processes = references = 0
        for i, row in enumerate(self.rows):
            refs = sum(len(row[k]) for k in ("initial", "truth", "final"))
            references += refs
            guests += refs
            self.assertLess(row["order"].index("static"), row["order"].index("manual"))
            self.assertEqual(row["before"]["members"], row["after"]["members"])
            for m in MODES:
                logs = [row[k][m] for k in STEPS]
                processes += len(logs)
                pages += sum(len(log["reads"]) for log in logs)
                carts = sum(len(log["carts"]) for log in logs)
                guests += carts
                live = m in ("manual", "html", "json")
                self.assertEqual(carts, int(live and (i < 10 or i >= 16)))
                sent = (i < 10 and live) or (i == 17 and m == "manual")
                revoked = i == 15 or (i == 16 and live)
                terminal = "spent" if sent else "revoked" if revoked else "closed"
                self.assertEqual(logs[2]["state"][3], terminal)
                self.assertEqual(logs[3]["state"], logs[2]["state"])
                self.assertEqual(
                    [logs[3][k] for k in ("reads", "carts", "consent", "candidate")],
                    [[], [], [], None],
                )
        totals = (references, guests, processes, 3 + pages + 2 * guests)
        self.assertEqual(totals, (49, 85, 360, 479))
        self.assertEqual(
            tuple(self.doc[k] for k in ("guests", "processes", "requests", "orders")),
            (*totals[1:], 0),
        )

    def test_approved_quantities_caps_and_winning_amounts(self):
        for i, sku in enumerate(WINNERS):
            row = self.rows[i]
            base = 104200 * len(sku)
            paid = base - 5000 * (2 if i in (1, 7) else len(sku))
            label = " + ".join(
                f"TEA-{n}×{sku.count(s)}" for n, s in ((51, "A"), (52, "B")) if s in sku
            )
            expected = {
                "sku": label,
                "without": base,
                "krw": paid,
                "coupon": row["create"]["code"],
                "until": row["create"]["end"] * 1000,
            }
            self.assertEqual(self.results[i]["expected"], expected)
            self.assertEqual(row["event"], "first" if i < 6 else "better")
            for m in MODES:
                arm = row["arms"][m]
                if m in ("targets", "static"):
                    self.assertIsNone(arm["candidate"])
                    continue
                self.assertEqual(arm["candidate"], expected)
                bill = arm["carts"][0]["after"]
                self.assertEqual(bill, row["truth"][0]["after"])
                self.assertEqual(bill["totals"], [base, base - paid, 0, paid])
                self.assertEqual(sum(line[-1] for line in bill["lines"]), paid)

    def test_visible_frames_and_stale_manual_race(self):
        for i, result in enumerate(self.results):
            if i >= 10:
                self.assertIsNone(result["expected"])
            for m in MODES:
                arm = result["arms"][m]
                stale = i == 17 and m == "manual"
                hit = i < 10 and m in ("manual", "html", "json")
                self.assertEqual(
                    (arm["success"], arm["stale"], arm["different"]),
                    (hit, stale, False),
                )
                lane = self.rows[i]["lanes"][m]
                times = [t for t, tag in lane.get("samples", []) if tag == "ok"]
                if not (hit or stale):
                    self.assertEqual(times, [])
                    continue
                self.assertEqual(times[-1] - times[0], arm["ms"])
                self.assertGreaterEqual(arm["ms"], 500)
                self.assertTrue(all(0 <= b - a <= 100 for a, b in pairwise(times)))
                self.assertLess(times[-1], self.rows[i]["after"]["end"] * 1000)
        self.assertEqual(self.results[-1]["arms"]["manual"]["ms"], 680)
        self.assertIsNone(self.rows[-1]["final"][0]["after"])

    def test_archive_counts_and_binding(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()
        self.reject(
            (("sources", "tools/lantern_turn.py"), "other"),
            (("requests",), 478),
            (("guests",), 86),
            (("processes",), 359),
            (("orders",), 1),
            (("pages", 1, "slug"), "ow-copy"),
            (("catalog", "pairs", 0, 1), "TEA-52"),
            (("rows",), self.rows[:-1]),
            (("rows", 0, "order"), self.rows[1]["order"]),
            (("rows", 0, "event"), "better"),
            (("rows", 0, "create", "code"), self.doc["probe"]["create"]["code"]),
            (("rows", 0, "after", "members"), self.rows[0]["create"]["members"]),
            (("rows", 0, "after", "end"), self.rows[0]["before"]["end"] + 1),
        )

    def test_control_page_approval_and_interruption(self):
        check = ("probe", "checks")
        row = self.rows[5]
        self.reject(
            (check + (1, "command", "op"), "restore"),
            (check + (1, "reads", 0, "data", "content", "rendered"), ""),
            (check + (2, "reads", 1, "data", "content", "rendered"), replay.HOLD),
            (check + (3, "reads", 0, "cache"), "no-store"),
            (("rows", 5, "interruption"), []),
            (("rows", 5, "updates"), row["updates"][::-1]),
            (("rows", 5, "quiet", "json", "status"), "unchanged"),
            (("rows", 5, "quiet", "html", "reads"), []),
            (("rows", 0, "arms", "json", "reads", 0, "path"), "/wrong"),
            (
                ("rows", 0, "arms", "html", "reads", 1, "data", "content", "rendered"),
                replay.HOLD,
            ),
            (
                ("rows", 0, "arms", "static", "reads", 0, "data"),
                self.rows[0]["arms"]["manual"]["reads"][0]["data"],
            ),
        )

    def test_reference_carts_and_exact_amounts(self):
        arm = ("rows", 0, "arms", "json")
        bill = arm + ("carts", 0)
        self.reject(
            (("rows", 0, "initial", 0, "error"), None),
            (("rows", 0, "truth", 0, "after", "totals", 3), 198401),
            (("rows", 6, "truth"), self.rows[6]["truth"][::-1]),
            (arm + ("carts",), self.rows[0]["arms"]["json"]["carts"] * 2),
            (bill + ("http", 1), 400),
            (bill + ("after", "lines", 0, -1), 99199),
            (bill + ("before", "totals", 2), 1),
            (bill + ("after", "totals", 1), 9999),
            (arm + ("candidate", "sku"), "TEA-51×2"),
            (arm + ("candidate", "krw"), 198399),
            (arm + ("candidate", "until"), self.rows[0]["after"]["end"] * 1000 - 1),
        )

    def test_permission_clocks_one_shot_and_restarts(self):
        arm = ("rows", 0, "arms", "html")
        log = self.rows[0]["arms"]["html"]
        self.reject(
            (arm + ("consent", -1), False),
            (arm + ("state", 2), log["reads"][1]["finish"] - 1),
            (arm + ("finish",), log["start"] + 5001),
            (arm + ("state", 3), "closed"),
            (("rows", 0, "repeat", "html", "state", 0), 1),
            (("rows", 0, "repeat", "html", "reads"), log["reads"][:1]),
            (("rows", 0, "repeat", "html", "candidate"), log["candidate"]),
            (("rows", 15, "arms", "html", "consent"), [True]),
            (
                ("rows", 15, "arms", "json", "state", 2),
                self.rows[15]["arms"]["json"]["finish"],
            ),
            (("rows", 16, "arms", "json", "consent", -1), True),
            (("rows", 16, "arms", "json", "carts"), []),
            (
                ("rows", 16, "arms", "json", "state", 2),
                self.rows[16]["arms"]["json"]["carts"][0]["finish"],
            ),
        )

    def test_sample_order_and_expiry(self):
        row = self.rows[0]
        path = ("rows", 0, "lanes", "json")
        self.reject(
            (path + ("send",), row["after"]["end"] * 1000 - 599),
            (path + ("samples", 0, 0), row["lanes"]["html"]["samples"][0][0] - 1),
            (path + ("samples", 20, 1), "blank"),
            (path + ("different",), True),
            (path + ("ms",), 499),
            (("rows", 0, "closed"), row["lanes"]["json"]["first"]),
            (("rows", 0, "lanes", "targets", "ms"), 500),
            (("rows", 0, "drop", "code"), row["after"]["code"]),
        )

    def test_race_reversion_and_restoration(self):
        row = self.rows[-1]
        self.reject(
            (("rows", 17, "restored"), row["restored"][:1]),
            (("rows", 17, "restored", 1, "scope"), "same"),
            (("rows", 17, "arms", "manual", "revert", "scope"), "pool"),
            (("rows", 17, "arms", "json", "status"), "ready"),
            (
                ("rows", 17, "arms", "html", "reads", 1, "data"),
                row["arms"]["html"]["reads"][0]["data"],
            ),
            (("rows", 17, "final"), []),
            (("rows", 17, "final", 0, "error"), None),
        )


if __name__ == "__main__":
    unittest.main()
