"""Single-promotion opportunity bounds and replay against Bulletin.next_read."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from tools import offerwatch_renew_launch_plan as plan


class Timing(unittest.TestCase):
    def test_short_sale(self):
        model = plan.replay(300, 270, 30)
        self.assertEqual(model["minimum_lead_for_full_ideal_coverage"], 271)
        phases = model["whole_second_replay"]
        self.assertEqual(
            (phases["fixed"], phases["announced"], phases["missed"]), (29, 299, 1)
        )
        self.assertEqual(phases["extra_reads_before_end"], 270)
        stress = model["stress_opportunities"]
        self.assertEqual(stress["one_second_processing_after_start_read"], 298)
        self.assertEqual(stress["each_pulled_forward_read_fails_once"], 29)
        self.assertEqual(plan.replay(300, 271, 30)["whole_second_replay"]["missed"], 0)

    def test_no_notice_and_boundary_overlap(self):
        for lead in (0, 29, 30, 270, 271, 299, 300, 301, 86400):
            row = plan.replay(300, lead, 30)["whole_second_replay"]
            self.assertEqual(row["heard_before_start"], min(300, lead))
            self.assertEqual(row["gained"], min(271, lead))
            self.assertEqual(row["reads_pulled_forward"], min(299, lead))
            self.assertEqual(row["extra_reads_before_end"], min(270, lead))

    def test_api_offsets(self):
        t = plan.START
        for phase in (0, 1, 299):
            sent = t + phase - 300
            page = plan.api.Page(sent, {}, t, False)
            self.assertEqual(
                plan.api.next_read(page, sent, sent, 300), t if phase == 0 else t + 0.35
            )
        self.assertEqual(plan.api.next_read(page, sent, t + 0.8, 300), t + 0.8)

    def test_no_improvement_can_still_cost_a_wake(self):
        model = plan.replay(30, 3600, 31)
        row = model["whole_second_replay"]
        self.assertEqual((row["fixed"], row["announced"]), (30, 30))
        self.assertEqual(
            (row["reads_pulled_forward"], row["extra_reads_before_end"]), (29, 0)
        )
        self.assertEqual(
            model["stress_opportunities"]["each_pulled_forward_read_fails_once"], 1
        )

    def test_fractional_start_phases(self):
        # Shift each phase off the integer grid. Page timestamps are still integral.
        for d in (3, 30, 60, 301):
            for lead in (0, 270, 271, 300):
                model = plan.replay(300, lead, d)
                observed = 0
                for tick in range(3000):
                    sent = plan.START - 300 + (tick + 0.5) / 10
                    seen = int(sent) >= plan.START - lead
                    page = plan.api.Page(
                        int(sent), {}, plan.START if seen else None, False
                    )
                    due = plan.api.next_read(page, sent, sent, 300)
                    observed += due < plan.START + d - 1
                self.assertEqual(
                    observed, model["whole_second_replay"]["announced"] * 10
                )

    def test_integer_phase_grid(self):
        for period in (30, 60, 300, 3600):
            for length in (3, 10, 30, 60, 300, 3600):
                for advance in (0, 1, period // 2, period, 86400):
                    model = plan.replay(period, advance, length)
                    row = model["whole_second_replay"]
                    self.assertEqual(row["announced"] + row["missed"], period)
                    target = model["minimum_lead_with_one_second_processing"]
                    self.assertEqual(
                        model["stress_opportunities"][
                            "one_second_processing_after_start_read"
                        ]
                        == period,
                        advance >= target,
                    )
                    self.assertLessEqual(
                        row["extra_reads_before_end"], row["reads_pulled_forward"]
                    )
                    self.assertEqual(
                        row["gained"], min(advance, max(0, period - length + 1))
                    )
                    self.assertEqual(
                        row["extra_reads_before_end"],
                        min(advance, max(0, period - length)),
                    )

    def test_valid_options(self):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(plan.main(["--duration", "3", "--lead", "0"]), 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["seconds"], 300)
        self.assertEqual(parsed["whole_second_replay"]["fixed"], 2)

    def test_invalid(self):
        for args in (
            [],
            ["--duration", "3"],
            ["--duration", "3", "--lead", "00"],
            ["--lead", "0", "--lead", "0"],
            ["--duration", "2", "--lead", "0"],
            ["--duration", "3", "--lead", "86401"],
            ["--duration", "3601", "--lead", "0"],
            ["--duration", "3", "--seconds", "29", "--lead", "1"],
            ["--duration", "3", "--seconds", "3601", "--lead", "1"],
            ["--duration", "3", "--lead", "SECRET" * 1000],
        ):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(plan.main(args), 2)
            self.assertFalse(out.getvalue())
            self.assertNotIn("SECRET", err.getvalue())
