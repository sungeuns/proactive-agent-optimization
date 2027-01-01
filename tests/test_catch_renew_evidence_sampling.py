"""Screen compression, deadline boundaries and adversarial sampling checks."""

import json
import unittest

from optional import catch_renew_evidence_sampling as study


class EvidenceSamplingTests(unittest.TestCase):
    def score(self, frames, due=2000):
        return study.checked(frames, study.runs(frames), "A", due)

    def test_exact_boundaries(self):
        base = [[t, "A"] for t in range(0, 1001, 100)]
        # Exactly one second qualifies. A blank exactly at expiry does not.
        self.assertEqual(self.score(base + [[1100, "blank"]], 1101), (0, 0))
        self.assertEqual(self.score(base + [[1100, "blank"]], 1100), (-1, -1))
        self.assertEqual(self.score(base + [[1101, "blank"]]), (-1, -1))
        self.assertEqual(self.score(base + [[1100, "unknown"]]), (-1, -1))
        self.assertEqual(self.score(base + [[1099, "unknown"], [1100, "B"]]), (899, 0))
        self.assertEqual(self.score(base), (-1, -1))
        self.assertEqual(self.score(base[:-1] + [[999, "A"], [1010, "B"]]), (-1, -1))

    def test_unknown_gap_and_return(self):
        frames = [[t, "A"] for t in range(0, 1201, 25)] + [[1225, "blank"]]
        self.assertEqual(self.score(frames), (774, 37))
        self.assertEqual(self.score(frames, 1236), (10, 10))
        self.assertEqual(self.score(frames + [[1500, "A"]]), (-1, -1))
        again = frames + [[1500, "A"], [1510, "blank"]]
        self.assertEqual(self.score(again), (489, 37))
        self.assertEqual(self.score(again, 1450), (-1, -1))
        for label in ("unknown", "blank", "B"):
            self.assertEqual(
                self.score([*frames[:20], [500, label], *frames[21:]]), (-1, -1)
            )
        self.assertEqual(self.score(frames[:20] + frames[24:]), (-1, -1))
        self.assertEqual(self.score(frames[:20] + frames[23:]), (774, 0))

    def test_never_merge_across_large_gaps_or_reverse_order(self):
        frames = [[0, "A"], [100, "A"], [201, "A"], [221, "unknown"], [241, "A"]]
        self.assertEqual(
            list(study.runs(frames)),
            [
                [0, 100, 100, "A"],
                [201, 201, 0, "A"],
                [221, 221, 0, "unknown"],
                [241, 241, 0, "A"],
            ],
        )
        for t in (240, 241):
            with self.assertRaises(ValueError):
                list(study.runs([*frames, [t, "B"]]))

    def test_published_artifacts_and_targeted_recomputation(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(study.sha(raw), study.PIN)
        data = json.loads(raw)
        for path, digest in data["sources"].items():
            self.assertEqual(study.sha((study.ROOT / path).read_bytes()), digest)
        screens = list(study.traces())
        self.assertEqual(len(screens), 132)
        self.assertEqual(sum(len(d) for _, d, _ in screens), 274)
        clock = study.main_clock_sensitivity(screens)
        self.assertEqual(clock, data["main_by_lane_by_fixed_offset_ms"])
        self.assertEqual(clock["500"], [8, 2, 10, 8])
        for stride in (1, 4, 5):
            row = study.summarize(screens, stride)
            self.assertEqual(row, data["cadence"][stride - 1])
        self.assertEqual(
            data["cadence"][0]["all_phases_main_by_lane"], [12, 18, 12, 18]
        )
        self.assertEqual(data["cadence"][0]["fixed_ms_all"], 357)
        self.assertEqual(data["cadence"][4]["shared_phase_range"], [23, 32])
        burst = study.summarize(screens, 1, 2)
        self.assertEqual(data["burst"][1], burst)
        self.assertEqual(burst["max_gap_ms"], 75)
        self.assertEqual(burst["fixed_ms_all"], 317)
        self.assertEqual(burst["whole_run_jitter_ms_all"], 14)
        stress = study.interruption(screens, 1)
        self.assertEqual(stress, data["interruption"][0])
        missed = stress["false_confirmations_by_nominal_ms"]
        self.assertEqual(missed["20"]["false"], 0)
        self.assertEqual(missed["80"], {"false": 822, "total": 1096})


if __name__ == "__main__":
    unittest.main()
