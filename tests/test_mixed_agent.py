"""Independent oracle and state transfer tests for the offline when-1 agent."""

import io
import json
import sys
import unittest
from itertools import combinations, pairwise
from unittest.mock import patch

from tools import mixed_agent as api

CREATED = 1_800_000_000
SCOPE = {"store": "demo", "country": "KR", "currency": "KRW", "edition": "one"}


def stamp(i):
    return CREATED + i * 60


def notice(rows, scope=SCOPE):
    data = {"v": "when-1", "scope": scope, "created": CREATED, "windows": rows}
    return json.dumps(data, separators=(",", ":"))


def example():
    pairs = [(1, 3), (2, 6), (4, 9), (4, 10), (8, 11)]
    rows = [[f"A{i}", stamp(a), stamp(b)] for i, (a, b) in enumerate(pairs)]
    settings = {
        "scope": SCOPE.copy(),
        "approved": True,
        "created": CREATED,
        "registeredAt": stamp(-1),
        "until": stamp(11),
        "slots": [stamp(i) for i in range(1, 11)],
        "budget": 2,
        "items": [row[0] for row in rows],
        "reserve": 15,
        "slack": 2,
        "localId": "demo",
        "strategy": "announced",
    }
    return notice(rows), settings


def enumerate_all(rows, settings):
    slots = settings["slots"]
    authorized = [row for row in rows if row[0] in settings["items"]]

    def covered(times):
        return [
            key
            for key, a, b in authorized
            if any(a <= t and b - t > settings["reserve"] for t in times)
        ]

    ranks = []
    for indices in combinations(range(len(slots)), settings["budget"]):
        times = [slots[i] for i in indices]
        seen = covered(times)
        opening = sum(s in times and code in seen for code, s, _ in authorized)
        path = (-1, *indices, len(slots))
        gap = sum((v - u) ** 2 for u, v in pairwise(path))
        rank = (
            -len(seen),
            -opening if settings["preferStarts"] else 0,
            gap,
            sum(1 << i for i in indices),
        )
        ranks.append((rank, times, seen))
    (_, _, gap, _), times, seen = min(ranks)
    return {
        "times": times,
        "covered": seen,
        "gap": gap,
        "reachable": len(covered(slots)),
        "withoutNotice": len(settings["items"]) - len(authorized),
    }


class OfflineReview(unittest.TestCase):
    def test_every_four_slot_family_and_both_tie_breaks(self):
        _, grant = example()
        slots = [stamp(1), stamp(2), stamp(4), stamp(9)]
        intervals = [(a, b + 16) for a in slots for b in slots if b >= a]
        family = [[f"ID{i}", a, b] for i, (a, b) in enumerate(intervals)]
        grant.update(slots=slots, items=[sku for sku, _, _ in family])
        cases = 0
        for mask in range(1 << len(family)):
            rows = [row for i, row in enumerate(family) if mask & (1 << i)]
            rows.append(["not-watched", stamp(1), stamp(10)])
            text = notice(rows)
            for early in (False, True):
                for budget in range(5):
                    grant.update(budget=budget, preferStarts=early)
                    self.assertEqual(
                        api.review(text, grant), enumerate_all(rows, grant)
                    )
                    cases += 1
        self.assertEqual(cases, 10240)

    def test_reserve_excludes_the_right_edge_and_preserves_publisher_order(self):
        _, grant = example()
        rows = [
            ["A4", stamp(1), stamp(2) + 16],
            ["A0", stamp(2), stamp(2) + 15],
            ["A2", stamp(2), stamp(2) + 16],
        ]
        grant.update(slots=[stamp(2)], budget=1)
        self.assertEqual(
            api.review(notice(rows), grant),
            {
                "times": [stamp(2)],
                "covered": ["A4", "A2"],
                "gap": 2,
                "reachable": 2,
                "withoutNotice": 2,
            },
        )
        self.assertEqual(
            api.review(notice(rows), grant | {"items": ["a4"]})["withoutNotice"], 1
        )

    def test_largest_schedule_and_independent_limits(self):
        _, grant = example()
        rows = [[f"Sku{i}", stamp(1024), stamp(1025)] for i in range(2000)]
        grant.update(
            slots=[stamp(i) for i in range(1, 1025)],
            items=[r[0] for r in rows],
            until=stamp(1026),
            budget=32,
        )
        text = notice(rows)
        result = api.review(text, grant)
        self.assertEqual(result["covered"], grant["items"])
        self.assertEqual(len(result["times"]), 32)
        self.assertEqual(result["times"][-1], stamp(1024))
        for edit in [
            {"slots": [stamp(0), *grant["slots"]]},
            {"items": [*grant["items"], "X"]},
            {"budget": 33},
        ]:
            with self.assertRaises(ValueError):
                api.review(text, grant | edit)
        with self.assertRaises(ValueError):
            api.review(notice([*rows, ["X", stamp(1), stamp(2)]]), grant)

    def test_canonical_bytes_and_entire_publication(self):
        text, grant = example()
        value = json.loads(text)
        row = value["windows"][0]
        for invalid in [
            None,
            text.encode(),
            text + "\n",
            " " + text,
            "\ufeff" + text,
            text.replace("A1", "A0"),
            text.replace("A1", "a0"),
            text.replace("A0", "A0\\u0020"),
            text.replace("A0", "A0\\n"),
            text.replace("when-1", "when-2"),
            text.replace('{"v":', '{"v":"when-1","v":'),
            text.replace('{"v":', '{"private":0,"v":'),
            text.replace(str(CREATED), "1800000000.0"),
            text.replace(str(CREATED), "1.8e9"),
            text.replace(str(CREATED + 60), "NaN"),
            "[]" * 300000,
            "[" * 20000 + "]" * 20000,
            notice([]),
            notice([None]),
            notice([row, ["B", stamp(1), True]]),
            notice([row, ["B", stamp(2), stamp(1)]]),
            notice([row, ["B", stamp(1), stamp(2), 4]]),
            notice([row, ["B", CREATED, stamp(2)]]),
            notice([row, ["B", CREATED + 30 * 86400 + 1, CREATED + 31 * 86400]]),
            notice([row, ["B", stamp(2), CREATED + 60 * 86400 + 1]]),
        ]:
            with self.assertRaises(ValueError):
                api.review(invalid, grant)
        limit = notice([["B", CREATED + 30 * 86400, CREATED + 60 * 86400]])
        self.assertEqual(api.review(limit, grant)["withoutNotice"], 5)

    def test_scope_and_grant_validation(self):
        text, grant = example()
        for key in (
            "scope",
            "created",
            "items",
            "approved",
            "registeredAt",
            "until",
            "budget",
            "slots",
            "reserve",
        ):
            with self.assertRaises(ValueError):
                api.review(text, {k: v for k, v in grant.items() if k != key})
        for k, v in [
            ("approved", 1),
            ("preferStarts", 0),
            ("reserve", 0),
            ("budget", 11),
            ("slots", []),
            ("slots", [stamp(1), stamp(1)]),
            ("slots", [stamp(2), stamp(1)]),
            ("slots", [stamp(1), stamp(11) - 15]),
            ("registeredAt", stamp(2)),
            ("items", []),
            ("items", ["a", "A"]),
            ("items", ["x" * 51]),
            ("items", ["A\n"]),
            ("items", [None]),
            ("scope", SCOPE | {"store": "other"}),
            ("scope", SCOPE | {"currency": "JPY"}),
            ("scope", SCOPE | {"edition": "two"}),
            ("scope", SCOPE | {"customer": "X"}),
        ]:
            with self.assertRaises(ValueError):
                api.review(text, grant | {k: v})
        for key in ["budget", "reserve", "registeredAt", "until", "created", "slots"]:
            for invalid in (None, True, False, 1.0, -1, 2**53, "1"):
                with self.assertRaises(ValueError):
                    api.review(
                        text,
                        grant
                        | {key: [invalid, stamp(2)] if key == "slots" else invalid},
                    )
        for country, currency in api.MARKETS.items():
            scope = SCOPE | {"country": country, "currency": currency}
            changed = notice(json.loads(text)["windows"], scope)
            self.assertEqual(
                api.review(changed, grant | {"scope": scope})["reachable"], 5
            )

    def test_command_input_rejects_duplicate_fields_without_echoing_data(self):
        text, settings = example()
        raw = json.dumps({"text": text, "settings": settings})

        def call(data):
            stream = io.TextIOWrapper(io.BytesIO(data))
            with (
                stream,
                patch.object(sys, "stdin", stream),
                patch.object(sys, "argv", ["mixed_agent.py", "review"]),
            ):
                return api.main()

        self.assertEqual(call(raw.encode()), api.review(text, settings))
        for data in [
            raw.replace(
                '"approved": true', '"approved": false,"approved": true'
            ).encode(),
            b'{"text": "private-token"}',
            b"x" * (3 * api.LIMIT + 1),
            b"\xff",
        ]:
            with self.assertRaises(ValueError) as raised:
                call(data)
            self.assertNotIn("private-token", str(raised.exception))


def day(n):
    return CREATED + n * 86400


def fortnight():
    spans = [(2, 11), (5, 8), (6, 14), (4, 5), (4, 11)]
    rows = [[f"A{i}", day(a), day(b)] for i, (a, b) in enumerate(spans)]
    grant = example()[1] | {"slots": [day(i) for i in range(1, 15)], "until": day(15)}
    return rows, grant


class TwoWeekPlans(unittest.TestCase):
    def test_each_method_has_a_distinct_tradeoff(self):
        rows, g = fortnight()
        text = notice(rows)
        self.assertEqual(
            api.compare(text, g),
            {
                "spread": {
                    "times": [day(4), day(6)],
                    "onTime": 5,
                    "late": 3,
                    "starts": 3,
                    "lateStarts": 1,
                },
                "hold": {
                    "times": [day(4), day(7)],
                    "onTime": 5,
                    "late": 4,
                    "starts": 2,
                    "lateStarts": 1,
                },
                "buffer": {
                    "times": [day(5), day(7)],
                    "onTime": 4,
                    "late": 5,
                    "starts": 1,
                    "lateStarts": 3,
                },
            },
        )
        self.assertEqual(
            api.timer(text, g | {"strategy": "spread"}).times, (day(5), day(10))
        )

    def test_empty_and_late_clipping_at_both_ends(self):
        _, g = fortnight()
        rows = [
            ["A0", CREATED + 1, day(1) + 15],
            ["A1", day(14), day(16)],
            ["A2", day(15), day(16)],
            ["other", day(3), day(6)],
        ]
        expected = {
            "times": [day(14)],
            "onTime": 1,
            "late": 0,
            "starts": 1,
            "lateStarts": 0,
        }
        for v in api.compare(notice(rows), g | {"budget": 1}).values():
            self.assertEqual(v, expected)
        for k, days in [(1, [7]), (2, [5, 10])]:
            silent = api.compare(notice(rows), g | {"items": ["silent"], "budget": k})
            for v in silent.values():
                self.assertEqual(
                    v,
                    {
                        "times": [day(i) for i in days],
                        "onTime": 0,
                        "late": 0,
                        "starts": 0,
                        "lateStarts": 0,
                    },
                )

    def test_exact_scores_against_exhaustive_sets_of_days(self):
        _, g = fortnight()
        spans = [(1, 2), (2, 5), (3, 4), (4, 13), (13, 14), (14, 15)]
        rows = [[f"F{i}", day(a) - 55, day(b)] for i, (a, b) in enumerate(spans)]
        for mask in range(1 << len(rows)):
            watched = [item for i, (item, _, _) in enumerate(rows) if mask & (1 << i)]
            actual = [
                {t for t in g["slots"] if a <= t < b - 15}
                for item, a, b in rows
                if item in watched
            ]
            shifted = [{t + 86400 for t in valid if t < day(14)} for valid in actual]

            def counts(times, windows):
                return (
                    sum(bool(valid & times) for valid in windows),
                    sum(bool(valid) and min(valid) in times for valid in windows),
                )

            for budget in (1, 2):
                candidates = []
                for days in combinations(range(1, 15), budget):
                    times = set(map(day, days))
                    a, b = counts(times, actual)
                    c, d = counts(times, shifted)
                    gap = sum((j - i) ** 2 for i, j in pairwise((0, *days, 15)))
                    metrics = {
                        "spread": (-a, -b),
                        "hold": (-a, -c, -b - d),
                        "buffer": (-a - c, -b - d),
                    }
                    values = {
                        "times": sorted(times),
                        "onTime": a,
                        "late": c,
                        "starts": b,
                        "lateStarts": d,
                    }
                    candidates.append((metrics, gap, sum(2**n for n in days), values))
                settings = g | {"items": watched or ["silent"], "budget": budget}
                result = api.compare(notice(rows), settings)
                for name in ("spread", "hold", "buffer"):
                    best = min(
                        candidates,
                        key=lambda entry, method=name: (
                            entry[0][method],
                            entry[1],
                            entry[2],
                        ),
                    )
                    self.assertEqual(result[name], best[3])

    def test_mode_specific_bounds_and_checkpoint_ownership(self):
        rows, g = fortnight()
        text = notice(rows)
        for change in (
            {"slots": g["slots"][:-1]},
            {"slots": [*g["slots"][:-1], day(14) + 1]},
            {"budget": 0},
            {"budget": 3},
            {"approved": False},
        ):
            with self.assertRaises(ValueError):
                api.compare(text, g | change)
            with self.assertRaises(ValueError):
                api.timer(text, g | change | {"strategy": "hold"})
        for key, other in [("hold", "buffer"), ("buffer", "hold")]:
            settings = g | {"strategy": key}
            t = api.timer(text, settings)
            a, b = api.compare(text, settings)[key]["times"]
            self.assertEqual(t.advance(a)["state"], "read")
            saved = t.checkpoint()
            restored = api.timer(text, settings, saved)
            self.assertEqual(restored.advance(a), {"state": "wait", "due": b})
            self.assertEqual(restored.advance(b)["state"], "read")
            with self.assertRaises(ValueError):
                api.timer(text, settings | {"strategy": other}, saved)


class LocalTimer(unittest.TestCase):
    def test_js_checkpoint_can_resume_the_exact_same_grant(self):
        text, settings = example()
        t = api.timer(text, settings)
        self.assertEqual(t.times, (stamp(2), stamp(8)))
        self.assertEqual(
            t.advance(stamp(2)), {"state": "read", "due": stamp(2), "next": stamp(8)}
        )
        # Captured using when_agent.cjs for the fixed synthetic example.
        saved = {
            "state": [1, stamp(2), False],
            "binding": "b281d400af2013dea920bccb17b1543afbfdaed0826d6f51450a3736ccb54838",
        }
        self.assertEqual(t.checkpoint(), saved)
        resumed = api.timer(text, settings, saved)
        self.assertEqual(resumed.advance(stamp(2)), {"state": "wait", "due": stamp(8)})
        self.assertEqual(
            resumed.advance(stamp(8) + 2),
            {"state": "read", "due": stamp(8), "next": None},
        )
        self.assertEqual(
            api.timer(text, settings, resumed.checkpoint()).advance(stamp(8) + 2),
            {"state": "closed"},
        )

    def test_isolated_inputs_and_stopped_state(self):
        text, g = example()
        t = api.timer(text, g)
        with self.assertRaises(AttributeError):
            t.times = ()
        g["items"].clear()
        g["slots"].clear()
        g["scope"]["store"] = "other"
        g.update(until=CREATED)
        snap = t.checkpoint()
        snap["state"][2] = True
        self.assertEqual(t.advance(stamp(2))["state"], "read")
        t.stop()
        self.assertEqual(
            api.timer(text, example()[1], t.checkpoint()).advance(stamp(8)),
            {"state": "closed"},
        )

    def test_skipping_closed_expired_and_clock_rollback(self):
        text, g = example()
        t = api.timer(text, g)
        self.assertEqual(t.advance(stamp(2) + 3), {"state": "wait", "due": stamp(8)})
        for when in [stamp(2) + 2, True, stamp(8) + 0.5, None]:
            with self.assertRaises(ValueError):
                t.advance(when)
        for at in [stamp(8) + 3, stamp(11) - 15]:
            self.assertEqual(api.timer(text, g).advance(at), {"state": "closed"})
        self.assertEqual(
            api.timer(text, g | {"budget": 0}).advance(CREATED), {"state": "closed"}
        )
        self.assertEqual(
            api.timer(text, g | {"strategy": "spread"}).times, (stamp(3), stamp(7))
        )

    def test_settings_limits_and_binding(self):
        text, g = example()
        for change in [
            {"localId": ""},
            {"localId": "../other"},
            {"slack": 15},
            {"slack": True},
            {"strategy": "automatic"},
            {"slack": 1, "slots": [stamp(1), stamp(1) + 1]},
        ]:
            with self.assertRaises(ValueError):
                api.timer(text, g | change)
        t = api.timer(text, g)
        t.advance(stamp(2))
        saved = t.checkpoint()
        for change in [
            {"approved": False},
            {"items": ["A0"]},
            {"localId": "other"},
            {"strategy": "spread"},
            {"preferStarts": True},
            {"until": stamp(12)},
            {"slack": 1},
            {"budget": 1},
        ]:
            with self.assertRaises(ValueError):
                api.timer(text, g | change, saved)
        for bad in [
            {},
            saved | {"state": [0, stamp(2), False]},
            saved | {"state": [False, stamp(2), True]},
            saved | {"state": [1, stamp(2), 1]},
            saved | {"binding": "bad"},
            saved | {"id": 1},
        ]:
            with self.assertRaises(ValueError):
                api.timer(text, g, bad)
        with self.assertRaises(ValueError):
            api.timer(text.replace("A0", "OTHER"), g, saved)


if __name__ == "__main__":
    unittest.main()
