"""Contact-only replay controls and previous-panel consistency."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_tail_resume as trial


def replay(*paths):
    block = [*paths, *([(100,) * 25] * (10 - len(paths)))]
    results = {schedule: trial.blank() for schedule in trial.SCHEDULES}
    trial.score(results, block)
    return results


class ResumeStudyTest(unittest.TestCase):
    def test_backward_changes_roundtrip_all_gaps_and_match_fixed_four(self):
        rows = [tuple(30_000 - (i * t) % 11 for i in range(10)) for t in range(21)]
        for gap in range(1, 21):
            window = rows[-gap - 1 :]
            raw = trial.rewind(25, window)
            self.assertEqual(trial.restore(25, 25 - gap, raw), window)
            if gap == 4:
                self.assertEqual(raw, trial.field.rewind(25, window))
            for bad in (raw + b"\x00", raw[:-1], b"X" + raw[1:]):
                with self.assertRaises(ValueError):
                    trial.restore(25, 25 - gap, bad)
        with self.assertRaises(ValueError):
            trial.restore(24, 4, raw)
        with self.assertRaises(ValueError):
            trial.restore(25, 6, raw)

    def test_silence_costs_one_explicit_exchange_per_contact(self):
        results = replay()
        for name, times in trial.SCHEDULES.items():
            data = results[name]
            self.assertEqual(data["episodes"], 0)
            for arm, row in data["arms"].items():
                self.assertEqual(row["messages"], len(times))
                self.assertEqual(row["request_bytes"], len(times))
                self.assertEqual(row["with64"], row["bytes"] + 64 * len(times))
                if arm in ("tail4", "tail32", "resume"):
                    # One request byte, sixteen timestamp bytes, then W + four fields.
                    self.assertEqual(row["bytes"], 22 * len(times))
        self.assertEqual(results["mixed"]["arms"]["rewind"]["bytes"], 5 * 29 + 20)

    def test_irregular_contacts_recover_early_drop_but_not_closed_interval(self):
        # Contact 7, then 17. The second price spell closes before return.
        data = replay([100] * 7 + [95] * 18, [100] * 10 + [94] * 6 + [100] * 9)["mixed"]
        self.assertEqual(
            (data["episodes"], data["ceiling"], data["vanished"]), (2, 1, 1)
        )
        self.assertEqual(data["arms"]["tail4"]["found"], 0)
        for name in ("tail32", "rewind", "resume"):
            arm = data["arms"][name]
            self.assertEqual((arm["found"], arm["exact"], arm["avoidable"]), (1, 1, 0))
        current = data["arms"]["current"]
        self.assertEqual(
            (current["found"], current["exact"], current["guessed_wrong"]), (1, 0, 1)
        )

    def test_no_duplicate_for_repeated_body_and_explicit_empty_updates_cursor(self):
        # Active at enrollment. It closes at 7 and starts again at 8.
        rows = [100] * 4 + [90, 90, 100] + [95] * 18
        with (
            patch.object(trial, "SCHEDULES", {"mixed": trial.SCHEDULES["mixed"]}),
            patch.object(trial.resume, "offer", wraps=trial.resume.offer) as offer,
        ):
            mixed = replay(rows)["mixed"]
        self.assertEqual(
            [(call.args[0], call.args[2]) for call in offer.call_args_list],
            [(7, 5), (17, 7), (18, 17), (22, 18), (25, 22)],
        )
        self.assertEqual(mixed["episodes"], 1)
        self.assertEqual(mixed["arms"]["resume"]["found"], 1)
        self.assertEqual(mixed["arms"]["resume"]["duplicates"], 0)
        self.assertLess(
            mixed["arms"]["resume"]["bytes"], mixed["arms"]["tail32"]["bytes"]
        )

    def test_lost_final_request_creates_no_charge_or_forced_recovery(self):
        data = replay([100] * 24 + [95])["lost10"]
        self.assertEqual((data["ceiling"], data["no_arrival"]), (0, 1))
        for arm in data["arms"].values():
            self.assertEqual((arm["received"], arm["missed"]), (18, 1))

    def test_default_report_is_raw_free_and_cost_order_depends_on_gap(self):
        with patch.object(trial.field.field.d, "daily", side_effect=AssertionError):
            doc = trial.read()
        data = trial.totals(doc)
        self.assertEqual(
            (data["episodes"], data["ceiling"], data["groups"]), (20987, 14703, 3658)
        )
        self.assertEqual(data["arms"]["resume"]["bytes"], 632201)
        self.assertLess(
            data["arms"]["resume"]["bytes"], data["arms"]["current"]["bytes"]
        )
        fixed = trial.totals(doc, "every10")["arms"]
        self.assertGreater(fixed["resume"]["bytes"], fixed["current"]["bytes"])
        doc["panels"]["jan26"]["results"]["mixed"]["arms"]["resume"][
            "request_bytes"
        ] -= 1
        with self.assertRaises(ValueError):
            trial.check(doc)
