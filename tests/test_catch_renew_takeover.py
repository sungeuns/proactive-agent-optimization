"""No GUI or outside state. Verify the recorded schedule, process logs and pixels."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_takeover as study

lab = study.lab
BLANK, A, B, WRONG = [f"{i:064x}" for i in range(4)]
LABELS = {BLANK: "blank", A: "A", B: "B", WRONG: "wrongA"}


def screen(*changes):
    frames = []
    for tick in range(-50, 3051, 50):
        h = max([(-50, BLANK), *((t, name) for t, name in changes if t <= tick)])[1]
        if not frames or frames[-1][0] != h:
            frames.append([h, []])
        frames[-1][1].append(tick)
    return {"frames": frames, "unstable": []}


class Rules(unittest.TestCase):
    def test_recover_only_before_arming(self):
        for stage in ("claim", "ready", "owned", "armed", "sent"):
            candidate = [["A", stage, 2, 1, 190, 0, 0]]
            for policy in ("ready", "hold", "retry"):
                self.assertFalse(study.choose(candidate, policy, 3, 269))
                expect = (
                    stage == "ready"
                    or policy != "ready"
                    and (
                        stage in ("claim", "owned")
                        or policy == "retry"
                        and stage == "armed"
                    )
                )
                self.assertEqual(bool(study.choose(candidate, policy, 3, 270)), expect)

    def test_priority_and_absolute_cutoff(self):
        state = [["A", "owned", 2, 1, 160, 0, 0], ["B", "ready", 1, 0, 350, 0, 0]]
        self.assertEqual(study.choose(state, "hold", 3, 1100), [["A", 2], ["B", 1]])
        self.assertEqual(study.choose(state, "first", 3, 1100), [["B", 1], ["A", 2]])
        self.assertEqual(study.choose(state, "first", 3, 1960), [["A", 2]])
        self.assertFalse(study.choose(state, "first", 3, 2680))

    def test_repeat_late_and_disjoint_short_prices(self):
        good = screen((100, A), (800, B), (1400, BLANK))
        self.assertTrue(study.pixels(good, LABELS, "normal")["screen"])
        for changes in (
            ((100, A), (800, B), (1400, A), (2200, BLANK)),
            ((100, A), (800, B), (2150, BLANK)),
            ((100, A), (800, B), (1200, BLANK), (1400, B), (1750, BLANK)),
            ((100, A), (800, B), (1400, WRONG), (1700, BLANK)),
        ):
            self.assertFalse(study.pixels(screen(*changes), LABELS, "normal")["screen"])

    def test_confirmed_fast_reread_or_hold(self):
        sample = screen((100, A), (800, B), (1400, BLANK))
        sample["unstable"] = [
            [[[794, 795, "f" * 64], [796, 797, B], [799, 800, B]], True]
        ]
        self.assertTrue(study.pixels(sample, LABELS, "normal")["screen"])
        for first, second in ((789, B), (794, A)):
            damaged = deepcopy(sample)
            damaged["unstable"][0][0][0][0] = first
            damaged["unstable"][0][0][1][2] = second
            with self.assertRaises(ValueError):
                study.pixels(damaged, LABELS, "normal")


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.data = study.verify()

    def row(self, scene, policy):
        b = self.doc["blocks"][lab.SCENES.index(scene)]
        return deepcopy(b["rows"][lab.POLICIES.index(policy)])

    def test_known_assignment(self):
        self.assertEqual(self.data["overall"]["trials"], 432)
        for group in self.data["by_scene"].values():
            self.assertEqual([t["trials"] for t in group.values()], [6] * 6)

    def test_refuse_corrupted_process_evidence(self):
        for key in ("snap", "deadline", "intent", "closed", "epoch", "status"):
            row = self.row("owner", "first")
            winner = next(
                a
                for a in row["actors"][3:]
                if any(e[0] == "notify" and e[3] == "A" for e in a[3])
            )
            if key == "snap":
                winner[3][0][4][0][1] = "armed"
            elif key == "deadline":
                next(e for a in row["actors"] for e in a[3] if e[0] == "close")[1] = 25
            elif key == "intent":
                next(e for e in winner[3] if e[0] == "arm")[-1] = 0
            elif key == "closed":
                row["final"][0][-1] = 0
            elif key == "epoch":
                row["history"][2][4] = 42
            else:
                row["actors"][2][2] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.process(row, "owner")

    def records(self, scene, policy):
        rows = [
            next(r for r in block["rows"] if r["policy"] == policy)
            for block in self.doc["blocks"]
            if block["scene"] == scene
        ]
        self.assertEqual(len(rows), 6)
        return rows

    def test_receivers_cannot_see_lost_response(self):
        for scene in ("before_late", "after_late"):
            for r in self.records(scene, "hold"):
                for actor in r["actors"][3:]:
                    a = actor[3][0][4][0]
                    # Exclude the last-write timestamp. The two events share one ledger state.
                    self.assertEqual(a[:4] + a[5:], ["A", "armed", 2, 1, 0, 0])
                self.assertEqual(
                    any(e[0] == "notify" for e in r["actors"][2][3]),
                    scene == "after_late",
                )
            arm = self.data["by_scene"][scene]["hold"]
            self.assertEqual(arm["a_missing"], 6 if scene == "before_late" else 0)

    def test_second_dispatcher_does_not_split_the_batch(self):
        for policy, order in (("hold", ["A", "B"]), ("first", ["B", "A"])):
            for r in self.records("delayed", policy):
                visits = [actor[3][0][5] for actor in r["actors"][3:]]
                self.assertEqual(sorted(map(len, visits)), [0, 2])
                self.assertEqual([k for batch in visits for k, _ in batch], order)
            metrics = self.data["by_scene"]["delayed"][policy]
            self.assertGreaterEqual(metrics["a_span"][0], 500)
            self.assertEqual(metrics["b_ok"], 0 if policy == "hold" else 6)

    def test_before_call_reassignment(self):
        for scene in ("claim", "owner"):
            for policy, expected in zip(lab.POLICIES, [0, 0, 6, 6, 6, 6], strict=True):
                self.assertEqual(
                    self.data["by_scene"][scene][policy]["success"], expected
                )

    def test_old_owner_can_outlive_its_last_check(self):
        scenes = self.data["by_scene"]
        self.assertEqual(scenes["stopped"]["retry"]["cas_lost"], 6)
        self.assertEqual(scenes["stopped"]["retry"]["duplicate"], 0)
        self.assertEqual(scenes["stopped"]["blind"]["duplicate"], 6)
        self.assertEqual(scenes["armed_stop"]["retry"]["duplicate"], 6)
        self.assertEqual(scenes["armed_stop"]["hold"]["duplicate"], 0)

    def test_deduplication_can_hide_second_dispatch(self):
        scenes = self.data["by_scene"]
        for scene in ("after", "after_late"):
            arm = scenes[scene]["retry"]
            self.assertEqual(arm["duplicate"], 6)
            self.assertEqual(arm["success"], 0)
            self.assertEqual(arm["hidden"], 6 if scene == "after" else 0)
            self.assertEqual(arm["a_repeat"], 6 if scene == "after_late" else 0)

    def test_pending_id_required_to_cancel(self):
        for scene in ("queue_lost", "queue_saved"):
            group = self.data["by_scene"][scene]
            self.assertEqual(group["single"]["a_late"], 6)
            self.assertEqual(group["hold"]["a_late"], 6 if scene == "queue_lost" else 0)
            self.assertEqual(group["hold"]["screen"], 0)

    def test_uncertain_frames_excluded(self):
        m = self.data["overall"]
        self.assertEqual(
            (m["first_uncertain"], m["unresolved"], m["invalid"]), (12, 3, 3)
        )
        self.assertEqual((m["screen"], m["success"], m["untouched"]), (191, 179, 173))

    def test_observed_queue_state_matches_nearby_pixel_counts(self):
        self.assertEqual(
            self.data["queue_diagnostic"],
            {
                "samples": 5328,
                "visible": 1470,
                "matched": 5328,
                "within_20ms": 5321,
                "max_ms": 26,
            },
        )
