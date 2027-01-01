"""Boundaries and counterexamples for antecedent-cart eligibility."""

import random
import unittest
from collections import Counter

from optional import catch_renew_cartlink_history as h

D = h.DAY
T = h.WEEK + 100
SEED = ("view", 1, 1, 100)
ADD = ("cart", 1, 1, 100)
DROP = ("view", 1, 2, 95)
PEEK = ("view", 1, 3, 100)
SECOND = ("cart", 2, 1, 100)


def run(*seq, end=T + 3 * D):
    data = h.analyze("cosmetics", ((T + t, b) for t, b in seq), end=end)
    return data["cohorts"]["other"]


class CartLinkHistory(unittest.TestCase):
    def test_single(self):
        g = run((-2, [ADD, SEED]), (0, [DROP]), (1, [SEED]))
        self.assertEqual(g["intersection"]["oneAdd"], 1)
        self.assertEqual(g["return"]["one"]["next.view"], 1)
        self.assertEqual(g["cart"]["oneAdd"], 1)

    def test_multi(self):
        g = run(
            (-2, [ADD, SEED, SECOND]),
            (0, [DROP]),
            (100, [("remove_from_cart", 1, 1, 95)]),
        )
        self.assertEqual(g["intersection"]["singleton"], 0)
        self.assertEqual(g["return"]["many"]["next.remove_from_cart"], 1)

    def test_unresolved_repetition(self):
        for seq in [((-3, [ADD, ADD, SEED]),), ((-3, [ADD]), (-2, [ADD, SEED]))]:
            g = run(*seq, (0, [DROP]))
            self.assertEqual(g["return"]["repeat"]["events"], 1)
            self.assertEqual(g["cart"]["events"], 1)

    def test_another_discount_at_add(self):
        g = run((-2, [SEED, ("cart", 1, 1, 96)]), (0, [DROP]))
        self.assertEqual(g["return"]["otherCart"]["events"], 1)
        self.assertEqual(g["cart"]["events"], 0)
        self.assertEqual(g["intersection"]["singleOneAddAnyPrice"], 1)

    def test_same_second(self):
        g = run((-2, [SEED]), (0, [DROP, ADD]))
        self.assertEqual(g["cart"]["events"], 0)
        self.assertEqual(g["return"]["sameSecondCart"]["events"], 1)
        for a in ([DROP, ("view", 1, 1, 95)], [("view", 1, 1, 95), DROP]):
            g = run((-2, [SEED, ADD]), (0, a))
            self.assertEqual(g["view"]["events"], 0)
            self.assertEqual(g["view"]["sameSecondView"], 1)

    def test_remove_cancels(self):
        for kind in ("purchase", "remove_from_cart"):
            for price in (0, 100):
                g = run((-2, [SEED, ADD]), (0, [DROP, ADD, (kind, 1, 1, price)]))
                self.assertEqual(g["view"]["events"], 0)
                self.assertEqual(g["cart"]["events"], 0)
        g = run((-2, [SEED, ADD, SECOND]), (-1, [("purchase", 2, 1, 100)]), (0, [DROP]))
        self.assertEqual(g["intersection"]["oneAdd"], 1)

    def test_expiry_and_refresh(self):
        for extra in (-1, 0):
            g = run((-h.WEEK, [SEED, ADD]), (-1 + extra, [PEEK]), (0, [DROP]))
            self.assertEqual(g["cart"]["events"], 0)
        g = run((-h.WEEK, [SEED, ADD]), (-1, [SEED, ADD]), (0, [DROP]))
        self.assertEqual(g["intersection"]["singleton"], 1)
        self.assertEqual(g["intersection"]["oneAdd"], 0)
        g = run((-h.WEEK, [SECOND]), (-1, [SEED, ADD]), (0, [DROP]))
        self.assertEqual(g["intersection"]["oneAdd"], 1)

    def test_unordered_or_ambiguous(self):
        with self.assertRaises(ValueError):
            run((-1, [SEED]), (-1, [DROP]))
        for price in (0, 1, 94):
            g = run((-2, [SEED, ADD]), (0, [DROP, ("view", 1, 4, price)]), (1, [DROP]))
            self.assertEqual(g["cart"]["events"], 0)
            self.assertEqual(g["view"]["events"], 0)

    def test_day_boundary(self):
        for d, n in ((D, 1), (D + 1, 0)):
            g = run((-d, [SEED, ADD]), (0, [DROP]))
            self.assertEqual(g["cart"]["events"], n)
        g = run((-1, [SEED]), (0, [DROP]), (D, [SEED, ADD]))
        self.assertEqual(g["return"]["noCart"]["next.multiple"], 1)
        g = run((-1, [SEED]), (0, [DROP]), (D + 1, [ADD]))
        self.assertEqual(g["return"]["noCart"]["next.cart"], 0)
        g = run((-1, [SEED]), (0, [DROP]), (1, [ADD]), end=T + D)
        self.assertEqual(g["return"]["noCart"]["censored"], 1)
        self.assertEqual(g["return"]["noCart"]["next.cart"], 0)

    def test_drop_is_consumed(self):
        g = run((-1, [SEED, ADD]), (0, [DROP]), (1, [PEEK]), (2, [DROP]))
        self.assertEqual(g["cart"]["events"], 1)
        self.assertEqual(g["view"]["priorCart"], 1)

    def test_curve(self):
        xs = [1, 2, 3, 4, 5, 6, 9, 10, 11, 20, 21, 50]
        table = Counter()
        for i in xs:
            h.profile(table, D, i - 1, 1, True)
            h.profile(table, h.HOUR + 1, i - 1, 2, True)
            h.profile(table, 1, i - 1, 1, False)
        for n in h.CAPS:
            k = sum(i <= n for i in xs)
            self.assertEqual(h.volume(table, n), 2 * k)
            self.assertEqual(h.volume(table, n, age="hour"), 0)
            self.assertEqual(h.volume(table, n, once=True, age="day"), k)
        self.assertEqual(h.volume(table), len(xs) * 2)
        with self.assertRaises(ValueError):
            h.volume(table, 4)

    def test_each_active_item_once(self):
        for count in (1, 2, 3, 5, 10, 11, 19, 20, 21, 22):
            rows = [("cart", i, 1, 100) for i in range(1, count + 1)]
            g = run((-1, [SEED, *rows]), (0, [DROP]))
            for name in ("cart", "intersection"):
                self.assertEqual(h.each_volume(g[name], 10), int(count <= 10))
                self.assertEqual(h.each_volume(g[name], 20), int(count <= 20))
                self.assertEqual(h.each_volume(g[name]), 1)

    def test_each_excludes_repeat_elsewhere(self):
        for seq in [((-4, [SECOND, SECOND]),), ((-4, [SECOND]), (-3, [SECOND]))]:
            g = run(*seq, (-1, [SEED, ADD]), (0, [DROP]))
            self.assertEqual(h.each_volume(g["intersection"]), 0)
            self.assertEqual(h.volume(g["intersection"], 2, once=True), 1)
            g = run(
                *seq,
                (-2, [("remove_from_cart", 2, 1, 100)]),
                (-1, [SECOND, SEED, ADD]),
                (0, [DROP]),
            )
            self.assertEqual(h.each_volume(g["intersection"]), 1)
        g = run((-h.WEEK, [SECOND, SECOND]), (-1, [ADD, SEED]), (0, [DROP]))
        self.assertEqual(h.each_volume(g["intersection"]), 1)

    def test_each_independent_suffix(self):
        # Build a separate reverse scanner for unresolved runs of additions.
        rng = random.Random(374)
        for _ in range(150):
            additions = []
            for t in range(100):
                key = rng.randint(2, 20)
                kind = rng.choice(["cart", "cart", "purchase", "remove_from_cart"])
                additions.append((t * 36000, [(kind, key, 1, 100)]))
            t = 100 * 36000
            history = [*additions, (t - 1, [SEED, ADD]), (t, [DROP])]
            g = run(*history, end=T + t + 5)
            distinct = 1
            repeated = False
            for key in range(2, 21):
                new = t
                count = 0
                for moment, [(event, sku, _, _)] in reversed(additions):
                    if sku != key:
                        continue
                    if new - moment >= h.WEEK or event != "cart":
                        break
                    count += 1
                    new = moment
                distinct += int(count > 0)
                repeated |= count > 1
            # This clock falls in November.
            cohort = h.analyze(
                "cosmetics", ((T + ts, rows) for ts, rows in history), T + t + 5
            )["cohorts"]["november"]
            self.assertNotIn("intersection", g)
            for limit in (1, 2, 3, 5, 10, 20):
                x = cohort["intersection"]
                self.assertEqual(h.volume(x, limit, once=True), int(distinct <= limit))
                self.assertEqual(
                    h.each_volume(x, limit), int(distinct <= limit and not repeated)
                )

    def test_each_ledger(self):
        sample = {
            "markets": {
                "demo": {
                    "cohorts": {"other": run((-1, [SEED, ADD, SECOND]), (0, [DROP]))}
                }
            }
        }
        each = h.separate(sample, each=True)["tables"]["other"]
        tab = h.separate(sample)["tables"]["other"]
        h.verify_each(tab, each)
        each["cart"]["each.hour.2"] += 1
        with self.assertRaises(ValueError):
            h.verify_each(tab, each)

    def test_scope_tamper(self):
        a = h.check()["markets"]["cosmetics"]["cohorts"]["november"]
        tab = h.load(h.SCOPE, h.SCOPE_PIN)["tables"]["november"]
        a["view"]["events"] += 1
        with self.assertRaises(ValueError):
            h.verify_counts(a, tab)
        a["view"]["events"] -= 1
        tab["intersection"]["scope.once.day.1"] += 1
        with self.assertRaises(ValueError):
            h.verify_counts(a, tab)

    def test_return_period(self):
        for period, lag in (("hour", h.HOUR), ("day", h.HOUR + 1)):
            a = run((-1, [SEED, ADD]), (0, [DROP]), (lag, [("purchase", 1, 1, 95)]))
            self.assertEqual(a["return"]["one"]["nextIn." + period], 1)
            self.assertEqual(a["return"]["one"]["next.purchase"], 1)

    def test_reported_total(self):
        record = h.check()
        self.assertEqual(sum(record["files"].values()), 21577969)

    def test_independent_rolling_oracle(self):
        # One target user never witnesses the price drop. Replay the full
        # prefix at every change; no incremental queues or retained counts.
        rng = random.Random(614)
        for _ in range(60):
            seq = []
            now = 0
            for _i in range(50):
                now += rng.choice([2, 900, 4200, DAY_PLUS])
                event = rng.choice(
                    [
                        SEED,
                        ADD,
                        SECOND,
                        DROP,
                        ("view", 1, 2, 100),
                        ("cart", 1, 1, 90),
                        ("remove_from_cart", 1, 1, 100),
                        ("purchase", 2, 1, 110),
                    ]
                )
                seq.append((now, [event]))
            g = run(*seq, end=T + now + 1)
            target = Counter()
            prev = None
            last_hit = -1
            for j, (ts, [(event, sku, acct, p)]) in enumerate(seq):
                if event != "view":
                    continue
                if (
                    p == 95
                    and acct == 2
                    and prev
                    and prev[1] == 100
                    and ts - prev[0] <= D
                ):
                    live = {}
                    view = None
                    for t, [(kind, key, user, price)] in seq[:j]:
                        if user != 1 or ts - t >= h.WEEK:
                            continue
                        if kind == "view":
                            view = t
                        elif kind == "cart":
                            live[key] = price
                        else:
                            live.pop(key, None)
                            if key == 1:
                                view = None
                    if view is not None and view > last_hit:
                        last_hit = ts
                        target["events"] += 1
                        target["priorCart"] += int(1 in live)
                        target["singleton"] += int(live == {1: 100})
                prev = ts, p
            self.assertEqual(
                [g["view"][k] for k in ("events", "priorCart")],
                [target[k] for k in ("events", "priorCart")],
            )
            self.assertEqual(
                g.get("intersection", {}).get("singleton", 0), target["singleton"]
            )


DAY_PLUS = D + 1
if __name__ == "__main__":
    unittest.main()
