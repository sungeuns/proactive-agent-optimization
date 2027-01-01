"""Equivalence and boundary cases for a public seller recovery packet."""

from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_renew_fold as study
from tools import offerwatch_renew_fold as fold


class Fold(TestCase):
    def test_two_contracts_on_the_same_screens(self):
        result = study.report()
        self.assertEqual(result["trials"], 12)
        totals = result["summary"]
        self.assertEqual(totals["latest"]["continuous"], 4)
        self.assertEqual(totals["latest"]["current"], 12)
        for k in ("changes", "fold", "all"):
            self.assertEqual(totals[k]["continuous"], 12)
            self.assertEqual(totals[k]["current"], 4)
            self.assertEqual(totals[k]["interrupted_shown_offline"], 8)

    def test_reject_mismatched_cursor_packet_screen_and_save(self):
        for key in ("cursor", "response", "ticket", "state", "save"):
            data = study.raw("first")
            row = data["rows"][0]
            log = row["logs"]["fold"]
            if key == "cursor":
                log["events"][1][2] = "2"
            elif key == "response":
                log["events"][1][3] = row["logs"]["last"]["events"][1][3]
            elif key == "ticket":
                log["closed"][2] += 1
            elif key == "state":
                row["frames"][-1][2] = "AAAAAA"
            else:
                row["saves"][1][1]["items"] = row["saves"][0][1]["items"]
            with self.assertRaises(ValueError):
                study.audit("first", data)

    def test_every_four_step_path(self):
        doc = fold.example("same")
        initial = doc["active"]
        v = doc["revisions"][0][1]
        alt = [20, "CL-02", 120000, 90000, 5000, True, 90000, 100, 115]
        # Direct expected lifetime of the initial claim, determined before replay.
        variants = [
            ([initial], 110),
            ([], 0),
            ([initial[:5] + [False] + initial[6:]], 0),
            ([initial[:3] + [95001, 5000, True, 95001] + initial[7:]], 0),
            ([initial[:-1] + [105]], 105),
            ([initial[:-1] + [120]], 110),
            ([initial[:-2] + [101, 110]], 0),
            ([[10, "ALT"] + initial[2:]], 0),
            ([initial[:3] + [94000, 6000, True, 94000] + initial[7:]], 110),
        ]
        for path in product(variants, repeat=4):
            revisions = [[11, dict(v, items=[initial, alt])]]
            for i, (rows, _) in enumerate(path, 1):
                revisions.append([11 + i, dict(v, at=100 + i, items=rows + [alt])])
            limit = min(t for _, t in path)
            expected = {
                "decision": {0: "close", 105: "shorten", 110: "keep"}[limit],
                "until_ms": 1000 * limit,
            }
            result = fold.compare(doc["store"], revisions, initial, 104001)
            self.assertEqual(result["folded"], expected)
            self.assertEqual(result["replay"], expected)
            self.assertEqual(
                result["packet"]["cuts"], [] if limit == 110 else [[10, limit]]
            )

    def test_cut_then_extension_cannot_restart(self):
        doc = fold.example("shorten")
        for now, decision in (
            (104999, "shorten"),
            (105000, "close"),
            (110000, "close"),
        ):
            self.assertEqual(
                fold.compare(**dict(doc, now_ms=now))["folded"]["decision"], decision
            )
        old = doc["revisions"]
        old[1][1]["items"][0][-1] = 101 + 1
        self.assertEqual(fold.compare(**doc)["folded"]["decision"], "close")

    def test_coverage_and_bad_rows(self):
        doc = fold.example("restore")
        packet = fold.compare(**doc)["packet"]
        self.assertEqual(packet["cuts"], [[10, 0]])
        for field, value in (
            ("store", "else.example"),
            ("base", 2),
            ("head", 4),
            ("base", True),
            ("at", 103),
            ("at", 99),
            ("cuts", [[10, 0], [10, 101]]),
            ("cuts", [[10, 0], [11, -3]]),
            ("cuts", [[10, False]]),
            ("sku", "CL-01"),
        ):
            with self.assertRaises(ValueError):
                fold.apply_packet(
                    doc["store"],
                    1,
                    3,
                    doc["active"],
                    doc["now_ms"],
                    {**packet, field: value},
                )
        for value in (1, 3, 4, True, 2.0):
            bad = deepcopy(doc)
            bad["revisions"][1][0] = value
            with self.assertRaises(ValueError):
                fold.compare(**bad)
        for name, value in (("at", 99), ("more", True), ("items", [doc["active"]] * 2)):
            bad = deepcopy(doc)
            bad["revisions"][1][1][name] = value
            with self.assertRaises(ValueError):
                fold.compare(**bad)
        for store in ("", "LOCAL", "shop.example/", ".a.b", "a..b", "a.-b", "a.b-"):
            with self.assertRaises(ValueError):
                fold.publish(store, doc["revisions"])

    def test_multiple_products_ties_and_unrelated_withdrawals(self):
        doc = fold.example("same")
        a, b, c = (p for _, p in doc["revisions"])
        second = [20, "B"] + doc["active"][2:]
        third = [30, "C"] + doc["active"][2:]
        a["items"].append(second)
        b.update(at=100, items=[doc["active"][:-1] + [106], third])
        c["items"] = [doc["active"][:-1] + [108], second]
        results = fold.compare(**doc)
        self.assertEqual(results["packet"]["cuts"], [[10, 106], [20, 0]])
        self.assertEqual(results["latest"]["until_ms"], 108000)
        self.assertEqual(results["folded"]["until_ms"], 106000)
        self.assertEqual(
            fold.compare(**dict(doc, active=second))["folded"]["decision"], "close"
        )
        with self.assertRaises(ValueError):
            fold.compare(**dict(doc, active=third))
