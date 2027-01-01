"""Cross-check public catalog selection against direct and adversarial histories."""

import random
import unittest
from collections import Counter
from unittest.mock import patch

from optional import catch_renew_watchlist_history as h
from optional import catch_renew_watchlist_history_budget as budget
from optional import catch_renew_watchlist_history_change as c

D, W = h.DAY, h.WEEK
T = W + 100


def view(key=1, who=1, price=100):
    return "view", key, who, price


def replay(*events):
    track = c.Track()
    diary, audit = h.collect(((T + t, rows) for t, rows in events), 10, track)
    return track, diary, audit


def measure(track, end=W + D):
    return c.evaluate("cosmetics", track.rows, end)["other"]


class WatchlistPublication(unittest.TestCase):
    def test_denominator(self):
        track, diary, audit = replay((-D, [view()]), (0, [view(who=3, price=95)]))
        self.assertEqual(audit["drops"], 1)
        self.assertEqual(diary[7].crossings, {(1, 6, "day"): 1})
        self.assertEqual(track.rows[0].hits, 1)

    def test_new_item_before_registration(self):
        _, diary, _ = replay((-200, [view()]), (0, [view(who=2, price=95)]))
        grid = h.publish("cosmetics", diary)["other"]["policies"]["week"]["100"]
        self.assertEqual(grid["drop"], 1)
        self.assertEqual(grid["registration"], 0)
        self.assertEqual(grid["both"], 0)

    def test_new_item_on_drop_day(self):
        _, diary, _ = replay((-2, [view()]), (0, [view(who=2, price=95)]))
        g = h.publish("cosmetics", diary)["other"]
        self.assertEqual(g["audit"]["new"], 1)
        self.assertEqual(g["policies"]["week"]["all"]["drop"], 0)
        self.assertEqual(g["policies"]["calendar"]["100"]["drop"], 1)

    def test_insensitive_to_future(self):
        diary = [h.Journal() for _ in range(11)]
        diary[0].views[900] = 10000
        diary[1].views.update({2: 3, 1: 1, 6: 3})
        diary[1].drops[6] = 1
        diary[7].views.update({5: 2, 1: 2})
        rank = h.order(diary, 8, {})
        self.assertEqual(list(rank["week"]), [1, 2, 6, 5])
        self.assertEqual(list(rank["day"]), [1, 5, 2, 6])
        self.assertEqual(list(rank["declines"]), [6, 1, 2, 5])
        for day in diary[8:]:
            day.views[5] = 999999
            day.drops[900] = 999999
            day.crossings[5, 7, "day"] = 999999
        self.assertEqual(rank, h.order(diary, 8, {}))

    def test_midway_absent(self):
        diary = [h.Journal() for _ in range(10)]
        diary[6].views[1] = 5
        diary[7].views.update({i: 100 for i in range(2, 102)})
        diary[8].views[1] = 105
        diary[9].crossings[1, 7, "week"] = 2
        diary[9].drops[1] = 1
        g = h.publish("cosmetics", diary)["other"]["policies"]["week"]
        self.assertEqual(g["100"]["both"], 2)
        self.assertEqual(g["100"]["continuous"], 0)
        self.assertEqual(g["100"]["insertions"], 102)
        self.assertEqual(g["200"]["continuous"], 2)

    def test_all_same_second_orders(self):
        one = view(who=2, price=95)
        two = view(who=3, price=94)
        for a, b in ((one, two), (two, one)):
            track, _, _ = replay((-1, [view()]), (0, [a, b]))
            self.assertFalse(track.rows)

    def test_both_ends_excluded(self):
        for when in (-D - 1, -W):
            track, _, _ = replay((when, [view()]), (0, [view(who=2, price=95)]))
            self.assertFalse(track.rows)
        track, _, _ = replay(
            (-W, [view()]), (-1, [view(who=2)]), (0, [view(who=3, price=95)])
        )
        self.assertEqual(track.rows[0].hits, 1)

    def test_equivalence_cartlink(self):
        rng = random.Random(375)
        for _ in range(35):
            seq = []
            for t in range(180):
                batch = [
                    (
                        rng.choice(
                            ["view"] * 6 + ["cart", "purchase", "remove_from_cart"]
                        ),
                        rng.randrange(3),
                        rng.randrange(4),
                        rng.choice([0, 90, 95, 100]),
                    )
                    for _ in range(rng.randint(1, 4))
                ]
                seq.append((t * 6000, batch))
            base = h.prior.analyze("cosmetics", seq, 14 * D)
            track = c.Track()
            diary, audit = h.collect(seq, 14, track)
            views = base["cohorts"]["other"]["view"]
            self.assertEqual(audit["sameSecondView"], views["sameSecondView"])
            self.assertEqual(sum(r.hits for r in track.rows), views["events"])
            self.assertEqual(audit["viewStarts"], base["audit"]["viewStarts"])
            self.assertEqual(sum(g.crossings.total() for g in diary), views["events"])

    def test_changes_replace(self):
        track, _, _ = replay(
            (-1, [view()]), (0, [view(who=2, price=95)]), (60, [view(who=3, price=90)])
        )
        tab = measure(track)
        self.assertEqual(tab["1"]["60"]["events"]["changed"], 1)
        self.assertEqual(tab["1"]["60"]["events"]["held"], 1)
        self.assertEqual(tab["1"]["60"]["events"]["evicted"], 0)

    def test_changed_before_reconfirmation(self):
        track, _, _ = replay(
            (-1, [view()]),
            (0, [view(who=2, price=95)]),
            (61, [view()]),
            (62, [view(price=95)]),
        )
        tab = measure(track)
        self.assertEqual(tab["100"]["60"]["events"]["held"], 1)
        self.assertEqual(tab["100"]["60"]["events"]["observedAgain"], 0)
        self.assertEqual(tab["100"]["300"]["events"]["changed"], 1)

    def test_confirmation_limits(self):
        for delta in (59, 60, D - 1, D, D + 1):
            track, _, _ = replay(
                (-1, [view()]), (0, [view(who=2, price=95)]), (delta, [view(price=95)])
            )
            hit = measure(track)["100"]["60"]["events"]
            self.assertEqual(hit["observedAgain"], int(60 <= delta < D))
            self.assertEqual(hit["held"], 1)

    def test_observation_edge(self):
        track, _, _ = replay((D - 161, [view()]), (D - 160, [view(who=2, price=95)]))
        hit = measure(track)["all"]["60"]["events"]
        self.assertEqual(hit["unobserved"], 1)
        self.assertEqual(hit["held"], 0)

    def test_same_time_eviction_admits_drop_without_watches(self):
        for keys in (range(1, 102), range(101, 0, -1)):
            track, _, _ = replay(
                (-1, [view(k) for k in keys]),
                (0, [view(1, 2, 95), *[view(k, 1, 95) for k in keys if k != 1]]),
            )
            tab = measure(track)
            self.assertEqual(tab["100"]["60"]["events"]["evicted"], 1)
            self.assertEqual(tab["100"]["60"]["changes"]["held"], 100)
            self.assertEqual(tab["all"]["60"]["events"]["held"], 1)

    def test_eviction_is_final(self):
        rows = [
            c.Drop(T, 1, 50, 1, T + 100, T),
            c.Drop(T + 10, 2, 90, 1, T + 11, T + 10),
        ]
        self.assertEqual(c.loss_times(rows, 1), {0: T + 10})

    def test_independent_second_by_second(self):
        rng = random.Random(735)
        for _ in range(30):
            rows = []
            end_by_key = Counter()
            for t in range(110):
                for key in sorted(rng.sample(range(140), rng.randrange(12))):
                    if end_by_key[key] <= t:
                        end_by_key[key] = t + rng.randint(1, 80)
                        rows.append(c.Drop(t, key, 100, 1, end_by_key[key], t))
            for cap in (1, 10, 100, 1000):
                removed = {}
                ids = []
                for t in range(110):
                    ids = [idx for idx in ids if rows[idx].end > t]
                    ids.extend(i for i, r in enumerate(rows) if r.start == t)
                    for i in ids[:-cap]:
                        removed[i] = t
                    ids = ids[-cap:]
                self.assertEqual(removed, c.loss_times(rows, cap))

    def test_uniform_phase_integer_average(self):
        rows = [c.Drop(T + i, i, 50, 2, T + i + 41, T + i) for i in range(10)] + [
            c.Drop(T + 300, 20, 50, 9, T + 500, T + 300)
        ]
        grid = budget.evaluate("cosmetics", rows, W + D)["other"]["1"]
        for lag in c.LAGS:
            total = sum(
                r.hits for r in rows for j in range(1, lag + 1) if r.start + j < r.end
            )
            self.assertEqual(grid[str(lag)]["eventSeconds"], total)

    def test_uniform_phase_evicted_on_insert(self):
        rows = [c.Drop(T, i, 50, 1, T + 61, T) for i in range(101)]
        grid = budget.evaluate("cosmetics", rows, W + D)["other"]
        self.assertEqual(grid["1"]["60"]["eventSeconds"], 6000)
        self.assertEqual(grid["2"]["60"]["eventSeconds"], 6060)
        self.assertEqual(grid["1"]["300"]["events"], 0)

    def test_corrupt_publication(self):
        data, _ = h.check()
        g = data["markets"]["cosmetics"]["groups"]["november"]
        truth = h.prior.check()["markets"]["cosmetics"]["cohorts"]["november"]
        g["policies"]["week"]["100"]["continuous"] += 999999
        with self.assertRaises(ValueError):
            h.verify_group(g, truth)

    def test_integrated_replay(self):
        def stream(folder, name, files):
            files[name] = 3
            yield T - 1, [view(4839276, 7832564)]
            yield T, [view(4839276, 9532678, 90)]
            yield T + 60, [view(4839276, 7278945, 90)]

        with patch.object(h.prior, "timeline", stream):
            data, rotation, cost = h.generate(None)
        self.assertEqual(
            data["markets"]["cosmetics"]["groups"]["other"]["audit"]["events"], 1
        )
        for item in (data, rotation, cost):
            self.assertNotIn("4839276", str(item))
            self.assertNotIn("7832564", str(item))
        for name, groups in cost["markets"].items():
            for tag, table in groups.items():
                budget.verify(table, rotation["markets"][name]["groups"][tag])

    def test_cost_table_tamper(self):
        _, rotation = h.check()
        table = budget.check(rotation)["markets"]["cosmetics"]["november"]
        table["2"]["60"]["eventSeconds"] = 1
        with self.assertRaises(ValueError):
            budget.verify(table, rotation["markets"]["cosmetics"]["groups"]["november"])

    def test_corrupt_rotation(self):
        track, _, _ = replay((-1, [view()]), (0, [view(who=2, price=95)]))
        tab = measure(track)
        total = {"changes": 1, "events": 1}
        c.verify_table(tab, total)
        tab["100"]["60"]["events"]["observedAgain"] += 3
        with self.assertRaises(ValueError):
            c.verify_table(tab, total)


if __name__ == "__main__":
    unittest.main()
