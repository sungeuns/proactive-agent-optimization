"""Offline quote protocol checks. No network calls or guest sessions in the test suite."""

import json
import re
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_quote as experiment

wire = experiment.wire


class Binding(unittest.TestCase):
    nonce = "c1" * 12
    sku = "WX-101"

    def setUp(self):
        self.query = wire.request(self.sku, self.nonce, 9900)
        self.reply = ["q1", self.sku, "KRW", 95000, 4000, 99000, True, 9870, self.nonce]
        self.backend = wire.Verifier(dict.fromkeys(wire.ITEMS, 1), 0, "invalid-lab-key")

    def test_full_request_is_canonical_and_scoped(self):
        self.assertEqual(wire.parse(self.query), (self.sku, self.nonce, 9900))
        malformed = [
            self.query + b" ",
            self.query[:-1],
            b'{"sku":"WX-101"}',
            b"0" * 257,
        ]
        for field, bad in (
            (0, "q2"),
            (1, "WX-109"),
            (2, "US"),
            (3, ""),
            (4, True),
            (4, 2),
            (5, "a" * 23),
            (5, "G" * 24),
            (6, True),
        ):
            fields = json.loads(self.query)
            fields[field] = bad
            malformed.append(wire.encode(fields))
        with patch.object(wire.cart.Session, "check") as mock:
            for body in malformed:
                with self.subTest(body=body):
                    self.assertEqual(self.backend.quote(body), (400, wire.HOLD))
            mock.assert_not_called()

    def test_match_and_nonmatching_payloads(self):
        expected = wire.validate(wire.encode(self.reply), self.query, 9850, 9899)
        self.assertEqual(expected, [95000, 4000, 99000])
        for ix, bad in (
            (0, "q0"),
            (1, "WX-102"),
            (2, "USD"),
            (3, 95001),
            (4, 0),
            (5, 99001),
            (6, 1),
            (7, 9849),
            (7, 9900),
            (8, "b" * 24),
        ):
            modified = self.reply.copy()
            modified[ix] = bad
            with self.subTest(ix=ix), self.assertRaises(ValueError):
                wire.validate(wire.encode(modified), self.query, 9850, 9899)
        with self.assertRaises(ValueError):
            wire.validate(wire.encode(self.reply), self.query, 9850, 9900)

    def test_expired_and_too_far_future_do_not_touch_woo(self):
        with (
            patch.object(wire.cart.Session, "check") as api,
            patch.object(wire, "now", return_value=9900),
        ):
            for deadline in (9899, 9900, 19901):
                self.assertEqual(
                    self.backend.quote(wire.request(self.sku, self.nonce, deadline)),
                    (408, wire.HOLD),
                )
            api.assert_not_called()

    def test_deadline_during_work_and_repeated_nonce_stay_held(self):
        with (
            patch.object(
                wire.cart.Session,
                "check",
                return_value=([95000, 4000, 99000], [200, 200, 201]),
            ) as api,
            patch.object(wire, "now", side_effect=[9899, 9900]),
        ):
            self.assertEqual(self.backend.quote(self.query), (408, wire.HOLD))
            self.assertEqual(self.backend.quote(self.query), (400, wire.HOLD))
            api.assert_called_once()

    def test_documented_round_trip_is_accepted(self):
        report = experiment.PLAN.with_name("catch-renew-quote.ko.md").read_text()
        query, reply = re.findall(rb"```text\n(.*?)\n```", report.encode())
        self.assertEqual([len(query), len(reply)], [71, 84])
        self.assertEqual(
            wire.validate(reply, query, 1800000000000, 1800000000131),
            [95000, 4000, 99000],
        )

    def test_backend_transport_fails_closed(self):
        with (
            patch.object(wire.cart.Session, "check", side_effect=TimeoutError),
            patch.object(wire, "now", return_value=9899),
        ):
            self.assertEqual(self.backend.quote(self.query), (502, wire.HOLD))


class PrivateAccounting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(experiment.OUT.read_bytes())
        cls.base = experiment.baseline("primary")

    def test_candidate_identity_and_handshake_tampering(self):
        for ix, val in ((0, "B"), (1, 1), (2, 19), (3, "WX-102"), (8, [0, 0])):
            copy = deepcopy(self.record)
            copy["rows"][0][ix] = val
            with self.subTest(ix=ix), self.assertRaises(ValueError):
                experiment.summarize(copy, *self.base)

    def test_mismatch_counted_even_if_cart_returned_200(self):
        copy = deepcopy(self.record)
        copy["rows"][0][6] += 1
        stats = experiment.summarize(copy, *self.base)
        self.assertEqual((stats["success"], stats["errors"]), (167, 1))

    def test_tls_internal_receipts_and_negative_controls_required(self):
        for kind in ("tls", "order", "request", "held", "callbacks", "wrong_control"):
            copy = deepcopy(self.record)
            row = copy["rows"][0]
            if kind == "tls":
                row[9][4] += 1
            elif kind == "order":
                copy["after"] = 1
            elif kind == "request":
                row[11].pop()
            elif kind == "callbacks":
                row[11][0][4] = 0
            elif kind == "wrong_control":
                copy["controls"]["mismatch"]["status"] = 200
            else:
                copy["controls"]["expired"]["held"] = False
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                experiment.summarize(copy, *self.base)

    def test_no_saved_contacts_credentials_or_addresses(self):
        for path in experiment.FILES.values():
            text = path.read_text().lower()
            for sensitive in (
                "63122",
                "cart-token",
                "nonce",
                "cookie",
                "x-ow-lab",
                "authorization",
                "shipping_address",
                "billing_address",
            ):
                self.assertNotIn('"' + sensitive + '"', text)

    def test_prior_connection_cost_restricts_possible_savings(self):
        result = self.record["summary"]
        old = self.base[0]["rows"]
        overhead = sum(r[7] + r[8] for r in old)
        self.assertEqual(result["handshake"], overhead)
        fixed = overhead + result["public"]
        self.assertEqual(fixed, 155515)
        self.assertGreater(fixed * 10, result["baseline"])
        self.assertEqual(result["baseline"] // 10 - result["total"] + overhead, 20801)

    def test_independent_per_hop_totals(self):
        for arm, path in experiment.FILES.items():
            doc = json.loads(path.read_bytes())
            stats = doc["summary"]
            rows = doc["rows"]
            profiles = {row[2] for row in rows}
            self.assertEqual(len(profiles), 14 if arm == "primary" else 41)
            self.assertEqual(stats["connections"], len({(r[0], r[2]) for r in rows}))
            http = sum(sum(r[9][:4]) for r in rows)
            self.assertEqual(stats["tls"], stats["handshake"] + http + len(rows) * 44)
            self.assertEqual(
                stats["internal_bytes"],
                sum(sum(call[:4]) for row in rows for call in row[-1]),
            )
            self.assertEqual(
                stats["sql"], sum(call[6] for row in rows for call in row[-1])
            )
            self.assertTrue(all(len(row[-1]) == 3 for row in rows))
            self.assertEqual(
                [
                    r[6]
                    for r in rows
                    if r[3] == "WX-101" and r[0] == "fare" and r[1] > 0
                ],
                [95000] * 12,
            )

    def test_rebuild_measured_totals(self):
        for arm, checks, connections, shared, baseline in (
            ("primary", 168, 30, 18535, 1197721),
            ("all", 519, 94, 18474, 3667485),
        ):
            with self.subTest(arm=arm):
                r = experiment.read(arm)
                self.assertEqual((r["orders"], r["errors"]), (0, 0))
                self.assertEqual(
                    (r["success"], r["checks"], r["guests"]), (checks,) * 3
                )
                self.assertEqual(
                    (r["connections"], r["internal_requests"]),
                    (connections, 3 * checks),
                )
                self.assertEqual(r["total"], r["tls"] + shared)
                self.assertEqual(r["baseline"], baseline)
                self.assertGreater(r["internal_bytes"], r["tls"])
                self.assertGreaterEqual(r["p95_us"], r["p50_us"])
                self.assertLess(r["total"], r["baseline"])
