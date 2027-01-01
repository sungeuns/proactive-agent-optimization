"""Deliver from measured WooCommerce histories using local devices and a fake renderer."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from optional import lantern_latch_return as prev
from optional import lantern_latch_return_trial as trial
from tools import lantern_latch_continue as follow
from tools import lantern_latch_receipt as receipt

ARM = "json_history"


def granted():
    return True


def message(row):
    proof = row["issued"][1]
    steps = row["steps"]
    first = steps[0]["full"][1][0]["seq"]
    notice = steps[row["lookup"][ARM] - first]["notice"][1]
    head = prev.seller.head(steps[-1]["full"][1][0])
    return notice, {"take_once": True, "head": head, "proof": proof}


def sync(path, steps):
    head = steps[-1]["full"][1][0]
    return follow.handle(
        path, "sync", {"expected": head["seq"]}, prev.payload(steps)[ARM]
    )


class DeviceReceipt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = {row["case"]: row for row in trial.read()["rows"]}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = self.enterContext(patch.object(receipt.f, "now"))
        self.emit = Mock(return_value=True)

    def prepare(self, name="first", suffix=""):
        row = self.rows[name]
        steps = row["steps"]
        self.path = self.root / f"{name}{suffix}.db"
        self.now.return_value = row["issued"][2]
        self.notice, self.request = deepcopy(message(row))
        first = steps[0]["full"][1][0]["seq"]
        follow.handle(
            self.path, "init", prev.settings(ARM, first), prev.payload(steps[:1])[ARM]
        )
        self.assertIsNotNone(sync(self.path, steps)["pending"])

    def deliver(self, allowed=granted):
        return receipt.deliver(
            self.path, self.notice, self.request, self.emit, allowed=allowed
        )

    def preview(self, allowed=granted):
        return receipt.preview(self.path, self.notice, self.request, allowed=allowed)

    def test_previews_leave_work_pending_and_replay_never_emits_twice(self):
        self.prepare()
        info = {"origin": 2, "through": 2}
        proof = self.request["proof"]
        card = info | {
            "sku": "LOC01",
            "sample_krw": 99000,
            "use_before_ms": proof["expires"],
            "start_before_ms": proof["checked"] + 350,
        }
        for _ in range(2):
            self.assertEqual(self.preview(), (card, info | {"status": "ready"}))
        self.assertIsNotNone(sync(self.path, self.rows["first"]["steps"])["pending"])
        for _ in range(2):
            self.assertEqual(self.deliver(), info | {"status": "accepted"})
        self.assertIsNone(sync(self.path, self.rows["first"]["steps"])["pending"])
        self.emit.assert_called_once_with(card)

    def test_unconfirmed_render_is_never_retried_even_after_renderer_failure(self):
        for i, outcome in enumerate(
            (False, None, 1, "yes", RuntimeError("lost response"))
        ):
            with self.subTest(outcome=outcome):
                self.prepare(suffix=str(i))
                self.emit = Mock(return_value=outcome)
                if isinstance(outcome, Exception):
                    self.emit.side_effect = outcome
                    with self.assertRaisesRegex(RuntimeError, "lost response"):
                        self.deliver()
                else:
                    self.assertEqual(self.deliver()["status"], "uncertain")
                self.emit.side_effect = None
                self.emit.return_value = True
                self.assertEqual(
                    self.deliver(), {"status": "uncertain", "origin": 2, "through": 2}
                )
                self.emit.assert_called_once()
                self.assertIsNone(
                    sync(self.path, self.rows["first"]["steps"])["pending"]
                )

    def test_withdrawal_overrides_pending_and_previous_receipts(self):
        for i, prior in enumerate((None, True, False)):
            with self.subTest(prior=prior):
                self.prepare(suffix=str(i))
                self.emit = Mock(return_value=prior)
                if prior is not None:
                    self.deliver()
                follow.handle(self.path, "withdraw", {})
                self.assertEqual(self.preview()[1]["status"], "withdrawn")
                self.assertEqual(self.deliver()["status"], "withdrawn")
                self.assertEqual(self.emit.call_count, int(prior is not None))

    def test_no_pending_after_independent_ack(self):
        self.prepare()
        follow.handle(self.path, "ack", {"through": 2})
        self.assertEqual(self.preview()[1]["status"], "empty")
        self.assertEqual(self.deliver()["status"], "empty")
        self.emit.assert_not_called()

    def test_receipt_replay_is_bound_to_the_episode_and_device_revision(self):
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                self.prepare(suffix=str(accepted))
                self.emit = Mock(return_value=accepted)
                saved = self.deliver()
                for section, key, bad in (
                    ("head", "sku", "Other"),
                    ("head", "seq", 3),
                    ("proof", "origin", 1),
                    ("proof", "prices", []),
                ):
                    self.request = deepcopy(message(self.rows["first"])[1])
                    self.request[section][key] = bad
                    with self.assertRaises(ValueError):
                        self.deliver()
                self.notice, self.request = message(self.rows["first"])
                self.assertEqual(self.preview(), (None, saved))
                # The subsequent out-of-budget revision has no receipt.
                steps = self.rows["first"]["steps"] + self.rows["deeper"]["steps"][:1]
                self.assertIsNone(sync(self.path, steps)["pending"])
                empty = {"status": "empty", "origin": None, "through": 3}
                self.assertEqual(self.preview(), (None, empty))
                self.assertEqual(self.deliver(), empty)
                self.emit.assert_called_once()

    def test_exact_freshness_and_proof_boundaries_are_exclusive(self):
        for duration, status in ((120, "expired"), (350, "stale")):
            with self.subTest(duration=duration):
                self.prepare(suffix=str(duration))
                proof = self.request["proof"]
                deadline = proof["checked"] + duration
                if duration < 350:
                    proof["expires"] = deadline
                self.now.return_value = deadline - 1
                self.assertEqual(self.preview()[0]["start_before_ms"], deadline)
                self.now.return_value = deadline
                self.assertEqual(self.preview()[1]["status"], status)
                self.assertEqual(self.deliver()["status"], status)
                self.emit.assert_not_called()
                self.assertIsNotNone(
                    sync(self.path, self.rows["first"]["steps"])["pending"]
                )

    def test_fresh_proof_recovers_work_after_stale_clock_or_check(self):
        self.prepare()
        proof = self.request["proof"]
        for offset in (-1, 350):
            self.now.return_value = proof["checked"] + offset
            self.assertEqual(self.deliver()["status"], "stale")
        self.emit.assert_not_called()
        proof["checked"] = self.now.return_value
        self.assertEqual(self.deliver()["status"], "accepted")
        self.emit.assert_called_once()

    def test_permission_or_time_lost_after_reservation_leaves_uncertain_receipt(self):
        for i, permission in enumerate((False, True)):
            with self.subTest(permission=permission):
                self.prepare(suffix=str(i))
                allowed = Mock(side_effect=[True, permission])
                if permission:
                    self.now.side_effect = [
                        self.now.return_value,
                        self.request["proof"]["checked"] + 350,
                    ]
                self.assertEqual(self.deliver(allowed)["status"], "uncertain")
                self.now.side_effect = None
                self.assertEqual(self.deliver()["status"], "uncertain")
                self.emit.assert_not_called()

    def test_withdrawal_or_new_head_between_commits_blocks_old_renderer(self):
        original = receipt.locked
        newer = self.rows["deeper"]
        steps = self.rows["first"]["steps"] + newer["steps"]

        for status in ("withdrawn", "superseded"):
            with self.subTest(status=status):
                self.prepare(suffix=status)

                # Interleave a real on-disk update immediately after the claim commits.
                @contextmanager
                def interleave(path, action=status):
                    with original(path) as state:
                        before_claim = "receipt" not in state
                        yield state
                    if before_claim and "receipt" in state:
                        if action == "withdrawn":
                            follow.handle(path, "withdraw", {})
                        else:
                            sync(path, steps)

                with patch.object(receipt, "locked", interleave):
                    self.assertEqual(self.deliver()["status"], status)
                self.emit.assert_not_called()
                if status == "superseded":
                    self.notice, self.request = message(newer)
                    self.now.return_value = newer["issued"][2]
                    self.assertEqual(self.deliver()["status"], "accepted")
                    self.emit.assert_called_once()

    def test_explicit_consent_required_and_denial_does_not_consume(self):
        self.prepare()
        for answer in (False, None, 1, "yes"):
            with self.subTest(answer=answer):
                allowed = Mock(return_value=answer)
                self.assertEqual(self.preview(allowed)[1]["status"], "denied")
                self.assertEqual(self.deliver(allowed)["status"], "denied")
                self.emit.assert_not_called()
        self.assertEqual(self.deliver()["status"], "accepted")

    def test_invalid_identity_proof_or_origin_preserves_the_real_alert(self):
        self.prepare()
        for key, value in (
            (("take_once",), 1),
            (("head", "sku"), "Other"),
            (("proof", "item"), 11),
            (("proof", "origin"), 1),
            (("proof", "profile"), "unknown"),
            (("proof", "prices"), []),
            (("proof", "prices", 0, 3), 98000),
            (("proof", "expires"), self.notice["expires"] + 1),
        ):
            self.request = deepcopy(message(self.rows["first"])[1])
            node = self.request
            for k in key[:-1]:
                node = node[k]
            node[key[-1]] = value
            for op in (self.preview, self.deliver):
                with (
                    self.subTest(key=key, op=op.__name__),
                    self.assertRaises(ValueError),
                ):
                    op()
        self.emit.assert_not_called()
        self.notice, self.request = message(self.rows["first"])
        self.assertEqual(self.deliver()["status"], "accepted")

    def test_recheck_uses_price_at_head_and_most_recent_entry(self):
        for name, origin, through, total in (
            ("up_after", 14, 15, 100000),
            ("down_after", 18, 19, 99000),
            ("second", 36, 36, 98000),
        ):
            with self.subTest(name=name):
                self.prepare(name)
                self.assertEqual(
                    self.deliver(),
                    {"status": "accepted", "origin": origin, "through": through},
                )
                self.assertEqual(self.emit.call_args.args[0]["sample_krw"], total)

    def test_same_total_reentry_survives_stale_or_processed_alert(self):
        # The two contiguous measured rows form a single price path
        # 102000 -> 99000 -> 102000 -> 100000 -> 99000 on one device.
        for i, first in enumerate((None, True, False)):
            with self.subTest(first=first):
                self.prepare(suffix=str(i))
                self.emit = Mock(return_value=first)
                if first is not None:
                    self.deliver()
                newer = self.rows["deeper"]
                steps = self.rows["first"]["steps"] + newer["steps"]
                pending = sync(self.path, steps)["pending"]
                self.assertEqual((pending["origin"], pending["total"]), (4, 99000))
                if first is None:
                    with self.assertRaises(ValueError):
                        self.deliver()
                self.notice, self.request = message(newer)
                self.now.return_value = newer["issued"][2]
                self.emit.return_value = True
                for _ in range(2):
                    self.assertEqual(
                        self.deliver(),
                        {"status": "accepted", "origin": 4, "through": 5},
                    )
                self.assertEqual(self.emit.call_count, 1 + int(first is not None))

    def test_concurrent_contenders_share_one_renderer_call(self):
        self.prepare()
        barrier = Barrier(12, timeout=5)

        def compete(_):
            barrier.wait()
            return self.deliver()["status"]

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(compete, range(12)))
        self.assertIn("accepted", results)
        self.assertLessEqual(set(results), {"accepted", "uncertain"})
        self.assertEqual(self.deliver()["status"], "accepted")
        self.emit.assert_called_once()
