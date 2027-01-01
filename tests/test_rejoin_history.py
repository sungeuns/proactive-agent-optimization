"""Calendar-by-calendar replay with actual UTF-8 packet encoding."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import rejoin_history as study


def direct(series, middle, online):
    table = {name: [0] * 5 for name in study.METHODS}
    packets = {name: {} for name in table}
    for k, (initial, prices) in enumerate(series):
        lifetime, active = [], []
        eligible = []
        received = {name: [] for name in table}
        previous = None
        joining = True
        for i, p in enumerate(prices):
            day = i + 16
            connected = bool((online >> i) % 2)
            if not connected:
                joining = True
                active.clear()
                previous = None
            if p is None or p >= initial:
                previous = None
                if connected:
                    joining = False
                continue
            free = p * (4 if day in [18, 21, 24, 27] else 2) >= 3 * middle
            t = p if free else p + max(1, (middle * 10 + 50) // 100)
            send = sum(a <= p and b <= t for a, b in lifetime) < 2
            lifetime.append((p, t))
            if not connected:
                continue
            if max(p, t) <= 9 * initial // 10:
                eligible.append(day)
            chosen = {
                "all": True,
                "lifetime": send,
                "snapshot": joining or send,
                "changes": previous != (p, t),
                "adjacent": previous is None or previous[0] > p or previous[1] > t,
                "session": not any(a <= p and b <= t for a, b in active),
            }
            for name, emit in chosen.items():
                if emit:
                    packets[name].setdefault(day, []).append([k, p, t])
                    if day in eligible:
                        received[name].append(day)
            previous = (p, t)
            joining = False
            active.append((p, t))
        for name, row in table.items():
            if received[name]:
                row[0] += received[name][0] == eligible[0]
                row[1] += 1
    for name, days in packets.items():
        for day, rows in days.items():
            body = json.dumps([day, rows], separators=(",", ":")).encode("utf-8")
            table[name][2] += 1
            table[name][3] += len(rows)
            table[name][4] += len(body)
    return table


def ledger(series, middle):
    costs, counts = study.empty_costs(), Counter()
    study.add_group(costs, counts, middle, series)
    return costs, counts


class RejoinHistory(unittest.TestCase):
    def test_all_105_gaps_and_short_calendars_with_real_body_lengths(self):
        for middle in (1, 99, 100, 117):
            series = [
                (100, (90,) * 14),
                (100, (80, None, 80, 90, 80, 100, 80) * 2),
                (134, (115, 117, 100, 90, None, 99, 1) * 2),
                (11, (10, 10, 8, 7, 3, 12, 11) * 2),
                (10000, (10000, 9999, 9000, None, 9800, 9000, 99) * 2),
            ]
            data = ledger(series, middle)
            for online in study.CASES.values():
                self.assertEqual(
                    study.evaluate(*data, online), direct(series, middle, online)
                )

    def test_every_short_disconnection_pattern(self):
        for prefix in product((None, 70, 90, 100), repeat=4):
            series = [(100, prefix + (None,) * 10)]
            data = ledger(series, 100)
            for online in range(16):
                self.assertEqual(
                    study.evaluate(*data, online), direct(series, 100, online)
                )

    def test_snapshot_receives_a_costly_quote_then_misses_free_shipping(self):
        series = [(100, (90,) * 14)]
        stats = study.evaluate(*ledger(series, 100), study.CASES["18-21"])
        for name in ("lifetime", "snapshot"):
            self.assertEqual(stats[name][:2], [0, 0])
        for name in ("all", "changes", "adjacent", "session"):
            self.assertEqual(stats[name][:2], [1, 1])
        self.assertGreater(stats["snapshot"][3], stats["lifetime"][3])

    def test_missing_yesterday_breaks_the_adjacent_price_comparison(self):
        series = [(100, (80, None, None, 80) + (None,) * 10)]
        stats = study.evaluate(*ledger(series, 100), study.FULL)
        self.assertEqual(stats["session"][3], 1)
        self.assertEqual(stats["adjacent"][3], 2)
        self.assertEqual(stats["changes"][3], 2)

    def test_exact_schedule_definitions_and_reconstruction(self):
        expected = {
            f"{a}-{b}": sum(2**i for i in range(14) if not a <= 16 + i <= b)
            for a in range(16, 30)
            for b in range(a, 30)
        }
        self.assertEqual(study.GAPS, expected)
        self.assertEqual(len(study.GAPS), 105)
        self.assertEqual(len(set(study.CASES.values())), 110)
        self.assertEqual(study.CASES["odd"] | study.CASES["even"], study.FULL)
        self.assertEqual(
            study.CASES["rest"], study.FULL - sum(2**i for i in (2, 5, 8, 11))
        )
        raw = study.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), study.PIN)
        d = study.verify(json.loads(raw))
        for k in ("odd", "even"):
            rows = d["total"]["cases"][k]
            for method in ("snapshot", "adjacent", "changes", "session"):
                self.assertEqual(rows[method], rows["all"])
        for day in range(16, 30):
            rows = d["total"]["cases"][f"{day}-{day}"]
            self.assertEqual(rows["all"][:2], rows["lifetime"][:2])
        d["single"]["snapshot"][0] += 1
        with self.assertRaises(ValueError):
            study.verify(d)
