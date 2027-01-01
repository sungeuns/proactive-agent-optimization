"""Compare compressed identity replay with independent, per-tick decisions."""

import unittest
from collections import defaultdict
from copy import deepcopy
from itertools import pairwise
from random import Random

from optional import lantern_latch_pulse_gap_display_id as study

DAY, WEEK = 86400, 604800


def replay(path, cap, reads, delivery):
    """Literal event-by-event simulation. Inputs arrive before equal-time reads."""
    result = study.arm(True)
    price = previous = path[0][1]
    actual = pushed = last_packet = last_proof = None
    edits = dict(path[1:])
    arrivals = defaultdict(list)
    for at, origin in delivery:
        arrivals[at].append(origin)
    first = {}
    same = set()
    log = {name: defaultdict(list) for name in result["methods"]}
    last_price_time = {}
    for t in sorted(set(edits) | set(reads) | set(arrivals)):
        if t in edits:
            new = edits[t]
            if price > cap >= new:
                actual = t
            if new > cap:
                actual = None
            price = new
        if t in arrivals:
            pushed = max(arrivals[t])
        if t not in reads:
            continue
        if price <= cap:
            if actual is not None and actual not in first:
                first[actual] = t
                result["hidden"] += previous <= cap
                if previous == price:
                    same.add(actual)
            elif price == previous:
                result["same_carry"] += 1
            candidate = (t, price, False)
            log["every"][actual].append(candidate)
            if previous > cap:
                log["edge"][actual].append(candidate)
            if t - last_price_time.get(price, -DAY) >= DAY:
                log["ttl24"][actual].append(candidate)
                last_price_time[price] = t
            if actual and last_proof != actual:
                log["proof"][actual].append(candidate)
                last_proof = actual
            if pushed and last_packet != pushed:
                log["packet"][actual].append((t, price, actual != pushed))
                last_packet = pushed
        previous = price
    result["reachable"] = len(first)
    result["within3h"] = sum(t - origin <= 10800 for origin, t in first.items())
    result["same_reentry"] = len(same)
    for method, records in log.items():
        m = result["methods"][method]
        m["displays"] = sum(map(len, records.values()))
        m["preexisting"] = len(records.pop(None, ()))
        m["hits"] = len(records)
        m["same_hits"] = len(same & records.keys())
        for start, attempts in records.items():
            once = len(attempts) == 1
            fast = attempts[0][0] - start <= 10800
            wrong = sum(r[2] for r in attempts)
            m["within3h"] += fast
            m["once"] += once
            m["once_within3h"] += once and fast
            m["same_once"] += once and start in same
            m["correct_once"] += once and not wrong
            m["wrong_origin"] += wrong
            m["repeated"] += not once
            m["duplicates"] += len(attempts) - 1
            m["changed_duplicates"] += sum(
                value != attempts[0][1] for _, value, _ in attempts
            )
    return result


def compare(path, reads, delivery):
    row = study.arm(True)
    starts = [t for ((_, old), (t, new)) in pairwise(path) if old > 100 >= new]
    study.score(row, path, 100, reads, starts, delivery)
    return row


class Identities(unittest.TestCase):
    def test_repeated_same_observation_from_opposite_histories(self):
        observed = [100, 200, 300]
        continuing = compare([(0, 110), (80, 100)], observed, [(90, 80)])
        renewed = compare(
            [(0, 110), (80, 100), (110, 101), (130, 100)],
            observed,
            [(90, 80), (150, 130)],
        )
        self.assertEqual((continuing["same_carry"], continuing["same_reentry"]), (2, 0))
        self.assertEqual((renewed["same_carry"], renewed["same_reentry"]), (1, 1))
        for key in ("every", "edge", "ttl24"):
            self.assertEqual(
                continuing["methods"][key]["displays"],
                renewed["methods"][key]["displays"],
            )
        self.assertEqual(renewed["methods"]["proof"]["correct_once"], 2)
        self.assertEqual(continuing["methods"]["proof"]["correct_once"], 1)
        self.assertEqual(renewed["methods"]["ttl24"]["same_hits"], 0)

    def test_not_yet_delivered_price_history_cannot_repair_a_packet(self):
        path = [(0, 110), (1, 100), (11, 101), (15, 100)]
        # Arriving at second 20, the first entry appears live but ended at 11.
        early = compare(path, [20, 40], [(20, 1), (41, 15)])
        late = compare(path, [20, 40, 41], [(20, 1), (41, 15)])
        self.assertEqual(early["reachable"], 1)
        self.assertEqual(early["methods"]["packet"]["wrong_origin"], 1)
        self.assertEqual(early["methods"]["packet"]["correct_once"], 0)
        self.assertEqual(late["methods"]["packet"]["duplicates"], 1)
        self.assertEqual(late["methods"]["proof"]["duplicates"], 0)

    def test_enrollment_is_not_a_display_and_timer_expires_exactly_at_one_day(self):
        path = [(0, 99), (3, 101), (4, 99), (5, 98), (6, 99)]
        r = compare(path, [1, 2, 4, 5, 6, DAY, DAY + 1], [(4, 4)])
        self.assertEqual(r["methods"]["every"]["preexisting"], 2)
        self.assertEqual(r["methods"]["every"]["changed_duplicates"], 1)
        self.assertEqual(r["methods"]["ttl24"]["preexisting"], 1)
        self.assertEqual(r["methods"]["ttl24"]["hits"], 1)
        self.assertEqual(r["methods"]["ttl24"]["duplicates"], 1)
        self.assertEqual(r["methods"]["proof"]["correct_once"], 1)

    def test_delayed_packet_crosses_week_but_does_not_wake_next_week(self):
        public = [[(WEEK, 0, 110, 100)], [], [(1, 0, 105, 100), (10201, 1, 110, 100)]]
        checks, sent, skipped, log = study.schedule(public, [100, 100], 170)
        self.assertEqual(checks, [WEEK, 2 * WEEK, 2 * WEEK + 10801, 3 * WEEK])
        self.assertEqual((sent, skipped), (2, 0))
        self.assertEqual(log[0][0], (WEEK + 600, WEEK))
        self.assertEqual(log[0][-1][0], log[1][-1][0])
        row = compare([(0, 110), (WEEK, 100)], checks[:2], log[0][:1])
        self.assertEqual(row["methods"]["packet"]["within3h"], 0)
        self.assertEqual(row["methods"]["proof"]["within3h"], 1)
        self.assertEqual(row["methods"]["packet"]["once"], 1)

    def test_random_ordered_delays_and_price_runs_vs_direct_scan(self):
        r = Random(137)
        for _ in range(350):
            duration = r.randrange(2, 21) * WEEK
            price = r.choice((88, 100, 110))
            path = [(0, price)]
            delivery = []
            last = 0
            for t in sorted(r.sample(range(1, duration + 1), 45)):
                new = r.choice([p for p in (80, 99, 100, 101, 120) if p != price])
                if price > 100 >= new:
                    last = max(last, t + r.randint(0, 3 * DAY))
                    delivery.append((last, t))
                path.append((t, new))
                price = new
            reads = sorted(r.sample(range(1, duration), 90)) + [duration]
            self.assertEqual(
                compare(path, reads, delivery), replay(path, 100, reads, delivery)
            )


class Aggregate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.read()
        cls.old = study.band.read()

    def test_continuous_replay_reproduces_prior_weekly_opportunity_oracle(self):
        for year in study.YEARS:
            for n in study.SIZES:
                r = study.totals(self.doc, n, (year,))
                prev = study.band.totals(self.old, n, "all", (year,))
                self.assertEqual(r["episodes"], prev["episodes"])
                for key, arm in r["arms"].items():
                    comparison = prev["arms"][key]
                    self.assertEqual(
                        arm["reachable"], comparison["within3h"] + comparison["late"]
                    )
                    self.assertEqual(arm["unreachable"], comparison["missed"])
                    self.assertEqual(
                        arm["methods"]["proof"]["once_within3h"], comparison["within3h"]
                    )
                    self.assertEqual(
                        arm["methods"]["proof"]["correct_once"], arm["reachable"]
                    )
                    self.assertEqual(
                        arm["methods"]["edge"]["avoidable_misses"], arm["hidden"]
                    )
                    self.assertEqual(arm["methods"]["edge"]["same_hits"], 0)
                    for m in arm["methods"].values():
                        self.assertEqual(
                            m["missed"], m["avoidable_misses"] + arm["unreachable"]
                        )

    def test_price_ambiguity_and_delay_are_distinct(self):
        for years, size, expected in (
            (study.MAIN, 500, (22324, 1625, 1203, 3, 1)),
            (study.EXTRA, 500, (2668, 90, 65, 0, 1)),
            (study.MAIN, 100, (22313, 2441, 1465, 6, 6)),
            (study.EXTRA, 100, (2665, 194, 92, 1, 1)),
        ):
            arm = study.totals(self.doc, size, years)["arms"]["band_long"]
            packet = arm["methods"]["packet"]
            self.assertEqual(
                (
                    arm["reachable"],
                    arm["hidden"],
                    arm["same_reentry"],
                    packet["wrong_origin"],
                    packet["avoidable_misses"],
                ),
                expected,
            )
            self.assertGreater(arm["same_carry"], arm["same_reentry"])
            self.assertGreater(
                arm["methods"]["proof"]["correct_once"], packet["correct_once"]
            )
        m = study.totals(self.doc)["arms"]["band_long"]["methods"]
        self.assertEqual(
            (m["every"]["preexisting"], m["every"]["duplicates"], m["every"]["once"]),
            (450210, 1011245, 1407),
        )
        self.assertEqual((m["ttl24"]["hits"], m["ttl24"]["once"]), (21839, 3621))

    def test_edited_paired_counts_and_false_attributions_rejected(self):
        for method, k in (
            ("proof", "wrong_origin"),
            ("every", "preexisting"),
            ("edge", "same_hits"),
            ("packet", "duplicates"),
            ("ttl24", "hits"),
        ):
            forged = deepcopy(self.doc["panels"]["2019"]["500"])
            forged["arms"]["band_long"]["methods"][method][k] += 1
            with self.subTest(method=method, k=k), self.assertRaises(ValueError):
                study.validate(forged, self.old["panels"]["2019"]["500"]["all"])
