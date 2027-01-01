"""Request correlation against saved WooCommerce data, with an in-memory transport."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import Mock, call, patch

from tools import offerwatch_catch_echo as echo

SAMPLE = Path(__file__).resolve().parents[1] / "results/measured/catch-fare.json"
FIRST, SECOND = "ab" * 16, "0f" * 16


def stamp(raw, check):
    rows = json.loads(raw)
    for row in rows:
        row["extensions"]["offerwatch_echo"] = {"check": check}
    return echo.w.encode(rows).encode()


class RequestCheck(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(SAMPLE.read_bytes())
        self.ids = self.doc["ids"]
        self.last = self.doc["last"]
        self.t = self.last["start"]
        self.path = echo.path(self.ids)
        self.calls = []
        self.body = stamp(self.last["raw"], FIRST)
        self.reply = echo.Response(
            "local", self.path, 200, "private, no-store", None, self.body
        )

    def fetch(self, path, headers, deadline):
        self.calls.append((path, headers, deadline))
        return replace(self.reply, body=stamp(self.last["raw"], headers[echo.HEADER]))

    def stale(self, path, headers, deadline):
        self.calls.append((path, headers, deadline))
        return replace(
            self.reply, body=stamp(self.doc["groups"][0]["view"]["raw"], "e" * 32)
        )

    def read(self, *, ticks=None, tokens=(FIRST, SECOND), **kwargs):
        # Wall time and elapsed time can be tested independently, without sleeping.
        times = iter(ticks if ticks is not None else [0, 0, 5, 7, 10])
        params = {
            "store": "local",
            "approved": self.ids,
            "fetch": self.fetch,
            "consent": lambda: True,
            "until_ms": self.t + 2000,
            "clock": lambda: self.t + next(times),
        }
        self.calls.clear()
        with patch.object(echo.secrets, "token_hex", side_effect=tokens) as issued:
            result = echo.read(**(params | kwargs))
        self.issued = issued.call_args_list
        return result

    def review(self, read, **kwargs):
        args = {
            "store": "local",
            "entries": self.doc["groups"][1]["entries"],
            "now_ms": self.doc["now"],
            "origin_current": True,
            "kr_single": True,
            "consent": True,
        }
        return read.review(**(args | kwargs))

    def test_public_request_has_no_private_context_or_result_body_in_repr(self):
        result = self.read(recover=self.stale)
        self.assertIsInstance(result, echo.Read)
        self.assertEqual(self.issued, [call(16)])
        self.assertEqual(
            self.path, echo.fare.path(self.ids) + "%2Cextensions.offerwatch_echo"
        )
        self.assertEqual(
            self.calls,
            [
                (
                    self.path,
                    {
                        "Cache-Control": "no-cache, no-store",
                        "X-OfferWatch-Check": FIRST,
                    },
                    self.t + 1001,
                )
            ],
        )
        self.assertEqual(result.scope, tuple(sorted(self.ids.items())))
        self.assertEqual(result.attempts, 1)
        self.assertEqual(
            (result.requested_ms, result.observed_ms), (self.t, self.t + 5)
        )
        self.assertEqual(result.raw, self.body)
        for record in (result, self.reply):
            self.assertNotIn(FIRST, repr(record))
            self.assertNotIn("regular_price", repr(record))
            with self.assertRaises(FrozenInstanceError):
                record.store = "different"
        self.assertEqual(self.review(result), self.doc["answers"]["full"])

    def test_exact_token_shape_and_single_use_between_attempts(self):
        for bad in (
            "",
            FIRST[:-1],
            FIRST + "0",
            FIRST.upper(),
            "g" * 32,
            FIRST + "\n",
            None,
            True,
            123,
        ):
            with self.assertRaises(ValueError):
                echo.headers(bad)
        self.assertIsNone(
            self.read(fetch=self.stale, recover=self.fetch, tokens=(FIRST, FIRST))
        )
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.issued, [call(16), call(16)])

    def test_cache_headers_are_a_narrow_contract(self):
        self.assertTrue(echo.acceptable(self.reply))
        self.assertTrue(
            echo.acceptable(replace(self.reply, cache_control=" No-Store , PRIVATE "))
        )
        for age in ("0", 0, "", False, "60", "-1"):
            self.assertFalse(echo.acceptable(replace(self.reply, age=age)))
        for control in (
            None,
            "",
            "private",
            "no-store",
            "public, no-store",
            "private, no-cache",
            "private, no-store, no-store",
            "no-store,private,max-age=0",
        ):
            self.assertFalse(
                echo.acceptable(replace(self.reply, cache_control=control))
            )

    def test_every_approved_sku_including_unavailable_requires_the_current_value(self):
        def check(rows):
            return echo.correlated(self.ids, echo.w.encode(rows).encode(), FIRST)

        rows = json.loads(self.body)
        rows.reverse()
        self.assertTrue(check(rows))
        self.assertFalse(check(rows[:-1]))
        self.assertFalse(echo.correlated(self.ids, self.body, SECOND))
        rows[0]["is_in_stock"] = False
        self.assertTrue(check(rows))
        ext = rows[0]["extensions"]
        del ext["offerwatch_echo"]
        self.assertFalse(check(rows))
        for value in (
            {"check": SECOND},
            {"check": FIRST, "extra": "unexpected"},
            {},
            None,
        ):
            ext["offerwatch_echo"] = value
            self.assertFalse(check(rows))

    def test_duplicate_sku_duplicate_key_and_mismatched_id_are_invalid(self):
        rows = json.loads(self.body)
        for modified in (
            [rows[0], rows[0], *rows[2:]],
            [rows[0] | {"id": 99999}, *rows[1:]],
            [rows[0] | {"sku": "OTHER"}, *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                echo.correlated(self.ids, echo.w.encode(modified).encode(), FIRST)
        for raw in (
            self.body.replace(b'"check":', b'"check":"old","check":', 1),
            self.body + b" " * (512 * 1024),
            b"not json",
        ):
            with self.assertRaises(ValueError):
                echo.correlated(self.ids, raw, FIRST)

    def test_retry_uses_new_value_new_request_time_and_original_deadline(self):
        data = self.read(fetch=self.stale, recover=self.fetch, until_ms=self.t + 80)
        self.assertEqual(self.issued, [call(16), call(16)])
        self.assertEqual([c[1][echo.HEADER] for c in self.calls], [FIRST, SECOND])
        self.assertEqual([c[2] for c in self.calls], [self.t + 80] * 2)
        self.assertEqual(
            (data.attempts, data.requested_ms, data.observed_ms),
            (2, self.t + 7, self.t + 10),
        )
        self.assertTrue(echo.correlated(self.ids, data.raw, SECOND))
        self.assertEqual(self.review(data), self.doc["answers"]["full"])
        self.assertIsNone(self.read(fetch=self.stale))
        self.assertIsNone(self.read(fetch=self.stale, recover=self.stale))
        self.assertEqual(len(self.calls), 2)
        self.assertIsNone(
            self.read(fetch=self.stale, recover=Mock(return_value=self.reply))
        )

    def test_bad_cache_policy_or_incomplete_body_can_recover_once(self):
        short = echo.w.encode(json.loads(self.body)[:-1]).encode()
        for change in ({"age": "0"}, {"cache_control": "no-cache"}, {"body": short}):
            first = Mock(return_value=replace(self.reply, **change))
            self.assertIsNone(self.read(fetch=first))
            recovered = self.read(fetch=first, recover=self.fetch)
            self.assertEqual(recovered.attempts, 2)
            self.assertEqual(len(self.calls), 1)

    def test_policy_and_request_value_as_separate_controls(self):
        # Same six products, same apparent receipt time. The first case alone
        # cannot establish any added value over checking the cache policy.
        old = self.doc["groups"][0]["view"]["raw"]
        before = stamp(old, SECOND)
        after = stamp(self.last["raw"], FIRST)
        for raw, policy, header_ok, value_ok in (
            (old.encode(), "public, max-age=30", False, False),
            (before, "private, no-store", True, False),
            (after, "public, max-age=30", False, True),
            (after, "private, no-store", True, True),
        ):
            reply = replace(self.reply, body=raw, cache_control=policy)
            self.assertEqual(echo.acceptable(reply), header_ok)
            self.assertEqual(echo.correlated(self.ids, raw, FIRST), value_ok)
            result = self.read(fetch=Mock(return_value=reply))
            self.assertEqual(result is not None, header_ok and value_ok)

    def test_identity_errors_and_malformed_data_stop_before_recovery(self):
        for bad in (
            None,
            replace(self.reply, store="elsewhere"),
            replace(self.reply, path=self.path + "&page=2"),
            replace(self.reply, status=304),
            replace(self.reply, status=302),
            replace(self.reply, status=503),
            replace(self.reply, status=200.0),
            replace(self.reply, body=b'{"invalid":true}'),
        ):
            recover = Mock(return_value=self.reply)
            self.assertIsNone(self.read(fetch=Mock(return_value=bad), recover=recover))
            recover.assert_not_called()
        for args in (
            {"approved": {}},
            {"store": "https://shop.invalid"},
            {"until_ms": True},
        ):
            self.assertIsNone(self.read(**args))
            self.assertEqual(self.calls, [])

    def test_consent_before_and_after_each_read(self):
        for permissions, count in (
            ([1], 0),
            ([False], 0),
            ([True, False], 1),
            ([True, True, False], 1),
            ([True, True, True, False], 2),
        ):
            consent = Mock(side_effect=permissions)
            self.assertIsNone(
                self.read(fetch=self.stale, recover=self.fetch, consent=consent)
            )
            self.assertEqual(consent.call_count, len(permissions))
            self.assertEqual(len(self.calls), count)
        self.assertIsNone(self.read(consent=Mock(side_effect=[True, False])))

    def test_wall_clock_reversal_and_deadline_boundaries(self):
        for ticks, count in (
            ([0, -1], 0),
            ([0, 5, 4], 1),
            ([0, 1, 1001], 1),
            ([0, 1001], 0),
        ):
            self.assertIsNone(self.read(ticks=ticks))
            self.assertEqual(len(self.calls), count)
        self.assertEqual(self.read(ticks=[0, 0, 1000]).observed_ms, self.t + 1000)
        self.assertIsNone(self.read(until_ms=self.t + 5))
        self.assertIsNone(
            self.read(fetch=self.stale, recover=self.fetch, ticks=[0, 0, 5, 4, 9])
        )
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(
            self.read(
                fetch=self.stale, recover=self.fetch, ticks=[0, 0, 980, 981, 1001]
            )
        )
        self.assertEqual(len(self.calls), 2)

    def test_elapsed_time_limit_even_if_wall_clock_stalls(self):
        for times, count in (([0, 10**9], 0), ([0, 1, 10**9 + 1], 1)):
            with patch.object(echo.time, "monotonic_ns", side_effect=times):
                self.assertIsNone(self.read(ticks=[0, 0, 0]))
            self.assertEqual(len(self.calls), count)

    def test_transport_errors_do_not_disclose_diagnostics(self):
        error = RuntimeError("private cart")
        for key in ("fetch", "consent", "clock", "recover"):
            args = {
                "fetch": self.stale,
                "recover": self.fetch,
                key: Mock(side_effect=error),
            }
            log = io.StringIO()
            with redirect_stdout(log), redirect_stderr(log):
                self.assertIsNone(self.read(**args))
            self.assertEqual(log.getvalue(), "")

    def test_review_checks_current_authority_guard_and_post_quote_order(self):
        data = self.read()
        for bad in (
            {"store": "other"},
            {"origin_current": False},
            {"origin_current": 1},
            {"kr_single": False},
            {"consent": False},
        ):
            with self.assertRaises(ValueError):
                self.review(data, **bad)
        sku = "WX-1"
        entries = self.doc["groups"][1]["entries"]
        checked = entries[sku]["bill"]["checked_ms"]
        self.assertEqual(
            self.review(data, now_ms=checked + 1001)[sku], {"status": "stale"}
        )
        before = self.read(ticks=[checked - self.t - 1, checked - self.t - 1, 0])
        self.assertEqual(self.review(before)[sku], {"status": "stale"})
        entries[sku]["guard"]["status"] = "cancelled"
        self.assertEqual(self.review(data)[sku], {"status": "hold"})

    def test_fresh_value_on_stale_business_data_cannot_detect_internal_cache(self):
        old = self.doc["groups"][0]
        response = replace(self.reply, body=stamp(old["view"]["raw"], FIRST))
        read = self.read(fetch=Mock(return_value=response))
        self.assertIsNotNone(read)
        with self.assertRaises(ValueError):
            self.review(read, entries=old["entries"], origin_current=False)
        # Negative control. A host that incorrectly trusts stale store data
        # reproduces three bad totals even when every token matches.
        trusted = self.review(read, entries=old["entries"])
        wrong = [
            r["sku"]
            for r in self.doc["control"]
            if r["total"] != trusted[r["sku"]]["total"]
        ]
        self.assertEqual(wrong, ["WX-1", "WX-2", "WX-3"])
