"""Offline WatchTray checks on disposable files and synthetic guest carts."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

from tests.test_catch_renew_feedresume_agent import (
    CAP,
    HIGH,
    LOW,
    START,
    history,
    quote,
    registration,
)
from tools import offerwatch_renew_watchtray as tray


class WatchTrayAgent(unittest.TestCase):
    def setUp(self):
        self.path = (
            Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "tray.db"
        )

    def act(self, op, event=None, now=START + 100, mark=None):
        return tray.apply(self.path, op, event or {}, clock=lambda: now, mark=mark)

    def enroll(self, row, cap=CAP):
        self.assertEqual(
            self.act("enroll", registration(row, cap)), {"status": "waiting"}
        )

    def test_failed_registration_before_and_after_setup_leaves_path_unused(self):
        high, low = history(HIGH, LOW)
        for samples in [(START + 60000,), (START, START + 60000), (START + 1, START)]:
            clock = iter(samples)
            with self.assertRaises(ValueError):
                tray.apply(
                    self.path, "enroll", registration(high), clock=clock.__next__
                )
            self.assertEqual(list(self.path.parent.iterdir()), [])
        self.enroll(high, LOW)
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        with self.assertRaises(FileExistsError):
            self.act("enroll", registration(high, LOW - 1))
        self.assertTrue(self.act("check", quote(low))["alert"])

    def test_registration_during_discount_is_quiet(self):
        _, low, lower, high, again = history(HIGH, LOW, 271720, HIGH, LOW)
        self.enroll(low)
        for row in (low, lower):
            self.assertEqual(self.act("check", quote(row)), {"status": "waiting"})
        self.assertEqual(self.act("check", quote(high)), {"status": "high"})
        new = self.act("check", quote(again))
        self.assertEqual((new["entry"], new["amount"], new["alert"]), (5, LOW, True))

    def test_same_price_new_episode_after_close(self):
        high, low, lower, back, _, again = history(HIGH, LOW, 271720, LOW, HIGH, LOW)
        self.enroll(high)
        card = self.act("check", quote(low))
        self.assertEqual(self.act("status"), {"status": "waiting"})
        self.assertEqual(self.act("check", quote(low)), card | {"alert": False})
        revised = self.act("check", quote(lower))
        self.assertEqual(
            (revised["alert"], revised["entry"], revised["rev"], revised["amount"]),
            (False, 2, 3, 271720),
        )
        with self.assertRaises(ValueError):
            self.act("dismiss", tray.receipt(card))
        receipt = tray.receipt(revised)
        for _ in range(2):
            self.assertEqual(self.act("dismiss", receipt), {"status": "hidden"})
        self.assertEqual(self.act("check", quote(back)), {"status": "hidden"})
        # No check during the intervening expensive revision.
        new = self.act("check", quote(again))
        self.assertEqual((new["entry"], new["amount"], new["alert"]), (6, LOW, True))
        with self.assertRaises(ValueError):
            self.act("dismiss", receipt)
        self.assertEqual(self.act("check", quote(again)), new | {"alert": False})

    def test_missing_peak_after_unvisited_interval_holds(self):
        high, _, lower, _, again = history(HIGH, LOW, 271720, HIGH, LOW, depth=1)
        self.enroll(high)
        self.assertEqual(self.act("check", quote(lower)), {"status": "hold"})
        current = self.act("check", quote(again))
        self.assertEqual((current["entry"], current["alert"]), (5, True))

    def test_renewed_cart_replaces_expiry_and_receipt(self):
        high, low = history(HIGH, LOW)
        self.enroll(high)
        card = self.act("check", quote(low))
        receipt = tray.receipt(card)
        until = card["until"]
        with self.assertRaises(ValueError):
            self.act("dismiss", receipt, until)
        with self.assertRaises(ValueError):
            self.act("check", quote(low), until)
        new = self.act("check", quote(low, until), until)
        self.assertEqual(new, card | {"alert": False, "until": until + 60000})
        with self.assertRaises(ValueError):
            self.act("dismiss", receipt, until)
        self.assertEqual(
            self.act("dismiss", tray.receipt(new), new["until"] - 1),
            {"status": "hidden"},
        )
        self.assertEqual(
            self.act("check", quote(low, new["until"]), new["until"]),
            {"status": "hidden"},
        )

    def test_expired_during_save_has_no_card_or_second_banner(self):
        high, low = history(HIGH, LOW)
        self.enroll(high)
        q = quote(low)
        cutoff = q["quote"]["until"]
        clock = iter([cutoff - 1, cutoff])
        self.assertEqual(
            tray.apply(self.path, "check", q, clock=clock.__next__),
            {"status": "expired"},
        )
        new = self.act("check", quote(low, cutoff), cutoff)
        self.assertEqual((new["status"], new["alert"]), ("card", False))

    def test_only_matching_basket_and_latest_quote_can_update(self):
        high, low, lower = history(HIGH, LOW, 271720)
        self.enroll(high)
        for event in (
            quote(low, first="C"),
            quote(low, shop="Other"),
            quote(low, series="Local2"),
            quote(low, amount=271720),
        ):
            with self.assertRaises(ValueError):
                self.act("check", event)
        card = self.act("check", quote(lower))
        self.assertEqual((card["entry"], card["rev"], card["alert"]), (2, 3, True))
        with self.assertRaises(ValueError):
            self.act("check", quote(low, START + 10))
        self.assertEqual(self.act("dismiss", tray.receipt(card)), {"status": "hidden"})

    def race(self, jobs):
        barrier = Barrier(len(jobs), timeout=5)

        def run(args):
            barrier.wait()
            return self.act(*args)

        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            return list(pool.map(run, jobs))

    def test_simultaneous_readers_and_close(self):
        high, low = history(HIGH, LOW)
        self.enroll(high)
        views = self.race([("check", quote(low))] * 8)
        self.assertEqual(sum(v["alert"] for v in views), 1)
        self.assertTrue(all(v["status"] == "card" and v["entry"] == 2 for v in views))
        receipt = tray.receipt(views[0])
        self.assertEqual(
            self.race([("dismiss", receipt)] * 4), [{"status": "hidden"}] * 4
        )
        self.assertEqual(
            self.race([("check", quote(low))] * 4), [{"status": "hidden"}] * 4
        )

    def test_retirement_blocks_waiting_reader(self):
        high, low = history(HIGH, LOW)
        self.enroll(high)
        card = self.act("check", quote(low))
        locked = Event()
        release = Event()

        def mark(stage):
            if stage == "staged":
                locked.set()
                self.assertTrue(release.wait(5))

        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(self.act, "retire", mark=mark)
            try:
                self.assertTrue(locked.wait(5))
                reader = pool.submit(self.act, "check", quote(low))
            finally:
                release.set()
            self.assertEqual(writer.result(), {"status": "retired"})
            self.assertEqual(reader.result(), {"status": "retired"})
        for op, event in (
            ("dismiss", tray.receipt(card)),
            ("retire", {}),
            ("status", {}),
            ("check", quote(low)),
        ):
            self.assertEqual(self.act(op, event), {"status": "retired"})
        with self.assertRaises(FileExistsError):
            self.act("enroll", registration(high))

    def test_interrupted_close_is_durable_only_after_commit(self):
        high, low = history(HIGH, LOW)
        self.enroll(high)
        card = self.act("check", quote(low))
        for cut, status in [("staged", "card"), ("saved", "hidden")]:

            def stop(stage, cut=cut):
                if stage == cut:
                    raise InterruptedError

            with self.assertRaises(InterruptedError):
                self.act("dismiss", tray.receipt(card), mark=stop)
            self.assertEqual(self.act("check", quote(low))["status"], status)

    def test_retirement_after_check_commit_can_overtake_its_response(self):
        """The frozen API serializes writes, but the caller must guard rendering."""
        high, low = history(HIGH, LOW)
        self.enroll(high)
        order = []

        def intervene(stage):
            if stage == "saved":
                order.append(self.act("retire")["status"])

        late = self.act("check", quote(low), mark=intervene)
        order.append(late["status"])
        self.assertEqual(order, ["retired", "card"])
        self.assertEqual((late["amount"], late["alert"]), (LOW, True))
        self.assertEqual(self.act("status"), {"status": "retired"})
        self.assertEqual(self.act("check", quote(low)), {"status": "retired"})

    def test_simultaneous_enrollment_publishes_one_file(self):
        high, low = history(HIGH, LOW)
        barrier = Barrier(2, timeout=5)

        def register_once(cap):
            barrier.wait()
            try:
                self.enroll(high, cap)
            except FileExistsError:
                return None
            return cap

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(register_once, [LOW, LOW - 1]))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        expected = "card" if LOW in results else "high"
        self.assertEqual(self.act("check", quote(low))["status"], expected)

    def test_still_live_receipt_cannot_close_a_new_confirmation(self):
        high, low = history(HIGH, LOW)
        self.enroll(high)
        prior = self.act("check", quote(low))
        renewed = self.act("check", quote(low, START + 50))
        self.assertEqual(renewed, prior | {"until": START + 60050, "alert": False})
        with self.assertRaises(ValueError):
            self.act("dismiss", tray.receipt(prior))
        self.assertEqual(
            self.act("dismiss", tray.receipt(renewed)), {"status": "hidden"}
        )
