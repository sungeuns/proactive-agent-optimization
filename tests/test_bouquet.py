"""Exercise persistent scheduling, consent, races and ZIP entry points without network."""

import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools import bouquet as b
from tools import bouquet_kit as kit

START = 1900000000
EPOCH = START * 1000


def policy():
    return {
        "origin": "https://shop.example",
        "shipping": 2500,
        "watch": [[13, "K", 100000], [10, "A", 100000], [11, "B", 100000]],
        "times": [START + t for t in (6, 16, 26)],
        "lead": 7,
        "until": START + 60,
    }


class State(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.tmp / "one"
        self.time = self.enterContext(patch.object(b.c, "millis", return_value=EPOCH))
        self.p = policy()
        self.rows = []
        self.collect = self.enterContext(
            patch.object(b, "collect", side_effect=self.read)
        )
        self.quote = self.enterContext(
            patch.object(b, "confirm", side_effect=self.confirm)
        )
        self.above = set()
        self.regular = set()
        self.changed = set()

    def read(self, fetch, p, mode, **kw):
        t = self.time.return_value
        fetch.traffic = [[t, t, 200, 200]]
        self.rows = []
        for i, sku, _ in self.p["watch"]:
            sale = i not in self.regular
            msg = {
                "product": i,
                "sku": sku,
                "unit": 97500,
                "instance": f"abcddcba-4321-4222-8999-2332233232{i}",
                "regular_at": START + 3,
                "read": t // 1000,
                "end": START + 55,
            }
            self.rows.append(
                {
                    "item": i,
                    "sale": sale,
                    "unit": 97500 if sale else 115000,
                    "offer": msg if sale else None,
                }
            )
        return self.rows

    def confirm(self, fetch, p, active):
        active()
        i = p["item"][0]
        proof = next(r for r in self.rows if r["item"] == i)["offer"].copy()
        if i in self.changed:
            proof["end"] += 1
        fee = int(i in self.above)
        return [97500, 2500, fee, 100000 + fee], proof

    def begin(self, **kwargs):
        return b.begin(self.home, self.p, **kwargs)

    def tick(self, sec):
        self.time.return_value = EPOCH + sec * 1000
        return b.tick(self.home, Mock())

    def test_restart_preference_and_single_delivery(self):
        self.begin()
        self.assertEqual(self.tick(4)["state"], "wait")
        self.collect.assert_not_called()
        result = self.tick(6)
        self.assertEqual(result["alerts"][0]["sku"], "K")
        self.assertEqual(result["alerts"][0]["show_by"], EPOCH + 48000)
        self.assertEqual(self.tick(26)["state"], "done")
        self.quote.assert_called_once()
        self.assertIsNone(b.pending(self.home))

    def test_missed_slots_coalesce_without_duplicate(self):
        self.begin()
        self.regular = {10, 11, 13}
        self.assertEqual(self.tick(22)["next"], EPOCH + 26000)
        self.assertEqual(self.tick(23)["state"], "wait")
        self.regular.remove(11)
        self.assertEqual(self.tick(26)["alerts"][0]["sku"], "B")
        self.assertEqual(self.collect.call_count, 2)

    def test_default_cart_exhausts_watch_even_if_above(self):
        self.begin()
        self.above.add(13)
        self.assertEqual(self.tick(6)["state"], "above")
        self.assertEqual(self.tick(16)["alerts"], [])
        self.quote.assert_called_once()

    def test_opted_second_and_no_third(self):
        self.begin(second=True)
        self.above = {13, 10}
        result = self.tick(6)
        self.assertEqual([r["item"] for r in result["attempts"]], [13, 10])
        self.assertFalse(result["alerts"])
        self.assertEqual(self.tick(26)["state"], "done")
        self.assertEqual(self.quote.call_count, 2)

    def test_opted_second_uses_next_in_private_order(self):
        self.begin(second=True)
        self.above = {13}
        result = self.tick(6)
        self.assertEqual(result["alerts"][0]["sku"], "A")
        self.assertEqual(result["spent"], 2)

    def test_changed_cart_refuses_old_offer(self):
        self.begin()
        self.changed.add(13)
        self.assertEqual(self.tick(6)["state"], "changed")

    def test_private_confirmation_crosses_lead_boundary(self):
        self.begin()

        def delayed(*a):
            self.time.return_value = EPOCH + 48001
            return self.confirm(*a)

        self.quote.side_effect = delayed
        self.assertEqual(self.tick(6)["state"], "short")

    def test_public_failure_debits_slot_only(self):
        self.begin()
        self.collect.side_effect = OSError()
        with self.assertRaises(OSError):
            self.tick(6)
        self.assertEqual(b.pending(self.home), EPOCH + 16000)
        self.assertEqual(self.tick(7)["spent"], 0)
        self.quote.assert_not_called()

    def test_private_failure_after_debit(self):
        self.begin(second=True)
        self.quote.side_effect = OSError()
        with self.assertRaises(OSError):
            self.tick(6)
        self.assertEqual(self.tick(15)["state"], "done")
        self.quote.assert_called_once()

    def test_active_revoked_during_request(self):
        self.begin()

        def revoked(*a):
            b.stop(self.home)
            return self.confirm(*a)

        self.quote.side_effect = revoked
        with self.assertRaises(ValueError):
            self.tick(6)
        self.assertEqual(b.memory.current(self.home), {"stopped": True})

    def test_public_revoked_during_request(self):
        self.begin()

        def revoked(*a, **kw):
            b.stop(self.home)
            return self.read(*a, **kw)

        self.collect.side_effect = revoked
        with self.assertRaises(ValueError):
            self.tick(6)
        self.quote.assert_not_called()

    def test_separate_workers_debit_once(self):
        self.begin()
        self.time.return_value = EPOCH + 6000
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: b.tick(self.home, Mock()), range(4)))
        self.assertEqual(sum(bool(r["alerts"]) for r in replies), 1)
        self.quote.assert_called_once()

    def test_no_network_after_expiry_or_clock_rollback(self):
        self.begin()
        self.assertEqual(self.tick(54)["state"], "expired")
        self.assertIsNone(b.pending(self.home))
        with self.assertRaises(ValueError):
            self.tick(20)
        with self.assertRaises(ValueError):
            self.tick(-1)
        self.collect.assert_not_called()

    def test_no_experimental_controls_for_live_origin(self):
        for m in b.CONTROLS:
            with self.assertRaises(ValueError):
                self.begin(mode=m)
        with self.assertRaises(ValueError):
            self.begin(second=1)

    def test_host_delay_never_shows_late(self):
        self.begin()
        result = self.tick(6)
        send = Mock()
        screen = b.Display(send, Mock(), clock=lambda: EPOCH + 48001)
        self.assertFalse(screen.deliver(result))
        send.assert_not_called()

    def test_loop_runs_until_empty_or_alert(self):
        self.begin()
        with patch.object(
            b.time,
            "sleep",
            side_effect=lambda d: setattr(
                self.time, "return_value", self.time.return_value + int(d * 1000)
            ),
        ):
            self.assertEqual(b.run(self.home)["alerts"][0]["sku"], "K")


class Standalone(unittest.TestCase):
    def test_demo_consent_and_revocation(self):
        with tempfile.TemporaryDirectory() as d:
            kitfile = Path(d) / "OfferWatch.zip"
            kitfile.write_bytes(kit.package())
            folder = Path(d) / "w"

            def run(*args, expect=0):
                p = policy()
                shift = b.c.millis() // 1000 + 50 - START
                p["until"] += shift
                p["times"] = [t + shift for t in p["times"]]
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", kitfile, *args],
                    input=b.c.compact(p),
                    capture_output=True,
                    check=False,
                    cwd=d,
                    timeout=10,
                )
                self.assertEqual(proc.returncode, expect, proc.stderr)
                return json.loads(proc.stdout) if not expect else None

            self.assertEqual(
                run("demo"),
                {
                    "simulation": True,
                    "sku": "LEAD-C",
                    "total": 100000,
                    "lists": 1,
                    "carts": 1,
                    "on_restart": "done",
                },
            )
            for flags in (
                [],
                ["--guest-cart"],
                ["--share-list"],
                ["--share", "--guest-cart"],
            ):
                run("begin", folder, *flags, expect=2)
                self.assertFalse(folder.exists())
            armed = run("begin", folder, "--share-list", "--guest-cart")
            self.assertEqual(run("pending", folder)["next"], armed["next"])
            self.assertEqual(run("tick", folder)["state"], "wait")
            self.assertEqual(run("stop", folder)["hide"], [1])
            run("tick", folder, expect=2)
