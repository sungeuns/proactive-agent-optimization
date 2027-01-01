"""Unprivileged tests. Do not launch a desktop, notification worker, or broker."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_overlap as study

lab = study.lab
NAMES = ("blank", "A", "A1", "A2", "B", "wrongA", "wrongB")
MAP = {str(i) * 64: k for i, k in enumerate(NAMES)}


def record(*changes):
    frames = []
    for t in range(-50, 3051, 50):
        k = max([(-50, "blank"), *((at, v) for at, v in changes if at <= t)])[1]
        h = str(NAMES.index(k)) * 64
        if not frames or frames[-1][0] != h:
            frames.append([h, []])
        frames[-1][1].append(t)
    return {"frames": frames}


class Thresholds(unittest.TestCase):
    def test_styles_do_not_break_consecutive_observations(self):
        r = record((100, "A"), (300, "A1"), (500, "A2"), (750, "B"), (1500, "blank"))
        d = study.pixels(r, MAP, "styles")
        self.assertEqual((d["a_segments"], d["a_span"], d["b_span"]), (1, 600, 700))
        self.assertTrue(d["one_each"])

    def test_same_late_pixels_require_episode_evidence(self):
        r = record(
            (100, "A"), (800, "B"), (1550, "blank"), (1850, "A"), (2600, "blank")
        )
        replay = study.pixels(r, MAP, "late")
        renew = study.pixels(r, MAP, "renew")
        self.assertTrue(replay["repeat"])
        self.assertFalse(replay["one_each"])
        self.assertFalse(renew["repeat"])
        self.assertTrue(renew["one_each"] and renew["renew_ok"])

    def test_masks_and_late_pricing_are_not_successes(self):
        r = record((100, "A"), (800, "B"), (1550, "blank"))
        for h in ("6" * 64, "8" * 64, "read-gap"):
            tampered = deepcopy(r)
            tampered["frames"][1][0] = h
            d = study.pixels(tampered, MAP, "same")
            self.assertTrue(d["invalid"])
            self.assertFalse(d["b_ok"] or d["one_each"])
        r = record((100, "A"), (800, "B"), (2150, "blank"))
        d = study.pixels(r, MAP, "same")
        self.assertTrue(d["b_ok"] and d["late"])
        self.assertFalse(d["one_each"])

    def test_incomplete_span(self):
        for endpoint, expected in ((1300, False), (1350, True)):
            r = record((100, "A"), (800, "B"), (endpoint, "blank"))
            d = study.pixels(r, MAP, "same")
            self.assertEqual(d["b_ok"], expected)
            self.assertEqual(d["b_short"], not expected)
        r["frames"][2][1].pop(3)
        self.assertTrue(study.pixels(r, MAP, "same")["invalid"])


class Stored(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.results = study.verify()

    def test_assignment(self):
        self.assertEqual(self.results["overall"]["trials"], 392)
        self.assertEqual(self.results["overall"]["processes"], 1736)
        for p in lab.POLICIES:
            self.assertEqual(self.results["by_policy"][p]["trials"], 56)
            for s in lab.SCENES:
                self.assertEqual(self.results["by_scene"][s][p]["trials"], 7)

    def test_queue_occupancy_before_b(self):
        duplicate = 0
        actual = 0
        for block in self.doc["blocks"]:
            for row in block["rows"]:
                t, _paused, shown, waiting, done = row["queue"][1]
                self.assertTrue(275 <= t <= done < 350)
                duplicate += shown + waiting > 1
                actual += sum(len(ts) for _, ts in row["frames"])
        self.assertEqual(self.results["overall"]["overlap"], duplicate)
        self.assertEqual(self.results["overall"]["n"], actual)

    def test_detect_mutated_agent_and_claim(self):
        for policy, mode in (
            ("auto", "pid"),
            ("tag", "tag"),
            ("relay", "delegate"),
            ("episode", "order"),
            ("claim", "winner"),
            ("fixed", "late"),
        ):
            r = deepcopy(self.doc["blocks"][0]["rows"][lab.POLICIES.index(policy)])
            actors = r["actors"]
            logs = actors[0][-1]
            if mode == "pid":
                actors[1][1] = actors[0][1]
            elif mode == "tag":
                logs[1][-1] = "other"
            elif mode == "delegate":
                actors[-1][-1][1][5] = "Other"
            elif mode == "order":
                actors[-1][-1].reverse()
            elif mode == "winner":
                r["won"].clear()
            else:
                logs[-1][1] = 110
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                study.audit_processes(r, "same")

    def test_source_and_identity(self):
        for field in ("config", "pins", "rotation"):
            doc = deepcopy(self.doc)
            if field == "rotation":
                doc["blocks"][0]["rotation"] = 3
            else:
                doc[field] = None
            with self.assertRaises(ValueError):
                study.audit(doc)

    def test_queue_time_and_state(self):
        r = deepcopy(self.doc["blocks"][0]["rows"][0])
        r["queue"][1][4] = 350
        with self.assertRaises(ValueError):
            study.audit_queue(r, "same")
        r = deepcopy(self.doc["blocks"][3]["rows"][0])
        r["queue"][1][1] = 0
        with self.assertRaises(ValueError):
            study.audit_queue(r, "paused")

    def test_separate_calibration_preserves_every_original_observation(self):
        original = {k: v for k, v in self.doc.items() if k != "supplement"}
        packed = (
            json.dumps(original, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        self.assertEqual(study.sha(packed), study.TRIAL_SHA)
        before = study.audit(original)
        self.assertEqual(before["overall"]["unknown"], 18800)
        self.assertEqual(before["overall"]["invalid"], 357)
        self.assertEqual(before["overall"]["overlap"], 91)
        self.assertEqual(len(study.calibration(self.doc)), 25)
        after = self.results["overall"]
        self.assertEqual(
            (after["n"], after["unknown"], after["invalid"]), (79751, 29, 28)
        )
        self.assertEqual(after["gap"][1], 66)
        self.assertEqual(after["early"] + after["late"] + after["wrong"], 0)

    def test_disagreeing_control_frames_cannot_resolve_a_trial(self):
        for field in ("digest", "depth", "fingerprint"):
            d = deepcopy(self.doc)
            supplement = d["supplement"]
            row = supplement["sets"][1]["controls"][3]
            if field == "digest":
                supplement["trial_sha"] = "f" * 64
            elif field == "depth":
                row[1][2] = 0
            else:
                row[2] = "f" * 64
            with self.assertRaises(ValueError):
                study.calibration(d)

    def test_different_apps_block_b_despite_one_continuous_price(self):
        apps = self.results["by_scene"]["apps"]
        self.assertEqual(apps["tag"]["queued"], [3, 3])
        self.assertEqual(apps["tag"]["b_ok"], 0)
        self.assertEqual(apps["tag"]["hidden"], 6)
        self.assertEqual(apps["tag"]["invalid"], 1)
        self.assertEqual(apps["tag"]["b_missing"], 6)
        self.assertEqual(apps["episode"]["queued"], [1, 1])
        self.assertEqual(apps["episode"]["b_ok"], 7)
        same = self.results["by_scene"]["same"]
        self.assertEqual(same["tag"]["queued"], [1, 1])
        self.assertEqual(same["tag"]["a_ids"], 21)
        self.assertEqual(self.results["by_scene"]["styles"]["auto"]["queued"], [3, 3])
        self.assertEqual(self.results["by_scene"]["styles"]["tag"]["queued"], [1, 1])

    def test_scope_and_failure_do_not_have_a_single_winner(self):
        arms = self.results["by_scene"]
        self.assertEqual(arms["late"]["relay"]["repeat"], 7)
        self.assertEqual(arms["late"]["episode"]["repeat"], 0)
        self.assertEqual(arms["renew"]["sku"]["renew_missing"], 7)
        self.assertEqual(arms["renew"]["claim"]["renew_ok"], 7)
        self.assertEqual(arms["abandon"]["claim"]["a_missing"], 7)
        self.assertEqual(arms["abandon"]["episode"]["perfect"], 7)
        self.assertEqual(arms["outage"]["episode"]["a_missing"], 7)
        self.assertEqual(arms["outage"]["episode"]["b_missing"], 7)
        self.assertEqual(arms["outage"]["claim"]["perfect"], 6)

    def test_none_of_the_81_fully_classified_overlaps_met_b(self):
        mapping = study.calibration(self.doc)
        metrics = [
            study.audit_row(r, mapping, b["scene"])
            for b in self.doc["blocks"]
            for r in b["rows"]
            if sum(r["queue"][1][2:4]) > 1
        ]
        self.assertEqual(len(metrics), 91)
        self.assertEqual(sum(r["invalid"] for r in metrics), 10)
        self.assertEqual(sum(r["hidden"] for r in metrics), 68)
        self.assertEqual(sum(r["b_short"] for r in metrics), 38)
        self.assertEqual(sum(r["b_missing"] for r in metrics), 43)
        self.assertFalse(any(r["b_ok"] for r in metrics))

    def test_unclassified_visual_cannot_erase_confirmed_queue_collision(self):
        for key, lower, upper in [
            ("auto", 4, 7),
            ("episode", 47, 49),
            ("claim", 46, 49),
        ]:
            arm = self.results["by_policy"][key]
            self.assertEqual(arm["perfect"], lower)
            self.assertEqual(arm["perfect_upper"], upper)
            self.assertLessEqual(upper, lower + arm["invalid"])
