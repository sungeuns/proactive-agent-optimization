import math
import unittest
from dataclasses import replace

from optional import catch_renew_vacancy as v


class Vacancy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = v.read()
        cls.original = v.base.read()
        cls.lanes = v.actual(cls.original)

    def test_frozen_replay_and_strict_integer_types(self):
        v.audit(self.doc)
        forged = {**self.doc, "plan": self.doc["source"]}
        with self.assertRaises(ValueError):
            v.audit(forged)

    def test_original_and_strong_baselines(self):
        for new, old, mask in [
            ("events", "integrated", 255),
            ("events", "timer", 0),
            ("poll1", "poll1", 15),
            ("poll2", "poll2", 15),
            ("all2", "hybrid2", 0),
            ("all3", "hybrid3", 0),
            ("all6", "hybrid6", 0),
        ]:
            for phase, prior in enumerate(self.original["policies"][old]):
                table = v.variants(self.lanes, new, phase, "instant")
                now = v.evaluate(table, new, mask, True)
                self.assertEqual(now["counts"], prior["counts"] | {"logs": 0})
                for name, (t, label, reads) in now["sku"].items():
                    self.assertEqual(prior["labels"][name], label)
                    self.assertEqual(prior["picks"].get(name, [None])[0], t)
                    self.assertEqual(
                        sum(row[1] == name for row in prior["reads"]), reads
                    )

    def test_coverage_cost_and_denominators(self):
        for mode in v.MODES:
            for count, group in enumerate(self.doc["replay"][mode]):
                for rule, cell in group.items():
                    s = cell["sum"]
                    n = math.comb(8, count) * max(1, v.RULES[rule][0])
                    self.assertEqual(cell["runs"], n)
                    self.assertEqual(sum(s[k] for k in v.LABELS), 8 * n)
                    self.assertEqual(s["blocked"], 0)
                    self.assertEqual(s["closed"], n)
                    self.assertEqual(s["tries"], s["timely"] + s["late"])
                    self.assertLessEqual(s["wakes"], s["checks"] + s["logs"])
                    self.assertLessEqual(s["logs"], s["wakes"])
                    self.assertLessEqual(s["wakes"], 84 * n)
                for rule in ("both2", "poll2", "all2"):
                    self.assertEqual(group[rule]["min_timely"], 7)
        lost = self.doc["replay"]["lost"][4]
        self.assertEqual(
            [lost[k]["full"] for k in ("log2", "gap2", "wrong2", "both2")],
            [10, 0, 52, 140],
        )
        self.assertEqual(lost["both2"]["sum"]["checks"], 14245)
        self.assertEqual(lost["both2"]["sum"]["logs"], 42 * 140)
        self.assertEqual(lost["poll2"]["sum"]["checks"], 193 * 140)

    def test_per_configuration_break_even_sensitivity(self):
        # Compare the SAME phase and mask. Equal aggregate reach alone does
        # not guarantee a lower total bill in every configuration.
        savings = []
        for phase in (0, 1):
            baseline = self.original["policies"]["poll2"][phase]["counts"]["checks"]
            for mask in range(256):
                if mask.bit_count() != 4:
                    continue
                checks = logs = 0
                names = ""
                for i, lane in enumerate(self.lanes):
                    covered = bool(mask & (1 << i))
                    if covered:
                        names += v.base.KEYS[i]
                    pick, r, h = v.select(
                        lane, "both2", phase, "lost", covered, covered
                    )
                    self.assertIn(v.score(lane, pick), ("timely", "closed"))
                    checks += r.bit_count()
                    logs |= h
                self.assertEqual(logs.bit_count(), 42)
                savings.append((baseline - checks, names, phase))
        self.assertEqual(min(savings), (37, "ABCH", 0))
        self.assertEqual(max(savings), (147, "DEFG", 1))
        for fee, counts in [(1, (138, 0, 2)), (2, (92, 2, 46))]:
            changes = [d - 42 * fee for d, _, _ in savings]
            self.assertEqual(
                (
                    sum(n > 0 for n in changes),
                    changes.count(0),
                    sum(n < 0 for n in changes),
                ),
                counts,
            )

    def test_omitted_record_and_omitted_push_are_different(self):
        h = self.lanes[-1]
        self.assertEqual(v.signals(h, "log2", 1, "lost", False), {})
        self.assertEqual(v.signals(h, "log2", 1, "lost", True), {33: {32}})
        self.assertEqual(v.select(h, "log2", 1, "lost", False, False)[0], None)
        self.assertEqual(v.select(h, "both2", 1, "lost", False, False)[0], 33)
        self.assertEqual(v.select(h, "wrong2", 1, "lost", False, True)[0], None)
        for j in range(8):
            self.assertEqual(v.index(1 << j, j, "wrong2"), 3)
            self.assertEqual(v.index(1 << j, (j + 1) % 8, "wrong2"), 2)

    def test_reordering_dedup_and_race(self):
        a, _, c, *_, h = self.lanes
        self.assertEqual(
            v.signals(c, "events", 0, "mixed", True),
            {29: {29}, 30: {29}, 34: {18}, 35: {18}},
        )
        self.assertEqual(
            v.select(c, "events", 0, "instant", True, True)[:2],
            (29, (1 << 18) | (1 << 29)),
        )
        self.assertEqual(
            v.select(c, "events", 0, "mixed", True, True)[:2], (29, 1 << 29)
        )
        self.assertEqual(
            v.select(h, "events", 0, "mixed", True, True)[:2], (None, 1 << 35)
        )
        self.assertEqual(v.select(a, "events", 0, "lag", True, True)[0], 10)
        self.assertEqual(v.score(a, 10), "late")
        # Cart verdicts cannot affect which inventory checks the policy makes.
        forged = replace(a, truth=(False,) * 85)
        decision = v.select(a, "both2", 0, "lost", True, True)
        self.assertEqual(v.select(forged, "both2", 0, "lost", True, True), decision)
        self.assertEqual(v.score(forged, decision[0]), "blocked")

    def test_recovery_charged_once_even_without_any_records(self):
        g = self.lanes[6]
        no_events = (g,) * 8
        table = v.variants(no_events, "both2", 0, "lost")
        self.assertEqual(v.evaluate(table, "both2", 255)["logs"], 42)
        self.assertEqual(v.evaluate(table, "both2", 255)["checks"], 0)
        self.assertEqual(v.evaluate(table, "both2", 0)["checks"], 42 * 8)
        self.assertEqual(v.evaluate(table, "both2", 0)["wakes"], 42)

    def test_one_tick_counterexample_and_separate_sensitivity(self):
        for i in range(32):
            fixture = v.generated(i)
            self.assertEqual(sum(any(lane.truth) for lane in fixture), 7)
            self.assertEqual(sum(len(lane.events) for lane in fixture), 6)
            for lane in fixture:
                self.assertFalse(lane.truth[0])
                self.assertEqual(tuple(view[0] for view in lane.views), lane.truth)
                for t, (_, expiry) in enumerate(lane.views):
                    self.assertTrue(expiry is None or expiry > t)
        for width, group in enumerate(self.doc["by_width"], 1):
            for name in ("poll2", "both2"):
                self.assertEqual(
                    group[name]["runs"], group[name]["full"] * (2 if width == 1 else 1)
                )
            self.assertEqual(group["both1"]["full"], group["both1"]["runs"])
        self.assertEqual(self.doc["posthoc"], ["both1"])
        self.assertEqual(self.doc["stress"]["both2"]["full"], 4130)
        self.assertEqual(self.doc["stress"]["both1"]["full"], 2240)
