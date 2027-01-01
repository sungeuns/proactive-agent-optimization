"""Validate both measured private relay episodes, including late and lost requests."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_relay_trial as trial

A, B = trial.wake.SKUS
SLOTS = ("1", "2", "4", "7")
FRESH = "tools/lantern_latch_pulse_fresh.py"
RELAY = "tools/lantern_latch_pulse_relay.py"


class RelayTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = trial.read(False), trial.read()
        cls.reports = [trial.grade(doc) for doc in cls.docs]

    def test_pinned_episodes_preserve_the_two_distinct_packages(self):
        before, after = self.docs
        self.assertNotIn(FRESH, before["package"])
        self.assertIn(FRESH, after["package"])
        self.assertNotEqual(before["package"][RELAY], after["package"][RELAY])
        self.assertLess(before["final"][2], after["rows"][0]["edit"][0])
        for repeat, key in ((False, "PIN"), (True, "SECOND_PIN"), (True, "PLAN")):
            with patch.object(trial, key, "0" * 64), self.assertRaises(ValueError):
                trial.read(repeat)

    def test_group_eligibility_withdrawal_and_retry_are_separate_from_receipt(self):
        for doc in self.docs:
            high, low = [row["edit"][1]["items"] for row in doc["rows"]]
            caps = [cap for cap, _ in doc["enroll"]]
            eligible = [
                i
                for i, cap in enumerate(caps, 1)
                if any(sum(low[k][:2]) <= cap < sum(high[k][:2]) for k in (A, B))
            ]
            self.assertEqual(eligible, [1, 2, 3, 4, 7])
            self.assertEqual(set(doc["views"]), set(SLOTS))
            never = [i for i in eligible if str(i) not in doc["views"]]
            self.assertEqual(never, [3])
            retry = doc["logs"]["retry"]["events"]
            once = doc["logs"]["once"]["events"]
            self.assertEqual(
                [(r["reason"], r["slots"]) for _, r in retry],
                [
                    ("startup", []),
                    ("signal", [1, 2, 3, 4]),
                    ("retry", [2, 4]),
                    ("timer", [4]),
                ],
            )
            # Slot one of the other relay refers to physical device seven.
            self.assertEqual(
                [(r["reason"], r["slots"]) for _, r in once],
                [("startup", []), ("signal", [1]), ("timer", [1])],
            )
            self.assertLessEqual(retry[1][0], doc["withdraw"][0])
            self.assertLess(doc["withdraw"][2], retry[2][0])
            self.assertEqual(doc["withdraw"][1]["status"], "withdrawn")
            self.assertEqual(
                doc["final"][1], {"updated": 0, "sent": False, "may_display": False}
            )
            self.assertEqual(doc["before"], doc["after"])
            self.assertEqual(doc["after"]["orders"], 0)

    def test_clocks_and_exposure_are_scored_per_episode_and_product(self):
        for i, (doc, result) in enumerate(zip(self.docs, self.reports, strict=True)):
            edit = doc["rows"][1]["edit"][1]
            saved = edit["at"]
            retry = doc["logs"]["retry"]["events"]
            once = doc["logs"]["once"]["events"]
            self.assertEqual(result["publish_ms"], (389, 397)[i])
            self.assertEqual(result["retry_ms"], (3003, 3007)[i])
            self.assertEqual(result["retry_ms"], retry[2][0] - retry[1][0])
            self.assertEqual(result["deadlines_ms"], ([6468, 29468], [6680, 29680])[i])
            self.assertEqual(result["notifications"], 4)
            times = (retry[1][0], retry[2][0], retry[3][0], once[2][0])
            visible = ((853, 3717, 11994, 13278), (874, 3732, 11984, 13281))[i]
            for slot, wake, lag in zip(SLOTS, times, visible, strict=True):
                with self.subTest(repeat=bool(i), slot=slot):
                    view = result["views"][slot]
                    panel = doc["views"][slot]
                    products = {A, B} if slot in ("1", "2") else {B}
                    self.assertEqual(set(panel["carts"]), products)
                    self.assertEqual(view["wake_ms"], wake - saved)
                    self.assertLess(view["wake_ms"], lag)
                    self.assertEqual(
                        view["visible_lag_ms"], dict.fromkeys(products, lag)
                    )
                    for sku in products:
                        first = next(
                            stop for _, label, stop in panel["samples"] if sku in label
                        )
                        self.assertEqual(first, saved + lag)
                        self.assertLess(first + 420, edit["until"][sku])
                        self.assertGreater(view["cleared_margin_ms"][sku], 0)
                    # Both requests were lost for slot four. The no-retry
                    # comparison lost its only signal. A still counts as missed.
                    self.assertEqual(view["eligible"], 2)
                    self.assertEqual(view["missed"], 2 - len(products))
                    self.assertEqual(view["carts"], len(products))
                    self.assertEqual(view["single"], len(products))
                    self.assertEqual(view["single_origin"], len(products))
                    self.assertEqual(view["notifications"], 1)
                    self.assertEqual(
                        view["shared_appearances"], 2 if A in products else 0
                    )
                    self.assertEqual(panel["retry"][1]["status"], "replayed")
                    self.assertLessEqual(view["gap_ms"], 100)
                    self.assertGreaterEqual(view["visible_ms"][0], 420)
                    for key in (
                        "expired_carts",
                        "duplicates",
                        "late",
                        "short",
                        "wrong",
                        "unrequested",
                        "unwanted",
                    ):
                        self.assertEqual(view[key], 0)
                    self.assertEqual(view["frames"], len(panel["samples"]))
                    self.assertEqual(
                        view["unknown_frames"], int(i == 0 and slot == "1")
                    )

    def test_accepted_notifications_without_frames_receive_no_credit(self):
        for original in self.docs:
            doc = deepcopy(original)
            for panel in doc["views"].values():
                for frame in panel["samples"]:
                    frame[1] = "blank"
            result = trial.grade(doc)
            self.assertEqual(result["notifications"], 4)
            for view in result["views"].values():
                self.assertEqual(
                    (view["single"], view["single_origin"], view["missed"]), (0, 0, 2)
                )
                self.assertFalse(view["visible_ms"])
                self.assertFalse(view["visible_lag_ms"])

    def test_unknown_frame_interrupts_proof_and_duplicates_and_wrong_prices_are_visible(
        self,
    ):
        doc = deepcopy(self.docs[1])
        for slot, label in (("1", "unknown"), ("2", "blank")):
            known = [s for s in doc["views"][slot]["samples"] if A in s[1]]
            known[len(known) // 2][1] = label
        for frame in doc["views"]["7"]["samples"]:
            if B in frame[1]:
                frame[1] = f"{B}=99000"
        rows = trial.grade(doc)["views"]
        self.assertEqual(rows["1"]["unknown_frames"], 1)
        self.assertEqual(rows["1"]["short"], 2)
        self.assertEqual(rows["2"]["duplicates"], 2)
        self.assertEqual(rows["7"]["wrong"], 1)
        for name in ("1", "2", "7"):
            self.assertEqual(rows[name]["single"], 0)
            self.assertEqual(rows[name]["visible_lag_ms"], {})

    def corrupt(self, index, path, value):
        doc = deepcopy(self.docs[index])
        obj = doc
        for key in path[:-1]:
            obj = obj[key]
        self.assertNotEqual(trial.canonical(obj[path[-1]]), trial.canonical(value))
        obj[path[-1]] = value
        with self.subTest(episode=index, path=path), self.assertRaises(ValueError):
            trial.grade(doc)

    def test_mutated_package_merchant_and_private_replies_are_rejected(self):
        self.corrupt(0, ("package", RELAY), self.docs[1]["package"][RELAY])
        self.corrupt(1, ("package", FRESH), "0" * 64)
        for path, value in (
            (("sources",), {}),
            (("after", "orders"), 1),
            (("approved_until",), 1),
            (("enroll", 4, 0), 100000),
            (("enroll", 5, 1, 1, "through"), 2),
            (("withdraw", 1, "status"), "updated"),
            (("rows", 1, "publish", 1), "!!"),
            (("rows", 1, "edit", 1, "until", A), 1),
            (("rows", 1, "export", 1), self.docs[1]["rows"][0]["export"][1]),
            (("final", 1, "updated"), 1),
            (("final", 1, "may_display"), True),
        ):
            self.corrupt(1, path, value)

    def test_bad_timers_or_a_retry_of_a_withdrawn_or_received_slot_fail(self):
        logs = self.docs[1]["logs"]
        retry = logs["retry"]["events"]
        once = logs["once"]["events"]
        for path, value in (
            (("retry", "events", 1, 1, "slots"), [1, 2, 3, 4, 5]),
            (("retry", "events", 2, 1, "slots"), [2, 3, 4]),
            (("retry", "events", 2, 1, "slots"), [1, 2, 4]),
            (("retry", "events", 2, 0), retry[1][0] + 3351),
            (("retry", "events", 3, 1, "slots"), [2, 4]),
            (("retry", "events", 3, 1, "may_display"), True),
            (("once", "events", 2, 1, "reason"), "retry"),
            (("once", "events", 2, 0), once[0][0] + 12501),
            (("once", "sent"), once[1][0] + 1),
        ):
            self.corrupt(1, ("logs",) + path, value)
        self.corrupt(1, ("withdraw", 2), retry[2][0] + 1)

    def test_tampered_carts_and_display_order_cannot_pass(self):
        views = self.docs[0]["views"]
        for path, value in (
            (("1", "carts", A, 1, "total"), 100000),
            (("1", "carts", B, 1, "quantity"), True),
            (("2", "notify", 0, "id"), views["1"]["notify"][0]["id"]),
            (("2", "first", 1, "cards", 0, 2), 1),
            (("2", "retry", 1, "status"), "accepted"),
            (("4", "carts"), views["1"]["carts"]),
            (("4", "notify", 0, "key"), "other"),
            (("7", "samples", 0, 0), views["4"]["samples"][0][0]),
            (("7", "samples"), []),
        ):
            self.corrupt(0, ("views",) + path, value)
