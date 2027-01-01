"""Offline accounting and rejection tests. No sockets or local database required."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_cart as trial
from optional import catch_renew_cart_hint as hints


class MeasuredCarts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expected = trial.inputs()
        cls.doc = json.loads(trial.OUT.read_bytes())

    def test_guest_and_per_profile_transfer_counts(self):
        self.assertEqual(trial.sha(trial.OUT.read_bytes()), trial.PIN)
        report = trial.validate(self.doc, self.expected)
        for n, checks, links in ((1, 36, 3), (10, 66, 10), (100, 519, 94)):
            self.assertEqual(
                (report[n]["carts"], report[n]["connections"]), (checks, links)
            )
            self.assertEqual(
                report[n]["tls_warm"], report[n]["http"] + checks * 3 * 2 * 22
            )
            self.assertEqual(
                report[n]["tls"], report[n]["handshake"] + report[n]["tls_warm"]
            )
        self.assertEqual(report[100]["combined"]["revalidate"], [3957060, 3514053])
        self.assertEqual(report[100]["combined"]["shared"], [3667485, 3224478])

    def test_reject_order_guest_reuse_or_saved_credentials(self):
        for key, value in (
            ("before", 1),
            ("after", 1),
            ("guests", 518),
            ("sessions", 518),
            ("token", "dummy"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.validate(self.doc | {key: value}, self.expected)

    def test_reject_changed_identity_fee_total_and_duplicate_handshakes(self):
        for line, key in [(0, 1), (0, 2), (0, 5), (0, 6), (1, 7), (1, 8)]:
            data = deepcopy(self.doc)
            data["rows"][line][key] += 1
            with self.subTest(line=line, key=key), self.assertRaises(ValueError):
                trial.validate(data, self.expected)

    def test_reject_bad_response_or_missing_request(self):
        for key in (0, 1, 2, 3, 4, 5, 6):
            data = deepcopy(self.doc)
            data["rows"][0][-1][0][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.validate(data, self.expected)
        with self.assertRaises(ValueError):
            trial.validate(self.doc | {"rows": self.doc["rows"][:-1]}, self.expected)

    def test_unknown_shipping_and_scope_require_normal_check(self):
        for fee in (None, -1, False, True, 10**11, "4000", 0):
            self.assertTrue(trial.keep(95000, 95000, fee))
        self.assertFalse(trial.keep(95000, 95000, 4000))
        doc = json.loads(trial.public.lab.OUTPUT.read_bytes())[0]
        raw, sample = next(trial.public.steps(doc))
        packet = json.loads(raw)
        names = packet[4]
        body = json.dumps(["kr-single-1", packet, [4000] * len(names)])
        _, fees = hints.unpack(body, sample, False)
        self.assertEqual(fees, dict.fromkeys(row[0] for row in names))
        with self.assertRaises(ValueError):
            hints.unpack(json.dumps(["kr-single-1", packet, []]), sample, True)

    def test_fresh_and_stale_fares(self):
        report = trial.screen()
        self.assertEqual(report["fresh"]["checks"], 168)
        self.assertEqual(report["fresh"]["missed"], 0)
        self.assertEqual(report["stale"]["missed"], 6)
        self.assertEqual(report["stale"]["lost_pairs"], 3)

    def test_second_measurement(self):
        self.assertEqual(trial.sha(hints.OUT.read_bytes()), hints.PIN)
        totals = hints.validate(json.loads(hints.OUT.read_bytes()))
        self.assertEqual(totals["connections"], 30)
        self.assertEqual(totals["after"], totals["public"] + totals["private"])
