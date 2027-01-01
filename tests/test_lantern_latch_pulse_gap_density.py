"""Fixed-prefix watch selection, page sharing and independent workload controls."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_density as study

W = study.WEEK


def frame(i, t, old=110, new=100):
    return i.to_bytes(2) + t.to_bytes(4) + old.to_bytes(5) + new.to_bytes(5)


def station(*changes):
    return (
        [study.base.ENROLL, *(study.base.START + t for t, _ in changes)],
        [120, *(p for _, p in changes)],
    )


class Density(unittest.TestCase):
    def test_nested_round_up_is_determined_by_actual_group_length(self):
        for size in range(1, 501):
            indices = study.prefixes(size)
            self.assertEqual(indices["one"], 1)
            self.assertEqual(indices["all"], size)
            self.assertLessEqual(indices["tenth"], size)
            self.assertLess((indices["tenth"] - 1) * 10, size)
            self.assertGreaterEqual(10 * indices["tenth"], size)

    def test_unwatched_drop_starts_public_clock_but_not_personal_check(self):
        items = [frame(20, 1), frame(0, 60), frame(20, 7000)]
        monitored, scopes = study.plans(items, [100] * 21, 1)
        self.assertEqual(monitored, 1)
        self.assertEqual(scopes["public"], (2, 48, [(3601, 0)], 1))
        self.assertEqual(scopes["matched"], (1, 16, [(3660, 0)], 1))
        self.assertEqual(scopes["pages"], scopes["matched"])
        # A coincidental head start can save a short opportunity.
        e = [(60, 3650, 0)]
        self.assertEqual(study.outcomes(e, scopes["public"][2], 1, {0}), (1, 1, 1))
        self.assertEqual(study.outcomes(e, scopes["pages"][2], 1, {0}), (0, 0, 0))

    def test_a_subscribed_page_still_delivers_non_watched_items(self):
        items = [frame(0, 10), frame(19, 12), frame(20, 13), frame(40, 16)]
        monitored, scopes = study.plans(items, [100] * 41, 1)
        self.assertEqual(monitored, 1)
        self.assertEqual([scopes[k][1] for k in study.SOURCES], [64, 16, 32, 32])
        self.assertEqual(scopes["pages"][2], [(3610, 0)])

    def test_subscriptions_share_store_cap_and_ties_use_page_index(self):
        drops = [(1 + 4000 * i, i) for i in range(14)] + [(52001, 20)]
        frames = [frame(i, t) for t, i in drops]
        episodes = [(t, t + 3700, i) for t, i in drops]
        r = study.blank()
        study.score(r, frames, [100] * 21, 21, episodes)
        arms = r["arms"]
        self.assertEqual((arms["pages"]["requests"], arms["pages"]["skipped"]), (16, 1))
        self.assertEqual(
            (arms["pages_uncapped"]["requests"], arms["pages_uncapped"]["found"]),
            (17, 15),
        )
        self.assertEqual((arms["pages"]["found"], arms["pages"]["sent"]), (14, 15))
        self.assertEqual(
            (arms["paged_store"]["requests"], arms["paged_store"]["found"]), (15, 15)
        )
        self.assertEqual((arms["public"]["requests"], arms["public"]["sent"]), (15, 14))
        _, scopes = study.plans(frames, [100] * 21, 21)
        self.assertEqual(scopes["pages"][2][-2:], [(55601, 0), (55601, 1)])

    def test_week_close_ignores_expired_and_avoids_double_charge(self):
        r = study.blank()
        study.score(
            r,
            [frame(0, W - 1), frame(20, W)],
            [100] * 21,
            21,
            [(W - 1, W, 0), (W, W + 1, 20)],
        )
        for a, cost in (("public", 1), ("pages", 2), ("paged_store", 1)):
            self.assertEqual(
                (r["arms"][a]["requests"], r["arms"][a]["found"]), (cost, 1)
            )

    def test_forecast_window_excluded_even_when_final_item_has_all_activity(self):
        items = [station((1, 90), (2, 110)) for _ in range(20)]
        items.append(station((4 * W + 10, 99)))
        rows = {name: study.blank() for name in study.WATCH}
        study.store(rows, items)
        for name, n, expected in (("one", 1, 0), ("tenth", 3, 0), ("all", 21, 1)):
            row = rows[name]
            self.assertEqual(
                (row["counts"]["watched"], row["counts"]["episodes"]), (n, expected)
            )
            self.assertEqual(row["counts"]["all_frames"], 1)
            self.assertEqual(row["arms"]["public"]["requests"], 20 + expected)
            self.assertEqual(row["arms"]["pages"]["requests"], 41 if expected else 20)
            self.assertEqual(row["arms"]["public"]["sent"], 1)
            self.assertEqual(row["arms"]["matched"]["sent"], expected)

    def test_each_twenty_all_replication_matches_existing_unmodified_publisher(self):
        saved = study.read()
        previous = study.packet.read()
        for year in study.YEARS:
            expected = previous["panels"][year]["w60_d0"]
            actual = study.totals(saved, selected=(year,))["arms"]["public"]
            for k in (
                "requests",
                "found",
                "within3h",
                "both_within3h",
                "sent",
                "bytes",
                "frames",
            ):
                self.assertEqual(actual[k], expected[k])

    def test_public_and_selective_scope_costs(self):
        saved = study.read()
        for years, actions, overlap, watched in (
            (study.MAIN, (111868, 45513, 28526), 2211, 1491),
            (study.EXTRA, (14835, 5444, 3264), 272, 237),
        ):
            r = study.totals(saved, 100, "tenth", years)
            self.assertEqual(r["watched"], watched)
            for name, cost in zip(("public", "pages", "matched"), actions, strict=True):
                arm = r["arms"][name]
                self.assertEqual(arm["actions"], cost)
                self.assertEqual(arm["both_within3h"], overlap)
                self.assertEqual(arm["paired_target"], name != "public")
                self.assertEqual(arm["frames"], arm["unwatched"] + r["watched_frames"])
            self.assertEqual(r["arms"]["matched"]["unwatched"], 0)

    def test_seller_size_breaks_the_tenfold_claim_and_removing_the_cap_has_a_cost(self):
        saved = study.read()
        for years in (study.MAIN, study.EXTRA):
            for size in study.SIZES:
                for w in study.WATCH:
                    r = study.totals(saved, size, w, years)
                    a = r["arms"]
                    self.assertEqual(a["public"]["paired_target"], size <= 20)
                    for name in study.SOURCES:
                        limited, free = a[name], a[name + "_uncapped"]
                        self.assertLessEqual(
                            limited["both_within3h"], free["both_within3h"]
                        )
                        self.assertEqual(
                            limited["requests"] + limited["skipped"], free["requests"]
                        )
                        self.assertEqual(limited["bytes"], free["bytes"])
            a = study.totals(saved, 500, "all", years)["arms"]
            self.assertLess(a["public"]["both_within3h"], a["hourly"]["within3h"] / 2)
            self.assertGreater(
                a["public_uncapped"]["both_within3h"], a["hourly"]["within3h"] * 0.99
            )

    def test_reject_budget_or_cost_tampering(self):
        saved = study.read()
        for path in (
            ("counts", "watched"),
            ("counts", "all_frames"),
            ("arms", "pages", "requests"),
            ("arms", "matched", "bytes"),
            ("arms", "public", "skipped"),
        ):
            doc = deepcopy(saved)
            target = doc["panels"]["2019"]["100"]["tenth"]
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] += 1
            with self.subTest(keys=path), self.assertRaises(ValueError):
                study.check(doc)
