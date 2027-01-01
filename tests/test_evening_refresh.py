"""Exercise the optional public read with real local grants and no network."""

import io
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from itertools import permutations
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from tests.test_evening import BASE, OTHER, SALE, SECRET, T, grant, packet
from tools import evening as e
from tools import evening_refresh as refresh


def window(**changes):
    return {
        "instance": SALE,
        "start": BASE + 2,
        "end": BASE + 16,
        "read": BASE + 7,
    } | changes


def price_tag(row, order=range(5)):
    end = datetime.fromtimestamp(row["end"], UTC)
    parts = [f'datetime="{end:%Y-%m-%dT%H:%M:%SZ}"']
    parts.extend(
        f'data-{key}="{row[key]}"' for key in ("instance", "start", "end", "read")
    )
    return (
        '<ins>97,500원</ins> <time class="offerwatch-evening" '
        + " ".join(parts[i] for i in order)
        + f">Sale ends {end:%Y-%m-%d %H:%M:%S} UTC</time>"
    )


def product(**edits):
    row = window(**edits)
    return {
        "id": 11,
        "sku": "LEAD-B",
        "on_sale": True,
        "prices": {
            "price": "97500",
            "sale_price": "97500",
            "regular_price": "111000",
            "currency_code": "KRW",
            "currency_minor_unit": 0,
        },
        "price_html": price_tag(row),
        "extensions": {refresh.NAME: row},
    }


def parse(data, mode="api", left=T + 7000, right=T + 7100):
    return refresh.observe(e.c.compact(data), grant(), mode, left, right)


class PriceEvidence(unittest.TestCase):
    def test_original_and_reordered_attributes(self):
        for order in permutations(range(5)):
            self.assertEqual(refresh.from_html(price_tag(window(), order)), window())
        self.assertIsNone(refresh.from_html("<ins>97,500원</ins>"))
        # Woo Store API and the PHP price template emitted different attribute orders.
        captured = (
            Path(__file__).resolve().parents[1] / "results/evening-woo-public.json"
        )
        records = json.loads(captured.read_bytes())["records"]
        for key in ("both", "extended", "active"):
            result = records[key]["result"]
            for field in ("product", "list"):
                response = result[field]
                for marker in (response["price_marker"], result["theme"]):
                    read = refresh.from_html("<ins>97,500원</ins> " + marker[0])
                    self.assertEqual(
                        {**read, "read": response["extension"]["read"]},
                        response["extension"],
                    )
                    self.assertLessEqual(records[key]["began"], read["read"])
                    self.assertLessEqual(read["read"], records[key]["done"])

    def test_human_text_timestamp_and_attribute_must_all_agree(self):
        tag = price_tag(window())
        wrong = price_tag(window(end=BASE + 17))
        mismatched_text = (
            tag.split(">Sale ends ")[0] + ">Sale ends " + wrong.split(">Sale ends ")[1]
        )
        for bad in (
            mismatched_text,
            tag.replace(" UTC", " KST"),
            tag.replace("datetime=", "data-read="),
            tag.replace("T", "X", 1),
            tag.replace("data-end=", "data-value="),
            tag.replace(f'data-end="{BASE + 16}"', f'data-end="{BASE + 17}"'),
            tag.replace('data-read="', 'data-read="0'),
            tag + tag,
            tag + " x",
            tag.replace("data-start=", 'alt="extra" data-start='),
            None,
        ):
            with self.subTest(markup=bad), self.assertRaises(ValueError):
                parse(product() | {"price_html": bad}, "time")

    def test_no_data_is_distinct_from_malformed_data(self):
        for data, mode in (
            (product() | {"price_html": "<ins>97,500원</ins>"}, "time"),
            (product() | {"extensions": {}}, "api"),
            (product() | {"extensions": {refresh.NAME: []}}, "api"),
            (product() | {"on_sale": False}, "api"),
            (product(), "bare"),
        ):
            self.assertIsNone(parse(data, mode)["window"])
        for item in (
            {"sku": "LEAD-X"},
            {"id": True},
            {"id": 12},
            {"on_sale": 1},
            {"extensions": {refresh.NAME: window() | {"price": 97500}}},
        ):
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse(product() | item)
        for edits in (
            {"currency_code": "USD"},
            {"currency_minor_unit": False},
            {"price": 97500},
            {"sale_price": "97501"},
            {"regular_price": "97500"},
            {"price": "097500"},
        ):
            data = product()
            data["prices"].update(edits)
            with self.subTest(fields=edits), self.assertRaises(ValueError):
                parse(data)

    def test_observation_must_fit_the_live_window(self):
        for mode in ("time", "api"):
            for edits in (
                {"instance": SALE.upper()},
                {"instance": "x"},
                {"start": BASE + 8},
                {"read": BASE + 6},
                {"read": BASE + 8},
                {"end": BASE + 7},
                {"read": True},
            ):
                with (
                    self.subTest(mode=mode, change=edits),
                    self.assertRaises(ValueError),
                ):
                    parse(product(**edits), mode)
            for right in (T + 6999, T + 16000):
                with self.assertRaises(ValueError):
                    parse(product(), mode, right=right)
            with self.assertRaises(ValueError):
                parse(product(end=BASE + 100), mode, right=T + 67000)
            self.assertEqual(
                parse(product(end=BASE + 100), mode, right=T + 66999)["unit"], 97500
            )


class PublicOnce(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.key = self.root / "key"
        self.key.touch(mode=0o600)
        self.enterContext(patch.object(e.c, "millis", lambda: self.now))
        self.home = self.root / "watch"
        self.now = T
        self.enterContext(
            patch.object(
                e.c, "HTTPS", side_effect=AssertionError("Unexpected transport")
            )
        )

    def send(self, **edits):
        notice = packet(**edits)
        return e.receive(
            self.home, self.key, notice["body"].encode(), notice["signature"]
        )

    def arm(self, *, early=True, retry=False, opening=24, origin=e.c.LAB, name="watch"):
        self.home = self.root / name
        self.now = T
        self.key.write_bytes(e.c.compact({"origin": origin, "secret": SECRET}))
        e.begin(
            self.home, grant() | {"origin": origin}, self.key, early=early, retry=retry
        )
        if opening is not None:
            self.now = T + 2000
            self.assertEqual(self.send(end=BASE + opening)["state"], "scheduled")
        self.now = T + 7000

    def transport(self, body=None, *, delay=50, callback=None):
        raw = e.c.compact(product() if body is None else body)
        left = self.now

        def read(path):
            self.assertEqual(path, "/wp-json/wc/store/v1/products/11")
            self.now = left + delay
            if callback:
                callback()
            return raw, "ignored-token"

        fetch = Mock(side_effect=read)
        fetch.traffic = [[left, left + delay, 200, len(raw)]]
        return Mock(return_value=fetch)

    def test_reanchor_and_chain_future_signed_corrections(self):
        self.arm()
        factory = self.transport()
        result = refresh.refresh(self.home, "api", factory)
        self.assertEqual((result["state"], result["next"]), ("earlier", T + 8000))
        factory.assert_called_once_with(e.c.LAB)
        factory.return_value.assert_called_once_with(e.c.API + "products/11")
        saved = e.state(self.home)
        self.assertEqual(saved["spent"], 0)
        self.assertTrue(saved["refresh"])
        self.assertEqual(saved["event"]["previous"], BASE + 24)
        self.assertNotIn("ignored-token", (self.home / "watch.json").read_text())
        self.now = T + 8000
        self.assertEqual(
            self.send(previous=BASE + 24, end=BASE + 22, read=BASE + 8)["state"],
            "unmatched",
        )
        self.assertEqual(
            self.send(previous=BASE + 16, end=BASE + 22, read=BASE + 8)["state"],
            "later",
        )
        self.assertEqual(e.pending(self.home), T + 14000)
        with self.assertRaises(ValueError):
            refresh.refresh(self.home, "time", factory)
        self.assertEqual(factory.call_count, 1)

    def test_api_and_time_move_later_same_or_hold(self):
        for index, (opening, edits, expected, due) in enumerate(
            (
                (20, {"end": BASE + 24}, "later", 14),
                (24, {"end": BASE + 30}, "same", 14),
                (24, {"start": BASE + 3}, "unmatched", 14),
                (24, {"instance": OTHER}, "unmatched", 14),
                (24, {"end": BASE + 14}, "earlier", 7),
            )
        ):
            for mode in ("time", "api"):
                with self.subTest(change=edits, mode=mode):
                    self.arm(name=f"{mode}{index}", opening=opening)
                    event = e.state(self.home)["event"]
                    result = refresh.refresh(
                        self.home, mode, self.transport(product(**edits))
                    )
                    self.assertEqual(
                        (result["state"], e.pending(self.home)),
                        (expected, T + due * 1000),
                    )
                    if expected == "unmatched":
                        self.assertEqual(e.state(self.home)["event"], event)
                    else:
                        self.assertEqual(
                            e.state(self.home)["event"]["end"], edits["end"]
                        )

    def test_permission_requires_signed_start_consent_and_open_interval(self):
        factory = Mock()
        for index, (early, opening, at, mode, origin) in enumerate(
            (
                (False, 24, 7000, "api", e.c.LAB),
                (True, None, 7000, "api", e.c.LAB),
                (True, 24, 6999, "time", e.c.LAB),
                (True, 24, 14000, "api", e.c.LAB),
                (True, 24, 120000, "api", e.c.LAB),
                (True, 24, 1999, "api", e.c.LAB),
                (True, 24, 7000, "unknown", e.c.LAB),
                (True, 24, 7000, "bare", "https://shop.invalid"),
            )
        ):
            with self.subTest(case=index):
                self.arm(name=str(index), early=early, opening=opening, origin=origin)
                self.now = T + at
                before = e.state(self.home)
                with self.assertRaises(ValueError):
                    refresh.refresh(self.home, mode, factory)
                self.assertEqual(e.state(self.home), before)
        factory.assert_not_called()

    def test_absence_bare_and_busy_deadline_leave_cart_planned(self):
        for mode in ("api", "bare", "time"):
            self.arm(name=mode)
            body = product() if mode == "bare" else product() | {"on_sale": False}
            out = refresh.refresh(self.home, mode, self.transport(body))
            self.assertEqual(out["state"], "absent")
            self.assertEqual(e.pending(self.home), T + 14000)
            self.assertTrue(e.state(self.home)["refresh"])
        self.arm()
        out = refresh.refresh(self.home, "time", self.transport(delay=7000))
        self.assertEqual(out["state"], "late")
        self.assertEqual(out["next"], T + 14000)
        self.assertEqual(e.state(self.home)["event"]["end"], BASE + 24)

    def test_newer_signed_event_wins_same_second(self):
        self.arm()
        self.assertEqual(
            self.send(previous=BASE + 24, end=BASE + 30, read=BASE + 7)["state"], "same"
        )
        event = e.state(self.home)["event"]
        result = refresh.refresh(self.home, "api", self.transport())
        self.assertEqual(result["state"], "late")
        self.assertEqual(e.state(self.home)["event"], event)

    def test_debit_survives_network_or_evidence_failure(self):
        for failure in (
            "construct",
            "fetch",
            "response",
            "size",
            "malformed",
            "duplicate",
            "clock",
        ):
            with self.subTest(failure=failure):
                self.arm(name=failure)
                factory = self.transport(
                    product() | ({"sku": "other"} if failure == "malformed" else {})
                )
                fetch = factory.return_value
                if failure == "construct":
                    factory.side_effect = OSError("offline")
                elif failure == "fetch":
                    fetch.side_effect = OSError("offline")
                elif failure == "response":
                    fetch.traffic[0][2] = 500
                elif failure == "size":
                    fetch.traffic[0][3] += 1
                elif failure == "duplicate":
                    fetch.traffic *= 2
                elif failure == "clock":
                    fetch.traffic[0][0] -= 1
                with self.assertRaises((OSError, ValueError)):
                    refresh.refresh(self.home, "api", factory)
                s = e.state(self.home)
                self.assertTrue(s["refresh"])
                self.assertEqual(
                    (s["next"], s["spent"], s["phase"]), (T + 14000, 0, "planned")
                )
                retry = Mock()
                with self.assertRaises(ValueError):
                    refresh.refresh(self.home, "time", retry)
                retry.assert_not_called()

    def test_revocation_before_during_and_after_optional_read(self):
        for when in ("before", "factory", "response", "after"):
            self.arm(name=when)

            def revoke():
                e.stop(self.home)

            factory = self.transport(callback=revoke if when == "response" else None)
            if when == "before":
                revoke()
            elif when == "factory":

                def close(_, transport=factory.return_value):
                    revoke()
                    return transport

                factory.side_effect = close
            if when == "after":
                refresh.refresh(self.home, "api", factory)
                revoke()
            else:
                with self.assertRaises(ValueError):
                    refresh.refresh(self.home, "api", factory)
            self.assertEqual(
                factory.return_value.call_count, int(when in ("response", "after"))
            )
            self.assertEqual(e.memory.current(self.home), {"stopped": True})
            with self.assertRaises(ValueError):
                e.tick(self.home, Mock())

    def test_budget_is_not_reopened_when_the_private_cart_was_deferred(self):
        self.arm(retry=True, opening=16)
        self.now = T + 8000
        proof = {"instance": SALE, "start": BASE + 2, "end": BASE + 24}
        with patch.object(e, "cart", return_value=([97500, 2500, 0, 100000], proof)):
            out = e.tick(self.home, Mock(return_value=Mock(traffic=[])))
        self.assertEqual((out["state"], out["spent"]), ("deferred", 1))
        self.assertNotIn("refresh", e.state(self.home))
        fetch = Mock()
        with self.assertRaises(ValueError):
            refresh.refresh(self.home, "api", fetch)
        fetch.assert_not_called()
        self.assertEqual(e.pending(self.home), T + 14000)

    def test_clock_rechecked_after_transport_setup_before_issuing_get(self):
        self.arm()
        fetch = Mock()

        def delayed_setup(_):
            self.now = T + 14000
            return fetch

        with self.assertRaises(ValueError):
            refresh.refresh(self.home, "time", delayed_setup)
        fetch.assert_not_called()
        self.assertTrue(e.state(self.home)["refresh"])
        self.assertEqual(e.pending(self.home), T + 14000)

    def test_private_cart_budget_independent_and_only_cart_can_alert(self):
        self.arm(retry=True)
        out = refresh.refresh(self.home, "time", self.transport())
        self.assertNotIn("alerts", out)
        factory = Mock(return_value=Mock(traffic=[]))
        proof = {"instance": SALE, "start": BASE + 2, "end": BASE + 24}
        with patch.object(e, "cart", return_value=([97500, 2500, 0, 100000], proof)):
            self.now = T + 8000
            self.assertEqual(e.tick(self.home, factory)["state"], "deferred")
            self.assertEqual(e.pending(self.home), T + 14000)
            with self.assertRaises(ValueError):
                refresh.refresh(self.home, "time", self.transport())
            self.now = T + 14000
            result = e.tick(self.home, factory)
            self.assertEqual(
                (result["state"], result["spent"], len(result["alerts"])),
                ("checked", 2, 1),
            )
            self.assertEqual(e.tick(self.home, factory)["alerts"], [])

    def test_concurrent_call_never_issues_second_get(self):
        self.arm()
        entered, release = Event(), Event()

        def barrier():
            entered.set()
            self.assertTrue(release.wait(5))

        factory = self.transport(callback=barrier)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(refresh.refresh, self.home, "api", factory)
            try:
                self.assertTrue(entered.wait(5))
                second = pool.submit(refresh.refresh, self.home, "time", factory)
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5)["state"], "earlier")
            with self.assertRaises(ValueError):
                second.result(timeout=5)
        self.assertEqual(factory.return_value.call_count, 1)

    def test_explicit_cli_permission_and_minimum_output(self):
        for args in ([], ["--html"], ["--public-once", "--mask"]):
            with (
                patch.object(sys, "argv", ["watch", "refresh", str(self.home), *args]),
                patch.object(refresh, "refresh") as execute,
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                refresh.main()
            execute.assert_not_called()
        with (
            patch.object(
                sys,
                "argv",
                ["watch", "refresh", str(self.home), "--html", "--public-once"],
            ),
            patch.object(
                refresh,
                "refresh",
                return_value={"state": "same", "next": T, "observation": product()},
            ) as execute,
            redirect_stdout(io.StringIO()) as output,
        ):
            refresh.main()
        execute.assert_called_once_with(self.home, "time")
        self.assertEqual(json.loads(output.getvalue()), {"state": "same", "next": T})


if __name__ == "__main__":
    unittest.main()
