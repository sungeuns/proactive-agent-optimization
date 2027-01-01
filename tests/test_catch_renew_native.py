"""Offline replay and failure conditions. Never starts the private fixture."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_native as study


class SingleUse(unittest.TestCase):
    def setUp(self):
        self.now = 10**12
        self.sku = "WX-101"
        self.ref = "7e" * 12
        self.gateway = study.lab.Verifier(dict.fromkeys(study.wire.ITEMS, 10), 0, "lab")
        self.query = study.wire.request(self.sku, self.ref, self.now + 10_000)
        self.reply = [
            "q1",
            self.sku,
            "KRW",
            95000,
            4000,
            99000,
            True,
            self.now + 1,
            self.ref,
        ]

    def test_replays_expiry_and_bad_schema_never_reach_php(self):
        response = (200, study.wire.encode(self.reply))
        with (
            patch.object(self.gateway, "call_once", return_value=response) as api,
            patch.object(
                study.wire, "now", side_effect=[self.now, self.now, self.now + 2]
            ),
        ):
            self.assertEqual(
                self.gateway.quote(self.query + b" "), (400, study.wire.HOLD)
            )
            self.assertEqual(
                self.gateway.quote(study.wire.request(self.sku, self.ref, self.now)),
                (408, study.wire.HOLD),
            )
            self.assertEqual(self.gateway.quote(self.query), response)
            self.assertEqual(self.gateway.quote(self.query), (400, study.wire.HOLD))
            api.assert_called_once_with(self.query)

    def test_late_wrong_sku_price_or_nonce_held(self):
        for index, value in [
            (1, "WX-102"),
            (3, 94500),
            (8, "ab" * 12),
            (7, self.now - 1),
            (6, 1),
        ]:
            invalid = self.reply.copy()
            invalid[index] = value
            self.gateway.used.clear()
            with (
                self.subTest(index=index),
                patch.object(
                    self.gateway,
                    "call_once",
                    return_value=(200, study.wire.encode(invalid)),
                ),
                patch.object(study.wire, "now", side_effect=[self.now, self.now + 2]),
            ):
                self.assertEqual(self.gateway.quote(self.query), (502, study.wire.HOLD))
        self.gateway.used.clear()
        with (
            patch.object(
                self.gateway,
                "call_once",
                return_value=(200, study.wire.encode(self.reply)),
            ),
            patch.object(study.wire, "now", side_effect=[self.now, self.now + 10_000]),
        ):
            self.assertEqual(self.gateway.quote(self.query), (408, study.wire.HOLD))

    def test_no_result_on_transport_failure(self):
        with (
            patch.object(self.gateway, "call_once", side_effect=TimeoutError),
            patch.object(study.wire, "now", return_value=self.now),
        ):
            self.assertEqual(self.gateway.quote(self.query), (502, study.wire.HOLD))


class PairedAccounting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.OUT.read_bytes())

    def test_matching_measured_private_and_public_costs(self):
        stats = study.read()
        for name, n in zip(study.ARMS, (504, 168), strict=True):
            s = stats[name]
            self.assertEqual(
                (s["success"], s["errors"], s["guests"], s["orders"]), (168, 0, 168, 0)
            )
            self.assertEqual((s["callbacks"], s["internal_requests"]), (504, n))
            self.assertEqual(
                (s["tls"], s["public"], s["total"]), (217416, 18535, 235951)
            )
            self.assertEqual((s["connections"], s["handshake"]), (30, 136980))
            self.assertEqual(s["sql"], s["bootstrap_sql"] + s["handler_sql"])
        self.assertEqual(stats["native"]["peak_sessions"], 0)
        self.assertEqual(stats["native"]["peak_session_bytes"], 0)
        self.assertEqual(stats["baseline"]["sessions"], 168)
        self.assertGreater(stats["baseline"]["session_bytes"], 0)

    def test_store_receipt_integrity_and_dispatches(self):
        for index, bad in [
            (1, 0),
            (3, 1),
            (4, 2),
            (5, 1000),
            (7, 0),
            (9, 2),
            (10, 100),
            (11, [200, 201, 200]),
            (12, [20, 30]),
        ]:
            copy = deepcopy(self.data["native"])
            copy["rows"][0][11][0][index] = bad
            with self.subTest(index=index), self.assertRaises(ValueError):
                study.summarize(copy, "native")

    def test_controls_and_guest_counts_required(self):
        for name in study.ARMS:
            for key in (
                "held",
                "controller_statuses",
                "internal_requests",
                "status",
                "guests",
                "after",
            ):
                copy = deepcopy(self.data[name])
                if key in ("guests", "after"):
                    copy[key] = 1
                else:
                    copy["controls"]["sold_out"][key] = False
                with self.subTest(name=name, key=key), self.assertRaises(ValueError):
                    study.summarize(copy, name)

    def test_mismatch_charged_even_if_completed(self):
        copy = deepcopy(self.data["native"])
        copy["rows"][-1][6] += 1
        changed = study.summarize(copy, "native")
        self.assertEqual((changed["success"], changed["errors"]), (167, 1))
        self.assertEqual(changed["internal_requests"], 168)

    def test_no_persisted_identity_or_request_content(self):
        raw = study.OUT.read_text().lower()
        for term in (
            '"63122"',
            '"nonce"',
            "cart-token",
            "cookie",
            "set-cookie",
            '"q1"',
            "authorization",
        ):
            self.assertNotIn(term, raw)
