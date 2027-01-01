"""Aggregate and counterexample checks for public change markers."""

import json
import unittest

from optional import pulse_history as p


class PulseHistory(unittest.TestCase):
    def test_retail_matches_board(self):
        d = json.loads(p.REPORT.read_bytes())
        p.verify_retail(d)
        b = json.loads(p.board.REPORT.read_bytes())
        for month, group in d["months"].items():
            ref = b["months"][month]["panels"]["main"]["days"]
            for day, prior in zip(group["days"], ref, strict=True):
                r = day["counts"]
                old = dict(zip(b["columns"], prior, strict=True))
                for k in ("users", "hits", "watches"):
                    self.assertEqual(r[k], old[k])
                self.assertEqual(r["unavailable"], old["unknown"])
                self.assertEqual(day["reads"]["direct"]["get"], old["personal"])
        counts = d["summary"]["counts"]
        self.assertEqual(
            (counts["users"], counts["watches"], counts["hits"]), (101449, 186780, 1592)
        )
        self.assertEqual(
            counts["cold_hits"] + counts["after_gap_hits"] + counts["known_hits"], 1592
        )
        costs = d["summary"]["reads"]
        self.assertEqual(
            costs["item"]["get"],
            counts["cold_get"] + counts["unknown_users"] + counts["certain_edits"],
        )
        for row in costs.values():
            self.assertEqual(row["model_bytes"], row["feed_bytes"] + 8 * row["rows"])
            self.assertEqual(
                row["with_common_checks"] - row["pull_requests"], 14084 + 1592
            )

    def test_extraneous_edit_and_nested_groups(self):
        before = dict.fromkeys(range(101), 200)
        today = {**before, 42: 195}
        tasks = [[(40, False)], [(91, False)], [(100, False)], [(42, True)]]
        _, a = p.step(before, today, {k: k for k in before}, tasks, False)
        self.assertEqual([a["reads"][k]["get"] for k in p.LEVELS], [4, 3, 2, 1])
        self.assertEqual([a["reads"][k]["unrelated"] for k in p.LEVELS], [3, 2, 1, 0])
        self.assertEqual(a["reads"]["values"]["rows"], 0)

    def test_absent_conflict_and_reentry(self):
        days = p.replay_retail(
            [3, 7, 9],
            [(0, [(3, 5, 3), (7, 5, 3), (9, 5, None)])],
            [{3: 10, 7: 10}, {3: 0}, {3: 5, 7: 5}],
        )
        r = days[2]["counts"]
        self.assertEqual(
            (r["changes"], r["after_absent_hits"], r["after_conflict_hits"]), (0, 1, 1)
        )
        self.assertEqual(r["item_price_only_hits"], 0)
        self.assertEqual(days[2]["reads"]["item"]["rows"], 3)
        self.assertEqual(days[2]["reads"]["values"]["rows"], 1)
        self.assertEqual(days[1]["reads"]["item"]["rows"], 3)

    def test_latest_handles_out_of_order_and_ties(self):
        day = {}
        for t, value in (("10", 10), ("09", 15), ("10", 10), ("10", 23), ("10", 10)):
            p.record_latest(day, 4, t, value)
        self.assertEqual(day[4], ("10", 0))
        p.record_latest(day, 4, "11", 24)
        self.assertEqual(day[4], ("11", 24))

    def test_over_hundred_and_new_slot(self):
        wanted = [(i, 50, None) for i in range(101)]
        days = p.replay_retail(
            range(101),
            [(0, wanted)],
            [dict.fromkeys(range(101), 60), dict.fromkeys(range(102), 60)],
        )
        self.assertEqual(days[0]["reads"]["item"]["get"], 2)
        self.assertEqual(days[1]["reads"]["item"]["get"], 0)
        self.assertEqual(days[1]["reads"]["store"]["get"], 2)
        self.assertEqual(days[1]["reads"]["hundred"]["rows"], 1)
        self.assertEqual(days[1]["reads"]["gap_only"]["rows"], 101)

    def test_intraday_matches_real_prices(self):
        data = json.loads(p.INTRADAY.read_bytes())
        p.verify_intraday(data)
        earlier = json.loads(
            p.spot.REPORT.with_name("surprise-bands.json").read_bytes()
        )[p.MONTH]
        self.assertEqual(
            earlier["source"]["enrolled_products"], data["source"]["products"]
        )
        self.assertEqual(
            earlier["targets_bps"]["100"]["policies"]["blackout"]["all"][0],
            data["runs"]["900"]["summary"]["edits"],
        )
        for r in data["runs"].values():
            self.assertEqual(r["all_polls"], r["windows"] * 7039)
        self.assertEqual(data["runs"]["900"]["summary"]["store_wake"], 20948064)

    def test_short_lived_reversal_and_tail_group(self):
        products = [[] for _ in range(101)]
        products[100] = [(1, 90, 80), (899, 80, 90), (900, 90, 89)]
        tail = p.hourly(products, 900, 1)
        r = tail["summary"]
        self.assertEqual((r["edits"], r["events"], r["reversals"]), (3, 2, 1))
        self.assertEqual([r[k + "_wake"] for k in p.LEVELS], [202, 2, 2, 2])
        self.assertEqual(tail["store_quiet_max"], 94)
        self.assertEqual(tail["uninterrupted"], 100)
        self.assertEqual(p.longest_silence([3, 6], 9), 3)
        self.assertEqual(p.longest_silence([], 8), 8)
        self.assertEqual(p.slot_cost(1000, {1}, 1), 4)
        self.assertEqual(p.slot_cost(1000, set(range(100)), 10), 13)

    def test_tampering(self):
        d = json.loads(p.REPORT.read_bytes())
        d["months"]["2019-Nov"]["days"][1]["counts"]["known_hits"] += 1
        d["summary"] = p.total_retail(
            [day for v in d["months"].values() for day in v["days"]]
        )
        with self.assertRaises(ValueError):
            p.verify_retail(d)
        d = json.loads(p.INTRADAY.read_bytes())
        d["runs"]["900"]["days"][0]["store_wake"] -= 1
        d["runs"]["900"]["summary"]["store_wake"] -= 1
        with self.assertRaises(ValueError):
            p.verify_intraday(d)

    def test_last_second_observations(self):
        d = json.loads(p.REPORT.read_bytes())
        last = json.loads(p.LAST.read_bytes())
        p.verify_latest(last, d)
        last["2019-Nov"]["moved"]["new"] += 1
        with self.assertRaises(ValueError):
            p.verify_latest(last, d)

    def test_sampling_costs_by_direct_enumeration(self):
        # Check mixed batch sizes, final partial groups and slot boundaries by
        # enumerating each subscriber and each hour, independent of group_ids.
        n = 117
        events = [
            [(i * 137, 70, 71), (82800 + i, 71, 70)] if i % 3 else [] for i in range(n)
        ]
        result = p.hourly(events, 3600, 1)
        for name, width in (("store", n), ("hundred", 100), ("ten", 10), ("item", 1)):
            wakes = 0
            for j in range(24):
                for sku in range(n):
                    start = (sku // width) * width
                    wakes += any(
                        j * 3600 <= t < (j + 1) * 3600
                        for seq in events[start : start + width]
                        for t, _, _ in seq
                    )
            self.assertEqual(result["summary"][name + "_wake"], wakes)
        data = json.loads(p.INTRADAY.read_bytes())
        quarter = data["runs"]["900"]
        s = quarter["summary"]
        self.assertEqual(
            s["item_bytes"] * quarter["subscriptions"] + 8 * s["item_wake"], 18433903452
        )
        self.assertEqual(
            quarter["all_polls"] * 8 * quarter["subscriptions"], 1179627379968
        )
