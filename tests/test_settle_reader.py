"""Offline Settle client tests using a scripted clock and a temporary Handoff watch."""

import io
import json
import subprocess
import sys
import time
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tools import handoff_demo as d
from tools import settle as s
from tools import settle_demo as demo
from tools import settle_kit as kit

LIST = (
    s.c.API
    + "products?include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices,extensions"
)
BAD = (KeyError, ValueError, TypeError)


def mark(value):
    return f'<small class="ow-settle">포장비 변경까지 약 {value}밀리초</small>'


def ext(value):
    return {"extensions": {"offerwatch-settle": {"wait_ms": value}}}


class Reader(unittest.TestCase):
    def test_strict_value_and_missing_key(self):
        for mode in ("guard", "data"):
            self.assertEqual(
                s.delay({"extensions": {"other": {"wait_ms": 45}}}, mode), 0
            )
            for valid in (1, 1500, 1501):
                self.assertEqual(s.delay(ext(valid), mode), valid)
            for invalid in (True, False, None, -1, 0, 1.0, 1502, "300", [], {}):
                with (
                    self.subTest(invalid=invalid, mode=mode),
                    self.assertRaises(ValueError),
                ):
                    s.delay(ext(invalid), mode)
            for body in (None, {}, [], {"clear": True}, {"wait_ms": 15, "extra": True}):
                with self.assertRaises(ValueError):
                    s.delay({"extensions": {s.KEY: body}}, mode)
        for mode in ("plain", "unknown"):
            with self.assertRaises(ValueError):
                s.delay(ext(1), mode)

    def test_html_exact_tail_utf8_limit_and_no_duplicate(self):
        self.assertEqual(
            s.delay({"price_html": "<small>1500밀리초</small>"}, "html"), 0
        )
        for value in (1, 1500, 1501):
            self.assertEqual(
                s.delay({"price_html": "금액 " + mark(value)}, "html"), value
            )
        last = mark(1)
        at_limit = "x" * (8192 - len(last.encode())) + last
        self.assertEqual(s.delay({"price_html": at_limit}, "html"), 1)
        for text in (
            None,
            b"",
            mark(0),
            mark("01"),
            mark("１"),
            mark(1502),
            mark(10) + mark(5),
            mark(4) + "\n",
            "가" + at_limit,
            mark(1).replace("약 ", "약  "),
        ):
            with self.assertRaises(ValueError):
                s.delay({"price_html": text}, "html")

    def test_maximum_from_response_receipt_and_exact_fields(self):
        for mode in ("plain", "guard", "html", "data"):
            rows = [ext(t) | {"price_html": mark(t + 1)} for t in (12, 710, 610)]
            response = (json.dumps(rows).encode(), "key")
            transport = Mock(traffic=[], return_value=response)
            reader = s.Reader(transport, mode)
            with patch.object(s.h, "steady", return_value=321):
                self.assertIs(reader(LIST), response)
            path = (
                LIST.replace("prices,extensions", "prices,price_html,extensions")
                if mode == "html"
                else LIST
            )
            transport.assert_called_once_with(path, None, None)
            expected = {"plain": 0, "guard": 710, "html": 711, "data": 710}[mode]
            self.assertEqual(reader.wait, expected)
            self.assertEqual(reader.resume, 321 + expected if mode != "plain" else 0)
            transport.traffic.append("list")
            reader("/cart", "key", {"dummy": 1})
            transport.assert_called_with("/cart", "key", {"dummy": 1})
            self.assertEqual(reader.wait, expected)

    def test_reject_wrong_route_list_size_and_duplicate_json(self):
        transport = Mock(traffic=[])
        with self.assertRaises(ValueError):
            s.Reader(transport, "old")
        reader = s.Reader(transport, "guard")
        for path in ("/cart", LIST + ",price_html", LIST.removesuffix(",extensions")):
            with self.assertRaises(ValueError):
                reader(path)
        transport.assert_not_called()
        for raw in (
            b"{}",
            b"[]",
            b"bad",
            json.dumps([ext(2)] * 11).encode(),
            b'[{"extensions":{"offerwatch-settle":{"wait_ms":1,"wait_ms":2}}}]',
        ):
            transport.return_value = (raw, "key")
            with self.assertRaises(ValueError):
                reader(LIST)

    def test_guard_only_accepts_single_true_boolean_on_last_read(self):
        transport = Mock(traffic=[])
        good = (b'{"extensions":{"offerwatch-settle":{"clear":true}}}', "rotated")
        transport.again.return_value = good
        self.assertIs(s.Reader(transport, "guard").again("cart"), good)
        transport.again.assert_called_once_with("cart")
        bad = [
            b"{}",
            b'{"extensions":{}}',
            b'{"extensions":{"offerwatch-settle":{"clear":true,"clear":true}}}',
        ]
        bad.extend(
            json.dumps({"extensions": {s.KEY: status}}).encode()
            for status in (
                None,
                False,
                [],
                {},
                {"clear": 1},
                {"clear": "true"},
                {"clear": False},
                {"clear": True, "wait_ms": 1},
            )
        )
        for raw in bad:
            transport.again.return_value = (raw, "key")
            with self.assertRaises(BAD):
                s.Reader(transport, "guard").again("cart")
            for mode in ("data", "html", "plain"):
                self.assertEqual(s.Reader(transport, mode).again("cart"), (raw, "key"))


@contextmanager
def watch(mode="guard", hint=800, edit=750, stage="address", shop_class=demo.Shop):
    shop = shop_class(mode, hint, edit)
    with (
        TemporaryDirectory() as tmp,
        patch.object(s.c, "millis", lambda: d.T + shop.now),
        patch.object(s.h, "steady", lambda: shop.now),
        patch("socket.socket", side_effect=AssertionError),
        patch("socket.getaddrinfo", side_effect=AssertionError),
    ):
        home = Path(tmp).resolve() / "watch"
        shop.now = -6000
        s.h.begin(home, d.POLICY, stage)
        shop.now = 0
        shop.prompts = []
        shop.sleeps = []

        def sleep(delay):
            ms = round(delay * 1000)
            shop.now += ms
            shop.sleeps.append(ms)

        def approve(msg, check):
            shop.prompts.append((msg["state"], len(shop.traffic), msg["id"]))
            return True

        def run(**kwargs):
            options = {"owner": approve, "factory": lambda _: shop, "sleep": sleep}
            return s.tick(home, mode, **(options | kwargs))

        yield home, shop, run


class Approvals(unittest.TestCase):
    def test_wait_from_list_receipt_not_owner_reply(self):
        for hint, at in ((1, 200), (100, 200), (101, 201), (800, 900), (1500, 1600)):
            with self.subTest(hint=hint), watch(hint=hint, edit=0) as (_, shop, run):
                result = run()
                self.assertEqual(shop.starts, [0, 100, at, at + 70, at + 140])
                self.assertEqual(sum(shop.sleeps), at - 200)
                self.assertTrue(all(1 <= n <= 50 for n in shop.sleeps))
                self.assertEqual(
                    [(p, n) for p, n, _ in shop.prompts],
                    [("wait-ready", 2), ("confirm-ready", 5)],
                )
                self.assertNotEqual(shop.prompts[0][2], shop.prompts[1][2])
                self.assertEqual(result["alerts"][0]["sku"], "LEAD-B")
                self.assertEqual(result["alerts"][0]["total"], 100000)
                self.assertEqual(
                    run(factory=Mock(side_effect=AssertionError))["state"], "done"
                )

    def test_owner_latency_counts_toward_wait_and_does_not_extend_it(self):
        with watch() as (_, shop, run):

            def owner(msg, check):
                if msg["state"] == "wait-ready":
                    shop.now = 1000
                return True

            self.assertEqual(run(owner=owner)["state"], "checked")
            self.assertEqual(shop.starts[2], 1000)
            self.assertEqual(shop.sleeps, [])

    def test_oversize_and_exclusive_cutoff(self):
        for hint, limit, expected in (
            (1501, 15000, "not-ready"),
            (800, 700, "not-ready"),
            (800, 701, "checked"),
        ):
            with (
                watch(hint=hint) as (_, shop, run),
                patch.object(s.h, "HOLD_MS", limit),
            ):
                result = run()
                self.assertEqual(result["state"], expected)
                if expected == "not-ready":
                    self.assertEqual(
                        (result["alerts"], shop.sleeps, shop.starts), ([], [], [0, 100])
                    )
                self.assertEqual(run()["state"], "done")

    def test_both_owner_permissions_and_final_time_limit(self):
        for first, last, delay, ok in (
            (1, True, 0, False),
            (False, True, 0, False),
            (True, False, 0, False),
            (True, 1, 0, False),
            (True, True, 250, True),
            (True, True, 251, False),
        ):
            with watch() as (_, shop, run):

                def owner(msg, check, shop=shop, delay=delay, first=first, last=last):
                    if msg["state"] == "wait-ready":
                        return first
                    shop.now += delay
                    return last

                result = run(owner=owner)
                self.assertEqual(result["state"], "checked" if ok else "not-ready")
                self.assertEqual(bool(result["alerts"]), ok)
                self.assertEqual(len(shop.traffic), 5 if first is True else 2)
                self.assertEqual(run()["state"], "done")

    def test_stop_or_clock_rollback_during_wait_sends_no_address(self):
        for stop in (True, False):
            with watch() as (home, shop, run):

                def interrupt(seconds, stop=stop, home=home, shop=shop):
                    if stop:
                        s.h.stop(home)
                    else:
                        shop.now -= 1

                with self.assertRaises(BAD):
                    run(sleep=interrupt)
                self.assertEqual(shop.starts, [0, 100])

    def test_wrong_handoff_stage_costs_neither_due_slot_nor_request(self):
        for stage in ("start", "list", "final"):
            with watch(stage=stage) as (home, shop, run):
                transport = Mock(return_value=shop)
                with self.assertRaises(ValueError):
                    run(factory=transport, owner=lambda *_: False)
                transport.assert_not_called()
                self.assertFalse(shop.traffic)
                self.assertEqual(s.h.pending(home), {"next": d.T})

    def test_stage_rechecked_before_opening_transport(self):
        with watch() as (_, shop, run):
            current = s.h.current
            seen = 0

            def read(folder):
                nonlocal seen
                seen += 1
                state = current(folder)
                return state if seen == 1 else state | {"stage": "final"}

            transport = Mock(return_value=shop)
            with (
                patch.object(s.h, "current", side_effect=read),
                self.assertRaises(ValueError),
            ):
                run(factory=transport)
            transport.assert_not_called()

    def test_initial_offer_checks_survive_wrapping(self):
        class Duplicate(demo.Shop):
            def product(self, i):
                return super().product(10 if i == 11 else i)

        with watch(shop_class=Duplicate) as (_, shop, run):
            with self.assertRaises(ValueError):
                run()
            self.assertEqual(shop.starts, [0])
            self.assertFalse(shop.prompts)

    def test_lowest_rank_sentinel_still_defers_whole_group(self):
        class LowPriority(demo.Shop):
            def product(self, i):
                item = super().product(i)
                if i == 12:
                    item["extensions"][s.KEY] = {"wait_ms": 1501}
                return item

        with watch(shop_class=LowPriority, hint=0, edit=0) as (_, shop, run):
            self.assertEqual(run()["state"], "not-ready")
            self.assertEqual(shop.starts, [0, 100])
            self.assertIsNone(shop.pick)

    def test_guard_does_not_replace_receipt_or_grant_retry(self):
        # Add starts at 270 ms, confirm starts at 340 ms. The fee changes between them.
        for edit in (300, 750):
            with watch(hint=0, edit=edit) as (_, shop, run):
                with self.assertRaises(ValueError):
                    run()
                self.assertEqual(len(shop.traffic), 5)
                self.assertEqual([v[0] for v in shop.prompts], ["wait-ready"])
                self.assertEqual(run()["state"], "done")
                self.assertEqual(len(shop.traffic), 5)

    def test_bad_estimate_and_owner_error_fail_closed(self):
        with watch(hint=True) as (_, shop, run):
            with self.assertRaises(ValueError):
                run()
            self.assertEqual(shop.starts, [0])
        with watch() as (_, shop, run):
            with self.assertRaises(OSError):
                run(owner=Mock(side_effect=OSError))
            self.assertEqual(shop.starts, [0, 100])
            self.assertEqual(run()["state"], "done")


class PackedClient(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.tmp = Path(work.name).resolve()
        self.path = self.tmp / "OfferWatch-Settle.zip"
        self.path.write_bytes(kit.package())

    def invoke(self, *args, stdin=b"", good=True):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(self.path), *args],
            cwd=self.tmp,
            env={"HOME": str(self.tmp), "TMPDIR": str(self.tmp), "LANG": "C.UTF-8"},
            input=stdin,
            check=False,
            capture_output=True,
            timeout=12,
        )
        self.assertEqual(result.returncode, 0 if good else 2, result.stderr)
        if good:
            self.assertEqual(result.stderr, b"")
            return json.loads(result.stdout)
        self.assertEqual(result.stdout, b"")
        self.assertNotIn(b"Traceback", result.stderr)

    def test_unchanged_client_files_and_all_required_plugins(self):
        self.assertEqual(kit.ZIP.name, self.path.name)
        self.assertEqual(self.path.read_bytes(), kit.package())
        with (
            zipfile.ZipFile(self.path) as kit_zip,
            zipfile.ZipFile(io.BytesIO(kit.handoff_kit.package())) as base,
        ):
            self.assertEqual(kit_zip.namelist(), sorted(set(kit_zip.namelist())))
            self.assertIsNone(kit_zip.testzip())
            for name in kit_zip.namelist():
                self.assertFalse(Path(name).is_absolute() or ".." in Path(name).parts)
            for name in base.namelist():
                if name != "__main__.py":
                    actual = "handoff.ko.md" if name == "README.ko.md" else name
                    self.assertEqual(kit_zip.read(actual), base.read(name))
            for name in (
                "settle",
                "settle_demo",
                "notice",
                "notice_owner",
                "notice_window",
            ):
                src = f"tools/{name}.py"
                self.assertEqual(kit_zip.read(src), (kit.ROOT / src).read_bytes())
            for name in ("settle", "next", "sprint", "select"):
                src = f"offerwatch-{name}/offerwatch-{name}.php"
                self.assertEqual(
                    kit_zip.read(src), (kit.ROOT / "woocommerce" / src).read_bytes()
                )
            self.assertIn("docs/next.ko.html", kit_zip.namelist())
            self.assertIn("packing.ko.md", kit_zip.namelist())
            self.assertEqual(
                kit_zip.read("README.ko.md"),
                (kit.ROOT / "pilot/settle.ko.md").read_bytes(),
            )

    def test_demo_replays_real_reader_and_all_eight_expected_outcomes(self):
        actual = self.invoke("demo")
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("socket.getaddrinfo", side_effect=AssertionError),
        ):
            self.assertEqual(actual, demo.demo())
        self.assertEqual(list(self.tmp.iterdir()), [self.path])
        self.assertIs(actual["offline"], True)
        self.assertEqual(
            (actual["fee_change_ms"], actual["best_after"]), (750, "LEAD-B")
        )
        for case, choices, elapsed in (
            ("announced", "ABBB", [510, 1110, 1110, 1110]),
            ("underestimated", "AAA-", [510, 560, 560, 560]),
        ):
            modes = ["plain", "html", "data", "guard"]
            self.assertEqual(set(actual[case]), set(modes))
            for mode, sku, ms in zip(modes, choices, elapsed, strict=True):
                expected = {
                    "sku": [] if sku == "-" else ["LEAD-" + sku],
                    "state": "rejected" if sku == "-" else "checked",
                    "elapsed_ms": ms,
                    "requests": 5,
                    "restart": "done",
                }
                self.assertEqual(actual[case][mode], expected)

    def test_begin_requires_both_permissions_and_pending_stop_are_local(self):
        future = int(time.time()) + 3600
        raw = json.dumps(d.POLICY | {"until": future + 60, "times": [future]}).encode()
        for flag in ("--guest-cart", "--share-list"):
            self.invoke("begin", "watch", flag, stdin=raw, good=False)
        args = ("begin", "watch", "--guest-cart", "--share-list")
        self.invoke(*args, stdin=b"{}", good=False)
        self.assertFalse((self.tmp / "watch").exists())
        self.assertEqual(
            self.invoke(*args, stdin=raw), {"state": "armed", "next": future * 1000}
        )
        self.assertEqual(self.invoke("pending", "watch"), {"next": future * 1000})
        self.invoke("tick", "watch", "--reader", "unknown", good=False)
        self.assertEqual(self.invoke("tick", "watch")["state"], "wait")
        self.assertEqual(
            self.invoke("stop", "watch"),
            {"state": "stopped", "hide": [1], "alerts": [], "next": None},
        )
        self.invoke("pending", "watch", good=False)
