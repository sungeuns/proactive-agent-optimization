"""Independent small-instance checks for post-quote public group timing."""

import itertools
import json
import random
import unittest

from optional import catch_pool_timing as trial

Job, Score = trial.Job, trial.Score


def brute(jobs, cost, serial):
    candidates = range(1 + max(j.until for j in jobs) - cost)
    best = (0, 0)
    for count in range(len(jobs) + 1):
        for points in itertools.combinations(candidates, count):
            if serial and any(q - p < cost for p, q in itertools.pairwise(points)):
                continue
            hits = sum(
                any(j.ready <= p and p + cost <= j.until for p in points) for j in jobs
            )
            best = max(best, (hits, -count))
    return Score(best[0], -best[1])


class Deadlines(unittest.TestCase):
    def test_bounds_against_all_integer_schedules(self):
        rng = random.Random(19081)
        for _ in range(300):
            jobs = []
            for _ in range(rng.randint(1, 5)):
                release = rng.randint(0, 8)
                jobs.append(Job(release, release, rng.randint(max(0, release - 1), 9)))
            cost = rng.randint(1, 4)
            self.assertEqual(trial.bound(jobs, cost), brute(jobs, cost, False))
            self.assertEqual(trial.serial_bound(jobs, cost), brute(jobs, cost, True))

    def test_no_serial_schedule_can_hit_both(self):
        requests = [Job(0, 0, 4), Job(1, 1, 5)]
        self.assertEqual(trial.bound(requests, 4), Score(2, 2))
        self.assertEqual(trial.serial_bound(requests, 4), Score(1, 1))

    def test_closed_quote_limit_exclusive_original_and_removal(self):
        self.assertEqual(trial.window(5, 6, 7, 4008, "quote").until, 1005000)
        self.assertEqual(trial.window(5, 6, 7, 4008, "original").until, 6000)
        self.assertEqual(trial.window(5, 6, 560, 4008, "guard").until, 7000)
        job = Job(3, 0, 11)
        self.assertEqual(trial.causal([job], 8, 0), Score(1, 1))
        self.assertEqual(trial.causal([job], 9, 0), Score(0, 1))

    def test_late_join_is_a_separate_failure(self):
        jobs = [Job(2, 2, 100), Job(5, 1, 100), Job(6, 4, 100), Job(12, 10, 100)]
        self.assertEqual(trial.causal(jobs, 10, "join"), Score(2, 2, 2, 1))
        self.assertEqual(trial.causal(jobs, 10, 0), Score(4, 2))
        self.assertEqual(trial.causal(jobs, 10, "single"), Score(4, 4))

    def test_wait_to_tightest_due_or_wake_on_arrival(self):
        jobs = [Job(0, 0, 100), Job(10, 10, 21), Job(12, 12, 21)]
        self.assertEqual(trial.causal(jobs, 9, "deadline", 9), Score(3, 1))
        self.assertEqual(trial.causal(jobs, 10, "deadline", 9), Score(1, 1))
        self.assertEqual(trial.causal(jobs, 9, 0), Score(2, 3))

    def test_floor_cannot_assume_too_slow_response(self):
        jobs = [Job(0, 0, 10)]
        self.assertEqual(trial.causal(jobs, 9, "deadline", 11), Score(1, 1))
        self.assertEqual(trial.causal(jobs, 9, "deadline", 11, 11), Score(0, 0))
        with self.assertRaises(ValueError):
            trial.causal(jobs, 9, "deadline", 10, 11)


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(trial.OUT.read_bytes())

    def test_byte_exact_replay(self):
        self.assertEqual(trial.encoded(trial.run()), trial.OUT.read_bytes())

    def test_denominators_and_service_units(self):
        stage, carts, shop = trial.sources()
        traces, serial = trial.traces(stage, carts, "guard")
        self.assertEqual(sum(map(len, traces.values())), 439)
        self.assertEqual(sum(map(len, serial)), 573)
        self.assertEqual(trial.times(shop)[100], [267652, 274051, 292560])
        self.assertEqual(self.record["waves"]["guard"]["expired"], [183, 271])

    def test_cushions_have_distinct_costs(self):
        groups = self.record["waves"]["guard"]
        central = groups["stage"]["100"][1]
        lag = groups["delay"]["100"]
        self.assertEqual(central["parallel"][:2], [117, 256])
        self.assertEqual(central["deadline"][:2], [109, 47])
        self.assertEqual(central["floor+0"][:2], [109, 18])
        self.assertEqual(central["join"], [18, 44, 211, 77])
        self.assertEqual(central["floor+100"][:2], [90, 18])
        self.assertEqual(lag["floor+0"][:2], [0, 18])
        self.assertEqual(lag["floor+100"][:2], [87, 18])

    def test_simultaneous_and_sparse_arrivals(self):
        groups = self.record["spacing"]
        for ms, calls in zip(trial.INTERVALS, (1, 2, 7, 13, 34, 100, 100), strict=True):
            test = groups[str(ms)]
            self.assertEqual(test["deadline"], [100, calls, 0, 0])
            self.assertEqual(test["unlimited"], test["deadline"])

    def test_quote_only_is_an_optimistic_scenario(self):
        a = self.record["waves"]["quote"]["stage"]["100"][1]
        self.assertEqual(a["parallel"][:2], [439, 439])
        self.assertEqual(a["deadline"][:2], [439, 45])
        self.assertEqual(a["serial_best"], a["deadline"])
