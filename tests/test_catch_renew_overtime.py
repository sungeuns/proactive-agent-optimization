"""Independent replay of dated observations and synthetic counterexamples."""

import json
import unittest
from collections import Counter
from datetime import date
from unittest.mock import patch

from optional import catch_renew_overtime as study


class Timeline(unittest.TestCase):
    def test_deadline_day_is_not_after(self):
        registered = [0, 0, -1, 2, 0]
        new = [0, 0, -1, 4, 0]
        observed = [registered, new, new]
        days = [0, 2, 3]
        score = study.score(observed, days)
        self.assertEqual(score["window"]["known_on"], 1)
        self.assertEqual(score["window"]["known_before"], 0)
        self.assertEqual(score["prior"]["reads"], 0)
        self.assertEqual(score["first"]["exact"], 1)
        self.assertEqual(study.amendments(observed, days)["longer_on_exact"], 1)
        self.assertEqual(study.score(observed[:2], days[:2])["window"]["censored"], 1)

    def test_calendar_hole_and_no_imputed_deadline(self):
        a = [0, 0, 0, 1, 0]
        b = [0, 0, 0, 15, 0]
        score = study.score([a, b], [0, 8])
        self.assertEqual(score["tomorrow"]["failed"], 1)
        self.assertEqual(score["first"]["exact"], 1)
        self.assertEqual(score["window"]["day_7"], 1)
        self.assertEqual(study.score([a, b], [0, 9])["window"]["exact"], 0)
        for invalid in ([0, 0, 0, None, 0], [0, 0, 0, 1, 0], [0, 0, 0, 3]):
            with self.assertRaises(ValueError):
                study.score([a, invalid], [0, 2])

    def test_early_shortening_and_later_extension(self):
        path = [[0, 0, -1, end, 0] for end in (7, 4, 4, 9)]
        changes = study.amendments(path, [0, 1, 2, 6])
        self.assertEqual(changes["shorter_before_exact"], 1)
        self.assertEqual(changes["unchanged_exact"], 1)
        self.assertEqual(changes["longer_after_exact"], 1)
        self.assertEqual(changes["longer_after_covered_earlier"], 1)

    def test_recovery_can_miss_after_an_inconclusive_second_visit(self):
        initial = [0, 0, 0, 1, 0]
        final = [0, 0, 0, 12, 0]
        for blank in ("branch", "many", "absent"):
            scores = study.score([initial, blank, "absent", final], [0, 2, 3, 4])
            self.assertEqual(scores["retry"]["reads"], 2)
            self.assertEqual(scores["retry"]["exact"], 0)
            self.assertEqual(scores["all"]["exact"], 1)
            self.assertEqual(scores["event"]["summaries"], 3)

    def test_same_price_different_id_and_same_id_different_conditions(self):
        original = [0, 0, -2, 1, 0]
        renewed = [0, 0, -2, 8, 0]
        changed = [0, 0, -2, 8, 2]
        other = [0, 1, 1, 8, 1]
        rows = [original, other, changed, renewed]
        result = study.score(rows, [0, 2, 3, 4])
        self.assertEqual(result["window"]["first_number_changed"], 1)
        self.assertEqual(result["second"]["same_not_exact"], 1)
        self.assertEqual(result["first"]["affordable"], 1)
        self.assertEqual(result["retry"]["exact"], 0)
        self.assertEqual(result["event"]["exact"], 0)
        self.assertEqual(result["all"]["exact"], 1)

    def test_equal_id_different_start_not_automatically_the_same(self):
        path = [[0, 0, 0, 1, 0], [0, 0, 2, 8, 0], [0, 0, 0, 8, 0]]
        result = study.score(path, [0, 2, 3])
        self.assertEqual(result["number"]["exact"], 0)
        self.assertEqual(result["event"]["exact"], 1)
        self.assertEqual(result["same_twice"]["exact"], 1)
        self.assertEqual(result["window"]["first_start_changed"], 1)

    def test_first_lower_price_can_preempt_later_extension(self):
        path = [[1, 0, 0, 1, 0], [0, 1, 2, 8, 1], [1, 0, 0, 8, 0]]
        result = study.score(path, [0, 2, 3])
        self.assertEqual(result["cap"]["exact"], 0)
        self.assertEqual(result["cap"]["first_affordable"], 1)
        self.assertEqual(result["same"]["first_affordable"], 0)
        self.assertEqual(result["same"]["exact"], 1)

    def test_preannounced_does_not_prove_later_availability(self):
        path = [[0, 0, 0, 2, 0], [0, 0, 0, 9, 0], "absent"]
        result = study.score(path, [0, 1, 3])
        self.assertEqual(result["prior"]["reads"], 1)
        self.assertEqual(result["prior"]["prior"], 1)
        self.assertEqual(result["prior"]["exact"], 0)
        self.assertEqual(result["window"]["first_absent"], 1)

    def test_confirmation_ignores_future_terms_when_scheduling(self):
        path = [[0, 0, 0, 1, 0], [0, 0, 0, 8, 1], [0, 0, 0, 8, 0]]
        edited = [path[0], path[2], path[1]]
        for m in study.METHODS:
            self.assertEqual(
                study.schedule(m, path, [0, 2, 3], [1, 2]),
                study.schedule(m, edited, [0, 2, 3], [1, 2]),
            )


class Archive(unittest.TestCase):
    def test_stored_scores(self):
        scored = study.verify()
        self.assertEqual(scored["amendments"]["longer"], 417)
        self.assertEqual(scored["amendments"]["longer_after"], 359)
        self.assertEqual(scored["window"]["exact"], 194)
        self.assertEqual(scored["retry"]["reads"], 66619)
        self.assertEqual(scored["retry"]["exact"], 194)
        self.assertEqual(scored["window"]["known_after"], 189)
        self.assertEqual(scored["span"]["exact"], 180)

    def test_summary_price_thresholds(self):
        scores = json.loads(study.OUT.read_bytes())["scores"]["primary"]

        def cost(key, summary_parts_per_million):
            r = scores[key]
            return r["reads"] * 1_000_000 + r["summaries"] * summary_parts_per_million

        for baseline, ratio, boundary in (
            ("retry", 1, 361422),
            ("retry", 10, 34867),
            ("same", 10, 440),
            ("number", 1, 231884),
        ):
            self.assertLess(cost("event", boundary) * ratio, cost(baseline, boundary))
            self.assertGreater(
                cost("event", boundary + 1) * ratio, cost(baseline, boundary + 1)
            )
            self.assertEqual(scores[baseline]["exact"], scores["event"]["exact"])

    def test_reject_changed_summary(self):
        with patch.object(study, "OUT") as output:
            output.read_bytes.return_value = b"{}"
            with self.assertRaises(ValueError):
                study.verify()

    def test_build_independent_alignment_for_every_block(self):
        # Existing calendar and old classifier, no calls to new study's scorer.
        old = json.loads(study.source.FILE.read_bytes())
        current = json.loads(study.OUT.read_bytes())["scores"]
        manifests = study.source.sources()
        manifests["netiv_dec2"] = manifests["netiv_nov"][3:]
        for name, files in manifests.items():
            rows = old["evidence"][name]
            day = date.fromisoformat(rows["date"])
            offsets = [(date.fromisoformat(m["day"]) - day).days for _, m in files]
            counts = Counter()
            amendments = Counter()
            for path, n in rows["paths"]:
                anchor = path[0]
                previous = {}
                for t, event in enumerate(study.source.classify(path)):
                    if isinstance(path[t], str) or path[t][0] > anchor[0]:
                        continue
                    ident = tuple(path[t][1:3])
                    if event[0] in ("longer", "shorter"):
                        prior = previous[ident]
                        relation = (
                            "before"
                            if offsets[t] < prior[3]
                            else "after"
                            if offsets[t] > prior[3]
                            else "on"
                        )
                        key = f"{event[0]}_{relation}"
                        amendments[key] += n
                        if "correction_only" in event:
                            amendments[key + "_exact"] += n
                    previous[ident] = path[t]
                # Build the 7 days after the first end, then mask by recorded
                # calendar presence. Never fill missing dates with an old price.
                items = dict(zip(offsets, path, strict=True))
                future = [
                    items[d] for d in range(anchor[3] + 1, anchor[3] + 8) if d in items
                ]
                signature = anchor[:3] + anchor[4:]
                good = [
                    isinstance(v, list) and v[:3] + v[4:] == signature for v in future
                ]
                lower = [isinstance(v, list) and v[0] <= anchor[0] for v in future]
                counts["first"] += n * any(good[:1])
                counts["twice"] += n * any(good[:2])
                counts["ever"] += n * any(good)
                counts["affordable"] += n * any(lower)
                counts["wanted"] += n * len(future)
                k = 2 if future and type(future[0]) is str else 1
                counts["retry"] += n * len(future[:k])
                counts["success"] += n * any(good[:k])
            stats = current[name]
            self.assertEqual(
                amendments,
                Counter(
                    {
                        k: v
                        for k, v in stats["amendments"].items()
                        if k.endswith(
                            (
                                "_on",
                                "_before",
                                "_after",
                                "_on_exact",
                                "_before_exact",
                                "_after_exact",
                            )
                        )
                    }
                ),
            )
            for key, label, field in (
                ("first", "first", "exact"),
                ("twice", "twice", "exact"),
                ("ever", "window", "exact"),
                ("affordable", "window", "affordable"),
                ("wanted", "all", "reads"),
                ("retry", "retry", "reads"),
                ("success", "retry", "exact"),
            ):
                self.assertEqual(counts[key], stats.get(label, {}).get(field, 0), name)


if __name__ == "__main__":
    unittest.main()
