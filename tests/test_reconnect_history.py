"""Independent event simulation and boundary cases for price signal recovery."""

import json
import random
import unittest

from optional import reconnect_history as rh
from optional.surprise_history import Window


def reference(w, start, duration, key, limit=950):
    """Explicit transmissions, source loss, deduplication and delayed response."""
    stop = start + duration
    seq = [(t, p) for t, p in zip(w.times, w.prices, strict=True)]
    first = min(t for t, p in seq if p <= limit)
    end = min([86400, *(t for t, p in seq if t > first and p > limit)])

    def price(time):
        return [p for t, p in seq if t <= time][-1]

    primary = [t for t, p in seq if p <= limit]
    missing = [t for t in primary if start <= t < stop]
    attempts = [(t, t) for t in primary]
    if key == "retry":
        attempts.extend((t + 120, t) for t in primary if t + 120 < 86400)
    if key == "defer":
        attempts.extend((t + duration, t) for t in primary if t + duration < 86400)
    if stop < 86400:
        if key == "replay":
            attempts.extend((stop, t) for t in missing)
        if (key == "catalog" or key == "current" and missing) and price(stop) <= limit:
            attempts.append((stop, -1))

    seen = set()
    requests = set()
    finish = 86400
    for sent, index in sorted(attempts):
        if key != "normal" and start <= sent < stop:
            continue
        if index in seen:
            continue
        seen.add(index)
        read = sent + 600
        if read < finish:
            requests.add(read)
            if price(read + 15) <= limit:
                finish = min(finish, read + 15)
    return (
        len(attempts) - len(primary),
        len(requests),
        int(finish < end),
        int(finish < min(end, first + 900)),
        int(finish < 86400),
    )


class Recovery(unittest.TestCase):
    def test_independent_random_walks(self):
        rng = random.Random(45686)
        for _ in range(65):
            start = rng.randrange(0, 86400, 3600)
            size = rng.randrange(1, 25 - start // 3600) * 3600
            stamps = {start + d for d in (0, 1, size - 120, size - 1, size, size + 1)}
            stamps.update(rng.sample(range(1, 86400), 15))
            days = (0, *sorted(t for t in stamps if 0 < t < 86400))
            prices = (1000, *[rng.randrange(900, 1000) for _ in days[1:]])
            low = tuple(t for t, p in zip(days, prices, strict=True) if p <= 950)
            if not low:
                continue
            w = Window(days, prices, ())
            end = next(
                (
                    t
                    for t, p in zip(days, prices, strict=True)
                    if t > low[0] and p > 950
                ),
                86400,
            )
            for k, (extra, issued) in rh.send(w, 950, low, start, size).items():
                score = (extra, *rh.check(w, 950, low[0], end, issued))
                self.assertEqual(score, reference(w, start, size, k), k)

    def test_recovery_edges_and_correlation(self):
        # The original right at 3600 and repeat right at 3600 both survive.
        w = Window((0, 200, 3420, 3480, 3600), (1000, 929, 924, 925, 932), ())
        a = rh.send(w, 950, w.times[1:], 0, 3600)
        self.assertEqual(a["retry"], (4, (3600, 3600)))
        self.assertEqual(a["replay"], (3, (3600, 3600)))
        self.assertEqual(a["current"], (1, (3600, 3600)))
        self.assertEqual(rh.check(w, 950, 200, 86400, a["current"][1]), (1, 1, 0, 1))
        self.assertEqual(rh.reason(0, 3600, 200, 3600), "expired")
        self.assertEqual(rh.reason(0, 3600, 200, 4215), "in_flight")
        self.assertEqual(rh.reason(0, 3600, 200, 4216), "recoverable")
        self.assertIsNone(rh.reason(0, 3600, 3600, 4216))
        self.assertEqual(rh.reason(82800, 3600, 82900, 86399), "day_end")

    def test_stale_replay_can_help_second_opportunity(self):
        # The old signal prompts an authoritative read during a different bargain.
        w = Window((0, 50, 3100, 4200, 4400), (1000, 920, 999, 931, 978), ())
        rows = rh.replay([w], 5)
        p = rows["durations"]["3600"][0]["policies"]
        self.assertEqual(p["current"][:5], [0, 1, 0, 0, 0])
        self.assertEqual(p["replay"][:5], [1, 1, 0, 0, 1])
        for size in rh.DURATIONS:
            rh.validate_phases(rows, size, rows["durations"][str(size)])

    def test_quoted_costs_including_lag_and_no_hit(self):
        w = Window((0, 20, 24, 35), (1000, 945, 941, 930), ())
        self.assertEqual(rh.check(w, 950, 20, 86400, (20, 24, 35)), (2, 1, 1, 1))
        self.assertEqual(rh.check(w, 950, 20, 86400, (85785, 85800)), (1, 0, 0, 0))
        rows = rh.replay([Window((0, 100), (1000, 999), ())], 5)
        for size in rh.DURATIONS:
            rh.validate_phases(rows, size, rows["durations"][str(size)])
        self.assertEqual(rows["signals"], 0)

    def test_counterexample_to_deferred_reissue(self):
        # Knowing the outage length still does not guarantee a timely retry.
        w = Window((0, 2200, 4800), (1000, 920, 980), ())
        rows = rh.replay([w], 5)
        p = rows["durations"]["3600"][0]["policies"]
        self.assertEqual(p["current"][:5], [1, 1, 1, 0, 1])
        for delayed in ("defer", "retry"):
            self.assertEqual(p[delayed][2], 0)
            self.assertEqual(p[delayed][0], 1)
        self.assertEqual(p["current"][5:], [1, 0])
        self.assertEqual(p["replay"], p["current"])

    def test_saved_aggregates(self):
        data = rh.verify(json.loads(rh.REPORT.read_bytes()))
        july = data["months"]["2024-07"]["discounts"]["5"]
        self.assertEqual(july["durations"]["21600"][0]["policies"]["retry"][2], 8499)
        d = data["months"]["2024-08"]["discounts"]["5"]
        d["durations"]["21600"][0]["policies"]["current"][2] += 1
        with self.assertRaises(ValueError):
            rh.verify(data)


class MissingFirst(unittest.TestCase):
    def test_exact_second_rotations(self):
        # Independently enumerate source messages and retry arrivals at every remaining gap.
        for events, end in (
            ((200, 870, 1900, 3700), 5000),
            ((39, 103, 145, 190, 700), 939),
            ((5500,), 6235),
            ((6800,), 7415),
            ((6800, 6802), 7416),
            ((84000, 84012), 86400),
        ):
            for shared in (False, True):
                expected = [0] * len(rh.SECONDARY)
                for remaining in range(1, 3601):
                    back = events[0] + remaining
                    original = [t for t in events if t >= back]
                    live = min(original + [86400])
                    repeats = [t + 120 for t in events]
                    narrow = repeats[:1] if shared else []
                    launches = [
                        events[0],
                        live,
                        min([live] + [t for t in repeats if t >= back]),
                        back,
                    ]
                    for lead in (1800, 3600):
                        for pool in (repeats, narrow):
                            launches.append(
                                min([live] + [t for t in pool if t >= back - lead])
                            )
                    for j, t in enumerate(launches):
                        expected[j] += int(t + 600 + 15 < end)
                self.assertEqual(rh.bounds(events, end, shared), expected)

    def test_deeper_price_after_first_event(self):
        w = Window((0, 3600, 3610), (1000, 944, 920), ())
        d = rh.sensitivity([w])
        self.assertEqual(d["repeat"], 2)
        self.assertEqual(d["first_only"], 1)
        self.assertEqual(d["targets"]["750"]["first_signal_shared"], 0)
        for cut, rescue in (("500", 1), ("750", 0)):
            scores = d["targets"][cut]["measures"]["quick"]["0"]
            self.assertEqual(scores[-2:], [1, rescue])

    def test_saved_offsets(self):
        data = rh.verify_sensitivity(json.loads(rh.SENSITIVITY.read_bytes()))
        september = data["months"]["2024-09"]["targets"]
        self.assertEqual(september["500"]["measures"]["quick"]["0"][2:4], [0, 0])
        self.assertEqual(september["750"]["measures"]["quick"]["0"][-2:], [553, 38])
        september["500"]["measures"]["quick"]["sum"][0] -= 1
        with self.assertRaises(ValueError):
            rh.verify_sensitivity(data)
