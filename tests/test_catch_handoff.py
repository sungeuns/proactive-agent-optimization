"""Eight-way paired cart and screen audit after loss or exit before receipt."""

import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_handoff as audit
from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools import offerwatch_catch_inbox as inbox

SINGLE = {"direct", "short", "rebound_a", "rebound_both", "crash"}
BACKUP = SINGLE | {"short_a", "hidden_a", "end_a"}
HISTORY = {"hidden_both", "crash_hidden"}
EXPECTED = {
    "html_a": SINGLE,
    "json_a": SINGLE,
    "run_a": SINGLE | HISTORY | {"hidden_a"},
    "html_ab": BACKUP,
    "json_ab": BACKUP,
    "run_ab": BACKUP | HISTORY,
    "legacy_html_ab": BACKUP - {"crash"},
    "legacy_run_ab": (BACKUP - {"crash"}) | {"hidden_both"},
}


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(audit.run, "measure", side_effect=AssertionError),
            patch.object(client, "publish", side_effect=AssertionError),
            patch.object(client, "decide", side_effect=AssertionError),
            patch.object(inbox, "handle", side_effect=AssertionError),
        ):
            cls.doc = audit.read()
            cls.result = audit.grade(cls.doc)
        cls.rows = {r["case"]: r for r in cls.doc["cases"]}

    def test_gate_and_first_pixels(self):
        self.assertEqual(self.result["carts"], 180)
        self.assertEqual(self.result["panels"], sum(map(len, EXPECTED.values())))
        self.assertEqual(set(self.result["methods"]), set(EXPECTED))
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        for arm, want in EXPECTED.items():
            stats = self.result["methods"][arm]
            self.assertEqual(stats["crossings"], 14)
            self.assertEqual(stats["eligible"], 11)
            self.assertEqual(stats["ticket"], len(want) + 3)
            self.assertEqual(stats["unwanted"], 0)
            self.assertEqual(stats["timely"], len(want))
            self.assertLessEqual(stats["gap_ms"], 100)
            first = 0
            for name, cases in self.result["cases"].items():
                with self.subTest(arm=arm, name=name):
                    event = cases[arm]
                    self.assertEqual(event["timely"], name in want)
                    if name not in want:
                        self.assertIsNone(event["tick"])
                        final = {
                            "shipping": "cart",
                            "withdrawn": "withdrawn",
                            "late": "late",
                        }.get(name, "empty")
                        self.assertEqual(event["status"], ["empty", final])
                        continue
                    self.assertGreaterEqual(event["ms"], 3000)
                    self.assertGreater(event["margin_ms"], 0)
                    self.assertLess(event["from_edit_ms"] + event["ms"], 5000)
                    self.assertGreaterEqual(
                        event["from_entry_ms"], event["from_edit_ms"]
                    )
                    first += event["tick"] == event["crossing"]
            self.assertEqual(stats["first_tick"], first)
            self.assertEqual(stats["entry_5s"], first)

    def test_failed_attempts_cost_bytes_and_lost_receipts_are_replayed(self):
        for arm, stats in self.result["methods"].items():
            ab = arm.endswith("_ab")
            self.assertEqual(stats["attempts"], 40 if ab else 30)
            self.assertEqual(stats["backups"], 10 if ab else 0)
            self.assertEqual(stats["lost"], 12 if ab else 8)
            self.assertEqual(stats["crashes"], 2)
            self.assertEqual(stats["delivered"], 28 if ab else 22)
            self.assertEqual(stats["receipts"], 26 if ab else 20)
            self.assertEqual(stats["replay"], 2 if ab else 0)
            self.assertEqual(
                stats["taken"], 0 if arm.startswith("legacy_") else (26 if ab else 22)
            )
            total = 0
            for row in self.rows.values():
                for step in row["steps"][1:]:
                    view = step["visit"]
                    cost = len(view["public"][1][audit.mode(arm)].encode())
                    total += cost * (len(view["paths"]) if ab else 1)
            self.assertEqual(stats["bytes"], total)

    def test_rebound_and_hidden_reentry_use_only_disclosed_history(self):
        for arm in audit.ARMS:
            shown = self.result["cases"]["rebound_a"][arm]
            if arm.endswith("_ab"):
                self.assertEqual((shown["tick"], shown["total"]), (1, 98000))
            else:
                self.assertEqual((shown["tick"], shown["total"]), (2, 99000))
            shared = self.result["cases"]["rebound_both"][arm]
            self.assertEqual((shared["tick"], shared["total"]), (2, 99000))
        for tail in product((98000, 100000, 101000), repeat=3):
            tables = [(100 + t * 6, {audit.SKU: p}) for t, p in enumerate(tail)]
            for prior in (0, 1):
                for arm in audit.ARMS:
                    ticket = audit.review(tables, prior, arm)
                    history = "run" in arm
                    clocks = [
                        t
                        for t in ([prior, 1] if history else [prior])
                        if tail[t] > 100000
                    ]
                    if clocks and tail[2] <= 100000:
                        self.assertEqual(ticket["over_at"], 100 + max(clocks) * 6)
                        self.assertEqual(ticket["total"], tail[2])
                    else:
                        self.assertIsNone(ticket)

    def test_replay_device_state_with_the_recorded_wire_bodies(self):
        # Reopen a separate device file for each action. An exit after the
        # first commit means that no caller can use that call's return value.
        with tempfile.TemporaryDirectory() as temp:
            for row in self.rows.values():
                folder = Path(temp).resolve() / row["case"]
                folder.mkdir(mode=0o700)
                for tick, step in enumerate(row["steps"]):
                    view = step["visit"]
                    at = step["edit"][1]["at"] // 1000
                    bodies = view["public"][1]
                    reached = set()
                    legacy = {}
                    for _, log, _ in view["paths"]:
                        if log["status"] == "lost":
                            continue
                        replies = {}
                        for arm in row["order"]:
                            if log["path"] == "b" and not arm.endswith("_ab"):
                                continue
                            reached.add(arm)
                            user = row["users"][arm]
                            receiver = client if arm.startswith("legacy_") else inbox
                            response = receiver.handle(
                                folder / arm,
                                "init" if not tick else "sync",
                                at,
                                at,
                                bodies[user["mode"]].encode(),
                                user if not tick else None,
                            )
                            if log["status"] == "crash":
                                continue
                            replies[arm] = response
                            if receiver is client and response["status"] == "review":
                                legacy[arm] = response
                        self.assertEqual(replies, log["responses"])
                    for arm in row["order"]:
                        ticket = legacy.get(arm)
                        again = None
                        if tick and arm in reached and not arm.startswith("legacy_"):
                            first = inbox.handle(folder / arm, "take", at, at)
                            if first["status"] == "review":
                                ticket = first
                            else:
                                self.assertEqual(first, client.view("empty"))
                            again = inbox.handle(folder / arm, "take", at, at)
                        self.assertEqual(
                            view["readers"][arm][1], {"ticket": ticket, "again": again}
                        )

    def test_reject_synthetic_replies_even_if_unpinned(self):
        row = self.rows["crash_hidden"]
        tables = [
            (
                s["edit"][1]["at"] // 1000,
                {k: v[1]["total"] for k, v in s["carts"].items()},
            )
            for s in row["steps"]
        ]
        visit = row["steps"][-1]["visit"]

        def replay(data):
            return audit.evidence(
                data,
                row["case"],
                row["order"],
                tables,
                0,
                dict.fromkeys(audit.ARMS, 0),
                {k: Counter() for k in audit.ARMS},
            )

        replay(visit)
        for path, value in (
            (("paths", 0, 1, "status"), "lost"),
            (("paths", 0, 1, "responses"), {"run_ab": {"status": "stored"}}),
            (("paths", 1, 1, "responses", "run_ab", "status"), "stored"),
            (("paths", 1, 1, "responses", "legacy_run_ab", "status"), "review"),
            (("readers", "run_a", 1, "ticket", "over_at"), tables[0][0]),
            (
                ("readers", "legacy_run_ab", 1, "ticket"),
                visit["readers"]["run_ab"][1]["ticket"],
            ),
            (("readers", "run_ab", 1, "again", "status"), "review"),
            (
                ("readers", "json_ab", 1, "ticket"),
                visit["readers"]["run_ab"][1]["ticket"],
            ),
            (("public", 1, "run"), visit["public"][1]["run"] + " "),
        ):
            changed = deepcopy(visit)
            obj = changed
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                replay(changed)

    def test_reject_incorrect_consent_and_pixels(self):
        visit = self.rows["direct"]["steps"][-1]["visit"]
        with patch.dict(visit, consent=False), self.assertRaises(ValueError):
            audit.grade(self.doc)
        samples = self.rows["direct"]["screens"]["html_a"]["samples"]
        i = next(
            j
            for j, (_, label, _) in enumerate(samples)
            if label == audit.SKU + "=99000"
        )
        saved = samples[i + 1][1]
        try:
            samples[i + 1][1] = audit.SKU + "=98000"
            with self.assertRaises(ValueError):
                audit.grade(self.doc)
        finally:
            samples[i + 1][1] = saved
