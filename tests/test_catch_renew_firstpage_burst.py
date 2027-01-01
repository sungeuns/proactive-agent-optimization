"""Page simulation checked against a separate second-by-second queue."""

import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_firstpage_burst as study


def queue_oracle(times, step, lag, size, mode, end):
    observed = []
    pending = []
    due = []
    ages = []
    calls = 0
    free_at = 0
    for second in range(1, end + 1):
        pending.extend([second - 1] * times.count(second - 1))
        if second % step or second < free_at:
            continue
        observed = pending
        pending = []
        spent = 0
        free_at = second
        while True:
            calls += 1
            spent += 1
            free_at += lag
            for _ in range(min(len(observed), size)):
                due.append((observed.pop(0), free_at + lag))
            if not observed:
                break
            if (
                mode == "one"
                or (mode == "two" and spent == 2)
                or (mode == "budget" and free_at + lag > second + step)
            ):
                pending = observed
                break
    ages.extend(at - t for t, at in due)
    ages.extend(end - t for t in pending)
    return calls, ages


class TestPageReplay(unittest.TestCase):
    def test_parallel_check_and_frozen_tail(self):
        # t=10 is still unpublished when the snapshot is taken, even on page two.
        ages, m = study.replay([0, 9, 10], 10, 3, 1, "drain", end=30)
        self.assertEqual(ages, [16, 10, 16])
        self.assertEqual((m["calls"], m["idle"], m["extraPages"]), (4, 1, 1))

    def test_no_extra_page_after_exact_limit(self):
        for size in (20, 100):
            for n in (size, size + 1):
                times = [0] * n
                one, _ = study.replay(times, 150, 5, size, "one", end=300)
                drain, m = study.replay(times, 150, 5, size, "drain", end=300)
                self.assertEqual(m["calls"], 2 + int(n > size))
                self.assertEqual(drain[:size], [160] * size)
                self.assertEqual(
                    (one[-1], drain[-1]), (310, 165) if n > size else (160, 160)
                )

    def test_horizon_and_strict_expiry(self):
        ages, m = study.replay([0, 0, 0], 10, 2, 1, "one", end=20)
        self.assertEqual((ages, m["unserved"]), ([14, 24, 20], 1))
        groups = [[(14, 15), (13, 14)], [], [(20, 20)]]
        self.assertEqual(study.hits(groups, ages), ([0, 0, 0], [1, 0, 0]))

    def test_reversing_ties_does_not_reverse_other_times(self):
        delays = study.ties([3, 3, 4, 5, 5], [1, 2, 3, 4, 5])
        self.assertEqual(delays, [2, 1, 3, 5, 4])
        opportunities = [[(2, 4)], [(2, 2)], [], [], []]
        a = study.hits(opportunities, delays)
        b = study.hits(opportunities, [1, 2, 3, 4, 5])
        self.assertEqual(study.paired(a, b), [[1, 1], [1, 0]])

    def test_retry_and_defer_keep_prior_position(self):
        parameters = {
            "times": [0, 11, 12, 22],
            "step": 10,
            "lag": 2,
            "size": 1,
            "end": 40,
            "failure": 20,
        }
        a, first = study.replay(mode="retry", **parameters)
        b, second = study.replay(mode="defer", **parameters)
        self.assertEqual(a, [14, 15, 16, 12])
        self.assertEqual(b, [14, 23, 24, 16])
        self.assertEqual((first["calls"], second["calls"]), (6, 6))

    def test_lost_peak_when_busy_moves_to_next_real_request(self):
        ages, r = study.replay([0, 0, 0, 10], 10, 5, 1, "retry", end=40, failure=20)
        self.assertEqual(ages, [20, 25, 30, 35])
        self.assertEqual((r["failureShiftTicks"], r["skips"]), (1, 1))

    def test_queue_oracle(self):
        rng = random.Random(353)
        for _ in range(120):
            step = rng.randrange(2, 12)
            lag, size = rng.randint(1, step), rng.randint(1, 8)
            end = step * 10
            times = sorted(rng.randrange(end) for _ in range(rng.randrange(120)))
            for mode in ("one", "two", "drain", "budget"):
                ages, m = study.replay(times, step, lag, size, mode, end=end)
                expected = queue_oracle(times, step, lag, size, mode, end)
                self.assertEqual((m["calls"], ages), expected)
                if mode == "budget":
                    self.assertEqual(m["skips"], 0)

    def test_untrusted_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "trace.tsv"
            f.write_bytes(b"1\tD\t1\t99\t1\n1\tW\t1\t3\t5\n")
            with self.assertRaises(ValueError):
                study.read(f)

    def test_raw_replay_requires_a_verified_intermediate(self):
        original = study.trace.frozen()
        with (
            patch.object(
                study.trace, "capture", return_value=original["reasons"]
            ) as build,
            patch.object(study.trace, "scan", return_value=original) as scan,
            patch.object(study, "derive", return_value="checked") as derive,
        ):
            self.assertEqual(study.capture(Path("source")), "checked")
            generated = build.call_args.args[1]
            scan.assert_called_once_with(generated)
            derive.assert_called_once_with(generated)
            self.assertFalse(generated.parent.exists())
            scan.return_value = original | {"bytes": 0}
            with self.assertRaises(ValueError):
                study.capture(Path("source"))
            self.assertEqual(derive.call_count, 1)

    def test_paired_accounting_and_aggregates(self):
        data = study.frozen()
        runs = data["runs"]
        self.assertEqual(len(runs), 108)
        self.assertEqual(runs["150/5/20/drain"]["vsOne"], [[3699, 0], [3040, 0]])
        self.assertEqual(runs["150/30/20/budget"]["vsDrain"], [[74, 0], [49, 0]])
        runs["150/30/20/budget"]["vsDrain"][0][0] += 1
        with self.assertRaises(ValueError):
            study.verify(data)


if __name__ == "__main__":
    unittest.main()
