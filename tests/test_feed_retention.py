"""Check bounded-feed decisions independently of the optional historical archive."""

import json
import random
import unittest

from optional import feed_retention as lab
from optional.station_history import DAY, WEEK, Week

Event = lab.Event


class Pages(unittest.TestCase):
    def test_invalid_clocks_and_unknown_mode(self):
        for options in ({"phase": -1}, {"phase": DAY}, {"lag": -1}):
            with self.assertRaises(ValueError):
                list(lab.pages([], "head", 3, DAY, **options))
        for method, cap, period in (
            ("weird", 2, DAY),
            ("cursor", 0, DAY),
            ("latest", 3, 0),
        ):
            with self.assertRaises(ValueError):
                list(lab.pages([], method, cap, period))

    def test_compare_incremental_head_with_full_page_and_seen_set(self):
        rng = random.Random(983)
        events = [
            Event(t, rng.randrange(12), t, bool(rng.randrange(2)))
            for t in sorted(rng.sample(range(1, WEEK), 300))
        ]
        for method in ("head", "latest", "drops"):
            for size in (1, 12, 25):
                seen = set()
                previous = []
                for now, new, sent, left in lab.pages(
                    events, method, size, 3600, lag=600
                ):
                    history = [e for e in events if e.at + 600 <= now]
                    if method == "latest":
                        history = sorted({e.key: e for e in history}.values())
                    elif method == "drops":
                        history = [e for e in history if e.cut]
                    head = history[-size:]
                    self.assertEqual(sent, len(head) if head != previous else 0)
                    self.assertEqual(new, [e for e in head if e not in seen])
                    self.assertEqual(left, 0)
                    previous = head
                    seen.update(head)

    def test_freshness_backlog_and_replacements(self):
        first = Event(1, 1, 90, True)
        second = Event(2, 2, 130, False)
        third = Event(3, 3, 140, False)
        replacement = Event(DAY + 4, 2, 80, True)
        events = [first, second, third, replacement]
        expected = {
            "cursor": [first, second, third, replacement],
            "newest_cursor": [third, replacement, second, first],
            "pending": [first, replacement, third],
            "pending_drops": [first, replacement],
            "head": [third, replacement],
            "latest": [third, replacement],
            "drops": [first, replacement],
            "backfill": [third, replacement, first],
            "cuts_first": [first, replacement, third],
        }
        for mode in lab.METHODS:
            pages = list(lab.pages(events, mode, 1, DAY))
            self.assertEqual([e for _, p, _, _ in pages for e in p], expected[mode])
            self.assertEqual(pages[-1][-1], 0)
            self.assertTrue(all(len(p) <= sent <= 1 for _, p, sent, _ in pages))

    def test_old_price_is_not_a_new_candidate_after_a_later_withdrawal(self):
        e = [Event(1, 0, 150, True), Event(2, 0, None, False)]
        w = Week((0, 1, 2), (200, 150, None), 160, 1)
        stats, _ = lab.score(e, {0: w}, "newest_cursor", 1, DAY)
        self.assertEqual((stats["checks"], stats["superseded"]), (0, 1))

    def test_same_public_work_for_both_queue_orders(self):
        rng = random.Random(293)
        events = sorted(
            Event(t, rng.randrange(19), t, True)
            for t in rng.sample(range(1, WEEK), 5000)
        )
        for n in (2, 30, 100):
            for burst in (None, 150):
                forward = lab.pages(events, "cursor", n, 3600, burst=burst)
                newest = lab.pages(events, "newest_cursor", n, 3600, burst=burst)
                backlog = []
                last = 0
                for a, b in zip(forward, newest, strict=True):
                    self.assertEqual((a[0], a[2], a[3]), (b[0], b[2], b[3]))
                    backlog += [e for e in events if last < e.at <= b[0]]
                    self.assertEqual(b[1], backlog[b[3] :])
                    backlog = backlog[: b[3]]
                    last = b[0]

    def test_duplicate_changes_and_non_watched_stations(self):
        events, watches = lab.week_data(
            [
                ([0, 2], [0, 2, WEEK], [200, 180, 140]),
                ([6], [6], [165]),
                ([-WEEK - 1], [-WEEK - 1, 8, 10], [190, None, 190]),
            ],
            0,
        )
        self.assertEqual(list(watches), [0])
        self.assertEqual(watches[0].first, 2)
        self.assertEqual(
            events,
            [
                Event(2, 0, 180, True),
                Event(6, 1, 165, True),
                Event(8, 2, None, False),
                Event(10, 2, 190, True),
            ],
        )
        counts, _ = lab.score(events, watches, "head", 1, DAY)
        self.assertEqual(counts["checks"], 0)
        counts, _ = lab.score(events, watches, "backfill", 1, DAY)
        self.assertEqual(counts["exact"], 1)

    def test_private_confirmation_and_expiry(self):
        e = [Event(DAY, 0, 150, True)]
        w = Week((0, DAY, DAY + 15), (200, 150, None), 160, DAY)
        result, _ = lab.score(e, {0: w}, "head", 1, DAY)
        self.assertEqual((result["exact"], result["wrong"]), (0, 1))
        result, _ = lab.score(e, {0: w}, "head", 1, DAY, lag=1)
        self.assertEqual((result["stale_checks"], result["wrong"]), (1, 0))
        result, _ = lab.score(e, {0: w}, "head", 1, WEEK - 15)
        self.assertEqual(result["checks"], 0)

    def test_fast_requires_first_window_and_strict_cutoff(self):
        for start, speed in ((DAY - 885, 0), (DAY - 884, 1)):
            e = [Event(start, 0, 150, True)]
            w = Week((0, start), (200, 150), 160, start)
            result, _ = lab.score(e, {0: w}, "head", 1, DAY)
            self.assertEqual((result["first_window"], result["fast"]), (1, speed))
        w = Week((0, DAY - 60, DAY - 30, DAY), (200, 150, None, 150), 160, DAY - 60)
        result, _ = lab.score([Event(DAY, 0, 150, True)], {0: w}, "head", 1, DAY)
        self.assertEqual(
            (result["exact"], result["first_window"], result["fast"]), (1, 0, 0)
        )

    def test_stale_candidates_do_not_get_unlimited_reads(self):
        e = [Event(i * DAY - 10, 0, 150, True) for i in (1, 2, 3)]
        w = Week((0, 3 * DAY), (200, 150), 160, 3 * DAY)
        result, _ = lab.score(e, {0: w}, "cursor", 1, DAY)
        self.assertEqual(
            (result["checks"], result["stale_checks"], result["exact"]), (2, 2, 0)
        )

    def test_no_borrowing_credits_from_future_scans(self):
        events = [Event(2 * DAY + 1, n, 170, True) for n in range(40)]
        for method in ("cursor", "pending", "backfill", "cuts_first"):
            with self.assertRaises(ValueError):
                list(lab.pages(events, method, 5, DAY, burst=4))
            for maximum in (5, 8, 100):
                prior = 0
                slots = []
                for i, (_, rows, sent, _) in enumerate(
                    lab.pages(events, method, 5, DAY, burst=maximum), 1
                ):
                    self.assertEqual(len(rows), sent)
                    self.assertLessEqual(sent, maximum)
                    prior += sent
                    self.assertLessEqual(prior, 5 * i)
                    slots.append(sent)
                self.assertEqual(slots, [0, 0, min(15, maximum), 5, 5, 5])

    def test_compare_thresholds_and_multiple_openings(self):
        window = Week((0, 10, 20, 30, 40), (200, 180, 173, None, 140), 180, 10)
        weeks = [([], {0: window})]
        self.assertEqual(lab.first_end(window), 30)
        self.assertEqual(lab.threshold(weeks, 27)[0][1][0].first, 20)
        self.assertEqual(lab.threshold(weeks, 60)[0][1][0].first, 40)
        self.assertEqual(lab.threshold(weeks, 61)[0][1][0].first, None)
        self.assertEqual(window.first, 10)


class RetentionArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.REPORT.read_bytes())
        cls.main = cls.data["main"]
        cls.target = next(
            row for row in cls.main if row["period"] == 900 and row["limit"] == 30
        )

    def test_source_and_existing_study(self):
        data = self.data
        before = json.loads(lab.history.REPORT.read_bytes())
        self.assertEqual(data["archive"], before["archive_sha256"])
        self.assertEqual(data["stations"], 5281)
        self.assertEqual(data["weeks"], 12)
        pop = data["population"]
        self.assertEqual((pop["watches"], pop["eligible"]), (50995, 14448))
        self.assertEqual((pop["changes"], pop["watched_changes"]), (131959, 123732))
        for block, reference in zip(
            data["blocks"], before["heldout"]["blocks"], strict=True
        ):
            for k in ("watches", "eligible"):
                self.assertEqual(block["population"][k], reference[k])
        for measure in pop:
            self.assertEqual(
                sum(row["population"][measure] for row in data["blocks"]), pop[measure]
            )

    def test_accounting_and_displacement(self):
        for t in (
            self.main
            + self.data["burst"]
            + self.data["blocks"]
            + list(self.data["sensitivity"].values())
        ):
            base = t["rows"]["head"]
            group = t.get("population", self.data["population"])
            for k in ("largest_page", "polls", "rows", "last_queue", "peak_queue"):
                self.assertEqual(t["rows"]["cursor"][k], t["rows"]["newest_cursor"][k])
            for mode, rec in t["rows"].items():
                limit = t["limit"]
                self.assertEqual(rec["polls"], base["polls"])
                self.assertLessEqual(rec["rows"], rec["polls"] * limit)
                self.assertLessEqual(rec["new"], rec["rows"])
                self.assertLessEqual(rec["new"], group["changes"])
                self.assertLessEqual(rec["largest_page"], t["burst"] or limit)
                self.assertEqual(
                    rec["checks"], rec["exact"] + rec["wrong"] + rec["stale_checks"]
                )
                self.assertLessEqual(rec["checks"], 2 * group["watches"])
                self.assertLessEqual(rec["fast"], rec["first_window"])
                self.assertLessEqual(rec["first_window"], rec["exact"])
                self.assertLessEqual(rec["exact"] + rec["wrong"], group["eligible"])
                for key, name in (
                    ("first_window", "first"),
                    ("fast", "fast"),
                    ("exact", "exact"),
                ):
                    self.assertEqual(
                        rec[key] - base[key], rec[name + "_won"] - rec[name + "_lost"]
                    )
                if mode in (
                    "cursor",
                    "newest_cursor",
                    "pending",
                    "pending_drops",
                    "backfill",
                    "cuts_first",
                ):
                    self.assertEqual(rec["rows"], rec["new"])
        for method, t in self.target["rows"].items():
            for field in t:
                values = [r["rows"][method][field] for r in self.data["blocks"]]
                combine = max if field in ("largest_page", "peak_queue") else sum
                self.assertEqual(t[field], combine(values))

    def test_bursts_and_comparison_counts(self):
        self.assertEqual(len(self.main), 16)
        expected = {
            "head": (10627, 8604),
            "latest": (10632, 8611),
            "cursor": (14419, 2243),
            "newest_cursor": (14423, 8604),
            "backfill": (14418, 8611),
            "cuts_first": (14426, 9296),
        }
        for method, pair in expected.items():
            row = self.target["rows"][method]
            self.assertEqual((row["exact"], row["fast"]), pair)
        self.assertEqual(self.target["rows"]["cuts_first"]["fast_lost"], 6)
        short = next(t for t in self.main if t["period"] == 900 and t["limit"] == 10)[
            "rows"
        ]
        self.assertEqual(
            [short[k]["fast"] for k in ("cursor", "newest_cursor", "head")],
            [171, 4494, 4494],
        )
        large = self.data["burst"][-1]["rows"]["cuts_first"]
        self.assertEqual(
            (large["fast"], large["largest_page"], large["rows"]), (13281, 419, 131036)
        )
        for trial in self.data["burst"]:
            self.assertEqual(trial["rows"]["head"], self.target["rows"]["head"])
            self.assertEqual(
                trial["rows"]["cursor"]["rows"], self.target["rows"]["cursor"]["rows"]
            )
