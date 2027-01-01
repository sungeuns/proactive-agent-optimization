"""Offline, independent reconstruction of the follow-up and all 1,320 scenarios."""

import json
import re
import unittest
from collections import Counter
from hashlib import sha256
from html import unescape
from itertools import pairwise

from tests import test_catch_renew_feedbridge_trial as plan

FOLLOW = "c454c43510d855a617874da3555fd765308f18c82bdece75b6af5c3ba6e04340"
SWEEP = "61050e577250f86cbffb917187a53a92c4de93a6bf30603131e95484b1bf6dc9"
SECOND_PLAN = "608c62ec7c3680eee3d69fc06ae9a6b8e4b7f7dd13aa4c0b566cdc9393480868"
NAMES = ("direct", "reserve", "paired")
LIVE = (*NAMES, "late", "lateReserve", "latePaired")
SLOTS = range(150)
STARTS = {t for t in SLOTS if plan.price(t - 1) > plan.CAP >= plan.price(t)}


def pinned(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise AssertionError(path.name)
    return json.loads(data)


def visible_schedule(delay, missing):
    """Use only the latest delivered version, including edits to an active ID.

    Every period ends inside its own ten-second block. Late deliveries from
    earlier blocks cannot still be active. Unlisted saves reveal no dates.
    """
    versions = {i: (1, period) for i, period in plan.ANNOUNCED.items()}
    prior = None
    for t in SLOTS:
        origin = t - delay
        saved = origin in plan.UNLISTED
        if origin in plan.CHANGES and origin != missing and not saved:
            versions[origin // 10] = (2, plan.CHANGES[origin])
        block = t // 10
        rev, span = versions.get(block, (0, None))
        event = (block, rev) if span and span[0] <= t < span[1] else None
        yield t, event is not None, event != prior, saved
        prior = event


def visits(mode, calendar, phase, confirm):
    """The only access to the economic oracle occurs after a visit is spent."""
    ledger = {-1: "registration"}
    previous = confirm(-1)
    wait_until = -1
    buckets = Counter()
    shown = {}
    for t, active, transition, pulse in calendar:
        bucket = (t - phase) // 10
        if buckets[bucket] >= 2 or len(ledger) >= 31:
            continue
        reason = None
        if mode == "direct":
            if transition:
                reason = "schedule"
        elif previous <= plan.CAP:
            if not active and (transition or t >= wait_until):
                reason = "rearm"
        elif active and transition:
            reason = "start"
        elif pulse and mode == "paired":
            reason = "save"
        elif 0 <= wait_until <= t:
            reason = "retry"
        if not reason:
            continue
        buckets[bucket] += 1
        ledger[t] = reason
        total = confirm(t)
        if previous > plan.CAP >= total:
            shown[t] = total
        previous = total
        wait_until = (
            t + 2 if reason == "save" or (not active and total <= plan.CAP) else -1
        )
    return ledger, shown


def expected_summary(cases):
    result = {}
    for name in NAMES:
        hits, reads = zip(*(v[name] for v in cases), strict=True)
        diff = Counter(
            (a > b) - (a < b) for a, b in ((v[name][0], v["direct"][0]) for v in cases)
        )
        result[name] = {
            "hits": sum(hits),
            "reads": sum(reads),
            "min": min(hits),
            "max": max(hits),
            "wins": diff[1],
            "losses": diff[-1],
            "ties": diff[0],
        }
    return {"n": len(cases), "methods": result}


class FeedBridgeFollow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = pinned(plan.RAW, plan.PIN)
        cls.live = pinned(
            plan.RAW.with_name("catch-renew-feedbridge-follow.json"), FOLLOW
        )
        cls.grid = pinned(
            plan.RAW.with_name("catch-renew-feedbridge-sweep.json"), SWEEP
        )
        cls.expected = {
            name: visits(
                NAMES[i % 3], visible_schedule(2 * (i // 3), None), 0, plan.price
            )
            for i, name in enumerate(LIVE)
        }

    def test_same_predeclared_cart_new_capture(self):
        for path, pin in (
            (plan.PLAN, plan.PLAN_PIN),
            (
                plan.PLAN.with_name("catch-renew-feedbridge-follow-plan.ko.md"),
                SECOND_PLAN,
            ),
        ):
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), pin)
        self.assertEqual(self.grid["original"], plan.PIN)
        self.assertEqual(self.live["plugin"], plan.PLUGIN)
        self.assertEqual(self.live["source"], self.original["source"])
        self.assertGreater(self.live["base"], self.original["records"][-1]["ack"])
        self.assertEqual(len(STARTS), 13)
        begin = self.live["base"]
        for t, r, old in zip(
            range(-1, 150), self.live["records"], self.original["records"], strict=True
        ):
            self.assertEqual(r["tick"], t)
            self.assertEqual(r["page"], old["page"])
            pct, qty = plan.TERMS_BY_TICK.get(t, (0, 2))
            offer = (
                f"Title Range Discount Local {t // 10} {qty} {pct}% ₩{96000 - 960 * pct:,}"
                if pct
                else ""
            )
            self.assertEqual(
                unescape(re.sub("<[^>]+>", "", r["page"])), "₩96,000₩97,000" + offer
            )
            amount = plan.price(t)
            body = r["quote"]
            day = plan.utc(begin, t)[:10]
            if t % 2:
                fields = re.findall(r">([^<>]+)<", body)
                at = int(fields[3].split()[1])
                self.assertEqual(
                    fields,
                    [
                        "Lab",
                        f"Lab1 / {plan.TERMS}",
                        f"{day} / revision 1",
                        f"From {at} until {at + 60000}",
                        "SKU",
                        "Count",
                        "Unit",
                        "Amount",
                        "A",
                        "2",
                        "96000",
                        str(amount - 97000),
                        "B",
                        "1",
                        "97000",
                        "97000",
                        f"Total {amount} KRW",
                    ],
                )
            else:
                q = json.loads(body)
                at = q["at"]
                self.assertEqual(
                    q,
                    {
                        "at": at,
                        "until": at + 60000,
                        "terms": plan.TERMS,
                        "rev": 1,
                        "series": "Lab1",
                        "quote": {
                            "day": day,
                            "shop": "Lab",
                            "skus": ["A", "B"],
                            "price_minor": [96000, 97000],
                            "basket_minor": amount,
                            "lines": [["A", 2, amount - 97000], ["B", 1, 97000]],
                        },
                    },
                )
            clock = begin + t * 1000
            times = [
                clock,
                r["begin"],
                r["now"],
                at,
                r["received"],
                r["view"]["stamp"],
                r["ack"],
            ]
            self.assertEqual(times, sorted(times))
            self.assertLess(times[-1], clock + 980)
            self.assertEqual(r["view"]["foreground"], "visible")

    def test_public_feed_only_and_observed_work(self):
        base = self.live["base"]
        expected = {
            -1: [plan.notice(base, i, span, 1) for i, span in plan.ANNOUNCED.items()]
        }
        expected.update(
            {
                t: [
                    plan.notice(base, t // 10, s, 2 if t // 10 in plan.ANNOUNCED else 1)
                ]
                for t, s in plan.CHANGES.items()
            }
        )
        self.assertEqual(
            {r["tick"]: r["rows"] for r in self.live["records"] if r["rows"]}, expected
        )
        self.assertEqual(
            self.live["cost"],
            {k: [12, 13 if k in ("paired", "latePaired") else 0] for k in LIVE},
        )
        self.assertEqual(
            [len(self.expected[a][0]) - 1 for a in LIVE], [24, 24, 27, 22, 22, 26]
        )
        self.assertEqual(
            [len(self.expected[a][1]) for a in LIVE], [9, 11, 12, 7, 9, 11]
        )
        scored = {a: set() for a in LIVE}
        for r in self.live["records"]:
            t = r["tick"]
            self.assertEqual(
                r["chosen"],
                {a: log[t] for a, (log, _) in self.expected.items() if t in log},
            )
            self.assertEqual(
                r["show"], {a: v[t] for a, (_, v) in self.expected.items() if t in v}
            )
            self.assertEqual(r["view"]["seen"], r["show"])
            for a, total in r["view"]["seen"].items():
                self.assertEqual(
                    plan.grade(t, total, r["ack"] - base, scored[a]), "hit"
                )
        self.assertEqual(sum(map(len, scored.values())), 59)
        self.assertEqual(STARTS - scored["paired"], {124})
        self.assertEqual(STARTS - scored["reserve"], {112, 144})
        self.assertEqual(STARTS - scored["latePaired"], {63, 124})

    def test_known_failures_and_rearming(self):
        direct, dh = self.expected["direct"]
        reserve, rh = self.expected["reserve"]
        paired, ph = self.expected["paired"]
        self.assertIn(92, direct)
        self.assertNotIn(92, reserve)
        self.assertEqual(reserve[97], "rearm")
        self.assertIn(103, direct)
        self.assertNotIn(103, dh)
        self.assertIn(103, rh)
        # The unnamed save grants no future start. The retry is two seconds later.
        self.assertEqual(
            [paired[t] for t in (111, 113, 120, 122)],
            ["save", "retry", "rearm", "start"],
        )
        self.assertNotIn(112, paired)
        self.assertIn(113, ph)
        self.assertNotIn(124, paired)
        self.assertIn(124, rh)
        self.assertNotIn(82, rh)
        self.assertEqual(self.expected["latePaired"][0][113], "save")
        self.assertNotIn(63, self.expected["latePaired"][0])

    def test_scoring_distinguishes_distinct_windows_and_missed_resets(self):
        from optional import catch_renew_feedbridge_follow as follow

        measured = follow.main.score(self.live, follow.Follow())
        self.assertEqual(set(measured), set(LIVE))
        for name, (log, seen) in self.expected.items():

            def economic_windows(ticks):
                return sorted(
                    {
                        max(a for a in STARTS if a <= t)
                        for t in ticks
                        if plan.price(t) <= plan.CAP
                    }
                )

            hits = economic_windows(seen)
            observed = economic_windows(log)
            self.assertEqual(
                measured[name],
                {
                    "reads": len(log) - 1,
                    "hits": hits,
                    "observed": observed,
                    "wrong": [],
                    "late": [],
                    "duplicates": [],
                    "missed": sorted(STARTS.difference(hits)),
                    "unarmed": sorted(set(observed).difference(hits)),
                },
            )

    def test_grid_every_cost_hit_and_summary(self):
        missing = [None, *sorted(set(plan.CHANGES) - plan.UNLISTED)]
        grid = self.grid["rows"]
        self.assertEqual(
            [(r["missing"], r["delay"]) for r in grid],
            [(d, t) for d in missing for t in range(11)],
        )
        split = {True: [], False: []}
        biggest = 0
        max_interval = 0
        for scenario in grid:
            lost, lag = scenario["missing"], scenario["delay"]
            calendar = tuple(visible_schedule(lag, lost))
            self.assertEqual(len(scenario["phases"]), 10)
            for phase, actual in enumerate(scenario["phases"]):
                checks = {}
                for mode in NAMES:
                    log, shows = visits(mode, calendar, phase, plan.price)
                    spent = Counter((t - phase) // 10 for t in log if t >= 0)
                    self.assertLessEqual(max(spent.values()), 2)
                    max_interval = max(
                        max_interval, max(b - a for a, b in pairwise(log))
                    )
                    biggest = max(biggest, len(log) - 1)
                    windows = set()
                    for t, amount in shows.items():
                        self.assertEqual(
                            plan.grade(t, amount, t * 1000, windows), "hit"
                        )
                    checks[mode] = [len(windows), sum(spent.values())]
                self.assertEqual(actual, checks, (lost, lag, phase))
                split[lost is None].append(checks)
        self.assertLess(max_interval, 60)
        self.assertEqual(biggest, 29)
        for intact, key, count, wins in (
            (True, "withoutLoss", 110, 47),
            (False, "withLoss", 1210, 518),
        ):
            rows = split[intact]
            self.assertEqual(len(rows), count)
            self.assertEqual(expected_summary(rows), self.grid[key])
            diffs = [r["paired"][0] - r["reserve"][0] for r in rows]
            self.assertEqual(sum(d > 0 for d in diffs), wins)
            self.assertEqual(min(diffs), 0)

    def test_unread_prices_cannot_sway_the_next_request(self):
        from optional import catch_renew_feedbridge_follow as follow

        # Change all unselected values for one method at a time, leaving both
        # its received notices and the prices it actually queried untouched.
        stream = follow.inputs(self.original)
        for idx, method in enumerate(LIVE):
            log, _ = self.expected[method]
            delay = idx // 3 * 2
            reserve, paired = idx % 3 != 0, idx % 3 == 2
            for fake in (100000, 400000):
                host = follow.Follow({method: (delay, reserve, paired)})
                for t, now, rows, amount in stream:
                    chosen = host.select(t, now, rows)
                    self.assertEqual(chosen, {method: log[t]} if t in log else {})
                    host.observe(t, chosen, amount if t in log else fake)
                self.assertEqual(host.rev[method], len(log))

    def test_quote_reader_observes_only_authorized_queries(self):
        from tools.offerwatch_renew_feedbridge_replay import Reader

        for idx, name in enumerate(LIVE):
            method = NAMES[idx % 3]
            delay = idx // 3 * 2
            reader = Reader(method, "A", plan.CAP)
            visits_due, shows = self.expected[name]
            invoked = []
            for r in self.live["records"]:
                t = r["tick"]
                source = -1 if t < 0 else t - delay
                available = t < 0 or source >= 0
                pulse = available and source in plan.CHANGES
                events = (
                    self.live["records"][source + 1]["rows"]
                    if available and source not in plan.UNLISTED
                    else []
                )

                def check(t=t, visits_due=visits_due, invoked=invoked):
                    self.assertIn(t, visits_due)
                    invoked.append(t)
                    return plan.price(t)

                reader.step(t, r["now"], events, pulse, check)
            self.assertEqual(invoked, list(visits_due))
            self.assertEqual(reader.entered, list(shows))
