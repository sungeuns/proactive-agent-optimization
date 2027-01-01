"""Seller hints never authorize a checkout, and revocation survives a blocked request."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

from optional import agenda_check as check
from optional import agenda_phase as phase
from tools import agenda as a
from tools import agenda_kit as kit
from tools.agenda_demo import BASE, Local, demo, offer, policy


class Device(unittest.TestCase):
    def setUp(self):
        self.now = BASE * 1000
        self.enterContext(patch.object(a.c, "millis", lambda: self.now))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.tmp / "state"
        self.p = policy()
        self.opened = BASE + 150
        self.end = BASE + 180
        self.create()
        self.original_quote = a.quote
        self.cart = self.enterContext(patch.object(a, "quote", side_effect=self.quote))

    def create(self, enabled=True):
        a.begin(self.home, self.p, activations=enabled)

    def quote(self, fetch, p, active):
        active()
        return (
            [97500, 2500, 0, 100000],
            {
                "product": 11,
                "sku": "LEAD-B",
                "read": self.now // 1000,
                "start": self.opened,
                "end": self.end,
                "unit": 97500,
            },
            self.now,
        )

    def tick(self, page=None):
        response = page or offer(self.now // 1000, self.opened, self.end)
        return a.tick(self.home, lambda _: Local(response))

    def signal(self):
        return {
            "origin": a.c.LAB,
            "product": 11,
            "sku": "LEAD-B",
            "read": self.now // 1000,
        }

    def test_demo(self):
        self.assertEqual(
            [x["state"] for x in demo()["timeline"]],
            ["planned", "wait", "planned", "checked", "done"],
        )

    def test_earlier_replayed_after_check(self):
        normal = self.tick()
        self.now += 5000
        sig = self.signal()
        moved = a.wake(self.home, sig)
        self.assertEqual(moved, {"state": "earlier", "next": self.now + 1000})
        self.assertLess(moved["next"], normal["next"])
        self.assertEqual(a.wake(self.home, sig)["state"], "unchanged")
        self.assertEqual(self.tick()["state"], "wait")
        self.now += 1000
        self.assertEqual(self.tick()["next"], normal["next"])
        self.assertEqual(a.wake(self.home, sig)["state"], "unchanged")
        self.assertFalse(self.cart.called)
        self.now = normal["next"]
        self.assertEqual(self.tick()["state"], "checked")
        self.assertIsNone(a.pending(self.home))
        self.assertEqual(a.wake(self.home, self.signal())["state"], "unchanged")

    def test_signal_requires_explicit_enable(self):
        self.home = self.tmp / "no"
        self.create(False)
        self.tick()
        self.now += 5000
        with self.assertRaises(ValueError):
            a.wake(self.home, self.signal())

    def test_wrong_scope(self):
        self.tick()
        self.now += 30000
        for change in (
            {"origin": "https://other.example"},
            {"sku": "OTHER"},
            {"product": True},
            {"read": BASE},
            {"read": BASE + 31},
            {"command": "open"},
            {"unit": 97500},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                a.wake(self.home, self.signal() | change)
        self.assertEqual(a.state(self.home)["reads"], 1)
        self.cart.assert_not_called()

    def test_cap_and_untrusted_time(self):
        p = policy() | {"interval": 60}
        self.assertEqual(a.plan(p, self.now, 1, BASE + 4), self.now + 60000)
        self.assertEqual(a.plan(p, self.now, 2, BASE + 99999999), self.now + 3600000)
        self.assertEqual(a.plan(p, self.now, 2, BASE - 1), self.now + 3600000)
        self.assertIsNone(a.plan(p, self.now, 3, BASE + 4))
        for hint in (True, 1.2, -1, 10**12):
            with self.assertRaises(ValueError):
                a.plan(p, self.now, 1, hint)

    def test_failure_debited_and_restart(self):
        for msg in (
            {a.FIELD: {"url": "https://other.example"}},
            {a.FIELD: {"check_at": True}},
        ):
            self.now = a.pending(self.home)
            with self.assertRaises(ValueError):
                self.tick(offer(BASE, self.opened, self.end) | {"extensions": msg})
        self.assertEqual(a.state(self.home)["reads"], 2)
        self.assertFalse(self.cart.called)

    def test_slow_public_then_faster_preserves_cart_interval(self):
        self.p.update(cadence=5, interval=5, budget=2)
        self.home = self.tmp / "lag"
        self.create()
        self.opened = BASE + 4
        self.tick()
        self.now = a.pending(self.home)

        def slow(fetch, p):
            self.now += 500
            return a.public(fetch, p)

        def unavailable(fetch, p, active):
            return [97500, 2500, 0, 100000], [], self.now

        self.cart.side_effect = unavailable
        r = a.tick(
            self.home,
            lambda _: Local(offer(BASE + 5, self.opened, self.end)),
            reader=slow,
        )
        self.assertEqual(r["next"], self.now + 5000)
        self.assertEqual(r["state"], "unconfirmed")
        self.now += 4900
        self.assertEqual(self.tick()["state"], "wait")
        self.now += 100
        self.cart.side_effect = self.quote
        self.assertEqual(self.tick()["state"], "checked")

    def test_missed_and_stopped(self):
        self.tick()
        self.now = (BASE + 86400) * 1000
        self.assertEqual(self.tick()["state"], "expired")
        self.assertIsNone(a.pending(self.home))
        self.assertEqual(a.stop(self.home)["hide"], [1])
        with self.assertRaises(ValueError):
            self.tick()
        self.cart.assert_not_called()

    def test_existing(self):
        self.opened = BASE - 100
        self.assertEqual(self.tick()["state"], "existing")
        self.cart.assert_not_called()

    def test_crossing_total(self):
        self.tick()
        self.now = a.pending(self.home)
        values, proof, began = self.quote(None, None, lambda: None)
        self.cart.side_effect = None
        self.cart.return_value = (values[:-1] + [102200], proof, began)
        self.assertEqual(self.tick()["state"], "changed")
        self.assertIsNone(a.pending(self.home))

    def test_quote_rejects_mixed_price_before_final(self):
        data = {
            "items": [
                {
                    "prices": {
                        "currency_code": "KRW",
                        "currency_minor_unit": 0,
                        "price": "97500",
                    },
                    "totals": {"line_total": "111000"},
                    "extensions": {},
                }
            ]
        }

        def fake(fetch, key, p, active):
            fetch("/add-item", None, None)
            return [], ""

        with patch.object(a.n.k.s, "quote", fake), self.assertRaises(ValueError):
            self.original_quote(
                lambda *_: (a.c.compact(data), None), self.p, lambda: None
            )

    def test_revocation_in_cart(self):
        self.tick()
        self.now = a.pending(self.home)
        started, release = Event(), Event()

        def blocked(*args):
            started.set()
            self.assertTrue(release.wait(3))
            return self.quote(*args)

        self.cart.side_effect = blocked
        with ThreadPoolExecutor(1) as pool:
            fut = pool.submit(self.tick)
            self.assertTrue(started.wait(3))
            a.stop(self.home)
            release.set()
            with self.assertRaises(ValueError):
                fut.result(3)
        self.assertEqual(a.memory.current(self.home), {"stopped": True})

    def test_duplicate_timer(self):
        self.tick()
        self.now = a.pending(self.home)
        with ThreadPoolExecutor(4) as pool:
            outputs = list(pool.map(lambda _: self.tick(), range(4)))
        self.assertEqual(self.cart.call_count, 1)
        self.assertEqual(sum(bool(r["alerts"]) for r in outputs), 1)

    def test_run_timer(self):
        def advance(s):
            self.now += int(s * 1000)

        def device(origin):
            return Local(offer(self.now // 1000, self.opened, self.end))

        with patch.object(a.time, "sleep", advance):
            result = a.run(self.home, device)
        self.assertEqual(result["state"], "checked")
        self.assertEqual(result["reads"], 2)

    def test_zip(self):
        archive = self.tmp / "run.zip"
        archive.write_bytes(kit.package())
        out = subprocess.check_output(
            [sys.executable, "-I", "-B", archive, "demo"], cwd=self.tmp
        )
        self.assertEqual(json.loads(out), demo())


class Results(unittest.TestCase):
    def test_phase(self):
        rows = phase.build()
        phase.verify(rows)
        self.assertEqual(rows, json.loads(phase.OUT.read_bytes()))

    def test_actual(self):
        d = json.loads(check.lab.REPORT.read_bytes())
        q = check.verify(d)
        for method, hits in (
            ("html", 2),
            ("plain", 2),
            ("time", 4),
            ("agenda", 4),
            ("once", 3),
            ("job", 4),
            ("both", 5),
        ):
            self.assertEqual(
                sum(c["methods"][method]["visible"] > 0 for c in q.values()), hits
            )
        self.assertFalse(any(m["visible"] for m in q["blind"]["methods"].values()))

    def test_mutation(self):
        original = json.loads(check.lab.REPORT.read_bytes())
        for key in ("hint", "cart", "signal", "expiry", "burst", "id"):
            d = copy.deepcopy(original)
            trial = d["cases"]["early"]
            lane = trial["lanes"]["both"]
            if key == "hint":
                trial["preview"]["hint"] = {}
            elif key == "cart":
                trial["active"]["result"]["total"] += 1
            elif key == "signal":
                trial["start"]["result"]["signals"] = []
            elif key == "expiry":
                lane["closed"] = lane["checks"][-1]["alerts"][0]["expires"] + 1
            elif key == "burst":
                lane["checks"].append(lane["checks"][-1])
            elif key == "id":
                lane["checks"][-1]["proof"]["product"] = 22
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify(d)
