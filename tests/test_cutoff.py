"""Exercise time, seller and notification identities without a running desktop."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from optional import cutoff_check as check
from optional import cutoff_close as closing
from optional import cutoff_live as live
from tools import cutoff as k
from tools import cutoff_demo as demo
from tools.cutoff_screen import Owner


class Policy(unittest.TestCase):
    def setUp(self):
        self.now = demo.BASE
        self.p = live.policy("json_once", self.now)
        self.enterContext(patch.object(k.c, "millis", lambda: self.now))
        self.enterContext(
            patch.object(
                k.s, "quote", return_value=([111000, 2500, 0, 113500], "secret")
            )
        )
        self.cart = self.enterContext(patch.object(k, "recheck"))
        self.fetch = Mock(traffic=[])
        self.first = demo.event(1, 6, 15)
        self.second = demo.event(2, 20, 35)
        self.watch = k.Watch(self.p, "key", True)
        self.call(None)

    def call(self, msg, at=None, proof=None, total=100000):
        if msg:
            self.now = at if at is not None else msg["ready"]
            self.cart.return_value = (
                [total - 2500, 2500, 0, total],
                "rotated",
                proof or {x: msg[x] for x in k.EXTRA if x in msg},
            )
        row = self.watch.tick(msg, lambda: None, self.fetch)
        self.assertNotIn("secret", str(row))
        self.assertNotIn("rotated", str(row))
        return row

    def cancel(self, source, at):
        return {k: source[k] for k in ("origin", "product", "instance")} | {
            "cancel": True,
            "ready": at,
            "expires": at + 60000,
        }

    def test_same_id_extension_then_new_same_price(self):
        a = self.call(self.first)
        ext = self.call(
            self.first | {"end": self.first["end"] + 4, "ready": demo.BASE + 16000}
        )
        self.assertEqual(ext["state"], "duplicate")
        self.assertEqual(ext["hide"], [])
        b = self.call(self.second)
        self.assertEqual(b["hide"], [1])
        self.assertEqual([v["alerts"][0]["number"] for v in (a, b)], [1, 2])
        self.assertEqual(self.cart.call_count, 2)
        now = self.now + 500
        self.assertEqual(self.call(self.cancel(self.first, now))["hide"], [])
        self.assertEqual(self.call(self.cancel(self.second, now + 1))["hide"], [2])
        self.assertEqual(self.call(self.cancel(self.second, now + 2))["hide"], [])

    def test_cancel_before_observation(self):
        self.call(self.cancel(self.first, demo.BASE + 5900))
        self.assertEqual(self.call(self.first)["state"], "duplicate")
        self.cart.assert_not_called()

    def test_shortening_or_equal_timestamp_correction(self):
        self.call(self.first)
        changed = self.call(self.first | {"total": 120000})
        self.assertEqual(changed["hide"], [1])
        self.call(self.second)
        short = self.call(
            self.second | {"end": self.second["end"] - 3, "ready": self.now + 1}
        )
        self.assertEqual(short["hide"], [2])
        self.assertEqual(self.cart.call_count, 2)

    def test_new_offer_retires_previous_on_price_mismatch(self):
        self.call(self.first)
        b = self.call(self.second, total=120000)
        self.assertEqual(b["state"], "changed")
        self.assertEqual(b["hide"], [1])
        self.assertEqual(self.watch.shown, [self.first["instance"]])

    def test_retire_without_new_alert(self):
        for extra, state in [
            ({"total": 100001}, "skip"),
            ({"end": self.second["start"] + 2}, "short"),
            ({}, "done"),
        ]:
            self.now = demo.BASE
            self.watch = k.Watch(self.p, "key", state != "done")
            self.call(None)
            self.call(self.first)
            b = self.call(self.second | extra)
            self.assertEqual((state, [1], []), (b["state"], b["hide"], b["alerts"]))

    def test_replayed_and_obsolete_offer_cannot_retire_new(self):
        self.call(self.second)
        old = self.call(self.first | {"ready": self.now + 1, "end": self.second["end"]})
        self.assertEqual((old["state"], old["hide"]), ("old", []))

    def test_expired_short_and_last_possible_ms(self):
        self.assertEqual(
            self.call(self.first, at=demo.BASE + 11850)["state"], "checked"
        )
        self.assertEqual(self.call(self.second, at=demo.BASE + 31851)["state"], "short")
        self.assertEqual(
            self.call(
                self.second | {"expires": demo.BASE + 80000}, at=demo.BASE + 80000
            )["state"],
            "expired",
        )
        self.assertEqual(self.cart.call_count, 1)

    def test_wrong_current_cart_binding(self):
        self.assertEqual(
            self.call(self.first, proof={v: self.second[v] for v in k.EXTRA})["state"],
            "changed",
        )
        self.assertEqual(self.watch.shown, [])
        self.assertEqual(self.call(self.second)["alerts"][0]["number"], 1)

    def test_strict_wire(self):
        for mode in k.MODES:
            for markup in (False, True):
                m = k.project(self.first, mode)
                wire = k.line(m, markup)
                d = k.parse(wire, markup)
                k.validate(d, self.p, mode, m["ready"])
                self.assertEqual(m, d)
                with self.assertRaises(ValueError):
                    k.parse(wire + wire, markup)
        for patch_data in (
            {"product": [12, "LEAD-B"]},
            {"end": False},
            {"start": 1.5},
            {"end": self.first["start"]},
            {"instance": "bad"},
            {"origin": "https://other.invalid"},
            {"action": "buy"},
            {"ready": self.first["ready"] + 1},
        ):
            with self.assertRaises(ValueError):
                k.validate(self.first | patch_data, self.p, "key", self.first["ready"])
        with self.assertRaises(ValueError):
            k.parse(k.line(self.first, True).replace(b"100,000", b"101,000"), True)
        with self.assertRaises(ValueError):
            k.parse(b'{"a":1,"a":2}\n')

    def test_challenge_and_time(self):
        m = self.first
        w = {
            "campaign": "lead-b",
            "from": m["start"],
            "until": m["end"],
            "check": "synthetic",
            "instance": m["instance"],
            "read": m["start"],
        }

        def get(**changes):
            data = {"items": [{"extensions": {"offerwatch-window": w | changes}}]}
            return k.windows(data, "synthetic", m["ready"], m["ready"] + 300)

        self.assertEqual(get()["instance"], m["instance"])
        for bad in (
            {"check": "prior"},
            {"read": m["start"] + 1},
            {"until": m["start"]},
            {"instance": None},
        ):
            with self.assertRaises(ValueError):
                get(**bad)


class Screen(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.mono = 0
        self.sends = []
        self.closed = []

        def send(alert, delay):
            self.sends.append(delay)
            return len(self.sends) * 3

        self.owner = Owner(
            send, self.closed.append, clock=lambda: self.now, mono=lambda: self.mono
        )

    def note(self, num, end=9000):
        return {
            "alerts": [
                {"checked": 100, "expires": 30000, "hide_by": end, "number": num}
            ],
            "hide": [],
        }

    def test_stale_cancel_and_early_close(self):
        self.assertTrue(self.owner.deliver(self.note(1)))
        self.assertTrue(self.owner.deliver(self.note(2)))
        self.owner.deliver({"alerts": [], "hide": [1]})
        self.assertEqual(self.closed, [3])
        self.owner.deliver({"alerts": [], "hide": [2]})
        self.assertEqual(self.closed, [3, 6])
        self.assertFalse(self.owner.deliver(self.note(2)))

    def test_expired_or_deferred_and_stop(self):
        self.now = 8999
        self.assertFalse(self.owner.deliver(self.note(1)))
        self.owner.stop()
        self.assertFalse(self.owner.deliver(self.note(2, 19000)))
        self.assertFalse(self.sends)

    def test_blocked_send_and_monotonic_deadline(self):
        self.owner.deliver(self.note(1))
        self.mono = 8900
        self.owner.poll()
        self.assertEqual(self.closed, [3])

        def slow(alert, delay):
            self.now += 12000
            return 42

        self.owner.send = slow
        self.assertFalse(self.owner.deliver(self.note(2)))
        self.assertEqual(self.closed, [3, 42])


class Results(unittest.TestCase):
    def test_demo_and_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / live.kit.ZIP.name
            kit.write_bytes(live.kit.package())
            cmd = [sys.executable, "-I", "-B", kit]
            d = json.loads(subprocess.check_output([*cmd, "demo"]))
            self.assertTrue(d["simulation"])
            self.assertEqual(d["one_alert"]["plain"]["at_sale"], [1])
            self.assertEqual(d["one_alert"]["key"], {"at_sale": [2], "rechecks": 1})
            r = subprocess.run([*cmd, "watch", tmp], capture_output=True, check=False)
            self.assertEqual(r.returncode, 2)

    def test_verified_totals_and_tampering(self):
        for case in live.CASES:
            d = json.loads(live.path(case).read_bytes())
            rows = check.verify(d, case)
            self.assertEqual(rows["json_quiet"]["episodes"], [])
            self.assertEqual(rows["json_twice"]["useful"], rows["html_twice"]["useful"])
            self.assertEqual(rows["json_twice"]["repeated"], 0)
            if case == "extension":
                self.assertEqual(rows["time_twice"]["repeated"], 1)
            if case == "early":
                self.assertLess(
                    rows["time_twice"]["visible"], rows["time_twice"]["useful"]
                )
            d["lanes"]["json_twice"]["decisions"][-1]["reply"]["hide"] = []
            with self.assertRaises(ValueError):
                check.verify(d, case)

    def test_report_aggregates(self):
        from statistics import median

        from tools.stream_page import cutoff

        data = cutoff()
        for mode, expected in {
            "plain": (3, 2, 2, 0, 2, 12, 1),
            "time": (4, 4, 3, 1, 0, 14, 3),
            "html": (5, 5, 5, 0, 1, 14, 4),
            "json": (5, 5, 5, 0, 1, 14, 4),
            "cart": (5, 5, 4, 0, 0, 16, 4),
        }.items():
            sample = [group[mode + "_twice"] for group in data["cases"].values()]
            fields = ("timely", "useful", "visible", "repeated", "late", "requests")
            clean = sum(
                len(
                    {
                        e["sale"]
                        for e in r["episodes"]
                        if e["visible_ms"] >= 3000
                        and not e["unknown"]
                        and e["after_ms"] == 0
                    }
                )
                for r in sample
            )
            self.assertEqual(
                tuple(sum(r[k] for r in sample) for k in fields) + (clean,), expected
            )
        for lag, expected in [(0, (8, 185, 157)), (100, (104, 295, 158))]:
            sample = data["parallel"][lag]
            saved, confirmed = sample["saved"], sample["confirmed"]
            self.assertEqual(
                (
                    median(a["blank"] for a in saved),
                    median(b["blank"] for b in confirmed),
                    min(
                        b["vs_saved"] - a["blank"]
                        for a, b in zip(saved, confirmed, strict=True)
                    ),
                ),
                expected,
            )

    def test_replicated_closing(self):
        for lag in (0, 100):
            d = json.loads(
                closing.REPORT.with_name(f"cutoff-parallel-{lag}.json").read_bytes()
            )
            result = closing.grade(d, lag)
            for mode in ("saved", "confirmed"):
                self.assertEqual(len(result[mode]), 5)
                for item in result[mode]:
                    self.assertGreater(item["blank"], item["vs_saved"])
                    self.assertLessEqual(item["blank"] - item["vs_saved"], item["gap"])
            with self.assertRaises(ValueError):
                closing.grade(d, 100 - lag)
            d["rows"][0]["check_started"] += 500
            with self.assertRaises(ValueError):
                closing.grade(d, lag)

    def test_revoke_observations(self):
        d = json.loads(closing.REPORT.read_bytes())
        rows = closing.grade(d)
        self.assertEqual(len(rows["advance"]), 5)
        d["rows"][0]["lanes"]["advance"]["revoke"] += 500
        with self.assertRaises(ValueError):
            closing.grade(d)
