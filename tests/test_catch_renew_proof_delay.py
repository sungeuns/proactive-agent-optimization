"""Publication-age proxies in two disjoint windows of archived batch metadata."""

import json
from unittest import TestCase

from optional import catch_renew_proof_delay as study


class Delay(TestCase):
    def test_cap_excludes_equality_and_does_not_reset_at_arrival(self):
        self.assertEqual(
            study.eligible([98, 99, 100, 157, 158], 100, 1),
            {"minute_start": 1, "minute_last_second": 4, "commit": 5, "receipt": 5},
        )
        self.assertEqual(
            study.eligible([1], 60, 60),
            {"minute_start": 0, "minute_last_second": 0, "commit": 0, "receipt": 1},
        )

    def test_final_second_never_places_observation_after_commit(self):
        self.assertEqual(study.eligible([4], 1, 1)["minute_last_second"], 0)

    def test_invalid_inputs(self):
        for args in (
            ([0], True, 0),
            ([1], 0, 0),
            ([], 60, 0),
            ([-1], 60, 0),
            ([1], 60, -1),
            ([False], 60, 1),
        ):
            with self.assertRaises(ValueError):
                study.eligible(*args)

    def test_batch_intervals_require_distinct_and_ordered_utc_evidence(self):
        a = {
            "path": "data/2026-11/2026-11-05_2122.csv",
            "start": "2026-11-05T21:22:00Z",
            "end": "2026-11-05T21:22:01Z",
            "commit": "a",
        }
        b = {
            "path": "data/2026-11/2026-11-05_2123.csv",
            "start": "2026-11-05T21:23:00Z",
            "end": "2026-11-05T22:23:00Z",
            "commit": "b",
        }
        self.assertEqual(study.gaps([a, b]), [1, 3600])
        for pair in (
            [b, a],
            [a, dict(b, commit="a")],
            [a, dict(b, path=a["path"])],
            [dict(a, end=b["start"]), b],
            [dict(a, start="2026-11-05T21:22:00+00:00")],
        ):
            with self.assertRaises(ValueError):
                study.gaps(pair)

    def test_metadata_pin(self):
        with self.assertRaises(ValueError):
            study.cohort("calendar", 140, "0" * 64)

    def test_both_cohorts_and_sensitivity_from_frozen_metadata(self):
        result = study.report()
        self.assertEqual(result, json.loads(study.OUT.read_bytes()))
        summer = result["cohorts"]["calendar"]
        autumn = result["cohorts"]["spacing"]
        self.assertEqual(summer["files"] + autumn["files"], 206)
        self.assertEqual(summer["start_to_commit_seconds"]["median"], 2270)
        self.assertEqual(autumn["start_to_commit_seconds"]["median"], 4928.5)
        self.assertEqual(summer["caps_minutes"]["60"]["minute_start"], 140)
        self.assertEqual(autumn["caps_minutes"]["60"]["minute_start"], 0)
        self.assertEqual(autumn["caps_minutes"]["80"]["minute_last_second"], 5)
        self.assertEqual(
            summer["cap_60_minutes_wait_seconds"]["1800"]["minute_start"], 60
        )
        for cohort in (summer, autumn):
            for group in ("caps_minutes", "cap_60_minutes_wait_seconds"):
                for values in cohort[group].values():
                    self.assertLessEqual(
                        values["minute_start"], values["minute_last_second"]
                    )
                    self.assertLessEqual(values["minute_last_second"], values["commit"])
                    self.assertLessEqual(values["commit"], values["receipt"])
                    self.assertEqual(values["receipt"], cohort["files"])
