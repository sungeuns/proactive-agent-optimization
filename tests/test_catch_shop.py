"""Offline evidence checks for seller-save-based deadlines and one-step repairs."""

import json
import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_shop as audit

run = audit.run
SKU, PEER = audit.SKU, audit.PEER
POLL = {"direct", "lasting", "rebound", "further", "double_loss", "reconnect"}
PAIR = {"direct", "hidden", "short", "lasting"}
EXPECTED = {
    "html": POLL,
    "history": POLL | {"hidden"},
    "frequent": POLL | {"hidden", "short"},
    "on_drop": {"direct", "short", "lasting", "further"},
    "pair": PAIR,
    "repeat": PAIR | {"rebound", "further", "reconnect"},
}


class CatchShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The reference recognizes evidence without running sellers or recipients.
        with (
            patch.object(run, "measure", side_effect=AssertionError),
            patch.object(run.trial.client, "handle", side_effect=AssertionError),
            patch.object(run.trial.client, "publish", side_effect=AssertionError),
            patch.object(run.catch, "candidate", side_effect=AssertionError),
            patch.object(run.catch, "publish", side_effect=AssertionError),
        ):
            cls.doc = audit.read()
            cls.result = audit.grade(cls.doc)
        cls.rows = {r["case"]: r for r in cls.doc["cases"]}

    def test_all_attempts_cover_six_arms_and_four_controls(self):
        self.assertEqual(self.result["carts"], 156)
        self.assertEqual(self.result["panels"], sum(map(len, EXPECTED.values())))
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        self.assertEqual(set(self.result["methods"]), set(EXPECTED))
        for arm, want in EXPECTED.items():
            with self.subTest(arm=arm):
                stats = self.result["methods"][arm]
                self.assertEqual(stats["eligible"], 9)
                self.assertEqual(stats["crossings"], 12)
                self.assertEqual(stats["ticket"], len(want) + 3)
                self.assertEqual(stats["shown"], len(want))
                self.assertEqual(stats["timely"], len(want))
                self.assertLessEqual(stats["gap_ms"], 100)
                self.assertEqual(stats["unwanted"], 0)
                first = 0
                for case, states in self.result["cases"].items():
                    event = states[arm]
                    self.assertEqual(event["timely"], case in want)
                    if case in want:
                        self.assertGreaterEqual(event["ms"], 3000)
                        self.assertGreater(event["margin_ms"], 0)
                        self.assertLessEqual(
                            event["from_edit_ms"] + event["ms"] + event["margin_ms"],
                            5000,
                        )
                        self.assertGreaterEqual(
                            event["from_entry_ms"], event["from_edit_ms"]
                        )
                        if event["tick"] == event["crossing"]:
                            first += 1
                            self.assertEqual(
                                event["from_entry_ms"], event["from_edit_ms"]
                            )
                    else:
                        self.assertIsNone(event["tick"])
                        self.assertEqual(event["ms"], 0)
                        self.assertEqual(
                            event["status"],
                            [
                                "empty",
                                {
                                    "shipping": "cart",
                                    "withdrawn": "withdrawn",
                                    "late": "late",
                                }.get(case, "empty"),
                            ],
                        )
                self.assertEqual(stats["first_tick"], first)
                self.assertEqual(stats["entry_5s"], first)

    def test_two_delivery_windows_with_all_drop_or_replay_schedules(self):
        # Independent clock and cap oracle. These are offline host-adapter tests.
        times = [100, 106, 112]
        for prices in product((98000, 99000, 100000, 101000, 120000), repeat=3):
            for active in product((False, True), repeat=2):
                for repeat in (False, True):
                    seen = -1
                    for tick, online in enumerate(active, 1):
                        tables = [{SKU: p} for p in prices[: tick + 1]]
                        body = run.catch.publish("Coast", tick, tables, repeat).decode()
                        if not online:
                            continue
                        reply = (
                            run.message(body, times[: tick + 1], seen)
                            if body
                            else {"ticket": None, "seen": seen}
                        )
                        winners = [
                            j
                            for j in range(1 if repeat else tick, tick + 1)
                            if j > seen
                            and prices[j - 1] > 100000
                            and max(prices[j : tick + 1]) <= 100000
                        ]
                        if winners:
                            (seen,) = winners
                            self.assertEqual(
                                reply["ticket"],
                                audit.study.result(
                                    "review",
                                    total=prices[tick],
                                    observed=times[tick],
                                    over_at=times[seen - 1],
                                ),
                            )
                        else:
                            self.assertIsNone(reply["ticket"])
                        self.assertEqual(reply["seen"], seen)

    def test_replay_from_recorded_guest_prices_and_saved_devices(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, row in self.rows.items():
                folder = Path(tmp).resolve() / name
                folder.mkdir(mode=0o700)
                cursors = {"pair": -1, "repeat": -1}
                tables = []
                for step in row["steps"]:
                    tables.append(
                        (
                            step["edit"][1]["at"] // 1000,
                            {k: q[1]["total"] for k, q in step["carts"].items()},
                        )
                    )
                    replay = run.visit(
                        folder, name, row["order"], tables, row["users"], cursors
                    )
                    saved = step["visit"]
                    self.assertEqual(replay["public"][1], saved["public"][1])
                    self.assertEqual(replay["readers"].keys(), saved["readers"].keys())
                    for arm, log in replay["readers"].items():
                        self.assertEqual(log[1], saved["readers"][arm][1])
                        if arm not in cursors:
                            self.assertEqual(
                                (folder / (arm + ".db")).stat().st_mode & 0o077, 0
                            )

    def test_repair_uses_the_fresh_price_or_stays_silent(self):
        for name, prices in (
            ("further", [120000, 99000, 98000]),
            ("rebound", [120000, 98000, 99000]),
        ):
            row = self.rows[name]
            lost, second = [step["visit"] for step in row["steps"][1:]]
            self.assertNotIn("repeat", lost["readers"])
            self.assertTrue(lost["public"][1]["repeat"])
            raw = second["public"][1]["repeat"]
            self.assertEqual(json.loads(raw)[3], [[SKU, prices]])
            result = self.result["cases"][name]
            self.assertEqual(result["repeat"]["total"], prices[-1])
            self.assertEqual(result["repeat"]["tick"], 2)
            self.assertEqual(result["repeat"]["crossing"], 1)
            self.assertEqual(result["frequent"]["total"], prices[1])
            self.assertFalse(result["pair"]["timely"])
        self.assertTrue(self.result["cases"]["further"]["on_drop"]["timely"])
        self.assertFalse(self.result["cases"]["hidden"]["on_drop"]["timely"])
        self.assertEqual(
            self.result["cases"]["lasting"]["repeat"]["status"], ["ready", "empty"]
        )
        self.assertFalse(
            self.rows["offline_short"]["steps"][2]["visit"]["public"][1]["repeat"]
        )

    def test_reject_regenerated_data_without_relying_on_file_pin(self):
        step = self.rows["direct"]["steps"][-1]
        view = step["visit"]
        edits = [
            (view["public"][1], "html", view["public"][1]["html"] + " "),
            (view["public"][1], "pair", ""),
            (view["readers"]["repeat"][1], "seen", -1),
            (view["readers"]["history"][1]["repeat"], "status", "review"),
            (view["readers"]["pair"][1]["ticket"], "over_at", 1),
            (view["carts"][SKU][1], "total", 98000),
            (view, "consent", False),
            (view["decisions"]["repeat"], "key", PEER + "=99000"),
            (view, "firm", view["firm"] + 1),
            (self.rows["direct"]["users"]["frequent"], "cap", 99000),
        ]
        for obj, key, replacement in edits:
            with (
                self.subTest(key=key),
                patch.dict(obj, {key: replacement}),
                self.assertRaises(ValueError),
            ):
                audit.grade(self.doc)

    def test_reject_unobserved_pixels_or_price_from_previous_tick(self):
        samples = self.rows["direct"]["screens"]["repeat"]["samples"]
        i = next(
            j for j, (_, label, _) in enumerate(samples) if label == SKU + "=99000"
        )
        for label in (PEER + "=99000", SKU + "=98000", "blank"):
            prior = samples[i + 2][1]
            try:
                samples[i + 2][1] = label
                with self.assertRaises(ValueError):
                    audit.grade(self.doc)
            finally:
                samples[i + 2][1] = prior
        prior = samples[i + 1][2]
        try:
            samples[i + 1][2] = samples[i][0] + 101
            with self.assertRaises(ValueError):
                audit.grade(self.doc)
        finally:
            samples[i + 1][2] = prior
