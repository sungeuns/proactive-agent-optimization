import itertools
import json
import unittest

from optional import url_history as u


def run(prices, per_day=1, n=1):
    replay = u.Replay(per_day, 10)
    replay.add([*prices, *([0] * (1 + u.DAYS * per_day - len(prices)))], n)
    trial = replay.result()
    u.validate_trial(trial, n, per_day, 10)
    return trial


class URLHistoryTests(unittest.TestCase):
    def test_same_price_reentry_is_missed_by_deduping_amount_alone(self):
        trial = run([100, 90, 90, 101, 90])
        p = trial["policies"]
        self.assertEqual(p["every"]["alerts"], 3)
        self.assertEqual(p["once"]["alerts"], 1)
        self.assertEqual(p["last_amount_differs"]["alerts"], 1)
        self.assertEqual(p["unique_amount"]["alerts"], 1)
        self.assertEqual(p["reentry"]["alerts"], 2)
        self.assertEqual(trial["history"]["same_entry_after_single_above"], 1)
        self.assertEqual(p["two_above"]["alerts"], 1)

    def test_missing_is_neither_price_nor_reset(self):
        trial = run([100, 90, 0, 0, 90, 0, 101, 0, 102, 0, 89])
        history, p = trial["history"], trial["policies"]
        self.assertEqual(history["inside_after_gap"], 1)
        self.assertEqual(history["entry_after_gap"], 1)
        self.assertEqual(p["reset_on_gap"]["alerts"], 3)
        self.assertEqual(p["two_above"]["alerts"], 2)
        self.assertEqual(p["reentry"]["alerts"], 2)
        self.assertEqual(p["wait_3d"]["alerts"], 3)

    def test_lower_record_resets_after_exit(self):
        trial = run([100, 81, 80, 81, 80, 97, 90, 88])
        p = trial["policies"]
        self.assertEqual(p["reentry"]["alerts"], 2)
        self.assertEqual(p["reentry_and_lower"]["alerts"], 4)
        self.assertEqual(p["global_low"]["alerts"], 2)
        self.assertEqual(trial["history"]["inside_lower_record"], 2)

    def test_cooldown_can_cover_an_episode_late(self):
        trial = run([100, 90, 100, 89, 89])
        three = trial["policies"]["wait_3d"]
        self.assertEqual((three["on_entry"], three["covered"]), (1, 2))
        self.assertEqual(trial["policies"]["wait_7d"]["covered"], 1)

    def test_coarse_cadence_can_hide_an_exit_even_if_both_prices_are_seen(self):
        trial = run([100, 90, 95, 89, 90, 101, 101, 101])
        row = trial["by_hours"]["72"][0]
        self.assertEqual(row["visible"], 2)
        self.assertEqual(row["alerts"], 1)
        self.assertEqual(row["initial_on_entry"], 1)
        self.assertEqual(trial["by_hours"]["72"][2]["initial_episode"], 0)

    def test_cap_rounds_down_and_zero_does_not_count(self):
        trial = run([99, 90, 0, 89], n=4)
        self.assertEqual(trial["history"]["once_checks"], 12)
        self.assertEqual(trial["policies"]["every"]["alerts"], 4)
        empty = run([99, 90, 0, -1])
        self.assertEqual(empty["history"]["once_checks"], u.DAYS)
        self.assertEqual(empty["history"]["entries"], 0)

    def test_unknown_followup_stays_enrolled_and_new_seller_does_not(self):
        slots = [{1: {2: 100, 3: 200}}, {2: {2: 50}, 1: {3: 101}}]
        paths, meta = u.enroll([*slots, *([{}] * (u.DAYS - 1))], 0, 1)
        self.assertEqual(meta["watches"], 2)
        self.assertEqual(meta["no_followups_known"], 1)
        self.assertEqual(meta["valid_followups"], 1)
        self.assertEqual({line[:2] for line in paths}, {(100, 0), (200, 101)})

    def test_all_short_paths_match_visible_runs_independent_of_missing_slots(self):
        # Independent oracle on the sequence of observed prices only.
        replay = u.Replay(1, 5)
        expected = 0
        for suffix in itertools.product((0, 80, 95, 96), repeat=5):
            visible = [100, *(p for p in suffix if p)]
            expected += sum(a > 95 >= b for a, b in itertools.pairwise(visible))
            replay.add([100, *suffix, *([0] * (u.DAYS - 5))])
        result = replay.result()
        u.validate_trial(result, 4**5, 1, 5)
        self.assertEqual(result["policies"]["reentry"]["alerts"], expected)

    def test_saved_aggregates_and_phase_tampering(self):
        report = json.loads(u.OUT.read_bytes())
        u.validate(report)
        main = report["panels"]["online"]["cuts"]["10"]
        self.assertEqual(main["history"]["entries"], 384)
        main["by_hours"]["24"][0]["initial_on_entry"] -= 1
        with self.assertRaises(ValueError):
            u.validate(report)
