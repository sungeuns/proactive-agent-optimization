"""Independent small calendars and the actual QuietBell consumer."""

import itertools
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_quietbell_data as q
from optional import catch_renew_quietbell_data_cost as costs
from tools import offerwatch_renew_quietbell_compare as csv_tool
from tools import offerwatch_renew_quietbell_gate as gate


def realize(rows, mode, *, period=4000, phase=1000, horizon=24000):
    meta = {
        "shop": "public",
        "zone": "test",
        "block": "g1",
        "codes": ["s1", "s2"],
        "until": horizon + 1001,
    }
    receiver = gate.Gate(meta, [["s1", 100], ["s2", 100]], mode, period, phase)
    prior = None
    calls = []
    seq = iter(sorted(rows.items()))
    tick = 0
    with (
        patch.object(gate.fg, "clock", lambda: tick + 1),
        patch.object(gate, "us", lambda: tick * 1000),
    ):
        for tick in sorted(set(rows) | set(range(phase, horizon, period))):
            if tick in rows:
                t, values = next(seq)
                quote = q.fg.Quote(
                    receiver.market,
                    1 if prior is None else prior.revision + 1,
                    t + 1,
                    values,
                )
                frame = q.cast.event(quote, prior)
                receiver.ingest(frame[:4])
                receiver.ingest(frame[4:])
                prior = quote
            _, requests = receiver.step(tick * 1000)
            if requests:
                calls.append((tick, requests))
    return calls


class PolicyTests(unittest.TestCase):
    def test_independent_single_item_examples(self):
        checked = 0
        for base in (90, 110):
            for tail in itertools.product((90, 100, 110, None), repeat=4):
                prices = (base, *tail)
                rows = (
                    ["ms,watched,other"]
                    + [f"{i},{v or ''},{i + 1}" for i, v in enumerate(prices)]
                    + [f"5,{prices[-1] or ''},5"]
                )
                src = "\n".join(rows).encode()
                events = q.episodes(list(enumerate(prices)), 100)
                for lag in (0, 1, 3):
                    report = csv_tool.compare(src, 100, 1, lag)
                    result = report["methods"]["entry"]
                    self.assertEqual(result["wakes"], len(events))
                    self.assertEqual(
                        result["hits"], q.delayed(events, lag, 5, [1, 2, 3, 4])["valid"]
                    )
                    self.assertEqual(
                        [(e.start, e.end or 5) for e in events],
                        [(e["start"], e["end"]) for e in report["episodes"]],
                    )
                    checked += 1
        self.assertEqual(checked, 1536)

    def test_actual_gate_and_pending_status(self):
        rows = {
            0: (110, 120),
            1000: (97, 99),
            7000: (96, 95),
            9000: (None, 98),
            14800: (105, 110),
            15100: (100, 95),
            20000: (99, 110),
        }
        expected = {"all": 6, "watched": 6, "drop": 4, "entry": 2}
        for mode, n in expected.items():
            calls = realize(rows, mode)
            self.assertEqual(len(calls), n)
            if mode == "entry":
                self.assertEqual([len(r) for _, r in calls], [2, 2])
        got = realize(rows, "periodic")
        self.assertEqual([t for t, _ in got], q.due(sorted(rows)[1:], 24000, 6, 6000))

    def test_ending_then_reopening_revokes_prior_request(self):
        events = q.episodes(
            [
                (0, 110),
                (1, 100),
                (2, 101),
                (3, 95),
                (4, None),
                (5, 80),
                (6, 110),
                (7, 90),
            ],
            100,
        )
        self.assertEqual(q.active_again([events], 6, 20), 2)
        c = q.delayed(events, 6, 20, [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual((c["valid"], c["closed"]), (1, 2))

    def test_same_episode_can_have_a_new_amount(self):
        events = q.episodes([(0, 110), (1000, 90), (1500, 88), (2000, 90)], 100)
        stamps = [1000, 1500, 2000]
        self.assertEqual(q.delayed(events, 500, 9000, stamps)["newAmount"], 1)
        self.assertEqual(q.delayed(events, 1000, 9000, stamps)["returnedAmount"], 1)
        self.assertEqual(q.delayed(events, 4000, 9000, stamps)["current"], 0)
        self.assertEqual(q.delayed(events, 8000, 9000, stamps)["truncated"], 1)

    def test_late_or_duplicate_publications_do_not_reenter(self):
        rows = [
            (0, 100),
            (1000, None),
            (2000, 80),
            (3000, 90),
            (4000, 101),
            (5000, 100),
            (6000, 100),
        ]
        self.assertEqual([e.start for e in q.episodes(rows, 100)], [5000])

    def test_price_freshness_boundary_and_ping(self):
        self.assertTrue(q.fresh([5000], 7999))
        self.assertFalse(q.fresh([5000], 8000))
        self.assertTrue(q.fresh([5000, 8000], 8000))
        self.assertEqual(q.pings([120000, 240001], 600001), 3)


class ClockTests(unittest.TestCase):
    def test_all_integer_phases_of_time_and_index_schedules(self):
        stamps = [1, 2, 6, 9, 10, 13, 17]
        events = [
            q.Episode(a, b, [], 0)
            for a, b in ((1, 6), (2, 13), (9, None), (13, 17), (17, None))
        ]
        horizon = 17
        for count in range(1, len(stamps) + 1):
            for lag, ttl in itertools.product((0, 1, 4), (0, 2, 6)):
                costs = q.periodic(events, stamps, horizon, count, ttl, lag)
                for positions, field in (
                    (list(range(horizon)), "clock"),
                    (stamps, "calendar"),
                ):
                    n = len(positions)
                    total = 0
                    for phase in range(n):
                        ticks = [
                            positions[(k * n + phase) // count] for k in range(count)
                        ]
                        total += sum(
                            any(
                                e.start <= x and x + lag < e.limit(horizon, ttl)
                                for x in ticks
                            )
                            for e in events
                        )
                    self.assertEqual(costs[field], q.scaled(total, n))

    def test_interval_bound_against_brute_force(self):
        pairs = [(s, t) for s in range(4) for t in range(s + 1, 6)]
        for intervals in itertools.combinations(pairs, 3):
            events = [q.Episode(a, b, [], 0) for a, b in intervals]
            for lag in (0, 1):
                wanted = [(a, b - lag) for a, b in intervals if a + lag < b]
                ideal = next(
                    k
                    for k in range(6)
                    if any(
                        all(any(a <= t < b for t in subset) for a, b in wanted)
                        for subset in itertools.combinations(range(5), k)
                    )
                )
                self.assertEqual(q.bound(events, 5, 0, lag), (ideal, len(wanted)))

    def test_delay_bundle_is_measured_from_first_event(self):
        events = [q.Episode(t, None, [], 0) for t in (100, 100, 800, 1100, 1700)]
        result = q.bundle(events, 10000, 1000, 1000)
        self.assertEqual((result["calls"], result["valid"], result["fresh"]), (2, 5, 5))
        self.assertEqual(q.bound(events, 10000, 3000, 1000), (1, 5))


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = q.read()

    def test_tiny_and_large_effects(self):
        groups = {
            k: g for m in self.doc["markets"].values() for k, g in m["groups"].items()
        }
        for k in ("steam", "wool"):
            dest = groups[k]["devices"]["64"]
            self.assertLess(dest["work"]["down"], 1.05 * dest["99"]["counts"]["calls"])
        for k in ("2025-11", "Unleaded"):
            dest = groups[k]["devices"]["64"]
            self.assertGreater(dest["work"]["down"], 10 * dest["99"]["counts"]["calls"])

    def test_delivery_and_width_are_separate(self):
        group = self.doc["markets"]["fuel"]["groups"]["Unleaded"]
        self.assertEqual(group["delays"]["99"]["3600000"]["current"], 310)
        self.assertEqual(group["delays"]["99"]["3600000"]["newAmount"], 70)
        self.assertEqual(
            group["devices"]["1"]["99"]["counts"]["events"],
            group["devices"]["64"]["99"]["counts"]["events"],
        )

    def test_integer_unit_break_even(self):
        g = self.doc["markets"]["fuel"]["groups"]["Unleaded"]
        args = {"decode": 10, "ping": 1, "compare": 1}
        example = costs.calculate(g, 64, 99, wake=100, **args)
        self.assertEqual(example["resident"], 13252677)
        self.assertEqual(example["cost"]["entry"], 13978077)
        minimum = example["strictMinimumWakeVsFreeSellerDrop"]
        self.assertEqual(minimum, 193)
        limits = example["strictMinimumWakeForLocalDropRatio"]
        self.assertEqual(limits, {"10": 32029, "100": None})
        for wake in (32028, 32029):
            r = costs.calculate(g, 64, 99, wake=wake, **args)["cost"]
            self.assertEqual(r["localDrop"] > 10 * r["entry"], wake == 32029)
        with self.assertRaises(ValueError):
            costs.calculate(g, True, 99, wake=100, **args)
        self.assertFalse(
            costs.calculate(g, 64, 99, wake=minimum - 1, **args)["beatsFreeSellerDrop"]
        )
        self.assertTrue(
            costs.calculate(g, 64, 99, wake=minimum, **args)["beatsFreeSellerDrop"]
        )
        self.assertEqual(
            costs.calculate(g, 1, 99, wake=100, **args)[
                "strictMinimumWakeVsFreeSellerDrop"
            ],
            5732,
        )
        with self.assertRaises(ValueError):
            costs.calculate(g, 64, 99, wake=-1, **args)
        with self.assertRaises(ValueError):
            costs.calculate(g, 3, 99, wake=100, **args)

    def test_published_trigger_and_wire_counts(self):
        report = q.PLAN.with_name("catch-renew-quietbell-data.ko.md").read_text()
        labels = {
            "wool": "호주 식료품",
            "steam": "미국 디지털",
            "Unleaded": "퀸즐랜드 무연",
            "Diesel": "퀸즐랜드 경유",
            "2024-09": "AWS 2024년 9월",
            "2025-11": "AWS 2025년 11월",
        }

        def present(label, columns):
            row = f"| {label} | " + " | ".join(columns) + " |"
            self.assertIn(row, report)

        frames = 0
        for source in self.doc["markets"].values():
            for name, g in source["groups"].items():
                label = labels[name]
                s = g["sample"]
                frames += s["frames"]
                a = g["audit"]
                present(
                    label,
                    [
                        f"{v:,}"
                        for v in (
                            a["groups"],
                            a["releases"],
                            s["boards"],
                            s["frames"],
                            s["first"] + s["edits"],
                            s["keepBytes"],
                        )
                    ],
                )
                if name not in ("2024-09", "Diesel"):
                    for width, device in g["devices"].items():
                        work = device["work"]
                        arm = device["99"]["counts"]
                        present(
                            label,
                            [width]
                            + [
                                f"{v:,}"
                                for v in (
                                    work["accounts"],
                                    work["public"],
                                    work["interest"],
                                    work["down"],
                                    arm["calls"],
                                    arm["silent"],
                                )
                            ],
                        )
                c = g["devices"]["64"]["99"]
                actual = g["delays"]["99"]["1000"]["valid"]
                columns = [f"{c['counts']['calls']:,}", f"{actual:,}"] + [
                    f"{c['period'][t][field] / q.UNIT:,.2f}"
                    for t, field in (
                        ("0", "clock"),
                        ("3600000", "clock"),
                        ("3600000", "calendar"),
                        ("3000", "clock"),
                    )
                ]
                present(label, columns)
        self.assertEqual(frames, 60907)

    def test_corrupt_aggregate_rejected(self):
        x = deepcopy(self.doc)
        x["markets"]["steam"]["groups"]["steam"]["devices"]["4"]["99"]["counts"][
            "calls"
        ] += 1
        with self.assertRaises(ValueError):
            q.verify(x)


if __name__ == "__main__":
    unittest.main()
