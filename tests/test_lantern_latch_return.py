"""Cross-check replay identities, immutable deadlines and independent displays."""

import unittest
from copy import deepcopy
from itertools import product

from optional import lantern_latch_return_trial as trial


class Reopened(unittest.TestCase):
    def test_only_observed_totals_are_in_ordinary_html(self):
        # Two price series ending at the same price cannot be distinguished
        # by a user of a current-only response, irrespective of serialization.
        make = trial.lab.payload

        def steps(values):
            return [
                {
                    "full": [
                        None,
                        [
                            {
                                "state": trial.state(trial.store.frame(single=value)),
                                "seq": seq,
                            }
                        ],
                    ]
                }
                for seq, value in enumerate(values, 1)
            ]

        constant = make(steps((4000, 4000, 4000)))
        returned = make(steps((4000, 5001, 4000)))
        for arm in trial.ARMS:
            self.assertEqual(constant[arm] == returned[arm], arm.endswith("_now"))
        visible = returned["html_now"]
        self.assertIn("99,000원".encode(), visible)
        self.assertNotIn(b"100,001", visible)
        for malformed in (visible + b"<script>", visible.replace(b"99,000", b"99000")):
            with self.assertRaises(ValueError):
                trial.lab.normalize("html_now", malformed)

    def test_episode_on_both_sides_and_equal_to_budget(self):
        for path in product((99999, 100000, 100001), repeat=6):
            # Earliest observation in the final uninterrupted in-budget run.
            j = len(path)
            while j and path[j - 1] <= trial.CAP:
                j -= 1
            expected = 11 + j if 0 < j < len(path) else None
            self.assertEqual(trial.episode(path, 11), expected)

    def test_replay_denominators_and_receipts(self):
        doc = trial.read()
        report = trial.verify(doc)
        self.assertEqual(
            (report["cases"], report["states"], report["controls"]), (12, 36, 288)
        )
        self.assertEqual(report["children"], 156)
        self.assertEqual(report["eligible"], 7)
        checks = report["verified"]
        self.assertEqual(checks["recovered_pending"], 8)
        self.assertEqual(checks["empty_replay"], 48)
        self.assertEqual(checks["withdrawn_silent"], 4)
        self.assertEqual(checks["expired_silent"], 4)
        self.assertEqual(
            checks["empty_second_take"],
            sum(r["displayed"] for r in report["decisions"].values()),
        )
        for arm in trial.ARMS:
            scores = report["decisions"][arm]
            self.assertEqual(scores["silent"], 5)
            self.assertEqual(scores["missed"] + scores["displayed"], 7)
            self.assertEqual(
                report["public_bytes"][arm],
                sum(r["requests"][arm][4] for r in doc["rows"]),
            )
            if scores["displayed"]:
                _, visible, cleared = report["screen_ms"][arm]
                self.assertGreaterEqual(visible[0], 500)
                self.assertGreater(cleared[0], 0)

    def test_reject_forged_transport_process_permission_and_display(self):
        doc = trial.read()
        row = doc["rows"][0]
        arm = "html_history"
        output = row["sync"][arm][1]
        frame = row["display"]["arms"][arm]["samples"]

        def corrupt(key, value):
            altered = deepcopy(row)
            current = altered
            for name in key[:-1]:
                current = current[name]
            current[key[-1]] = value
            doc["rows"][0] = altered
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.verify(doc)

        corrupt(("requests", arm, 5), "bad")
        corrupt(("requests", arm, 6), "application/json")
        corrupt(("init", arm, 1, "input", "cap"), trial.CAP - 1)
        corrupt(("init", arm, 1, "inbox_input", "watches", 0, "code"), "00000")
        corrupt(("sync", arm, 1, "pid"), row["init"][arm][1]["pid"])
        corrupt(("sync", arm, 1, "body_sha256"), "0" * 64)
        corrupt(("sync", arm, 1, "result", "may_display"), True)
        corrupt(("retry", arm, 1, "result", "pending"), None)
        corrupt(("replay", arm, 1, "result", "pending"), output["result"]["pending"])
        corrupt(("ack", arm, 1, "seq"), 1)
        corrupt(("lookup", arm), 1)
        corrupt(("issued", 1, "expires"), row["issued"][1]["expires"] + 1)
        corrupt(("again", arm, 1, "ready"), row["host"][arm][1]["ready"])
        corrupt(
            ("display", "arms", arm, "samples"), [[a, "blank", b] for a, _, b in frame]
        )
        corrupt(("display", "arms", arm, "sent"), row["issued"][1]["expires"])

    def test_hold_expiry_withdrawal_and_reopened_episode(self):
        doc = trial.read()
        index = {r["case"]: i for i, r in enumerate(doc["rows"])}
        arm = "json_history"
        for case in ("expired", "withdraw"):
            altered = deepcopy(doc)
            row = altered["rows"][index[case]]
            row["display"]["arms"][arm]["samples"][0][1] = "99000"
            with self.subTest(case=case), self.assertRaises(ValueError):
                trial.verify(altered)
        row = doc["rows"][index["second"]]
        row["lookup"][arm] = row["steps"][1]["full"][1][0]["seq"]
        with self.assertRaises(ValueError):
            trial.verify(doc)
