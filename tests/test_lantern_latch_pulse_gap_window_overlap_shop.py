"""Replay the recorded carts and frame labels without launching a shop or a screen."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_shop as study

run = study.run
SKU = study.SKU
TRAIL = ("trail_html", "trail_mcp")


def history(row):
    return [
        (
            step["edit"][1]["at"] // 1000,
            {k: step["carts"][k][1]["total"] for k in study.SKUS},
        )
        for step in row["steps"]
    ]


class OverlapShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(run, "measure", side_effect=AssertionError),
            patch.object(run, "publish", side_effect=AssertionError),
            patch.object(run, "run_cli", side_effect=AssertionError),
        ):
            cls.doc = study.read()
            cls.report = study.grade(cls.doc)
        cls.rows = {r["case"]: r for r in cls.doc["cases"]}

    def test_paired_denominators_and_suppressed_controls(self):
        self.assertEqual(len(self.rows), 12)
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        self.assertEqual(self.report["carts"], 216)
        self.assertEqual(self.report["reads"], 48)
        self.assertEqual(self.report["panels"], 67)
        self.assertEqual(self.report["naive_extra"], 3)
        for arm, counts in self.report["methods"].items():
            with self.subTest(arm=arm):
                again = 3 if arm in TRAIL else int(arm == "high_json")
                self.assertEqual(counts["eligible"], 15)
                self.assertEqual(counts["crossings"], 21)
                self.assertEqual(counts["ordinary"], 12)
                self.assertEqual(counts["again"], again)
                self.assertEqual(counts["timely"], 12 + again)
                self.assertEqual(counts["shown"], 12 + again)
                self.assertEqual(counts["ticket"], 21 if arm in TRAIL else 12 + again)
                self.assertEqual(counts["unwanted"], 0)
                self.assertLessEqual(counts["gap_ms"], 100)
                seen = set()
                for case, result in self.report["cases"].items():
                    first, second = result[arm]
                    self.assertTrue(first["timely"])
                    for event in (first, second):
                        if event["timely"]:
                            self.assertGreaterEqual(event["ms"], 3000)
                            self.assertGreater(event["margin_ms"], 0)
                        else:
                            self.assertEqual(event["ms"], 0)
                    if second["timely"]:
                        seen.add(case)
                    if case in study.HOLD:
                        self.assertEqual(
                            second["status"],
                            study.HOLD[case] if arm in TRAIL else "empty",
                        )
                want = (
                    {"lower", "middle", "tie"}
                    if arm in TRAIL
                    else {"tie"}
                    if arm == "high_json"
                    else set()
                )
                self.assertEqual(seen, want)

    def test_content_parity_and_private_replay(self):
        for name, row in self.rows.items():
            tables = history(row)
            for i in (1, 2, 3, 5):
                view = row["steps"][i]["visit"]
                public = view["public"][1]
                bodies = public["body"]
                self.assertEqual(public["params"], {"uri": "offerwatch://local/prices"})
                self.assertEqual(
                    run.unpack(bodies["trail_html"]), bodies["trail_mcp"].encode()
                )
                current = run.base.paths.decode(
                    "current_html", bodies["current_html"].encode()
                )
                self.assertEqual(current, json.loads(bodies["current_json"]))
                self.assertEqual(current, tables[i][1])
                for arm in TRAIL:
                    with self.subTest(case=name, step=i, arm=arm):
                        read = view["readers"][arm][1]
                        replies = [response for _, response in read["log"]]
                        for reply in replies:
                            for flag in ("sent", "scheduled", "may_display"):
                                self.assertIs(reply[flag], False)
                        if i == 1:
                            self.assertEqual(len(replies), 1)
                            self.assertEqual(replies[0]["status"], "started")
                            continue
                        self.assertEqual(
                            [r["status"] for r in replies[2:]],
                            ["replay", "empty", "replay"],
                        )
                        if tables[i - 1][1][SKU] > study.CAP >= current[SKU]:
                            self.assertEqual(read["ticket"], replies[1])
                            self.assertEqual(
                                read["ticket"]["over_at"], tables[i - 1][0]
                            )
                            self.assertEqual(read["ticket"]["observed"], tables[i][0])
                        else:
                            self.assertIsNone(read["ticket"])

    def test_same_original_peak_and_endpoints_different_returns(self):
        for name, extra in (
            ("steady", []),
            ("lower", [[4, 101000]]),
            ("middle", [[4, 110000]]),
            ("tie", None),
        ):
            row = self.rows[name]
            tables = history(row)
            body = row["steps"][-1]["visit"]["public"][1]["body"]
            highs = json.loads(body["high_json"])[SKU]
            idx = 4 if name == "tie" else 2
            self.assertEqual(highs, [99000, 120000, tables[idx][0]])
            points = dict(json.loads(body["trail_mcp"])[3])[SKU]
            self.assertEqual(points, [[idx, 120000], *(extra or []), [5, 99000]])
            for arm in ("current_html", "current_json", "high_json"):
                decoded = run.local(
                    arm, body[arm], tables[-1][0], [tables[3][0], 99000], None
                )
                self.assertEqual(decoded, row["steps"][-1]["visit"]["readers"][arm][1])

    def test_rejects_noncanonical_html_and_omitted_peak_even_in_both_formats(self):
        row = self.rows["lower"]
        public = row["steps"][-1]["visit"]["public"][1]
        html = public["body"]["trail_html"]
        for bad in (
            html + "<!-- ignored -->",
            html.replace("101,000", "101000"),
            html.replace(SKU, "SKU9"),
        ):
            with self.assertRaises(ValueError):
                run.unpack(bad)
        changed = deepcopy(public)
        body = changed["body"]
        packet = json.loads(body["trail_mcp"])
        del packet[3][0][1][1]
        body["trail_mcp"] = json.dumps(packet, separators=(",", ":"))
        body["trail_html"] = run.packet_html(packet)
        self.assertEqual(run.unpack(body["trail_html"]), body["trail_mcp"].encode())
        with self.assertRaises(ValueError):
            study.publication(changed, history(row))

    def test_rejects_private_params_replayed_ticket_and_old_high(self):
        row = self.rows["lower"]
        tables = history(row)
        for fault in (
            "params",
            "over_at",
            "second_take",
            "permission",
            "stale_receipt",
        ):
            view = deepcopy(row["steps"][-1]["visit"])
            decoded = view["readers"]["trail_mcp"][1]
            if fault == "params":
                view["public"][1]["params"]["sku"] = SKU
            elif fault == "over_at":
                decoded["ticket"]["over_at"] = tables[2][0]
                decoded["log"][1][1] = decoded["ticket"]
            elif fault == "second_take":
                decoded["log"][3][1] = decoded["ticket"]
            elif fault == "permission":
                decoded["log"][1][1]["may_display"] = True
            else:
                view["readers"]["current_json"][1]["receipt"][0] -= 1
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                study.evidence(view, row["order"], tables, tables[3][0], 0)

    def test_rejects_forged_cart_controls_and_duplicate_notification_id(self):
        for name, fault in (
            ("shipping", "fee"),
            ("stock", "quantity"),
            ("withdrawn", "consent"),
            ("late", "firm"),
            ("lower", "duplicate"),
            ("cheaper", "total"),
        ):
            row = self.rows[name]
            changed = row | {"steps": deepcopy(row["steps"])}
            visit = changed["steps"][-1]["visit"]
            if fault == "consent":
                visit["consent"] = True
            elif fault == "firm":
                visit["firm"] += 1
            elif fault == "duplicate":
                earlier = row["steps"][3]["visit"]["decisions"]["trail_html"]
                visit["decisions"]["trail_html"]["send"][1] = earlier["send"][1]
            else:
                visit["carts"][SKU][1][fault] += 1
            with self.subTest(case=name), self.assertRaises(ValueError):
                study.ledger(changed, 0, dict(run.CASES)[name], set())

    def test_rejects_wrong_sku_amount_and_phantom_second_display(self):
        row = self.rows["steady"]
        index = list(self.rows).index("steady")
        windows, stop = study.ledger(row, 0, run.LOW, set())
        arm = "trail_html"
        for fault in ("SKU0000=98000", "SKU0001=99000", "duplicate"):
            panel = deepcopy(row["screens"][arm])
            frames = panel["samples"]
            if fault == "duplicate":
                start = windows[-1][0]["issued"]
                frame = next(f for f in frames if f[0] > start)
                frame[1] = SKU + "=99000"
            else:
                frame = next(f for f in frames if f[1] == SKU + "=99000")
                frame[1] = fault
            changed = row | {"screens": {arm: panel}}
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                study.screens(changed, arm, index, 0, stop, windows, Counter())
