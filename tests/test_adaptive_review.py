"""Causality, exact two-probe optimization and replay of frozen comparisons."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import adaptive_review as review
from optional.woo import surprise_trial


class TwoProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prior = review.prior()
        cls.policies = review.fit(cls.prior)
        cls.report = json.loads(review.OUT.read_bytes())

    def test_rule_freeze_precedes_stress(self):
        frozen = review.encode(review.freeze(self.policies))
        self.assertEqual(
            hashlib.sha256(frozen.encode()).hexdigest(),
            "d4b617955440cf0931b77f2b28275fbb2e5bbb0b3eb7eba16f27e75179e5b655",
        )
        self.assertEqual(json.loads(frozen), self.report["frozen"])
        self.assertEqual((len(self.prior), sum(self.prior.values())), (756, 2400000))
        self.assertEqual(self.policies["tuned"], review.Timetable((6, 7), (0, 1)))

    def test_trajectory_counts_equal_optimal_values(self):
        replay = review.score(self.prior, self.policies)
        self.assertEqual(replay, self.report["train"])
        for key, policy in self.policies.items():
            if isinstance(policy, review.Policy):
                r = replay["scores"][key]
                self.assertEqual(
                    (policy.train_hits, policy.train_checks), (r["hits"], r["checks"])
                )
            for tape in self.prior:
                attempts = review.run(tape, policy)
                self.assertLessEqual(len(attempts), 2)
                self.assertEqual(
                    sorted({t for t, _ in attempts}), [t for t, _ in attempts]
                )
                self.assertNotIn(review.HIT, [q for _, q in attempts[:-1]])

    def test_direct_optimum_independent_enumeration(self):
        # No message. Fix first time and one later time per distinct failed price.
        # Sentinel ten is never used for a quote.
        best = (0, 0)
        for first in range(10):
            choices = range(first + 1, 11)
            paid = sum(self.prior.values())
            won = sum(
                n for tape, n in self.prior.items() if tape.totals[first] == review.HIT
            )
            counts = Counter()
            extra = Counter()
            for tape, n in self.prior.items():
                initial = tape.totals[first]
                counts[initial] += n
                for t in range(first + 1, 10):
                    extra[initial, t] += n * (tape.totals[t] == review.HIT)
            for a, b in product(choices, repeat=2):
                hits = won + extra[review.SALE, a] + extra[review.FULL, b]
                checks = (
                    paid
                    + (a < 10) * counts[review.SALE]
                    + (b < 10) * counts[review.FULL]
                )
                best = max(best, (hits, -checks))
        p = self.policies["direct"]
        self.assertEqual(best, (p.train_hits, -p.train_checks))

    def test_identical_message_cannot_resolve_three_tied_windows(self):
        rows = {review.watch(0, 3, lag, 1): 1 for lag in (1, 2, 3)}
        policy = review.learn(cases=rows)
        self.assertEqual((policy.train_hits, policy.train_checks), (2, 5))
        self.assertEqual(
            sum(review.run(case, policy)[-1][1] == review.HIT for case in rows), 2
        )
        never = review.learn(cases={review.watch(0, 3, "never", 1): 1})
        self.assertEqual((never.actions, never.train_checks), (frozenset(), 0))

    def test_future_mail_cannot_change_actions(self):
        for key, rule in self.policies.items():
            if isinstance(rule, review.Policy):
                for t in range(10):
                    for history in [(), ((t - 1, review.SALE),)]:
                        self.assertEqual(
                            rule.due(t, None, None, history),
                            rule.due(t, t + 1, 2, history),
                        )
                        self.assertFalse(rule.due(t, None, None, ((0, review.HIT),)))
                        self.assertFalse(
                            rule.due(
                                t, None, None, ((0, review.FULL), (1, review.SALE))
                            )
                        )
            elif isinstance(rule, review.Timetable):
                for seen, hint in product(range(10), repeat=2):
                    slots = rule.slots(seen, hint)
                    self.assertEqual(
                        tuple(t for t in slots if t < seen),
                        tuple(t for t in rule.fixed if t < seen),
                        key,
                    )

    def test_prior_checkout_boundaries_and_previous_rules(self):
        rows = list(review.observed())
        self.assertEqual(len(rows), 32)
        self.assertEqual(
            rows[-3].totals, (review.SALE,)
        )  # revoked before the second tick
        self.assertIsNone(rows[-1].seen)
        self.assertEqual(rows[-2].seen, 8)
        for case in rows:
            for name in ("fixed", "retry", "blend"):
                checks = []
                for tick, total in enumerate(case.totals):
                    if surprise_trial.due(name, tick, checks, *case.current(tick)):
                        checks.append((tick, total))
                        if total == review.HIT:
                            break
                self.assertEqual(tuple(checks), review.run(case, self.policies[name]))
        s = self.report["prior_exceptions"]["scores"]["adaptive"]
        self.assertEqual(s, {"hits": 3, "checks": 11, "won": 1, "lost": 1})

    def test_stress_all_cases_and_counts(self):
        self.assertEqual(
            review.encode(review.report()), review.OUT.read_text(encoding="utf-8")
        )
        rows = self.report["stress"]
        self.assertEqual(sum(r["watches"] for r in rows.values()), 96000)
        for row in rows.values():
            base = row["scores"]["blend"]["hits"]
            for entry in row["scores"].values():
                self.assertEqual(entry["hits"], base + entry["won"] - entry["lost"])
                self.assertLessEqual(entry["checks"], 2 * row["watches"])
                self.assertLessEqual(entry["hits"], row["eligible"])
        self.assertEqual(rows["lost"]["scores"]["retry"]["checks"], 0)

    def test_outcomes_arrive_only_after_choice_and_expire(self):
        learner = review.Selector(window=4)
        for arm in review.ARMS:
            self.assertEqual(learner.choose(), arm)
            learner.update(arm, arm == "adaptive")
        self.assertEqual(learner.choose(), "adaptive")
        learner.update("adaptive", False)
        self.assertEqual(learner.choose(), "blend")
        self.assertEqual(sum(learner.count.values()), 4)
        cases = [review.watch(2, 2, "long", 1)] * 4
        report = review.compare_stream(cases, self.policies, block=2)
        self.assertEqual(report["picks"]["all"], Counter(review.ARMS))
        self.assertEqual(report["hits"]["all"], 4)

    def test_unchosen_results_cannot_teach_selectors(self):
        # First selection is blend (4, 6) and misses both. The unselected
        # direct rule would instead have caught one of the two changes.
        tail = list(review.series(36100, 4096))[:600]
        reports = [
            review.compare_stream(
                [review.watch(0, 3, change, None), *tail], self.policies, 512
            )
            for change in (3, "never")
        ]
        left, right = reports
        self.assertNotEqual(left["hits"]["direct"], right["hits"]["direct"])
        self.assertEqual(left["picks"], right["picks"])
        for method in ("all", "recent"):
            for counter in ("checks", "hits"):
                self.assertEqual(left[counter][method], right[counter][method])

    def test_stream_counts_and_first_seeds(self):
        result = json.loads(review.DRIFT.read_bytes())
        self.assertEqual(set(result), {"4096", "512", "32"})
        for label, runs in result.items():
            self.assertEqual(len(runs), 8)
            seed = min(runs)
            n = int(label)
            regenerated = review.compare_stream(
                review.series(int(seed), n), self.policies, n
            )
            self.assertEqual(regenerated, runs[seed])
            for r in runs.values():
                self.assertEqual(r["watches"], 4096)
                self.assertGreaterEqual(r["best_blocks_after"], r["best_fixed_after"])
                self.assertLessEqual(r["best_blocks_after"], r["eligible"])
                for learner in ("all", "recent"):
                    self.assertEqual(sum(r["picks"][learner].values()), r["watches"])
                    self.assertLessEqual(r["checks"][learner], 2 * r["watches"])
                    self.assertLessEqual(r["hits"][learner], r["eligible"])
