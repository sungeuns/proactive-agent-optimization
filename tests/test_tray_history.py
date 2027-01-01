"""Independent routing by device, checkout day, and per-request limit."""

import hashlib
import json
import random
import unittest
from collections import Counter
from itertools import product

from optional import tray_history as h


def route(watches, cap, gap, risk):
    result = {
        "sessions": 0,
        "active": 0,
        "first": 0,
        "failed": 0,
        "retry": 0,
        "mixed": 0,
        "successDays": [0] * 14,
        "sizes": [0] * (cap + 1),
        "firstSizes": [0] * (cap + 1),
        "retrySizes": [0] * (cap + 1),
    }
    for start in range(0, len(watches), cap):
        group = watches[start : start + cap]
        attempts = Counter()
        finished = set()
        connected = False
        for i in range(14):
            if gap and 18 <= 16 + i <= 21:
                connected = False
                continue
            if not connected:
                result["sessions"] += 1
            connected = True
            counts = [0, 0]
            for k, (eligible, chosen) in enumerate(group):
                if k in finished or not eligible & (1 << i):
                    continue
                counts[attempts[k]] += 1
                attempts[k] += 1
                if attempts[k] == 1 and (
                    risk == "all" or (risk == "item10" and chosen)
                ):
                    result["failed"] += 1
                else:
                    finished.add(k)
                    result["successDays"][i] += 1
            if sum(counts):
                result["sizes"][sum(counts)] += 1
                result["mixed"] += all(counts)
                if counts[0]:
                    result["firstSizes"][counts[0]] += 1
                    result["first"] += counts[0]
                if counts[1]:
                    result["retrySizes"][counts[1]] += 1
                    result["retry"] += counts[1]
            if len(finished) == len(group):
                break
        result["active"] += bool(attempts)
    return result


class TrayHistory(unittest.TestCase):
    def test_direct_devices_and_all_matched_subsets(self):
        randomizer = random.Random(509)
        for count in (5, 20, 25, 35, 100, 130, 215):
            inputs = [
                (
                    randomizer.choice([0, 2, 16, 1024, randomizer.randrange(1 << 14)]),
                    bool(randomizer.randrange(2)),
                )
                for _ in range(count)
            ]
            stats = h.table()
            h.store(stats, inputs)
            for cohort, limit in (("registered", 1), ("full25", 25), ("full100", 100)):
                selected = inputs[: count // limit * limit]
                for width, record in stats[cohort].items():
                    n = int(width)
                    self.assertEqual(record["items"], len(selected))
                    self.assertEqual(record["devices"], (len(selected) + n - 1) // n)
                    self.assertEqual(record["full"], len(selected) // n)
                    for key, cases in record["cases"].items():
                        for risk, result in cases.items():
                            self.assertEqual(
                                result, route(selected, n, key == "18-21", risk)
                            )

    def test_new_and_retry_together_only_inside_the_shop(self):
        stats = h.table()
        for _ in range(2):
            h.store(stats, [(3, True), (2, False), (0, False), (4, False), (16, False)])
        always = stats["registered"]["100"]["cases"]["always"]["item10"]
        self.assertEqual(always["first"], 8)
        self.assertEqual(always["retry"], 2)
        self.assertEqual(always["sizes"][1:3], [6, 2])
        self.assertEqual(always["mixed"], 2)
        self.assertEqual(h.calls(always["sizes"], 25), 8)
        self.assertEqual(sum(always["firstSizes"]) + sum(always["retrySizes"]), 10)

    def test_early_success_ends_a_connection_and_one_day_cannot_use_two_carts(self):
        for m in range(1 << 6):
            for is_failed in (False, True):
                record = h.blank(1)
                h.session(record, [(m, is_failed)], 1)
                for schedule, args in record["cases"].items():
                    rows = args["item10"]
                    self.assertEqual(
                        rows, route([(m, is_failed)], 1, schedule == "18-21", "item10")
                    )
                    self.assertLessEqual(
                        rows["first"] + rows["retry"], min(2, m.bit_count())
                    )

    def test_prices_hash_assignments_and_incomplete_store_tails(self):
        catalog = {i: (1 if i <= 27 else 2, i) for i in range(1, 35)}
        days = [dict.fromkeys(catalog, 100)]
        for i in range(16, 30):
            days.append({k: (90 if k % 2 else 80) for k in catalog if i != 18})
        data = h.measure("2025-01", catalog, days)
        ordered = []
        for store, indices in ((1, range(1, 28)), (2, range(28, 35))):
            order = sorted(
                indices,
                key=lambda k: hashlib.sha256(
                    f"when-groups/2025-01/{store}/{k}".encode()
                ).digest(),
            )
            ordered.extend((store, k) for k in order[: len(order) // 5 * 5])
        self.assertEqual(len(ordered), 30)
        self.assertEqual(data["registered"]["100"]["devices"], 2)
        self.assertEqual(data["full25"]["1"]["items"], 25)
        self.assertEqual(data["full100"]["1"]["items"], 0)
        row = data["registered"]["5"]["cases"]["always"]["item10"]
        assigned = sum(
            int.from_bytes(
                hashlib.sha256(f"refill/2025-01/{s}/{k}".encode()).digest(), "big"
            )
            % 10
            == 0
            for s, k in ordered
        )
        self.assertEqual(row["failed"], assigned)
        self.assertEqual(row["retry"], assigned)
        self.assertEqual(row["first"], 30)
        self.assertEqual(row["successDays"][2], 0)

    def test_request_packing_matches_explicit_slices(self):
        for cap, n in product(range(1, 101), range(1, 101)):
            raw = [0] * (n + 1)
            raw[n] = 2
            expected = [0] * (cap + 1)
            for i in range(0, n, cap):
                expected[len(range(n)[i : i + cap])] += 2
            self.assertEqual(h.request_hist(raw, cap), expected)
            self.assertEqual(h.calls(raw, cap), sum(expected))
        for cap in (True, 0, 101, 3.5):
            with self.assertRaises(ValueError):
                h.calls([0, 1], cap)

    def test_request_histograms_conserve_work_across_all_caps(self):
        data = h.verify(json.loads(h.OUT.read_bytes()))
        for cohort, devices in data["summary"].items():
            for size, schedules in devices.items():
                for key, risks in schedules.items():
                    for risk, table in risks.items():
                        raw = data["total"][cohort][size]["cases"][key][risk]
                        count = raw["first"] + raw["retry"]
                        self.assertEqual(table["calls"][0], count)
                        self.assertEqual(
                            sum(i * v for i, v in enumerate(table["requests25"])), count
                        )
                        self.assertEqual(sum(table["requests25"]), table["calls"][3])
                        self.assertEqual(table["calls"][-1], sum(raw["sizes"]))
                        self.assertEqual(
                            table["separateCalls"][-1] - table["calls"][-1],
                            raw["mixed"],
                        )
                        for split, joined in zip(
                            table["separateCalls"], table["calls"], strict=True
                        ):
                            self.assertGreaterEqual(split, joined)
                        self.assertEqual(
                            sorted(table["calls"], reverse=True), table["calls"]
                        )

    def test_pinned_aggregates_and_prior_month(self):
        raw = h.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), h.PIN)
        data = h.verify(json.loads(raw))
        row = data["months"]["2025-01"]["registered"]["5"]["cases"]["always"]["item10"]
        row["sessions"] -= 1
        data["total"] = h.prior.prior.combine(list(data["months"].values()))
        with self.assertRaises(ValueError):
            h.verify(data)
