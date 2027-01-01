"""Keep archived results separate and verify the release, clocks and read counts."""

import json
import unittest
import zipfile
from io import BytesIO

from optional import lantern_latch_pulse_assistant_kit as kit
from optional import lantern_latch_pulse_confirm_clock as clock
from optional import lantern_latch_pulse_confirm_trial as trial


class Evidence(unittest.TestCase):
    def evidence(self, suffix, digest):
        raw = (trial.q.BASE / (trial.STEM + "-" + suffix + ".json")).read_bytes()
        self.assertEqual(trial.q.digest(raw), digest)
        return json.loads(raw)

    def test_only_the_gated_release_is_shipped(self):
        blob = kit.build()
        self.assertEqual(trial.q.digest(blob), trial.SHA)
        self.assertNotEqual(blob, kit.baseline())
        with zipfile.ZipFile(BytesIO(blob)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                archive.read("__main__.py"),
                b"from tools.lantern_latch_pulse_confirm import main\nmain()\n",
            )
            self.assertEqual(archive.read("START.ko.md"), kit.GUIDE.read_bytes())
            self.assertIn("0.2.0", kit.GUIDE.read_text())
            self.assertFalse(any(k.endswith(".zip") for k in archive.namelist()))

    def test_same_requests_across_wire_protocols(self):
        doc = trial.read()
        self.assertEqual(doc["zip"], trial.SHA)
        self.assertEqual(doc["native"], trial.native.PIN)
        self.assertEqual(doc["baseline"], trial.trial.REVISED_ZIP)
        self.assertEqual(doc["plan"], trial.q.digest(trial.PLAN.read_bytes()))
        self.assertEqual(doc["proposals"], len(trial.proposals()))
        rows = doc["protocols"][trial.a.MODERN]
        self.assertEqual(rows, doc["protocols"][trial.a.LEGACY])
        self.assertEqual(rows["approve"]["connections"], 58)
        self.assertEqual(rows["before"]["unrelated"], 11)
        self.assertEqual(rows["reject"]["connections"], 0)
        self.assertEqual(rows["one_error"]["unrelated"], 1)
        self.assertEqual(rows["ideal"]["intended"], 18)
        for mode in trial.POLICIES:
            group = rows[mode]
            self.assertEqual(
                group["connections"], 2 * (group["intended"] + group["unrelated"])
            )
            self.assertEqual(group["forms"], group["replays"])

    def test_rate_is_a_sensitivity_calculation(self):
        self.assertAlmostEqual(trial.interruptions(1 / 6), 29 / 18)
        self.assertAlmostEqual(trial.interruptions(1 / 100), 13.1)
        self.assertEqual(trial.interruptions(1), 1.0)
        for val in (0, -1, 1.1):
            with self.assertRaises(ValueError):
                trial.interruptions(val)

    def test_discovery_does_not_claim_an_actual_call(self):
        client = self.evidence(
            "claude", "a2035d64b8c710227b39c86c2dd0488491dc4ca86cbcb928ca114207c8865861"
        )
        self.assertEqual(client["model_turns"], 0)
        self.assertEqual(client["sha256"], trial.SHA)
        self.assertEqual([r["action"] for r in client["checks"]], ["list", "get"])
        for row in client["checks"]:
            self.assertTrue(row["connected"])
            discover, listing, answer = row["events"]
            self.assertEqual(discover["method"], "server/discover")
            self.assertTrue(discover["form"])
            self.assertEqual(listing, {"method": "tools/list"})
            self.assertEqual(answer, {"tools": 1, "read_only": True})

    def test_client_provenance_and_clock_invariants(self):
        run = self.evidence(
            "host", "ebbc8099d25d9bd21c020dbee07c3cc125681a60f556168bd61c4cbea1099ab3"
        )
        self.assertEqual(run["sha256"], trial.SHA)
        self.assertEqual(
            (run["model_turns"], run["requests"], run["resolved"]), (0, 11, 11)
        )
        self.assertEqual(
            [x["case"] for x in run["sample"] + run["device"] if x["returned"]],
            ["duplicate", "fresh", "control"],
        )
        client = self.evidence(
            "client", "4f6a97d9543a89b52a369236c845231d8c8d351ced20c3e823629e150bcf04b7"
        )
        self.assertEqual(client["sha256"], trial.SHA)
        self.assertEqual(
            [
                sum(s[k] for s in client["sessions"])
                for k in ("allowed", "refused", "malformed", "forms")
            ],
            [27, 36, 9, 57],
        )
        traces = self.evidence(
            "clock", "06a991c71c0dc4e8d42e2c6016e423847c7daf85527121ee00fd9ea8d0529d2b"
        )
        self.assertEqual(traces["sha256"]["Assistant"], trial.SHA)
        self.assertEqual(traces["sha256"]["Changes"], trial.q.digest(kit.base.build()))
        clock.validate(traces)
        for key in ("late_denied", "pending_preserved", "preapproval_files"):
            row = traces["cases"]["modern_partial"]
            row[key] = 1 - row[key]
            with self.assertRaises(ValueError):
                clock.validate(traces)
            row[key] = 1 - row[key]
