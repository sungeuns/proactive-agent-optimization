"""Independent offline tests of the seller records and sampled X11 evidence."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_shelf as audit


class Frames(unittest.TestCase):
    expected = "a" * 64
    blank = "b" * 64
    other = "c" * 64

    def setUp(self):
        self.series = [
            [self.blank, [-100, 0]],
            [self.expected, list(range(100, 1101, 100))],
            [self.blank, list(range(1200, 1601, 100))],
        ]

    def score(self):
        proof = {
            "blank": self.blank,
            "expected": self.expected,
            "frames": self.series,
            "altered": [[self.other, "d" * 64]],
        }
        return audit.display(proof, ["WX-101"], 3000, 4500, 3050)

    def test_one_second_inclusive_and_gap_up_to_150(self):
        self.series[1][1][2] = 350
        result = self.score()
        self.assertEqual(result["duration_ms"], 1000)
        self.assertEqual(result["max_gap_ms"], 150)
        self.assertEqual(result["margin_ms"], 300)
        self.assertEqual(result["visible"], ["WX-101"])

    def test_gap_is_measured_across_frame_boundaries(self):
        self.series[0][1][-1] = -51
        result = self.score()
        self.assertEqual(result["duration_ms"], 1000)
        self.assertEqual(result["max_gap_ms"], 151)
        self.assertEqual(result["reasons"], ["gap"])
        self.assertEqual(result["visible"], [])

    def test_999ms_and_single_frame_never_suffice(self):
        self.series[1][1][-1] = 1099
        self.assertEqual(self.score()["reasons"], ["short"])
        self.series[1][1] = [100]
        self.assertEqual(self.score()["duration_ms"], 0)
        self.assertFalse(self.score()["visible"])

    def test_unknown_run_splits_reference_interval(self):
        self.series[1:2] = [
            [self.expected, list(range(100, 601, 100))],
            [self.other, [620, 650, 680]],
            [self.expected, list(range(700, 1101, 100))],
        ]
        result = self.score()
        self.assertEqual(result["segments"], 2)
        self.assertEqual(result["unknown"], 3)
        self.assertEqual(result["duration_ms"], 500)
        self.assertIn("fragmented", result["reasons"])
        self.assertFalse(result["visible"])

    def test_no_tick_after_expiry_is_inconclusive(self):
        self.series[-1][1] = [1200, 1300, 1400]
        self.assertIn("incomplete", self.score()["reasons"])
        self.assertFalse(self.score()["visible"])

    def test_late_clear_and_unknown_after_deadline_are_inconclusive(self):
        self.series[1][1].extend([1200, 1300, 1400])
        self.series[-1][1] = [1500, 1600]
        self.assertEqual(self.score()["reasons"], ["expiry"])
        self.series[-1] = [self.other, [1500, 1600]]
        self.assertFalse(self.score()["visible"])

    def test_no_display_means_zero_without_crashing(self):
        self.series = [[self.blank, list(range(-100, 1601, 100))]]
        self.assertEqual(self.score()["matches"], 0)
        self.assertIsNone(self.score()["first_ms"])
        self.assertEqual(self.score()["visible"], [])

    def test_negative_time_gap_is_invalid_data(self):
        self.series[1][1][5] = 100
        with self.assertRaises(ValueError):
            self.score()


class Shelf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trials = audit.verify()
        cls.base = json.loads((audit.DATA / "catch-renew-shelf-380.json").read_bytes())

    def test_public_reads_and_reconciled_private_checks(self):
        for width, trial in self.trials.items():
            self.assertEqual(trial["registrations"], 14)
            self.assertEqual(trial["different_from_install_by_round"], [7, 7])
            self.assertEqual((trial["public_reads"], trial["quote_http"]), (14, 54))
            self.assertEqual((trial["php"], trial["callbacks"]), (54, 162))
            self.assertEqual((trial["orders"], trial["sessions"]), (0, 0))
            self.assertEqual(trial["confirmed_windows"], 14)
            self.assertEqual(trial["max_gap_ms"], 60 if width == "380" else 61)
            self.assertEqual(trial["unknown_frames"], 0)
            self.assertEqual(
                (trial["catalog_opportunities"], trial["catalog_controls"]), (10, 6)
            )
            self.assertEqual(
                (trial["restored_after_expiry"], trial["sale_flag_after_expiry"]),
                (0, 16),
            )

    def test_offsets_and_distinct_margins_are_independently_recoverable(self):
        for width, trial in self.trials.items():
            timing = trial["timing_ms"]
            self.assertEqual(
                timing["accepted_to_first"], [5, 53] if width == "380" else [6, 57]
            )
            self.assertEqual(
                timing["first_to_deadline"],
                [7337, 9481] if width == "380" else [6872, 9305],
            )
            self.assertEqual(
                timing["margin"], [3319, 5464] if width == "380" else [2899, 5312]
            )
            self.assertEqual(
                timing["quote_window"], [310, 2385] if width == "380" else [84, 2447]
            )

    def test_score_all_modes_against_fixed_denominators(self):
        for width, trial in self.trials.items():
            expected = {
                "price": 2,
                "single": 2,
                "three": 4 if width == "380" else 6,
                "five": 4,
                "short3": 6,
                "short5": 10,
                "peek": 2,
            }
            for name, hits in expected.items():
                m = trial["by_mode"][name]
                with self.subTest(width=width, mode=name):
                    self.assertEqual((m["hit"], m["miss"]), (hits, 10 - hits))
                    self.assertEqual(m["outside"], 2 if name == "price" else 0)
                    self.assertEqual(
                        m["registered_outside"], 4 if name == "price" else 0
                    )
                    self.assertEqual(m["all"], 2 if name == "short5" else 0)
                    self.assertEqual(
                        m["miss"], m["not_selected"] + m["selected_unconfirmed"]
                    )
                    self.assertEqual(m["checks"], m["visible"] + m["unconfirmed"])
                    self.assertEqual(m["visible"], m["hit"] + m["outside"])

    def test_each_mutation_must_affect_the_same_sku(self):
        row = self.trials["560"]["by_mode"]["five"]
        self.assertEqual(
            (row["sku_changed"], row["price_changed"], row["both"]), (6, 6, 4)
        )
        pixels = row["phases"][0]["pixels"]
        self.assertEqual(pixels["sku_changed"], ["WX-105", "WX-104", "WX-101"])
        self.assertEqual(pixels["price_changed"], ["WX-105", "WX-102", "WX-101"])
        self.assertEqual(pixels["visible"], ["WX-105", "WX-101"])

    def test_unconfirmed_screen_and_one_hidden_price_keep_denominator(self):
        sample = deepcopy(self.base)
        first, second = [c["visual"]["short5"] for c in sample["cases"]]
        first["altered"][2][1] = first["expected"]
        second["frames"] = [
            [second["blank"], [t for _, run in second["frames"] for t in run]]
        ]
        mode = audit.validate(sample)["by_mode"]["short5"]
        self.assertEqual(
            (mode["registered_hit"], mode["hit"], mode["miss"]), (10, 4, 6)
        )
        self.assertEqual(mode["checks"], 10)
        self.assertEqual(mode["phases"][0]["missed"], ["WX-103"])

    def test_worker_flag_compares_with_installation(self):
        sample = deepcopy(self.base)
        sample["records"]["three"][3][2]["event"]["newWorker"] = False
        self.assertEqual(
            audit.validate(sample)["different_from_install_by_round"], [7, 6]
        )

    def test_corrupted_control_or_observation_is_rejected(self):
        cases = [
            (("before",), 1),
            (("after",), 1),
            (("sessions",), 1),
            (("callbacks",), 108),
            (("codes", 0), [0, 1]),
            (("php",), 53),
            (("cases", 0, "previous", 3, 1), 1),
            (("cases", 0, "observed", 5, 1), 120000),
            (("cases", 1, "observed", 1, 2), False),
            (("cases", 0, "current", 6, 3), self.base["cases"][0]["previous"][6][3]),
            (("cases", 0, "normal", 0, 0), "WX-109"),
            (("reads", "price", 1, 5, 1), 3999),
            (("reads", "short5", 2, 3), "WX-101"),
            (("records", "peek", 1, 2, "event", "items", 1, 1), 99999),
            (("records", "peek", 1, 2, "event", "accepted"), 0),
            (("records", "peek", 1, 2, "event", "newWorker"), 1),
            (("records", "five", 2, 2, "removed"), False),
            (("cases", 0, "visual", "short3", "text", 1), "mismatch"),
        ]
        for path, value in cases:
            sample = deepcopy(self.base)
            node = sample
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.validate(sample)


class Repetition(unittest.TestCase):
    def test_separate_sources_and_no_double_counted_catalog(self):
        primary = audit.verify()
        repeated = audit.verify_repeat()
        self.assertEqual(set(primary), {"380", "560"})
        self.assertEqual(set(primary), set(repeated))
        for width, row in repeated.items():
            w = int(width)
            self.assertNotEqual(audit.REPEAT_PINS[w], audit.PINS[w])
            first = json.loads(
                (audit.DATA / f"catch-renew-shelf-{width}.json").read_bytes()
            )
            second = json.loads(
                (audit.DATA / f"catch-renew-shelf-repeat-{width}.json").read_bytes()
            )
            self.assertGreater(second["cases"][0]["due"], first["cases"][1]["due"])
            self.assertEqual(row["catalog_opportunities"], 10)
            self.assertEqual(row["catalog_controls"], 6)
            self.assertEqual(row["public_reads"], 14)
            self.assertEqual(
                (row["quote_http"], row["php"], row["callbacks"]), (54, 54, 162)
            )
            self.assertEqual((row["sessions"], row["orders"]), (0, 0))

    def test_replay_keeps_hidden_items_and_observations_separate(self):
        for trial in audit.verify_repeat().values():
            for row in trial["by_mode"].values():
                self.assertEqual(row["opportunities"], 10)
                self.assertEqual(row["hit"] + row["miss"], 10)
                self.assertEqual(row["checks"], row["visible"] + row["unconfirmed"])
                self.assertEqual(row["visible"], row["hit"] + row["outside"])
                self.assertLessEqual(row["visible"], row["both"])
                for run in row["phases"]:
                    pix = run["pixels"]
                    self.assertEqual(
                        set(pix["both"]),
                        set(pix["sku_changed"]) & set(pix["price_changed"]),
                    )
                    self.assertEqual(
                        pix["visible"], [] if pix["reasons"] else pix["both"]
                    )
                    if pix["visible"]:
                        self.assertGreaterEqual(pix["duration_ms"], 1000)
                        self.assertLessEqual(pix["max_gap_ms"], 150)
                        self.assertGreater(pix["margin_ms"], 0)

    def test_worker_window_is_independent_of_seller_and_individual_expiry(self):
        repeated = audit.verify_repeat()["560"]
        self.assertEqual(repeated["sale_ends_after_start_window"], 2)
        self.assertEqual(repeated["quotes_expiring_before_sale"], 16)
        self.assertEqual(repeated["timing_ms"]["wake"], [3, 66])
        self.assertEqual(repeated["timing_ms"]["end"], [10163, 10163])
        self.assertEqual(repeated["timing_ms"]["earliest_quote_end"], [10009, 10069])
        raw = (audit.DATA / "catch-renew-shelf-repeat-560.json").read_bytes()
        for change in ("wake", "premature", "late", "posted"):
            doc = json.loads(raw)
            case = doc["cases"][0]
            event = doc["records"]["short5"][1][2]["event"]
            if change == "wake":
                event["time"] = case["due"] + 10000
            elif change == "premature":
                event["items"][0][2] = case["due"] + 9999
            elif change == "late":
                event["items"][0][2] = case["current"][0][4]
            else:
                for key in ("current", "normal"):
                    for entry in case[key]:
                        entry[4] += 1000
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.validate(doc, 560)
