"""Independent boundary and comparison checks for the archive replay."""

import unittest
from itertools import product

from optional import catch_renew_firstwake_history as h


class HistoryTests(unittest.TestCase):
    def test_threshold_and_missingness(self):
        self.assertEqual(h.masks([-101, 80, 81, 0, -50]), (1, 4))
        with self.assertRaises(ValueError):
            h.masks([100, 0])

    def test_registration_known_and_scan_already_started(self):
        w = {"times": [(2, 4), (5, 6), (9, 10)]}
        self.assertEqual(h.slots(w, [3, 4, 9, 11]), [1, 2])
        self.assertEqual(h.slots(w, [2, 3, 5]), [0, 1])

    def test_short_long_and_censored(self):
        times = [(i * h.DAY, i * h.DAY + 1) for i in range(4)]
        self.assertEqual(h.episode(0b0101, 0, times), (0, 0, "short"))
        self.assertEqual(h.episode(0b0111, 0, times), (0, 2, "long"))
        self.assertEqual(h.episode(0b0101, 2, times), (0, 0, "unknown"))
        self.assertEqual(h.episode(0b1100, 0, times), (2, 3, "unknown"))
        self.assertEqual(h.episode(0, 0, times), (-1, -1, "none"))

    def test_exhaustive_price_paths(self):
        # Enumerate valid cuts, missing rows and ineligible prices without bit logic.
        times = [(i * h.DAY, i * h.DAY + 1) for i in range(5)]
        plans = {"announced": [1], "after": [0, 3], "two": [1, 4]}
        for path in product((80, 0, -100), repeat=5):
            yes, missing = h.masks([-100, *path])
            r = h.score([(yes, missing, 1)], times, plans)
            observed = [i for i, p in enumerate(path) if p == 80]
            for name, points in plans.items():
                hit = next((i for i in points if path[i] == 80), None)
                m = r["methods"][name]
                self.assertEqual(
                    m["reads"], 1 + sum(hit is None or i <= hit for i in points)
                )
                self.assertEqual(m["first"], bool(observed and hit == observed[0]))
                during = hit is not None and all(
                    x == 80 for x in path[observed[0] : hit + 1]
                )
                self.assertEqual(m["during"], during)
                self.assertEqual(m["later"], hit is not None and not during)

    def test_registration_and_batch_work(self):
        rows = [(0, 0, 100), (1, 0, 1)]
        r = h.score(rows, [(1, 2), (3, 4)], {"announced": [0, 1]})
        self.assertEqual(r["methods"]["announced"]["reads"], 302)
        self.assertEqual(r["methods"]["announced"]["batches"], 5)
        self.assertEqual(r["totals"]["opportunities"], 1)

    def test_invalid_patterns(self):
        for row in [(0, 1, -1), (1, 1, 1), (2, 0, 1), (0, 0, True)]:
            with self.assertRaises(ValueError):
                h.score([row], [(1, 2)], {"announced": [0]})

    def test_overlapping_cohorts_never_train_on_an_open_period(self):
        _, windows = h.metadata()
        panels = []
        for w, day in zip(windows[:3], [3, 9, 12], strict=True):
            point = h.daily(w)[day][0]
            panels.append({m: [[1 << point, 0, day]] for m in h.MARKETS})
        result = h.summarize({"patterns": panels}, windows[:3])
        self.assertEqual([r["completed"] for r in result["cohorts"]], [0, 0, 1])
        self.assertEqual([r["trainedDays"][0] for r in result["cohorts"]], [4, 4, 3])
        self.assertEqual(result["fittedDays"][0], 12)

    def test_preannouncement_no_longer_visible(self):
        before = [3, 6, 1]
        trace = [before, [-1, 0, 0], before, before]
        stats = h.notice_case([1, 2, 3, 4], trace, "terms")
        self.assertEqual(stats["previewPolicy"]["reads"], 2)
        self.assertEqual(stats["previewPolicy"]["hit"], 0)
        self.assertEqual(stats["duePolicy"]["hit"], 1)
        self.assertEqual(stats["nextPolicy"]["first"], 0)

    def test_never_reuse_expired_terms_or_overcharge_registration(self):
        trace = [[3, 4, 1], [3, 5, 0], [3, 5, 0]]
        loose = h.notice_case([2, 3, 4], trace, "amount")
        strict = h.notice_case([2, 3, 4], trace, "dates")
        self.assertEqual(loose["previewPolicy"]["reads"], 2)
        self.assertEqual(loose["due"], 1)
        self.assertEqual(loose["nextPolicy"]["hit"], 0)
        self.assertEqual(strict["due"], 0)

    def test_offline_replay(self):
        r = h.verify()
        self.assertEqual(r["retrospectiveDays"], [11, 4])
        self.assertEqual(r["pooled"]["methods"]["weekly"]["first"], 43970)
        self.assertEqual(r["autumn"]["pooled"]["methods"]["announced"]["first"], 45494)
        self.assertEqual(r["city"]["amount"]["due"], 126)
        self.assertEqual(r["city"]["terms"]["beforeAndDue"], 58)
        self.assertEqual(r["equalReadLowerBound"]["during"], 74174)

    def test_report_tables_match_offline_counts(self):
        r = h.verify()
        report = h.PLAN.with_name("catch-renew-firstwake-history.ko.md").read_text(
            encoding="utf-8"
        )
        rows = []
        for rule in ("amount", "dates", "terms"):
            city = r["city"][rule]
            rows.append(
                [city[k] for k in ("eligible", "before", "beforeAndDue", "due")]
                + [city["nextPolicy"][k] for k in ("hit", "first")]
            )

        def reservation_rows(season, names):
            for name in names.split():
                rows.append(
                    [
                        season["methods"][name][k]
                        for k in ("first", "during", "reads", "batches")
                    ]
                )

        reservation_rows(
            r["pooled"],
            "announced other monday1 monday2 past early late retry bracket thirds weekly",
        )
        for c in r["cohorts"]:
            rows.append(
                [
                    c["totals"]["opportunities"],
                    c["first"]["announced"],
                    c["first"]["other"],
                    c["during"]["weekly"],
                    c["during"]["retry"],
                ]
            )
        reservation_rows(r["autumn"]["pooled"], "announced past late retry weekly")
        for length in ("short", "long", "unknown"):
            row = []
            for season in (r["pooled"], r["autumn"]["pooled"]):
                row.append(season["totals"][length])
                row.extend(season["methods"][k][length] for k in ("weekly", "thirds"))
            rows.append(row)
        printed = []
        for line in report.splitlines():
            if line.startswith("| "):
                fields = [f.strip().replace(",", "") for f in line.split("|")[2:-1]]
                if fields and all(f.isdecimal() for f in fields):
                    printed.append(list(map(int, fields)))
        self.assertEqual(printed, rows)
