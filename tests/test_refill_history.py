"""Independent chronological deliveries and exact per-subscriber UTF-8 sizes."""

import hashlib
import json
import random
import unittest
from itertools import product

from optional import refill_history as study


def model(series, middle, online):
    days = []
    previous = {}
    was_online = False
    yesterday = set()
    goals = [[] for _ in series]
    for i in range(14):
        day = 16 + i
        if not (online >> i) % 2:
            previous = {}
            was_online = False
            yesterday = set()
            continue
        current = {}
        for j, (initial, prices) in enumerate(series):
            p = prices[i]
            if p is None or p >= initial:
                continue
            free = p * (4 if day in (18, 21, 24, 27) else 2) >= 3 * middle
            total = p + (0 if free else max(1, (middle + 5) // 10))
            current[j] = (p, total)
            if p * 10 <= initial * 9 and total * 10 <= initial * 9:
                goals[j].append(day)
        basic = {
            j
            for j, (p, t) in current.items()
            if j not in previous or previous[j][0] > p or previous[j][1] > t
        }
        repeat = basic | (yesterday & current.keys())
        days.append((day, not was_online, current, basic, repeat))
        previous = current
        yesterday = basic
        was_online = True
    return days, goals


def replay(source, mask, method, separate):
    days, goals = source
    active = set(range(5))
    attempts = [0] * 5
    achieved = [None] * 5
    body = rows = messages = reopens = opens = 0
    retry = set()
    for day, head, quotes, basic, repeat in days:
        failed = set()
        connections = [{k} for k in sorted(active)] if separate else [active.copy()]
        for members in connections:
            if not members:
                continue
            opening = method == "refill" and bool(retry & members)
            opens += bool(opening or head)
            reopens += bool(opening and not head)
            ids = (
                set(quotes)
                if method == "all" or head or opening
                else repeat
                if method == "repeat"
                else basic
            )
            if not ids:
                continue
            packet = [day, [[k, *quotes[k]] for k in sorted(ids)]]
            body += len(json.dumps(packet, separators=(",", ":")).encode("utf8"))
            rows += len(ids)
            messages += 1
            for k in members & ids:
                if day in goals[k]:
                    attempts[k] += 1
                    if mask & (1 << k) and attempts[k] == 1:
                        failed.add(k)
                    else:
                        achieved[k] = day
                        active.remove(k)
        retry = failed
    assert max(attempts) <= 2
    targets = [q[1 if mask & (1 << j) else 0 :] for j, q in enumerate(goals)]
    results = [(a, targets[j][0]) for j, a in enumerate(achieved) if a]
    return {
        "first": sum(a == t for a, t in results),
        "ever": len(results),
        "attempts": sum(attempts),
        "delayedDays": sum(a - t for a, t in results),
        "days": [achieved.count(i) for i in range(16, 30)],
    }, [opens, reopens, messages, rows, body]


class Refill(unittest.TestCase):
    def test_direct_packets_against_all_methods_and_subscriptions(self):
        rng = random.Random(71)
        for middle in (1, 99, 100, 111):
            for online in study.SCHEDULES.values():
                for _ in range(3):
                    series = [
                        (
                            100,
                            tuple(
                                rng.choice((None, 1, 74, 75, 80, 80, 90, 99, 100))
                                for _ in range(14)
                            ),
                        )
                        for j in range(5)
                    ]
                    masks = (0, rng.randrange(32), rng.randrange(32), 31)
                    rows = study.blank()
                    study.group(rows, study.calendar(middle, series), masks, online)
                    source = model(series, middle, online)
                    for risk, mask in zip(study.RISKS, masks, strict=True):
                        for method in study.METHODS:
                            result = rows[risk]["methods"][method]
                            for separate in (True, False):
                                goal, cost = replay(source, mask, method, separate)
                                self.assertEqual({k: result[k] for k in goal}, goal)
                                self.assertEqual(
                                    result["separate" if separate else "shared"], cost
                                )

    def test_all_small_target_masks_and_no_stale_replays(self):
        for prefix in product((None, 80, 90, 100), repeat=4):
            series = [(100, prefix + (None,) * 10)] * 5
            calendar = study.calendar(100, series)
            for online in range(16):
                result = study.blank()
                study.group(result, calendar, (0, 7, 31, 31), online)
                target = model(series, 100, online)[1][0]
                for method in ("refill", "repeat"):
                    out = result["all"]["methods"][method]
                    self.assertEqual(out["first"], 5 * int(len(target) > 1))
                    self.assertEqual(out["attempts"], 5 * min(2, len(target)))

    def test_reopen_once_after_five_failures_and_stop_after_success(self):
        series = [(100, (80,) * 14)] * 5
        for schedule, expected, opens in (("always", 1, 2), ("even", 0, 2)):
            data = study.blank()
            study.group(
                data,
                study.calendar(100, series),
                (0, 0, 0, 31),
                study.SCHEDULES[schedule],
            )
            rows = data["all"]["methods"]
            self.assertEqual(rows["refill"]["shared"][:4], [opens, expected, 2, 10])
            self.assertEqual(
                rows["refill"]["separate"][:4], [opens * 5, expected * 5, 10, 50]
            )
            self.assertEqual(rows["refill"]["attempts"], 10)
            if schedule == "always":
                self.assertEqual(rows["adjacent"]["first"], 0)
                self.assertEqual(rows["adjacent"]["delayedDays"], 5)

    def test_no_future_information_for_empty_observations(self):
        series = [(100, (80,) + (None,) * 13)] * 5
        rows = study.blank()
        study.group(rows, study.calendar(100, series), (0, 0, 0, 31), study.base.FULL)
        row = rows["all"]["methods"]["refill"]
        self.assertEqual(row["shared"][:4], [2, 1, 1, 5])
        self.assertEqual((row["attempts"], row["ever"]), (5, 0))

    def test_pins_examples_and_deterministic_cohorts(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), study.PIN)
        data = study.verify(json.loads(raw))
        for key, item in data["examples"].items():
            code = item["item"]
            assigned = study.selected(item["month"], item["store"], [code, 1, 2, 3, 4])
            self.assertTrue(assigned[1] & 1)
            series = [(item["initial"], item["prices"])] * 5
            source = model(series, item["median"], study.base.FULL)
            self.assertEqual(source[1][0][:2], [item["failure"], item["refill"]])
            result, _ = replay(source, 31, "adjacent", False)
            self.assertEqual(result["ever"], 5 if key == "delayed" else 0)
            if item["adjacent"]:
                self.assertEqual(result["days"][item["adjacent"] - 16], 5)
        for j in range(50):
            a = study.selected("2025-01", j, [3, 5, 7, 8, 9])
            b = study.selected("2025-01", j, [9, 8, 7, 5, 3])
            self.assertEqual(a[2], b[2])
            self.assertEqual(a[1], int(f"{b[1]:05b}"[::-1], 2))
        data["total"]["groups"] -= 1
        with self.assertRaises(ValueError):
            study.verify(data)
