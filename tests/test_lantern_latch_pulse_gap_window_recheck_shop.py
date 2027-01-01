"""Regrade recorded Woo evidence. Never start a listener or display a card."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_recheck_shop as study


class RecheckShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(study.run, "measure", side_effect=AssertionError),
            patch.object(study.run.http, "loopback", side_effect=AssertionError),
        ):
            cls.doc = study.read()
            cls.result = study.grade(cls.doc)
        cls.rows = {r["case"]: r for r in cls.doc["cases"]}

    def test_paired_reentry_rotates_processing_and_display_order(self):
        for arm in study.ARMS:
            cases = [self.rows[f"return{i}"] for i in range(1, 5)]
            self.assertEqual(
                sorted(r["screens"][arm]["screen"] for r in cases), list(range(4))
            )
            self.assertEqual(
                sorted(r["order"].index(arm) for r in cases), list(range(4))
            )
            for row in cases:
                with self.subTest(arm=arm, case=row["case"]):
                    prices = [x["carts"][study.SKU][1]["total"] for x in row["steps"]]
                    self.assertEqual(prices, [99000, 102000, 99000])
                    self.assertGreater(
                        row["returned"], json.loads(row["notice"])["firm"]
                    )
                    self.assertEqual(
                        [a[1]["status"] for a in row["requests"][arm]],
                        ["refresh", "consumed"],
                    )
                    log = row["review"][arm]
                    snapshot = json.loads(log["snapshot"])
                    self.assertEqual(snapshot["rows"][0][:2], [study.SKU, 99000])
                    seen = [
                        at
                        for at, label, _ in row["screens"][arm]["samples"]
                        if label == "SKU0000=99000"
                    ]
                    if arm.startswith("pulse"):
                        self.assertEqual(
                            snapshot["rows"][0][2],
                            [[99000, 101999, row["steps"][-1]["edit"][1]["at"]]],
                        )
                        self.assertGreaterEqual(seen[-1] - seen[0], 3000)
                        self.assertLess(seen[-1], snapshot["firm"])
                    else:
                        self.assertEqual(snapshot["rows"][0][2], [])
                        self.assertNotIn("102000", log["call"][1].split("SKU0001")[0])
                        self.assertEqual(seen, [])

    def test_no_separate_request_when_held(self):
        for name, want in study.HOLD.items():
            row = self.rows[name]
            self.assertNotIn("review", row)
            self.assertNotIn("carts", row)
            for arm in study.ARMS:
                self.assertEqual(
                    [a[1]["status"] for a in row["requests"][arm]], [want, want]
                )
                self.assertEqual(
                    {x[1] for x in row["screens"][arm]["samples"]}, {"blank"}
                )
        for arm in study.ARMS:
            row = self.rows["quiet"]
            self.assertEqual(row["requests"][arm][0][1]["status"], "refresh")
            self.assertEqual(row["first"][arm]["submit"][1]["status"], "empty")
            self.assertEqual(
                self.rows["other"]["remember"][arm][1]["status"], "skipped"
            )

    def test_same_content_across_html_and_json_and_ack_loss(self):
        for name, row in self.rows.items():
            if name in study.HOLD:
                continue
            for prefix in ("current", "pulse"):
                html, js = (prefix + x for x in ("_html", "_json"))
                a, b = (row["review"][k] for k in (html, js))
                self.assertTrue(a["call"][1].startswith("<!doctype html>"))
                self.assertTrue(b["call"][1].startswith("{"))
                self.assertEqual(
                    study.run.http.decode(a["call"][1].encode(), html),
                    json.loads(b["call"][1]),
                )
                self.assertEqual(a["snapshot"], b["snapshot"])
                self.assertEqual(a["pin"], b["pin"])
                for arm in (html, js):
                    retry = row["retry"][arm]
                    self.assertFalse(retry["notify"])
                    if name == "ambiguous":
                        first = row["first"][arm]
                        self.assertEqual(
                            first["submit"][1],
                            {"status": "uncertain", "route": "backup"},
                        )
                        self.assertEqual(retry["roles"], ["primary"])
                        self.assertEqual(retry["after"][1]["outcome"], "uncertain")

    def test_primary_denominator_and_control_cases(self):
        self.assertEqual(len(self.rows), 11)
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        self.assertEqual(self.result["carts"], 102)
        self.assertLessEqual(self.result["gap_ms"], 100)
        for arm, stats in self.result["methods"].items():
            timely = 6 if arm.startswith("pulse") else 2
            self.assertEqual(
                (stats["eligible"], stats["controls"], stats["unwanted"]), (8, 3, 0)
            )
            self.assertEqual((stats["requests"], stats["cached"]), (7, 0))
            self.assertEqual(
                (stats["timely"], stats["missed"], stats["shown"]),
                (timely, 8 - timely, timely),
            )
            self.assertEqual((stats["accepted"], stats["uncertain"]), (timely - 1, 1))
            self.assertEqual((stats["primary"], stats["backup"]), (1, timely - 1))
            self.assertEqual(
                stats["total_bytes"],
                stats["gzip_bytes"]
                + stats["response_headers"]
                + stats["request_bytes"],
            )

    def test_paired_discordance_is_attributable_to_the_same_four_events(self):
        for label, comparison in self.result["paired"].items():
            self.assertEqual(comparison["first_only"], [])
            if label in ("html", "json"):
                self.assertEqual(
                    comparison["second_only"],
                    ["return1", "return2", "return3", "return4"],
                )
                self.assertEqual(comparison["neither"], ["late", "revoked"])
                self.assertEqual(comparison["both"], ["ambiguous", "direct"])
            else:
                self.assertEqual(comparison["second_only"], [])

    def test_rejects_counterfeit_guest_total_and_unapproved_route(self):
        row = self.rows["return2"]
        tables, edit, t = study.evidence(row, study.run.CASES[2][1], 0)
        t = study.requests(row, tables, edit["until"], t)
        states, _ = study.check_reads(row, tables, edit, t, set())
        for label in ("SKU0000=98000", "SKU0001=98000"):
            changed = deepcopy(row)
            hit = next(
                s
                for s in changed["screens"]["pulse_html"]["samples"]
                if s[1] != "blank"
            )
            hit[1] = label
            with self.assertRaises(ValueError):
                study.screen_result(
                    changed,
                    "pulse_html",
                    states["pulse_html"],
                    tables,
                    0,
                    0,
                    2,
                )
        bad = deepcopy(row)
        bad["first"]["pulse_json"]["notify"][0]["role"] = "primary"
        with self.assertRaises(ValueError):
            study.check_reads(bad, tables, edit, t, set())

    def test_rejects_misattributed_item_or_stale_read(self):
        row = self.rows["direct"]
        tables, edit, t = study.evidence(row, study.run.CASES[0][1], 0)
        tampered = deepcopy(row)
        tampered["returned"] = tables[-1][0] + 4900
        with self.assertRaises(ValueError):
            study.requests(tampered, tables, edit["until"], t)
        tampered = deepcopy(row)
        tampered["steps"][0]["carts"][study.SKU][1]["total"] = 99000
        with self.assertRaises(ValueError):
            study.evidence(tampered, study.run.CASES[0][1], 0)

    def test_rejects_replayed_call_and_forged_claim(self):
        row = self.rows["ambiguous"]
        tables, edit, t = study.evidence(row, study.run.CASES[-1][1], 0)
        t = study.requests(row, tables, edit["until"], t)
        arm = row["order"][0]
        for stage in ("first", "retry"):
            bad = deepcopy(row)
            if stage == "first":
                bad[stage][arm]["notify"][0]["origin"] -= 1
            else:
                bad[stage][arm]["notify"] = row["first"][arm]["notify"]
            with self.assertRaises(ValueError):
                study.check_reads(bad, tables, edit, t, set())
