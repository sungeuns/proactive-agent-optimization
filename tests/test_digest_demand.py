"""No raw buyer or product records are needed for the digest replay checks."""

import json
import random
import unittest
from collections import Counter

from optional import digest_demand as dd
from optional import pool_interest as p


def insert(panel, day, item, user=1, price="10", event="view"):
    p.collect(panel, day, event, item, user, price)


class DigestDemand(unittest.TestCase):
    def test_reference_ambiguity_is_sticky_for_that_day(self):
        panel = p.new_panel()
        for item in range(1, 6):
            for d in [0, 1]:
                insert(panel, d, item)
        insert(panel, 2, 1, 2, price="11")
        insert(panel, 2, 1, 2, price="10")
        insert(panel, 2, 2, price="0")
        insert(panel, 14, 3, price="9.5")
        insert(panel, 14, 3, 2, price="9.4")
        insert(panel, 15, 3, price="9.5")
        insert(panel, 14, 4, price="9.51")
        s = dd.simulate(panel)
        self.assertEqual(s["store"]["unusable_reference"], 2)
        self.assertEqual(s["store"]["later"], {"invalid": 0, "usable": 2, "absent": 1})
        self.assertEqual(s["store"]["new_by_day"], [0, 1] + [0] * 12)
        self.assertEqual(s["repeat"]["missing_shop_reference"], 2)
        self.assertEqual(s["repeat"]["users"]["items"], 3)

    def test_no_interest_from_repeats_on_one_date_or_purchase(self):
        panel = p.new_panel()
        for day in [1, 1, 2]:
            insert(panel, day, 1)
        insert(panel, 4, 1, event="purchase")
        for _ in range(3):
            insert(panel, 2, 2)
        insert(panel, 3, 2, event="cart")
        insert(panel, 3, 2, event="remove_from_cart")
        insert(panel, 2, 3, event="cart")
        s = dd.simulate(panel)
        self.assertEqual(s["repeat"]["users"]["count"], 0)
        self.assertEqual(s["cart"]["users"]["items"], 1)
        self.assertEqual(s["any"]["users"]["items"], 1)
        self.assertEqual(s["cart"]["active_user_days"]["max"], 0)

    def test_last_personal_price_and_registration_price_can_differ(self):
        panel = p.new_panel()
        for item, late, drop in [
            (1, "9", "9"),
            (2, "11", "10"),
            (3, "9", "8"),
            (4, "9", "9"),
        ]:
            for d in [0, 1]:
                insert(panel, d, item)
            insert(panel, 13, item, 2, price=late)
            insert(panel, 14, item, price=drop)
            if item == 4:
                insert(panel, 15, item, price="8")
        s = dd.simulate(panel)["repeat"]
        self.assertEqual(
            s["per_view"],
            {
                "excluded": 0,
                "personal": 3,
                "same": 1,
                "other": 1,
                "miss": 1,
                "extra": 1,
            },
        )
        self.assertEqual(s["active_user_days"]["items"], 3)

    def test_popularity_ignores_future_views(self):
        panel = p.new_panel()
        for item in [1, 2]:
            insert(panel, 1, item)
            insert(panel, 14, item, price="9.5")
        insert(panel, 2, 2)
        for _ in range(5):
            insert(panel, 14, 1, price="9.5")
        s = dd.simulate(panel, caps=(1,))["repeat"]
        self.assertEqual(
            s["capacity"]["1"],
            {
                "catalog": 0,
                "popular": 1,
                "local": 1,
                "page_msgs": 1,
                "page_rows": 1,
                "page_count": 1,
            },
        )

    def test_direct_enumeration_of_daily_and_individual_messages(self):
        rng = random.Random(727)
        panel = p.new_panel()
        # Initial observations of all products by a single non-repeat viewer.
        catalog = list(range(41))
        for item in catalog:
            insert(panel, 0, item, user=0)
        interested = {}
        popular = Counter(catalog)
        for user in range(1, 15):
            interested[user] = set(rng.sample(catalog, rng.randint(1, 29)))
            for item in interested[user]:
                for day in (2, 4):
                    insert(panel, day, item, user=user)
                    popular[item] += 1
        daily = [[] for _ in range(14)]
        for item in catalog:
            d = rng.randrange(5)
            if d != 4:
                daily[d].append(item)
                for ahead in range(3):
                    insert(panel, 14 + d + ahead, item, user=100, price="8")
        limits = (1, 3, 7, 25, 40, 41, 100)
        s = dd.simulate(panel, caps=limits)["repeat"]
        for cap in limits:
            result = Counter()
            for watched in interested.values():
                pages = [set(catalog[i : i + cap]) for i in range(0, len(catalog), cap)]
                subs = [g for g in pages if watched & g]
                result["page_count"] += len(subs)
                for day in daily:
                    result["catalog"] += len(set(day[:cap]) & watched)
                    prior = sorted(day, key=lambda item: (-popular[item], item))
                    result["popular"] += len(set(prior[:cap]) & watched)
                    result["local"] += len([i for i in day if i in watched][:cap])
                    visible = set()
                    for page in subs:
                        body = set(day) & page
                        if body:
                            result["page_msgs"] += 1
                            result["page_rows"] += len(body)
                            visible.update(body & watched)
                    self.assertEqual(visible, set(day) & watched)
            self.assertEqual(s["capacity"][str(cap)], dict(result))

    def test_raw_missing_is_not_a_drop(self):
        panel = p.new_panel()
        insert(panel, 3, 2)
        insert(panel, 14, 2, price="0")
        insert(panel, 14, 3, price="1")
        s = dd.simulate(panel)
        self.assertEqual(s["store"]["later"], {"invalid": 1, "usable": 0, "absent": 0})
        self.assertEqual(s["store"]["first_hits"], 0)

    def test_distribution_order_and_ties(self):
        h = dd.spread(Counter([1, 2, 2, 12, 16, 18, 23, 26, 27, 48]))
        self.assertEqual(
            (h["p50"], h["p90"], h["p99"], h["ge16"], h["ge48"]), (16, 27, 48, 6, 1)
        )
        self.assertEqual(dd.quantile({}, 99), 0)

    def test_existing_aggregates(self):
        data = json.loads(dd.OUT.read_bytes())
        dd.check(data)
        self.assertEqual(dd.render(data), dd.OUT.read_bytes())
        for month in dd.MONTHS:
            self.assertEqual(data[month]["source"]["sha256"], dd.MONTHS[month])
        data["2019-Nov"]["repeat"]["capacity"]["192"]["local"] = 0
        with self.assertRaises(ValueError):
            dd.check(data)


class DemandLayout(unittest.TestCase):
    def test_complete_and_truncated_boundaries_are_separate(self):
        from optional import digest_demand_layout as study

        for cap in study.LIMITS:
            for layout in study.digest.FORMATS:
                max_items = study.fit(layout, cap)
                self.assertLessEqual(len(study.template(max_items, layout)), cap)
                if max_items < study.WIDTH:
                    self.assertGreater(len(study.template(max_items + 1, layout)), cap)
                self.assertLessEqual(max_items, study.seen(study.WIDTH, layout, cap))
        self.assertLess(
            study.fit("lead", 20000), study.seen(study.WIDTH, "lead", 20000)
        )

    def test_one_message_cut_and_next_message_start(self):
        from optional import digest_demand_layout as study

        width = study.WIDTH
        last = study.seen(width, "html", 20000)
        numeric = [0] * (width + 1)
        numeric[last - 1] = 1
        numeric[last] = 2
        numeric[-1] = 5
        ranked = sorted(numeric, reverse=True)
        pairs = [(numeric, ranked), ([], [])]
        r = study.layout_counts(pairs, "html", 20000)
        self.assertEqual((r["id"], r["id_first"]), (6, 1))
        self.assertEqual((r["popular"], r["popular_first"]), (8, 8))
        self.assertEqual((r["complete"], r["messages"]), (1, 2))

    def test_no_price_rows_in_empty_market(self):
        from optional import digest_demand_layout as study

        r = study.layout_counts([([], [])], "table", 4000)
        self.assertEqual(r["id"], 0)
        self.assertEqual(r["messages"], 0)
        self.assertEqual(r["fit_bytes"], 0)

    def test_verified_activity_and_layout_match(self):
        from optional import digest_demand_layout as study

        source = json.loads(dd.OUT.read_bytes())
        doc = json.loads(study.FILE.read_bytes())
        study.check(doc, source)
        for month, values in doc.items():
            table = values["20000"]["table"]
            self.assertEqual(
                table["id"], source[month]["repeat"]["active_user_days"]["items"]
            )
            self.assertEqual(
                table["id_first"], source[month]["repeat"]["capacity"]["384"]["catalog"]
            )
            self.assertEqual(table["complete"], table["messages"])


class DemandFirst(unittest.TestCase):
    def test_first_day_multiple_items_single_user(self):
        from optional import digest_demand_first as study

        panel = p.new_panel()
        for sku in [2, 3, 4]:
            for day in [0, 1]:
                insert(panel, day, sku)
        insert(panel, 14, 2, price="9")
        insert(panel, 14, 3, price="9")
        insert(panel, 15, 4, price="9")
        result = study.analyze(panel)
        self.assertEqual(result["small"]["people"], 1)
        self.assertEqual(result["small"]["offers"], 2)
        self.assertEqual(result["small"]["20000"]["only"]["id"]["visible"], 1)

    def test_first_message_and_complete_body_are_independent(self):
        from optional import digest_demand_first as study

        data = [(3, [[(1, 0, 15), (0, 0, 384)], [(0, 350, 384), (0, 1, 384)]])]
        by_id = study.distinct(data, "html", 20000)
        self.assertEqual(
            by_id["id"], {"visible": 1, "first": 0, "first_complete": 0, "complete": 1}
        )
        self.assertEqual(
            by_id["popular"],
            {"visible": 1, "first": 1, "first_complete": 0, "complete": 0},
        )

    def test_compact_only_listing_keeps_visible_row_count(self):
        from optional import digest_demand_first as study

        for cap in (4000, 20000):
            self.assertEqual(
                study.bounds(384, "only", cap)[0], study.bounds(384, "lead", cap)[0]
            )
        self.assertEqual(study.bounds(384, "lead", 20000)[1], 0)
        self.assertEqual(study.bounds(384, "only", 20000)[1], 384)

    def test_verified_distinct_people(self):
        from optional import digest_demand_first as study

        totals = json.loads(study.OUT.read_bytes())
        reference = json.loads(dd.OUT.read_bytes())[study.MONTH]
        study.check(totals, reference)
        self.assertLess(
            totals["all"]["people"], reference["repeat"]["active_user_days"]["count"]
        )
