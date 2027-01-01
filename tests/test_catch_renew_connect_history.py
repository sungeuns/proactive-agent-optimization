"""Past-only scheduling, validity boundaries and dated grocery watch lists."""

import random
import unittest
from datetime import date

from optional import catch_renew_connect_history as study

M = study.MINUTE
T = study.pc.FIRST


def offer(**changes):
    return {
        "name": "Box",
        "brand": "B",
        "unit": "200 g",
        "url": "https://example.invalid/box",
        "valid_from": "2026-12-21",
        "valid_to": "2026-12-27",
        "price_eur": 2,
        "old_price_eur": 4,
        "note": None,
        **changes,
    }


class ConnectArchive(unittest.TestCase):
    def replay(self, issues, mode="preview", policy="once", limit=600, **options):
        rows = [
            study.Issue(
                T + p * M,
                [study.Sale(num, T + s * M, T + e * M, True) for num, s, e in active],
                [T + t * M for t in preview],
            )
            for p, active, preview in issues
        ]
        calls = []
        summary = study.replay(
            rows, mode, policy, trace=calls, first=T, limit=T + limit * M, **options
        )
        return [(t - T) // M for t in calls], summary

    def test_publication_is_not_a_free_refresh(self):
        initial = [(-1, [], [10])]
        for change in ([], [20], [21, 30]):
            calls, score = self.replay([*initial, (11, [(1, 10, 50)], change)])
            self.assertEqual(calls, [0, 10])
            self.assertEqual(score["beforeEnd"], 0)
        calls, score = self.replay(
            [*initial, (11, [(1, 10, 50)], [])], policy="backoff"
        )
        self.assertEqual(calls, [0, 10, 11])
        self.assertEqual(score["hour"], 1)

    def test_duplicate_times_collapse_but_keep_distinct_offers(self):
        calls, score = self.replay(
            [
                (-5, [(0, -10, 60)], [60, 60]),
                (60, [(1, 60, 250), (2, 60, 250)], []),
                (120, [(1, 60, 250), (2, 60, 250)], []),
            ],
            "both",
            period=60 * M,
            limit=150,
        )
        self.assertEqual(calls, [0, 60, 120])
        self.assertEqual((score["beforeEnd"], score["paidHour"]), (2, 2))

    def test_move_or_cancel_replaces_older_appointments(self):
        for times, expected in (([], [0, 60, 120]), ([90], [0, 60, 90, 120])):
            calls, score = self.replay(
                [(-1, [], [70]), (50, [], times)], period=60 * M, limit=125
            )
            self.assertEqual(calls, expected)
            self.assertEqual(score["beforeEnd"], 0)

    def test_graceful_empty_issue_does_not_renew_forever(self):
        issues = [(-1, [(0, -10, 20)], []), (20, [], []), (30, [(1, 20, 180)], [])]
        self.assertEqual(self.replay(issues, "end", "nearHour24")[0], [0, 20])
        calls, score = self.replay(
            issues, "end", "nearHour24", limit=120, keep_window=True
        )
        self.assertEqual(calls, [0, 20, 75])
        self.assertEqual(score["hour"], 1)
        calls, score = self.replay(
            issues[:2], "end", "nearHour24", limit=3000, keep_window=True
        )
        self.assertEqual(calls[-1], 1460)
        self.assertEqual(score["beforeEnd"], 0)

    def test_delivery_is_strictly_before_both_deadlines(self):
        for end, limit, expected in ((11, 50, 0), (12, 50, 1), (80, 11, 0)):
            _, score = self.replay(
                [(-1, [], [10]), (10, [(1, 10, end)], [])], limit=limit
            )
            self.assertEqual(score["beforeEnd"], expected)
        calls, score = self.replay(
            [(-1, [], [10]), (10, [(1, 10, 20)], []), (11, [], [30])]
        )
        self.assertEqual(calls, [0, 10])
        self.assertEqual(score["withdrawnInFlight"], 1)
        self.assertEqual(score["beforeEnd"], 0)

    def test_loss_cannot_observe_newer_issue(self):
        rows = [(-1, [], [70]), (50, [], [80])]
        normal = self.replay(rows, period=60 * M, limit=100)[0]
        missed = self.replay(rows, period=60 * M, limit=100, loss="read", residue=1)[0]
        retry = self.replay(
            rows, period=60 * M, limit=100, loss="read", residue=1, recover=True
        )[0]
        self.assertEqual(normal, [0, 60, 80])
        self.assertEqual(missed, [0, 60, 70, 80])
        # The 70 minute read discovers the new issue after the 60 minute read fails.
        self.assertEqual(retry, [0, 60, 61, 80])

    def test_signal_dropped_without_direct_read(self):
        issues = [(p, [(p, p, p + 9)], []) for p in (10, 20, 30, 40)]
        calls, score = self.replay(issues, "signal", loss="signal")
        self.assertEqual(calls, [0, 10, 20, 40])
        self.assertEqual((score["hour"], score["lost"], score["errors"]), (3, 1, 0))

    def test_post_times_and_previews_are_directional(self):
        for bad in (
            [study.Issue(T, [], [T])],
            [study.Issue(T, [], [])] * 2,
            [study.Issue(T, [study.Sale(1, T + 1, T + 2, True)], [])],
        ):
            with self.assertRaises(ValueError):
                study.decode(bad)

    def test_minute_clock_matches_events_on_irregular_snapshots(self):
        # A slower independent clock recomputes eligibility each minute. Each
        # synthetic item appears in just one issue whose stamp equals its start.
        rng = random.Random(700733)
        for _ in range(40):
            rows = []
            for num, p in enumerate(
                [-20, *sorted(rng.sample(range(1, 340), rng.randrange(1, 10)))]
            ):
                t = T + p * M
                live = (
                    [study.Sale(num, t, t + rng.randrange(2, 60) * M, True)]
                    if rng.randrange(3)
                    else []
                )
                upcoming = [
                    t + rng.randrange(1, 100) * M for _ in range(rng.randrange(5))
                ]
                rows.append(study.Issue(t, live, upcoming))
            for mode in ("end", "preview", "both"):
                for policy in ("once", "backoff", "nearHour24"):
                    calls = []
                    score = study.replay(
                        rows, mode, policy, first=T, limit=T + 360 * M, trace=calls
                    )
                    expected = []
                    arrivals = {}
                    last = None
                    for now in range(T, T + 360 * M, M):
                        if last is not None:
                            goals = [] if mode == "end" else list(last.starts)
                            if mode != "preview":
                                goals.extend(item.end for item in last.active)
                            if not any(
                                now - goal == step * M
                                for goal in goals
                                for step in study.RETRIES[policy]
                            ):
                                continue
                        expected.append(now)
                        last = next(r for r in reversed(rows) if r.stamp <= now)
                        if any(now < r.stamp <= now + M for r in rows):
                            continue
                        for item in last.active:
                            if T <= item.start and now + M < min(item.end, T + 360 * M):
                                arrivals.setdefault(item.number, now + M - item.start)
                    self.assertEqual(calls, expected)
                    self.assertEqual(
                        score["hour"], sum(d <= study.HOUR for d in arrivals.values())
                    )

    def test_frozen_archive_replay(self):
        result = study.frozen()
        for market, n, calls in (("GB", 34, 192), ("USD", 30, 196)):
            data = result["pc"][market]
            self.assertEqual(data["base"]["every60"]["hour"], n)
            self.assertEqual(data["base"]["every60"]["calls"], 3048)
            self.assertEqual(data["base"]["preview/once"]["hour"], 0)
            combo = data["exploratory"]["weekEnd"]
            self.assertEqual(combo["base"]["calls"], calls)
            self.assertEqual(combo["base"]["hour"], n)
            self.assertTrue(all(v["hour"] == n for v in combo["threeLossPositions"]))
            self.assertLess(data["emptyStress"]["strict"]["hour"], n)
            self.assertEqual(data["emptyStress"]["window"]["hour"], n)
        observed = result["grocery"].values()
        self.assertEqual(
            [
                sum(x[k] for x in observed)
                for k in ("new", "exact", "watchedNew", "cheaper", "strictDrop")
            ],
            [835, 833, 11, 5, 0],
        )


class GroceryArchive(unittest.TestCase):
    def summary(self, eve, morning):
        return study.grocery_summary(
            {"Sample": study.basket(eve, morning, date(2026, 12, 21))}
        )

    def test_announcement_is_not_prior_interest(self):
        score = self.summary([offer()], [offer()])
        self.assertEqual((score["new"], score["exact"], score["watched"]), (1, 1, 0))
        prior = offer(valid_from="2026-12-19", valid_to="2026-12-20", price_eur=3)
        score = self.summary([prior, offer()], [offer()])
        self.assertEqual((score["cheaperPlanned"], score["strictDrop"]), (1, 1))
        score = self.summary([prior, offer(), offer(name="Bag")], [offer()])
        self.assertEqual((score["cheaper"], score["strictDrop"]), (1, 0))

    def test_changed_terms_missing_price_and_retracted_candidates(self):
        for changed in (
            [],
            [offer(price_eur=1)],
            [offer(old_price_eur=None)],
            [offer(note="club")],
            [offer(unit="300 g")],
            [offer(valid_to="2026-12-25")],
        ):
            score = self.summary([offer()], changed)
            self.assertEqual(
                (score["unconfirmedPreview"], score.get("exact", 0)), (1, 0)
            )
        score = self.summary([offer(), offer()], [offer()])
        self.assertEqual((score["announced"], score["new"]), (0, 1))

    def test_ambiguous_malformed_or_unusable_offers(self):
        _, _, counts = study.labels(
            [
                offer(valid_from=None),
                offer(name="  "),
                offer(price_eur=False),
                offer(valid_to="2026-12-01"),
            ]
        )
        self.assertEqual(
            counts, {"rows": 4, "invalidDates": 2, "blankName": 1, "invalidPrice": 1}
        )
        score = self.summary([offer()], [offer(), offer(note="members only")])
        self.assertEqual((score["unconfirmedPreview"], score.get("new", 0)), (1, 0))
