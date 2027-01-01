"""Replay persisted clocks and private framebuffer classifications, never open D-Bus."""

import json
import unittest
from copy import deepcopy

from optional.return_native import (
    ARMS,
    CASES,
    LEAD,
    REPORT,
    ZONES,
    close_deadline,
    grade_lane,
    summarize,
    verify_record,
)
from optional.return_native_agent import decide, read_visible, visible
from optional.woo.screen import decode, encode


class NativeReturn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = [
            json.loads(path.read_bytes())
            for path in (
                REPORT.with_name("return-native-first.json"),
                REPORT.with_name("return-native-independent.json"),
                REPORT,
            )
        ]
        cls.first = cls.runs[0]
        cls.records = [
            shop["cases"] for run in cls.runs for shop in run["stores"].values()
        ]

    def test_regrade_every_frame(self):
        for run in self.runs:
            self.assertEqual(summarize(run), run["summary"])
            self.assertEqual(set(run["stores"]), set(ZONES))
            for shop in run["stores"].values():
                self.assertEqual(shop["orders"], 0)
                self.assertEqual(set(shop["cases"]), set(CASES))
        self.assertEqual(
            sum(
                s["outcomes"].get("uncertain", 0)
                for s in self.first["summary"].values()
            ),
            7,
        )

    def test_close_deadline_is_derived_without_a_release_schedule(self):
        for shop in self.runs[-1]["stores"].values():
            for row in shop["cases"].values():
                due = row["display"]["close_by_ms"]
                if row["first"]["decisions"]["guard"] != "candidate":
                    self.assertIsNone(due)
                    continue
                quote = row["first"]["row"]
                watch = row["watch"]
                self.assertEqual(due, close_deadline(watch, quote))
                self.assertEqual(
                    due,
                    (min(quote["window"]["until"], watch["expires"]) - LEAD) * 1000
                    - 200,
                )
                earlier = quote["window"]["until"] - 1
                self.assertEqual(
                    close_deadline(watch | {"expires": earlier}, quote),
                    (earlier - LEAD) * 1000 - 200,
                )

    def test_screens_always_use_real_saved_approval_and_new_baskets(self):
        for cases in self.records:
            for r in cases.values():
                self.assertLess(r["setup"]["exited_ms"], r["first"]["ready_ms"])
                self.assertLess(r["first"]["exited_ms"], r["second"]["ready_ms"])
                for phase in ("first", "second"):
                    read = r[phase]["row"]
                    paths = read["calls"]
                    self.assertEqual(paths[0], f"products/{r['watch']['id']}")
                    self.assertEqual(
                        paths[1:],
                        []
                        if r["case"] == "empty"
                        else ["cart", "cart/update-customer", "cart/add-item"],
                    )
                for arm in ARMS:
                    result = grade_lane(r, arm)
                    self.assertLessEqual(result["episodes"], 1)
                    self.assertNotEqual(r["second"]["decisions"][arm], "candidate")
                    if result["submitted"]:
                        self.assertEqual(
                            r["second"]["decisions"][arm],
                            "permission" if r["case"] == "withdraw" else "duplicate",
                        )

    def test_saved_cutoff_and_same_start_are_not_a_campaign(self):
        for cases in self.records:
            for case in ("unchanged", "extension"):
                r = cases[case]
                for arm in ("native", "html", "line", "guard"):
                    status = grade_lane(r, arm)
                    self.assertTrue(status["visible"])
                    self.assertGreaterEqual(status["remaining_ms"], LEAD * 1000)
            self.assertFalse(grade_lane(cases["extension"], "saved")["visible"])
            self.assertLess(
                grade_lane(cases["shortened"], "saved")["remaining_ms"], LEAD * 1000
            )
            for case in ("relist", "reused", "retag"):
                r = cases[case]
                self.assertEqual(r["setup"]["break_total"], 150000)
                self.assertTrue(grade_lane(r, "saved")["visible"])
                self.assertEqual(grade_lane(r, "native")["visible"], case != "relist")
                for arm in ("html", "line", "guard"):
                    self.assertFalse(grade_lane(r, arm)["visible"])
            same = cases["reused"]
            old = same["setup"]["row"]["window"]
            current = same["first"]["row"]["window"]
            self.assertEqual(
                [old[k] for k in ("from", "until", "campaign")],
                [current[k] for k in ("from", "until", "campaign")],
            )
            self.assertNotEqual(old["instance"], current["instance"])

    def test_scope_and_ceiling_apply_to_all(self):
        for cases in self.records:
            for name in ("cancel", "ended", "empty", "freight", "revoked", "consent"):
                for arm in ARMS:
                    self.assertFalse(grade_lane(cases[name], arm)["submitted"])
            self.assertEqual(cases["freight"]["first"]["row"]["quote"]["total"], 114000)

    def test_same_fields_control(self):
        for cases in self.records:
            for record in cases.values():
                for phase in ("first", "second"):
                    row = record[phase]["row"]
                    result = record[phase]["decisions"]
                    self.assertEqual(result["html"], result["line"])
                    if row.get("window"):
                        line = row["window"]
                        self.assertEqual(
                            read_visible(visible(line)),
                            {
                                k: line[k]
                                for k in ("from", "until", "campaign", "instance")
                            },
                        )
        with self.assertRaises(ValueError):
            read_visible("<p>행사 lamp-dec</p><p>행사 lamp-dec</p>")

    def test_paused_and_revoked_after_acceptance(self):
        for cases in self.records:
            for case in ("withdraw", "paused"):
                r = cases[case]
                d = r["display"]
                guard = d["arms"]["guard"]
                self.assertLess(guard["accepted"], guard["closed"])
                self.assertLess(guard["closed"], d["resumed"])
                self.assertFalse(grade_lane(r, "guard")["visible"])
                normal = grade_lane(r, "line")
                self.assertTrue(normal["visible"])
                if case == "withdraw":
                    self.assertLess(guard["accepted"] + d["zero_ms"], r["revoke_ms"])
                    self.assertGreater(normal["first_ms"], r["revoke_ms"])
                else:
                    self.assertLess(normal["remaining_ms"], LEAD * 1000)
                    self.assertLess(
                        guard["closed"] + d["zero_ms"], (r["stop"] - LEAD) * 1000
                    )

    def test_incomplete_evidence_rejected(self):
        r = deepcopy(self.records[0]["unchanged"])
        r["first"]["row"]["quote"]["total"] += 1
        with self.assertRaises(RuntimeError):
            verify_record(r)
        for state, expected in (("wrong", "wrong"), ("unknown", "uncertain")):
            r = deepcopy(self.records[0]["unchanged"])
            row = r["display"]["arms"]["line"]
            trace = decode(row["trace"])
            row["trace"] = encode(
                [[t, state if value == "exact" else value] for t, value in trace]
            )
            self.assertEqual(grade_lane(r, "line")["outcome"], expected)
        r = self.records[0]["extension"]
        grant = {
            "watch": r["watch"] | {"expected": "f" * 32},
            "public": r["setup"]["row"]["public"],
        }
        self.assertEqual(
            decide("line", grant, r["first"]["row"], r["first"]["received_ms"] // 1000),
            "stale",
        )
