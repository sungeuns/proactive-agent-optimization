"""Replay real Swift evidence against the host review policy. No network, DB or desktop."""

import unittest
from copy import deepcopy
from http.client import BadStatusLine
from unittest.mock import Mock

from optional import swift_check as audit
from tools.beacon_review import MODES, Review, matches
from tools.swift_display import Gate

BASE = b'{"product":1,"shipping":0}'
EDIT = b'{"product":2,"shipping":0}'
FEE = b'{"product":1,"shipping":1}'


class ReviewTests(unittest.TestCase):
    def setUp(self):
        row = audit.record("new")
        self.regular, self.result = row["lanes"]["batch"]["checks"]
        self.policy = audit.lab.wire.grant(row["epoch"], "save")
        proof = self.result["proof"]
        self.body = {
            "unit": proof["unit"],
            "shipping": self.result["values"][1],
            "stock": True,
            "sale": True,
            "start": proof["start"],
            "end": proof["end"],
        }

    def create(self, mode):
        self.send = Mock(return_value=41)
        self.close = Mock()
        self.wall = self.result["at"]
        gate = Gate(self.policy, clock=lambda: self.wall, mono=lambda: 0)
        return Review(self.policy, mode, gate=gate)

    def start(self, mode="select"):
        review = self.create(mode)
        review.start(None if mode == "direct" else BASE)
        self.wall = self.result["checked"] + 1
        return review

    def show(self, review, result=None):
        return review.show(
            self.result if result is None else result, self.send, self.close
        )

    def test_matches_typed_fields_and_exact_dates(self):
        self.assertTrue(matches(self.result, self.body.copy()))
        for k, v in self.body.items():
            for other in (
                None,
                str(v),
                not v if type(v) is bool else v + 1,
                int(v) if type(v) is bool else float(v),
            ):
                with self.subTest(field=k, other=other):
                    self.assertFalse(matches(self.result, self.body | {k: other}))
            self.assertFalse(
                matches(
                    self.result, {name: x for name, x in self.body.items() if name != k}
                )
            )
        for bad in (None, [], b"{}", self.body | {"item": 11}):
            self.assertFalse(matches(self.result, bad))
        for bad in (
            None,
            {},
            self.regular,
            self.result | {"proof": None},
            self.result | {"values": []},
            self.result | {"values": None},
        ):
            self.assertFalse(matches(bad, self.body))

    def test_start_and_first_comparison(self):
        with self.assertRaises(ValueError):
            self.create("both")
        for mode in MODES[2:]:
            with self.subTest(mode=mode):
                review = self.create(mode)
                with self.assertRaises(ValueError):
                    review.recheck(self.result, lambda: BASE, lambda: self.body)
                with self.assertRaises(ValueError):
                    review.start(BASE if mode == "direct" else None)
                review = self.start(mode)
                with self.assertRaises(ValueError):
                    review.start(None if mode == "direct" else BASE)
                with self.assertRaises(ValueError):
                    review.check(self.result, BASE)
                self.assertEqual(review.turns, 0)
                self.assertFalse(self.show(review))
                self.assertTrue(
                    review.recheck(self.result, lambda: BASE, lambda: self.body)
                )
                self.assertFalse(self.show(review, deepcopy(self.result)))
                self.assertTrue(self.show(review))
                self.assertFalse(self.show(review))
                payload = self.send.call_args.args[0]
                self.assertEqual(payload["basis"], "cart_response")
                self.assertEqual(payload["as_of_s"], self.result["proof"]["read"])
                self.assertEqual(
                    payload["hide_by"], self.result["alerts"][0]["hide_by"]
                )
                self.assertEqual(payload["total"], 100000)
                self.send.assert_called_once()

    def test_public_view_cannot_supply_missing_or_late_cart_evidence(self):
        for patch in (
            {"alerts": []},
            {"private": []},
            {"state": "regular"},
            {"subcodes": [200, 400]},
            {"values": [97500, 2500, 1, 100001]},
        ):
            review = self.start("direct")
            bad = self.result | patch
            self.assertTrue(matches(bad, self.body))
            review.recheck(bad, None, lambda: self.body)
            self.assertFalse(self.show(review, bad))
            self.send.assert_not_called()
        review = self.start("direct")
        self.wall = self.result["alerts"][0]["hide_by"] - 2999
        review.recheck(self.result, None, lambda: self.body)
        self.assertFalse(self.show(review))
        self.send.assert_not_called()

    def test_edits_without_push_recheck_exact_terms(self):
        for mode in MODES[2:]:
            for tag, field, x in (
                (EDIT, "unit", 97501),
                (EDIT, "unit", 97499),
                (FEE, "shipping", 4000),
                (FEE, "shipping", 0),
                (EDIT, "sale", False),
                (EDIT, "stock", False),
                (EDIT, "start", self.body["start"] - 1),
                (EDIT, "end", self.body["end"] + 1),
                (EDIT, "stock", 1),
            ):
                for visible in (False, True):
                    with self.subTest(mode=mode, field=field, x=x, visible=visible):
                        review = self.start(mode)
                        if visible:
                            self.assertTrue(
                                review.recheck(
                                    self.result, lambda: BASE, lambda: self.body
                                )
                            )
                            self.assertTrue(self.show(review))
                        changed = Mock(return_value=self.body | {field: x})
                        self.assertFalse(
                            review.recheck(self.result, Mock(return_value=tag), changed)
                        )
                        changed.assert_called_once_with()
                        self.assertEqual(review.reason, "terms")
                        self.assertFalse(
                            review.recheck(self.result, lambda: BASE, lambda: self.body)
                        )
                        self.assertFalse(self.show(review))
                        self.assertEqual(self.send.call_count, int(visible))
                        if visible:
                            self.close.assert_called_once_with(41)
                        else:
                            self.close.assert_not_called()

    def test_same_price_resave_does_not_extend_display(self):
        for mode in ("select", "combined"):
            review = self.start(mode)
            fetch = Mock(return_value=self.body)
            self.assertTrue(review.recheck(self.result, lambda: BASE, fetch))
            self.assertTrue(self.show(review))
            fetch.assert_not_called()
            for _ in range(2):
                self.wall += 500
                self.assertTrue(review.recheck(self.result, lambda: EDIT, fetch))
                self.assertFalse(self.show(review))
            self.assertEqual(review.reference, {"product": 2, "shipping": 0})
            self.assertEqual((review.turns, review.probes), (3, 1))
            fetch.assert_called_once_with()
            self.close.assert_not_called()
            self.wall = self.result["alerts"][0]["hide_by"]
            review.gate.poll()
            self.close.assert_called_once_with(41)
            self.send.assert_called_once()

    def test_bad_tag_falls_back_permanently_and_bad_terms_close(self):
        for bad in (
            None,
            b'{"product":false,"shipping":0}',
            b"\xff",
            TimeoutError(),
            BadStatusLine("invalid"),
            ValueError(),
            RecursionError(),
        ):
            review = self.start()
            tag = Mock(side_effect=[bad])
            terms = Mock(side_effect=[self.body, self.body, BadStatusLine("invalid")])
            for _ in range(2):
                self.assertTrue(review.recheck(self.result, tag, terms))
            self.assertTrue(review.direct)
            self.assertTrue(self.show(review))
            self.assertFalse(review.recheck(self.result, tag, terms))
            self.assertEqual((review.turns, review.probes), (3, 3))
            tag.assert_called_once_with()
            self.close.assert_called_once_with(41)
            self.assertEqual(review.reason, "terms")
        for bad in (None, {}, ValueError(), RecursionError(), OSError()):
            review = self.start("direct")
            self.assertFalse(review.recheck(self.result, None, Mock(side_effect=[bad])))
            self.assertFalse(self.show(review))

    def test_user_stop_during_tag_or_conditions_and_after_display(self):
        for stage in ("tag", "terms", "shown"):
            review = self.start()

            def read(which, answer, review=review, stage=stage):
                if stage == which:
                    review.cancel("revoked")
                return answer

            self.assertTrue(
                review.recheck(self.result, lambda: BASE, lambda: self.body)
            )
            if stage == "shown":
                self.assertTrue(self.show(review))
                review.cancel("revoked")
            tag = Mock(side_effect=lambda: read("tag", EDIT))
            terms = Mock(side_effect=lambda: read("terms", self.body))
            self.assertFalse(review.recheck(self.result, tag, terms))
            self.assertEqual(terms.call_count, int(stage == "terms"))
            self.assertEqual(tag.call_count, int(stage != "shown"))
            review.cancel("other")
            self.assertFalse(self.show(review))
            self.assertEqual(review.reason, "revoked")
            if stage == "shown":
                self.close.assert_called_once_with(41)
            else:
                self.send.assert_not_called()

    def test_eighth_check_is_last_and_ninth_closes_without_network(self):
        for mode in MODES[2:]:
            review = self.start(mode)
            tag, terms = Mock(return_value=BASE), Mock(return_value=self.body)
            for _ in range(8):
                self.assertTrue(review.recheck(self.result, tag, terms))
            self.assertTrue(self.show(review))
            for _ in range(2):
                self.assertFalse(review.recheck(self.result, tag, terms))
            self.assertEqual(review.reason, "limit")
            self.assertEqual(tag.call_count, 0 if mode == "direct" else 8)
            self.assertEqual(terms.call_count, 8 if mode == "direct" else 0)
            self.close.assert_called_once_with(41)

    def test_result_identity_and_content_are_bound_across_checks(self):
        for which in ("copy", "in_place"):
            for visible in (False, True):
                with self.subTest(which=which, visible=visible):
                    review = self.start()
                    original = deepcopy(self.result)
                    self.assertTrue(review.recheck(original, lambda: BASE, None))
                    if visible:
                        self.assertTrue(self.show(review, original))
                    if which == "copy":
                        changed = deepcopy(original)
                    else:
                        changed = original
                        changed["public"][0][-1] += 1
                    self.assertFalse(self.show(review, changed))
                    self.assertFalse(review.recheck(changed, None, None))
                    self.assertEqual(review.reason, "receipt")
                    self.assertFalse(self.show(review, original))
                    self.assertEqual(self.close.call_count, int(visible))
                    self.assertEqual(self.send.call_count, int(visible))

    def test_same_sample_cannot_know_about_a_later_change(self):
        # The stale response was correct when read. No second edit was yet visible to the host.
        review = self.start()
        terms = Mock(return_value=self.body | {"unit": 97501})
        self.assertTrue(review.recheck(self.result, lambda: BASE, terms))
        self.assertTrue(self.show(review))
        terms.assert_not_called()
        self.assertFalse(review.recheck(self.result, lambda: EDIT, terms))
        self.close.assert_called_once_with(41)

    def test_terms_changed_after_read_only_detected_on_the_next_read(self):
        review = self.start("direct")
        public = self.body.copy()

        def capture():
            snapshot = public.copy()
            public["stock"] = False
            return snapshot

        self.assertTrue(review.recheck(self.result, None, capture))
        self.assertFalse(public["stock"])
        self.assertTrue(self.show(review))
        self.assertFalse(review.recheck(self.result, None, capture))
        self.close.assert_called_once_with(41)
        self.send.assert_called_once()
