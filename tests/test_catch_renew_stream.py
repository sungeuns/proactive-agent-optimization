"""Check streaming decisions against a minute-grid replay that sees only past grants."""

import itertools
import unittest

from optional import catch_renew_stream as stream
from optional import catch_renew_stream_shadow as shadow


def reference(days, policy, extra, serial):
    answers = []
    grants = []
    for d, events in days:
        selected = set()
        grants = [end for end in grants if end >= d]
        for t in range(max(e[1] for e in events)):
            active = [e for e in events if e[0] <= t]
            grants.extend(d + 7 for e in active if e[0] == t and e[3])
            budget = sum(e[3] for e in active)
            while grants and (extra is None or len(selected) < budget + extra):
                candidates = []
                for at, until, sku, issued, target in active:
                    if not target or sku in selected or until <= t:
                        continue
                    if policy == "immediate" and at != t:
                        continue
                    if policy == "protected":
                        key = (-issued, until, at, sku)
                    elif policy == "fifo":
                        key = (at, until, sku)
                    else:
                        key = (until, at, sku)
                    candidates.append((key, sku))
                if not candidates:
                    break
                sku = min(candidates)[1]
                selected.add(sku)
                answers.append((d, t, sku))
                grants.remove(min(grants))
                if serial:
                    break
    return answers


class TestShadow(unittest.TestCase):
    def test_shadow_budget(self):
        states = [(1, 0, 1), (1, 1, 1), (1, 1, 4), (0, 1, 1), (0, 1, 4), (0, 1, 16)]
        for seq in itertools.product(states, repeat=3):
            events = [
                (t, t + n, sku, a, r)
                for sku, (t, (a, r, n)) in enumerate(zip((0, 0, 2), seq, strict=True))
            ]
            days = [
                (0, [(0, 1, 4, 1, 0), (1, 2, 5, 1, 0)]),
                (7, sorted(events)),
                (8, [(0, 1, 8, 0, 1)]),
            ]
            for _, servers, mode, protect in shadow.arms():
                trace = []
                result = shadow.replay(days, servers, mode, protect, trace=trace)
                bank = []
                base = {}
                actual = {}
                for d, rows in days:
                    bank = [v for v in bank if v >= d]
                    published = spent = 0
                    for day, t, chosen, served in trace:
                        if d != day:
                            continue
                        eligible = sorted(
                            (end, at, sku)
                            for at, end, sku, ask, _ in rows
                            if at <= t < end and ask and (day, sku) not in base
                        )
                        expected = tuple(sku for _, _, sku in eligible[:servers])
                        self.assertEqual(chosen, expected)
                        bank.extend([d + 7] * len(chosen))
                        published += len(chosen)
                        for sku in chosen:
                            base[d, sku] = t
                        spent += len(served)
                        self.assertLessEqual(len(served), servers)
                        self.assertLessEqual(len(served), len(bank))
                        if mode == "limited":
                            self.assertLessEqual(spent, published + 1)
                        if mode == "slot":
                            self.assertLessEqual(len(served), len(chosen))
                        for sku in served:
                            bank.remove(min(bank))
                            self.assertNotIn((d, sku), actual)
                            self.assertTrue(
                                any(
                                    at <= t < end and sku == key and target
                                    for at, end, key, _, target in rows
                                )
                            )
                            actual[d, sku] = t
                        if mode == "slot":
                            bank = []
                    for at, end, key, _, target in rows:
                        if (d, key) in base and target and protect:
                            self.assertLessEqual(actual[d, key], base[d, key])
                self.assertEqual(
                    (result["used"], result["attempts"]), (len(actual), len(base))
                )

    def test_competing_deadlines(self):
        jobs = [(0, 1, 1, 0, 1), (0, 2, 2, 1, 1)]
        d = shadow.replay([(0, jobs)], 1, "limited", False)
        p = shadow.replay([(0, jobs)], 1, "limited", True)
        self.assertEqual((d["gained"], d["lost"]), (1, 1))
        self.assertEqual((p["gained"], p["lost"]), (0, 0))

    def test_shadow_report(self):
        doc = shadow.verified()
        summary = shadow.summary(doc)
        for k, r in summary.items():
            if "preserve" in k:
                self.assertEqual(r["lost"] + r["late"], 0)
        doc["data"]["2024Q3"]["rows"]["1/week/preserve"]["late"] += 1
        with self.assertRaises(ValueError):
            shadow.audit(doc)


class TestArrivalReplay(unittest.TestCase):
    def test_inventory_grid(self):
        states = [(1, 0, 1), (1, 1, 1), (1, 1, 4), (0, 1, 1), (0, 1, 4), (0, 1, 16)]
        for seq in itertools.product(states, repeat=3):
            events = [
                (t, t + n, sku, a, r)
                for sku, (t, (a, r, n)) in enumerate(zip((0, 0, 2), seq, strict=True))
            ]
            days = [
                (0, [(0, 1, 1, 1, 0), (1, 2, 2, 1, 0)]),
                (7, sorted(events)),
                (8, [(0, 1, 4, 0, 1)]),
            ]
            for policy, extra, serial in itertools.product(
                stream.POLICIES, (1, None), (True, False)
            ):
                got = []
                part = stream.replay(days, policy, extra, serial, trace=got)
                self.assertEqual(got, reference(days, policy, extra, serial))
                self.assertEqual(len(got), part["used"])
                self.assertEqual(
                    part["used"] + part["unused"] + part["expired"],
                    sum(e[3] for _, rows in days for e in rows),
                )

    def test_later_release_never_affects_now(self):
        earlier = [(0, 4, 1, 0, 1), (1, 2, 2, 1, 1), (1, 4, 3, 0, 1)]
        for policy, extra, serial in itertools.product(
            stream.POLICIES, (1, None), (True, False)
        ):
            base = []
            stream.replay([(5, earlier)], policy, extra, serial, trace=base)
            for grant, target in ((1, 0), (1, 1), (0, 1)):
                later = []
                stream.replay(
                    [(5, [*earlier, (2, 4, 4, grant, target)])],
                    policy,
                    extra,
                    serial,
                    trace=later,
                )
                self.assertEqual(
                    [x for x in base if x[1] < 2], [x for x in later if x[1] < 2]
                )

    def test_expiry_is_exclusive(self):
        day = [(0, 2, 1, 0, 1), (0, 3, 2, 0, 1), (2, 3, 3, 1, 0), (2, 3, 4, 1, 0)]
        trace = []
        r = stream.replay([(0, day)], "deadline", 1, trace=trace)
        self.assertEqual(trace, [(0, 2, 2)])
        self.assertEqual(r["slots"], 2)
        self.assertEqual(stream.replay([(0, day)], "immediate", 1)["used"], 0)

    def test_day_boundary(self):
        rows = [(1, [(0, 1, 1, 1, 0)]), (8, [(0, 1, 1, 0, 1)])]
        self.assertEqual(stream.replay(rows, "fifo", 1)["used"], 1)
        rows[1] = (9, rows[1][1])
        self.assertEqual(stream.replay(rows, "fifo", 1)["expired"], 1)
        self.assertEqual(stream.replay(rows, "fifo", 1)["used"], 0)

    def test_protection_has_cost(self):
        rows = [(0, [(0, 2, 1, 0, 1), (1, 6, 2, 1, 1), (2, 3, 3, 1, 0)])]
        early = stream.replay(rows, "deadline", 1)
        guard = stream.replay(rows, "protected", 1)
        self.assertEqual((early["used"], guard["used"]), (2, 1))
        rows[0][1].pop()
        self.assertEqual(stream.replay(rows, "deadline", 1)["lost"], 1)
        self.assertEqual(stream.replay(rows, "protected", 1)["lost"], 0)

    def test_daily_increment(self):
        backlog = [(0, 1, i, 1, 0) for i in range(4)]
        demand = [(0, 1, i, 0, 1) for i in range(4)]
        rows = [(1, backlog), (3, demand + [(2, 3, 6, 1, 0)])]
        self.assertEqual(stream.replay(rows, "deadline", 1)["used"], 1)
        self.assertEqual(stream.replay(rows, "deadline", None)["used"], 4)

    def test_reports(self):
        doc = stream.verified()
        result = stream.summary(doc)
        self.assertEqual(result["counts"]["episodes"], 404115)
        for mode, target in (("week", 370816), ("limited", 364508)):
            self.assertEqual(result["rows"][f"after/{mode}/immediate"]["used"], target)
        doc["data"]["2025Q3"]["rows"]["spread/limited/deadline"]["used"] -= 1
        with self.assertRaises(ValueError):
            stream.audit(doc)
