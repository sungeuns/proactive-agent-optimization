"""Offline checks of quote selection, censoring and causal expiry predictions."""

import copy
import json
import unittest
from collections import Counter
from datetime import date

from optional import catch_batch_history as study

ANCHOR = date(2026, 11, 27)
KEY = (("chain", "branch"), "product")


def page(age, offers=(), present=True):
    rates = {}
    for price, ident, start, expiry, terms in offers:
        offer = study.panel.archive.a.c.Offer(
            ANCHOR + start * study.DAY, ANCHOR + expiry * study.DAY, terms
        )
        rates.setdefault(price, set()).add((ident, offer))
    return study.panel.Snapshot(
        ANCHOR + age * study.DAY,
        {KEY[0]} if present else set(),
        {KEY: rates} if rates else {},
    )


QUOTE = (100, "a", 0, 6, b"terms")


def block(*pages):
    return study.extract_block({p.day: p for p in pages})


class Enrollment(unittest.TestCase):
    def test_defer_ambiguous_and_enroll_once(self):
        alt = (100, "b", 0, 5, b"same price")
        low = (90, "b", 0, 5, b"lower")
        d = block(
            page(0, [QUOTE, alt]),
            page(1, [QUOTE, low]),
            page(2, [QUOTE]),
            page(3, [low]),
        )
        self.assertEqual((d["products"], d["branches"]), (1, 1))
        [row] = d["paths"]
        self.assertEqual(row[:2], ["2026-11-29", 4])
        self.assertEqual(row[2], [["other_lower", 3]] + [["outside", 0]] * 6)
        self.assertEqual(row[3], 1)

    def test_no_imputed_cancellation(self):
        d = block(
            page(0, [QUOTE]),
            page(2, present=False),
            page(3),
            page(4, [QUOTE, (100, "b", 0, 5, b"x")]),
            page(5, [QUOTE]),
        )
        self.assertEqual(
            [s for s, _ in d["paths"][0][2]],
            [
                "no_day",
                "no_branch",
                "no_candidate",
                "multiple",
                "terms",
                "outside",
                "outside",
            ],
        )
        result = study.score(d["paths"])
        self.assertEqual(result["all"]["counts"]["comparable"], 1)
        self.assertEqual(result["events"]["early_missing"], 1)
        self.assertEqual(result["events"]["returned"], 1)
        self.assertEqual(result["all"]["forecast"]["recent"]["tp"], 1)

    def test_identity_and_timing_separated(self):
        cases = [
            ((100, "a", 0, 6, b"terms"), "terms"),
            ((100, "a", 0, 7, b"terms"), "terms"),
            ((100, "a", 0, 5, b"edit"), "edited"),
            ((100, "a", 1, 6, b"terms"), "restart"),
            ((100, "b", 0, 6, b"terms"), "other"),
            ((120, "a", 0, 6, b"new"), "higher"),
            ((99, "a", 0, 6, b"new"), "lower"),
            ((120, "a", 1, 6, b"new"), "other_higher"),
        ]
        for new, expected in cases:
            with self.subTest(new=new):
                paths = block(page(0, [QUOTE]), page(1, [new]))["paths"]
                metrics = study.score(paths)
                self.assertEqual(paths[0][2][0], [expected, new[3]])
                self.assertEqual(metrics["all"]["counts"]["exact"], int(new == QUOTE))
                self.assertEqual(
                    metrics["events"]["repriced"], int(expected in ("lower", "higher"))
                )

    def test_predict_before_reading_each_day(self):
        trail = [
            ("terms", 2),
            ("other", 5),
            ("higher", 8),
            ("terms", 7),
            ("no_day", 0),
            ("terms", 7),
        ]
        turns = list(study.predictions(4, trail))
        self.assertEqual(
            [t[-1] for t in turns],
            [
                (True, True, True),
                (True, False, False),
                (True, False, True),
                (False, False, False),
                (False, True, True),
                (False, True, True),
            ],
        )
        for i in range(len(trail)):
            changed = list(study.predictions(4, trail[:i] + [("other", 10)]))
            self.assertEqual(changed[-1][-1], turns[i][-1])
        groups = study.score([["", 4, trail, 2]])
        self.assertEqual(groups["edge"]["forecast"]["recent"]["fn"], 2)
        self.assertEqual(groups["next"]["counts"]["no_day"], 2)
        self.assertEqual(groups["events"]["same_after"], 2)
        self.assertEqual(groups["all"]["forecast"]["revised"]["fixed"], 4)
        self.assertEqual(groups["all"]["forecast"]["revised"]["lost"], 2)

    def test_later_repeats_do_not_improve_first_prediction(self):
        visits = [
            ("no_candidate", 0),
            ("no_day", 0),
            ("other", 7),
            ("other", 7),
            ("other", 7),
        ]
        report = study.score([["", 2, visits, 3]])
        first = report["first_comparable_after"]
        self.assertEqual(first["counts"]["other"], 3)
        self.assertEqual(first["forecast"]["recent"]["fn"], 3)
        self.assertEqual(first["forecast"]["recent"]["tp"], 0)
        self.assertEqual(report["after"]["forecast"]["recent"]["tp"], 6)
        self.assertEqual(report["events"]["later_comparable"], 3)
        self.assertEqual(report["events"]["returned"], 0)


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(study.FILE.read_bytes())
        cls.summary = study.verify(cls.doc)

    def test_recount_from_strict_prefix(self):
        # An independent oracle reads the last comparable entry of each prefix.
        totals = {method: Counter() for method in ("original", "revised", "recent")}
        due = Counter()
        after_same = 0
        for record in self.doc["evidence"].values():
            for _, end, trail, n in record["paths"]:
                if end <= 7:
                    due[trail[end - 1][0]] += n
                for j, (current, expiry) in enumerate(trail):
                    if expiry == 0:
                        continue
                    retained = [t for f, t in trail[:j] if f in ("terms", "edited")]
                    known = [(flag, t) for flag, t in trail[:j] if t]
                    recent, deadline = known[-1] if known else ("terms", end)
                    revised = retained[-1] if retained else end
                    same = {"terms", "edited", "restart", "other"}
                    original = j + 1 < end
                    actual = current in same
                    after_same += n * (not original and actual)
                    for rule, yes in (
                        ("original", original),
                        ("revised", j + 1 < revised),
                        ("recent", recent in same and j + 1 < deadline),
                    ):
                        outcome = {
                            (True, True): "tp",
                            (True, False): "fp",
                            (False, True): "fn",
                            (False, False): "tn",
                        }[yes, actual]
                        totals[rule][outcome] += n
                        if original != yes:
                            totals[rule]["fixed" if yes == actual else "lost"] += n
        combined = self.summary["combined"]
        for method, counts in totals.items():
            self.assertEqual(counts, Counter(combined["all"]["forecast"][method]))
        self.assertEqual(after_same, combined["after"]["counts"]["same_price"])
        self.assertEqual(sum(due.values()), combined["edge"]["counts"]["total"])
        for flag, n in due.items():
            self.assertEqual(combined["edge"]["counts"][flag], n)

    def test_no_missing_rows_scored(self):
        for view in self.summary.values():
            self.assertEqual(
                view["events"]["enrolled"] * 7, view["all"]["counts"]["total"]
            )
            for name in (
                "before",
                "after",
                "edge",
                "next",
                "all",
                "first_comparable_after",
            ):
                g = view[name]
                counts = g["counts"]
                unknown = sum(
                    counts[k]
                    for k in (
                        "no_candidate",
                        "no_day",
                        "no_branch",
                        "multiple",
                        "outside",
                    )
                )
                n = counts["total"] - unknown
                self.assertEqual(n, counts["comparable"])
                for scores in g["forecast"].values():
                    self.assertEqual(scores["tp"] + scores["fn"], counts["same_price"])
                    self.assertEqual(
                        sum(scores[k] for k in ("tp", "fp", "fn", "tn")), n
                    )
            self.assertEqual(view["after"]["counts"]["exact"], 0)
            self.assertEqual(view["after"]["counts"]["same_end"], 0)

    def test_first_post_expiry_and_changed_prediction_breakdown(self):
        counts = Counter()
        for block in self.doc["evidence"].values():
            for _, end, trail, n in block["paths"]:
                first = next((flag for flag, t in trail[end - 1 :] if t), None)
                counts[first] += n
                for j, (flag, t) in enumerate(trail):
                    if not t:
                        continue
                    updates = [u for f, u in trail[:j] if f in ("terms", "edited")]
                    if updates and updates[-1] <= j + 1 < end and flag == "other":
                        counts["replacement"] += n
        combined = self.summary["combined"]
        first = combined["first_comparable_after"]
        self.assertEqual(counts["replacement"], 224)
        self.assertEqual(
            counts["replacement"], combined["all"]["forecast"]["revised"]["lost"]
        )
        self.assertEqual(
            first["counts"]["total"],
            counts.total() - counts[None] - counts["replacement"],
        )
        self.assertEqual(first["counts"]["total"], 27823)
        self.assertEqual(first["counts"]["other"], counts["other"])
        self.assertEqual(first["counts"]["same_price"], 5506)
        self.assertEqual(first["forecast"]["recent"]["tp"], 36)
        self.assertEqual(first["forecast"]["recent"]["fn"], 5470)
        self.assertEqual(combined["next"]["counts"]["other"], 3892)

    def test_reject_changed_provenance_trace_and_score(self):
        for case in ("source", "weight", "expiry", "summary", "calendar"):
            doc = copy.deepcopy(self.doc)
            row = doc["evidence"]["city_oct"]["paths"][0]
            if case == "source":
                doc["sources"].clear()
            elif case == "weight":
                row[-1] += 1
            elif case == "expiry":
                row[1] += 1
            elif case == "calendar":
                row[2][-1] = ["terms", 7]
                with self.assertRaises(ValueError):
                    study.validate("city_oct", doc["evidence"]["city_oct"])
            else:
                doc["summary"]["combined"]["all"]["forecast"]["original"]["tp"] += 1
            with self.subTest(case=case), self.assertRaises(ValueError):
                study.verify(doc)
