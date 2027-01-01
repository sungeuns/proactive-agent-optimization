"""Weekly public signal payload, loss and re-delivery tests."""

import json
import unittest
from itertools import product

from optional import catch_renew_doorbell_price as lab


def sample(values):
    all_prices = [100] * 7 + [90] + list(values)
    return lab.prepare(
        (9, 73), all_prices, [20240701 + i for i in range(len(all_prices))]
    )


def trial(values, scenario="ok", offset=0):
    w = sample(values)
    return lab.simulate(w, offset - w.prefix, lab.SCENARIOS[scenario])


def explicit(days, lost, period, lag, retries):
    """Select paid days independently by scanning every outgoing date."""
    prev = 90
    evidence = {}
    active = None
    episodes = {}
    for i, val in enumerate(days):
        if val <= 0:
            continue
        if prev > 95 >= val:
            active = i
            evidence[i] = True
        if val > 95:
            active = None
        if active is not None:
            episodes[i] = active
        prev = val
    captured = set()
    seen = set()
    selected = set()
    for now in range(len(days)):
        emitted = now - lag
        if emitted >= 0 and emitted % period >= lost:
            for outbound in evidence:
                if outbound not in seen and emitted - outbound in retries:
                    seen.add(outbound)
                    if now // 7 not in selected:
                        selected.add(now // 7)
                        if now in episodes:
                            captured.add(episodes[now])
        if now % 7 == 6 and now // 7 not in selected:
            selected.add(now // 7)
            if now in episodes:
                captured.add(episodes[now])
    return len(captured)


class DoorbellPricing(unittest.TestCase):
    def test_bare_hint_can_spend_too_early(self):
        result = trial([89, 99, 90, 90, 90, 90, 90])
        self.assertEqual(result["plain"][0], 0)
        self.assertEqual(result["current"][0], 0)
        self.assertEqual(result["pair"][0], 1)
        self.assertEqual(result["changes"][0], 1)

    def test_tail_remains_in_denominator(self):
        prices = sample([90] * 7 + [110, 90])
        self.assertEqual((prices.end, prices.later, len(prices.drops)), (7, 1, 0))
        self.assertIsNone(lab.prepare((9, 73), [100] * 15, []))

    def test_leftover_duplicate_does_not_advance_next_week(self):
        a = trial([100] * 6 + [90] + [90, 100, 90, 100, 100, 100, 100])
        self.assertEqual(a["four"][0].bit_count(), 2)
        self.assertEqual(a["four"][5], 6)
        self.assertEqual(a["four"][:2], a["pair"][:2])

    def test_actual_packet_bytes(self):
        a = trial([110, 90, 90, 90, 90, 90, 90])
        self.assertEqual(a["plain"][3], len(b"[9,73,20240710]\n"))
        self.assertEqual(a["pair"][3], len(b"[9,73,20240710,110,90]\n"))
        self.assertEqual(a["four"][3], 4 * a["pair"][3])
        self.assertEqual(
            a["fresh"][3], a["pair"][3] + 3 * len(b"[9,73,20240710,110,90,90]\n")
        )
        self.assertEqual(a["ack"], a["pair"])

    def test_delayed_retry_can_waste_a_check(self):
        a = trial([100, 90, 100, 100, 100, 90, 100], "burst_0")
        self.assertEqual(a["pair"][0], 2)
        self.assertEqual(a["four"][0], 0)
        self.assertEqual(a["fresh"][0], 2)

    def test_against_forward_simulation(self):
        for days in product((-1, 90, 101), repeat=7):
            for scenario in ("single_0", "burst_0", "slowburst_0"):
                lost, period, _, lag = lab.SCENARIOS[scenario]
                outcomes = trial(days, scenario)
                for key in ("pair", "next", "third", "four"):
                    truth = explicit(
                        days, lost, period, lag, lab.RETRIES.get(key, (0,))
                    )
                    self.assertEqual(outcomes[key][0].bit_count(), truth)
                self.assertEqual(outcomes["ack"][:2], outcomes["four"][:2])
                self.assertLessEqual(outcomes["ack"][3], outcomes["four"][3])

    def test_report_bound(self):
        report = json.loads(lab.RESULT.read_bytes())
        lab.verify(report)
        bad = report["q3"]["results"]["single_0"]["pair"]
        bad["plus"] += 1
        with self.assertRaises(ValueError):
            lab.verify(report)


class ReissueTest(unittest.TestCase):
    def test_bound_matches_price_pair_and_refresh(self):
        from optional import catch_renew_doorbell_price_retry as retry

        for high in range(2, 12):
            for low in range(1, high):
                for now in range(-1, 13):
                    limit = retry.bound(high, low, now)
                    for cap in range(1, 14):
                        good = low <= cap < high and 0 < now <= cap
                        self.assertEqual(
                            good, limit is not None and limit <= cap < high
                        )

    def test_wait_for_first_meaningful_retry(self):
        from optional import catch_renew_doorbell_price_retry as retry

        w = sample([101, 90, -1, 90, 90, 101, 101])
        msgs = retry.messages(w, (0, 1), [20240701 + i for i in range(15)])
        route = [True, False] + [True] * 5

        def trial(m):
            return retry.replay(w, msgs, route, 0, m)

        self.assertEqual(trial("fresh_ack")[0], 0)
        self.assertEqual(trial("once")[0], 1)
        self.assertEqual(trial("gate")[0], 1)
        self.assertEqual(trial("gate_ack")[1], 2)
        self.assertEqual(trial("gate_full")[0], trial("gate")[0])
        self.assertLess(trial("gate")[2], trial("gate_full")[2])
        self.assertLess(trial("gate_ack")[2], trial("gate")[2])

    def test_bound_summary(self):
        from optional import catch_renew_doorbell_price_retry as retry

        result = json.loads(retry.RESULT.read_bytes())
        retry.verify(result)
        result["q2"]["ok"]["gate"]["hit"] -= 1
        with self.assertRaises(ValueError):
            retry.verify(result)
