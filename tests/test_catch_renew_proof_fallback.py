"""The fallback must choose a full sample before it knows whether that sample exists."""

import json
from unittest import TestCase

from optional import catch_renew_proof_fallback as study
from optional.catch_renew_proof import raw


def fixture(case):
    return next(row for row in raw("first")["rows"] if row["case"] == case)


class Fallback(TestCase):
    def test_no_unselected_direct_read(self):
        row = fixture("stable")
        row["logs"].pop("direct")
        result = study.replay(row, "after240_open", 0, self.fail)
        self.assertTrue(result["kept"])
        self.assertEqual(result["scheduled_ms"], [])

    def test_missed_probe_uses_budget_without_a_reply(self):
        row = fixture("held")
        calls = []

        def outage(i):
            calls.append(i)

        r = study.replay(row, "after240_open", 0, outage)
        self.assertEqual([study.live.TICKS[i] for i in calls], [2680])
        self.assertEqual(r["scheduled_ms"], [2680])
        self.assertEqual((r["missing"], r["full_bytes"], r["finish_ms"]), (1, 0, 2890))

    def test_exact_timeout_charged_without_reopening(self):
        row = fixture("held")
        replies = row["logs"]["direct"]["events"]
        i = study.live.TICKS.index(2680)
        wait = row["base"] * 1000 + 2890 - replies[i][0]
        on_time = study.replay(row, "after240_1", wait - 1, replies.__getitem__)
        expired = study.replay(row, "after240_open", wait, replies.__getitem__)
        self.assertEqual(on_time["finish_ms"], 3130)
        self.assertEqual(expired["finish_ms"], 2890)
        self.assertEqual(expired["late"], 1)
        self.assertEqual(on_time["full_bytes"], expired["full_bytes"])
        self.assertGreater(expired["full_bytes"], 0)

    def test_direct_correction_is_timely_if_it_causes_close(self):
        row = fixture("replay")
        replies = row["logs"]["direct"]["events"]
        result = study.replay(row, "after240_open", 0, replies.__getitem__)
        self.assertEqual(result["late"], 0)
        self.assertEqual(result["scheduled_ms"], [2680])
        self.assertEqual(
            result["finish_ms"],
            replies[study.live.TICKS.index(2680)][0] - row["base"] * 1000,
        )

    def test_same_tick_arrival_does_not_influence_probe_choice(self):
        row = fixture("held")
        slot = row["base"] * 1000 + 2680
        fresh = "data: " + study.proof.encode("json", 1, slot - 50, []) + "\n\n"
        row["logs"]["json"]["events"].append([slot, None, fresh])
        r = study.replay(row, "after240_1", 0, lambda _: None)
        self.assertEqual(r["scheduled_ms"], [2680])
        row["logs"]["json"]["events"][-1][0] -= 1
        earlier = study.replay(row, "after240_1", 0, lambda _: None)
        self.assertGreater(earlier["scheduled_ms"][0], 2680)

    def test_negative_latency_is_not_a_counterfactual(self):
        with self.assertRaises(ValueError):
            study.replay(fixture("held"), "after240_open", -1, self.fail)

    def test_all_trials_cost_and_preservation(self):
        result = study.recompute()
        self.assertEqual(result, json.loads(study.OUT.read_bytes()))
        cases = result["extra_full_delay_ms"]
        for delay, methods in cases.items():
            for name, s in methods.items():
                self.assertEqual(s["total_bytes"], s["json_bytes"] + s["full_bytes"])
                self.assertGreaterEqual(s["attempts"], s["late"] + s["missing"])
                limit = study.METHODS[name][2]
                if limit is not None:
                    self.assertLessEqual(s["attempts"], 16 * limit)
            self.assertEqual(methods["json"], cases["0"]["json"])
            self.assertEqual(
                methods["after240_open"]["held_kept"], 0 if delay == "300" else 2
            )
        self.assertEqual(cases["0"]["after240_open"]["attempts"], 34)
        self.assertEqual(cases["0"]["after240_open"]["total_bytes"], 17358)
        self.assertEqual(cases["0"]["after240_4"]["held_kept"], 0)
        self.assertEqual(cases["180"]["after300_open"]["held_kept"], 0)
        self.assertEqual(cases["300"]["full240"]["closed_before_raise"], 8)
