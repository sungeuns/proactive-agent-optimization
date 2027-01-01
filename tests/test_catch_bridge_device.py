"""Exercise the durable device boundary against static merchant data."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree.ElementTree import ParseError

from tools import offerwatch_catch_bridge as device
from tools import offerwatch_catch_bridge_cafe as cafe

CLI = [sys.executable, "-I", "-B", str(Path(device.__file__).resolve())]


class DeviceCalendar(unittest.TestCase):
    def setUp(self):
        self.fixture = device.fixture()
        self.old, self.board = self.fixture["before"], self.fixture["after"]
        self.row = self.board["offers"][0]
        self.t = self.board["at"] * 1000
        self.watch = {
            "board": self.old,
            "sku": "P1",
            "limit": 100000,
            "mode": "episode",
        }
        self.quote = {
            "store": "shop1",
            "channel": "mobile",
            "currency": "KRW",
            "sku": "P1",
            "checked_ms": self.t + 1,
            "price": 95000,
            "fee": 5000,
            "stock": True,
            "active": True,
            "end": self.row["end"],
            "episode": "B",
        }

    def signal(self, kind="json", mode="episode", delay=0):
        return {
            "kind": kind,
            "now": self.t + delay,
            "body": device.render(self.board, kind, mode).decode(),
        }

    def opened(self):
        st, _ = device.apply(None, "watch", self.watch)
        st, request = device.apply(st, "check", self.signal())
        self.assertEqual(request, {"status": "check", "ticket": 1, "sku": "P1"})
        return st

    def confirm(self, st, ticket=1, delay=10, **changes):
        return device.apply(
            st,
            "confirm",
            {
                "ticket": ticket,
                "now": self.t + delay,
                "quote": {**self.quote, **changes},
            },
        )[1]

    def test_same_public_evidence_and_no_unexposed_fields(self):
        self.row["episode"] = "PRIVATE_CAMPAIGN"
        expected = {
            "price": (),
            "once": (),
            "cart": (),
            "start": ("start",),
            "window": ("start", "end"),
            "terms": ("start", "end"),
            "episode": ("start", "end", "episode"),
        }
        for mode, extras in expected.items():
            results = []
            for kind in ["html", "json"]:
                raw = device.render(self.board, kind, mode)
                self.assertEqual(b"PRIVATE_CAMPAIGN" in raw, mode == "episode")
                self.assertNotIn(b"script", raw)
                self.assertNotIn(b"limit", raw)
                result = device.decode(raw, kind, mode)
                self.assertEqual(
                    set(result["offers"][0]), {"price", "sku", "active", *extras}
                )
                results.append(result)
            self.assertEqual(results[0], results[1])

    def test_ambiguous_input_must_not_form_a_candidate(self):
        d = device.render(self.board, "json", "episode")
        h = device.render(self.board, "html", "episode")
        for raw in [
            d.replace(b'"price":', b'"price":10,"price":'),
            d.replace(b'"at":', b'"at":0,"at":'),
            d.replace(b'"version":1', b'"version":true'),
            d.replace(b"95000", b"95000.0"),
            d.replace(b'"active":true', b'"active":1'),
            d + b"{}",
            b"x" * (device.LIMIT + 1),
        ]:
            with self.assertRaises(ValueError):
                device.decode(raw, "json", "episode")
        for raw in [
            h.replace(b"<tr>", b'<tr hidden="yes">'),
            h.replace(b"95000", b"95&#48;00"),
            h.replace(b"P1", b"<span>P1</span>"),
            h.replace(b"</tbody>", b"<script>x</script></tbody>"),
            h + h,
            h.replace(b"95000", b"095000"),
        ]:
            with self.assertRaises((ValueError, ParseError, AttributeError, TypeError)):
                device.decode(raw, "html", "episode")
        with self.assertRaises(ValueError):
            device.validate({**self.board, "offers": [self.row, self.row.copy()]})
        with self.assertRaises(ValueError):
            device.validate({**self.board, "currency": "USD"})
        with self.assertRaises(ValueError):
            device.validate({**self.board, "offers": [{**self.row, "sku": "<X>"}]})

    def test_cli_packs_are_consumed_byte_for_byte(self):
        for kind in ("json", "html"):
            packed = subprocess.check_output(
                [*CLI, "pack", kind, "episode"], input=device.encode(self.board)
            )
            self.assertEqual(packed, device.render(self.board, kind, "episode"))
            self.assertEqual(device.decode(packed, kind, "episode"), self.board)
        for kind in ("json", "html"):
            packet = device.render(self.board, kind, "start")
            shifted = packet.replace(
                str(self.row["start"]).encode(), str(self.board["at"] + 1).encode()
            )
            self.assertNotEqual(packet, shifted)
            with self.assertRaises(ValueError):
                device.decode(shifted, kind, "start")

    def test_enrolment_preserves_only_known_projections(self):
        changed = {**self.board, "at": self.old["at"]}
        for kind in ("json", "html"):
            for mode in device.MODES:
                st = device.enroll(self.old, "P1", 100000, mode)
                raw = device.render(changed, kind, mode)
                if mode == "episode":
                    with self.assertRaises(ValueError):
                        device.propose(st, raw, kind, st["last"])
                else:
                    self.assertEqual(raw, device.render(self.old, kind, mode))
                    self.assertIn(
                        device.propose(st, raw, kind, st["last"])["status"],
                        ("repeat", "check"),
                    )

    def test_direct_helpers_respect_stop(self):
        st = self.opened()
        device.apply(st, "stop", {})
        self.assertEqual(
            device.propose(
                st, device.render(self.board, "html", "episode"), "html", self.t
            ),
            {"status": "withdrawn"},
        )
        self.assertEqual(
            device.checkout(st, 1, self.quote, self.t + 20), {"status": "withdrawn"}
        )
        self.assertIsNone(st["pending"])

    def test_direct_calls_reject_clock_reversal_between_checks_and_confirm(self):
        st = device.enroll(**self.watch)
        packet = device.render(self.board, "json", "episode")
        self.assertEqual(device.propose(st, packet, "json", self.t + 4000)["ticket"], 1)
        with self.assertRaises(ValueError):
            device.propose(st, packet, "json", self.t + 1)
        quote = {**self.quote, "checked_ms": self.t + 4010}
        with self.assertRaises(ValueError):
            device.checkout(st, 1, quote, self.t + 3999)
        self.assertEqual(
            device.checkout(st, 1, quote, self.t + 4020)["status"], "local_card"
        )
        with self.assertRaises(ValueError):
            device.propose(st, packet, "json", self.t + 4019)

    def test_only_armed_item_and_scope_can_progress(self):
        for field, v in (("channel", "web"), ("store", "elsewhere")):
            changed = {**self.board, field: v}
            st = device.enroll(**self.watch)
            with self.assertRaises(ValueError):
                device.propose(
                    st, device.render(changed, "html", "episode"), "html", self.t
                )
        for field, v in (
            ("channel", "web"),
            ("currency", "USD"),
            ("store", "other"),
            ("sku", "P2"),
        ):
            with self.assertRaises(ValueError):
                self.confirm(self.opened(), **{field: v})
        for rows in [
            [],
            [{**self.row, "sku": "P2"}],
            [{**self.row, "active": False}],
            [{**self.row, "price": 100001}],
        ]:
            self.board["offers"] = rows
            st = device.enroll(**self.watch)
            self.assertEqual(
                device.apply(st, "check", self.signal())[1], {"status": "quiet"}
            )
        for sku, limit in (("missing", 100000), ("P1", True), ("P1", 0)):
            with self.assertRaises(ValueError):
                device.enroll(self.old, sku, limit)

    def test_checkout_is_not_a_display_receipt(self):
        card = self.confirm(self.opened())
        self.assertEqual(card["status"], "local_card")
        self.assertEqual(card["total"], 100000)
        self.assertEqual(card["duration_ms"], 3500)
        self.assertLess(card["issued_ms"], card["start_before_ms"])
        self.assertLess(card["start_before_ms"] + 3500, card["remove_by_ms"])
        self.assertNotIn("sent", card)
        for delta, result in [
            ({"fee": 5001}, "over"),
            ({"price": 94000}, "changed"),
            ({"episode": "C"}, "changed"),
            ({"stock": False}, "unavailable"),
            ({"active": False}, "unavailable"),
        ]:
            st = self.opened()
            self.assertEqual(self.confirm(st, **delta)["status"], result)
            self.assertEqual(self.confirm(st)["status"], "spent")
            request = device.apply(st, "check", self.signal(delay=10))[1]
            self.assertEqual(request["status"], "check")
        for delta in [{"stock": 1}, {"fee": -1}, {"checked_ms": True}, {"active": "T"}]:
            with self.assertRaises(ValueError):
                self.confirm(self.opened(), **delta)

    def test_checkout_freshness_and_exact_deadline_edges(self):
        for delay, offset, status in [
            (1001, 1, "local_card"),
            (1002, 1, "stale"),
            (100, 101, "stale"),
            (0, -1, "stale"),
            (3000, 3000, "local_card"),
            (3001, 3001, "stale"),
        ]:
            self.assertEqual(
                self.confirm(self.opened(), delay=delay, checked_ms=self.t + offset)[
                    "status"
                ],
                status,
            )
        soon = self.board["at"] + 4
        for early_public in (False, True):
            self.row["end"] = soon if early_public else soon + 1
            for delay, status in [(369, "local_card"), (370, "late")]:
                result = self.confirm(
                    self.opened(), delay=delay, end=soon + 1 if early_public else soon
                )
                self.assertEqual(result["status"], status)
                if delay == 369:
                    self.assertEqual(result["start_before_ms"], soon * 1000 - 3630)
        for delay, want in [(369, "check"), (370, "late")]:
            st = device.enroll(**self.watch)
            self.assertEqual(
                device.apply(st, "check", self.signal(delay=delay))[1]["status"], want
            )

    def test_replayed_snapshot_old_ticket_and_revocation(self):
        for delay, want in [(-1, False), (4999, True), (5000, False)]:
            st = device.enroll(**self.watch)
            if want:
                self.assertEqual(
                    device.apply(st, "check", self.signal(delay=delay))[1]["status"],
                    "check",
                )
            else:
                with self.assertRaises(ValueError):
                    device.apply(st, "check", self.signal(delay=delay))
        st = self.opened()
        self.assertEqual(
            device.apply(st, "check", self.signal(kind="html"))[1]["ticket"], 2
        )
        self.assertEqual(self.confirm(st)["status"], "spent")
        self.assertEqual(self.confirm(st, ticket=2)["status"], "local_card")
        self.assertEqual(
            device.apply(st, "check", self.signal(delay=20))[1]["status"], "repeat"
        )
        with self.assertRaises(ValueError):
            device.apply(st, "check", self.signal(delay=19))
        self.row["price"] -= 1
        with self.assertRaises(ValueError):
            device.apply(st, "check", self.signal(delay=21))
        self.row["price"] += 1
        self.board["at"] -= 1
        with self.assertRaises(ValueError):
            device.apply(st, "check", self.signal(delay=21))
        self.board["at"] += 1
        st = self.opened()
        self.assertEqual(device.apply(st, "stop", {})[1]["status"], "withdrawn")
        self.assertEqual(self.confirm(st)["status"], "withdrawn")
        self.assertEqual(
            device.apply(st, "check", self.signal())[1]["status"], "withdrawn"
        )

    def test_both_cafe_exports_go_through_the_independent_cli(self):
        before = cafe.demo()
        edited = cafe.sample()
        edited["seller"]["at"] = "2026-05-02T12:01:00+09:00"
        edited["seller"]["campaigns"][0]["episode"] = "next"
        after = cafe.convert(edited)
        data = {**self.fixture, "before": before, "after": after, "fee": 1000}
        result = json.loads(
            subprocess.check_output([*CLI, "compare"], input=json.dumps(data).encode())
        )
        self.assertTrue(result["simulation"])
        self.assertFalse(result["orders"] or result["sent"])
        for mode, paths in result["modes"].items():
            expected = "local_card" if mode in ("episode", "cart", "once") else "repeat"
            for arm in paths.values():
                self.assertEqual(arm["result"], expected)

    def test_restart_racing_confirmations_and_persistent_opt_out(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "device.db"

            def call(op, body):
                return json.loads(
                    subprocess.check_output(
                        [*CLI, op, str(path)], input=json.dumps(body).encode()
                    )
                )

            self.assertEqual(call("watch", self.watch)["status"], "watching")
            first = call("check", self.signal(kind="html"))
            self.assertEqual(first["ticket"], 1)
            event = {"now": self.t + 10, "ticket": first["ticket"], "quote": self.quote}
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(
                    pool.map(lambda _: call("confirm", event)["status"], range(6))
                )
            self.assertCountEqual(results, ["local_card"] + ["spent"] * 5)
            self.assertEqual(call("check", self.signal(delay=20))["status"], "repeat")
            self.board["at"] += 1
            self.row["episode"] = "third"
            self.t += 1000
            nxt = call("check", self.signal())
            self.assertEqual(nxt["status"], "check")
            self.assertEqual(call("stop", {})["status"], "withdrawn")
            event.update(
                now=self.t + 10,
                ticket=nxt["ticket"],
                quote=dict(self.quote, checked_ms=self.t + 1, episode="third"),
            )
            self.assertEqual(call("confirm", event)["status"], "withdrawn")
            self.assertEqual(
                call("check", self.signal(delay=20))["status"], "withdrawn"
            )
            again = subprocess.run(
                [*CLI, "watch", str(path)],
                input=json.dumps(self.watch).encode(),
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(again.returncode, 0)
            self.assertFalse(again.stdout)
