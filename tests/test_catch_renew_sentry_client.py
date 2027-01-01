"""Local host and bundled seller integration. Only synthetic carts and observations."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_sentry_app as bundle
from tools import offerwatch_renew_sentry_app as example
from tools import offerwatch_renew_sentry_client as host

URI = "offerwatch://local/delivered-price"
pocket, show = host.w, host.show


class BundledHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = bundle.package()

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app = self.home / "local test.pyz"
        self.app.write_bytes(self.archive)
        self.at = pocket.now()
        self.key, self.file, self.db = example.example(self.home, "04524", self.at)
        self.old = self.file.read_text(encoding="ascii")
        self.grant = show.claim(self.db, 6500)
        self.assertEqual(self.grant["status"], "claimed")

    def invoke(self, *args, requests=()):
        child = subprocess.run(
            [sys.executable, "-I", "-B", "-S", str(self.app), *args],
            text=True,
            input="".join(json.dumps(q) + "\n" for q in requests),
            capture_output=True,
            check=True,
            cwd=self.home,
            timeout=6,
        )
        self.assertEqual(child.stderr, "")
        return [json.loads(line) for line in child.stdout.splitlines()]

    def connect(self):
        source = self.enterContext(host.Source(self.app, self.file))
        guard = host.Guard(self.db, self.grant, source)
        self.assertTrue(guard.check())
        self.assertEqual((source.reads, source.notifications), (1, 0))
        return source, guard

    def publish(self, revision=4, unit=96000, fee=4000, available=True, ttl=15000):
        row = [
            revision,
            self.at - 100 + revision,
            unit,
            fee,
            available,
            self.at + ttl,
        ]
        example.publish(self.file, self.key, row)

    def assert_retired(self):
        self.assertFalse(show.check(self.db, self.grant))
        self.assertEqual(pocket.inbox(self.db), pocket.EMPTY)
        self.assertEqual(show.receipt(self.db, self.grant["event"]), pocket.EMPTY)
        with pocket.local(self.db, readonly=True) as state:
            self.assertTrue(state["active"])
            self.assertEqual(state["anchor"], 1)
            self.assertIsNone(state["pending"])
            self.assertNotIn("display", state)

    def observation(self):
        return {
            "owner": self.grant["owner"],
            "event": self.grant["event"],
            "card": {
                "revision": 3,
                "sku": "CL-101",
                "currency": "KRW",
                "total": 100000,
            },
            "times": list(range(self.at, self.at + 1001, 100)),
        }

    def test_zipapp_demo_without_project_import_path(self):
        (result,) = self.invoke("demo")
        self.assertEqual(
            result,
            {
                "alerts": 0,
                "orders": 0,
                "cart": "simulated",
                "demo": [
                    {
                        "zone": "63122",
                        "at_claim": 100000,
                        "new_total": 100001,
                        "action": "cancel",
                        "updates": 1,
                        "reads": 2,
                    },
                    {
                        "zone": "04524",
                        "at_claim": 100000,
                        "new_total": 100000,
                        "action": "keep",
                        "updates": 1,
                        "reads": 2,
                    },
                ],
            },
        )

    def test_price_increase_survives_runner_restart_and_stale_resubmission(self):
        source, guard = self.connect()
        self.publish(fee=4001)
        self.assertFalse(guard.check(wait_ms=1800))
        self.assertEqual(
            (source.notifications, source.reads, guard.reason), (1, 2, "terms")
        )
        self.assert_retired()
        with pocket.local(self.db, readonly=True) as state:
            self.assertEqual(state["min_revision"], 4)
        old = {"op": "visit", "docs": [{"format": "csv", "body": self.old}]}
        read = {"op": "read"}
        self.assertEqual(
            self.invoke("runner", "listen", str(self.db), requests=[old, read]),
            [{"status": "hold"}, {"status": "empty"}],
        )
        self.assert_retired()
        self.publish(5)
        new = {
            "op": "visit",
            "docs": [{"format": "csv", "body": self.file.read_text()}],
        }
        pending, inbox = self.invoke(
            "runner", "listen", str(self.db), requests=[new, read]
        )
        self.assertEqual(
            (pending["status"], pending["revision"], inbox), ("ask", 5, pocket.EMPTY)
        )
        self.assertFalse(guard.check(refresh=True))

    def test_no_notice_leaves_stale_card_until_mandatory_final_read(self):
        source, guard = self.connect()
        # Deliberately remove the subscription. This models a missed notification.
        self.assertEqual(source.call("resources/unsubscribe", {"uri": URI}), {})
        self.publish(available=False)
        self.assertTrue(guard.check())
        self.assertEqual(source.reads, 1)
        self.assertEqual(guard.finish(self.observation()), {"status": "stale"})
        self.assertEqual(
            (source.notifications, source.reads, guard.reason), (0, 2, "terms")
        )
        self.assert_retired()

    def test_same_total_with_changed_price_and_fee_invalidates(self):
        _, guard = self.connect()
        self.publish(unit=95999, fee=4001)
        self.assertFalse(guard.check(refresh=True))
        self.assertEqual(guard.reason, "terms")
        self.assert_retired()

    def test_same_terms_keep_original_revision_and_confirm_only_once(self):
        source, guard = self.connect()
        self.publish()
        self.assertTrue(guard.check(wait_ms=1800))
        self.assertEqual((source.reads, guard.gate.current[0]), (2, 4))
        with pocket.local(self.db, readonly=True) as d:
            slot = d["display"]
        observation = self.observation()
        observation["times"] = [slot["started"] + i for i in range(0, 1001, 100)]
        with (
            patch.object(pocket, "now", return_value=slot["started"] + 1020),
            patch.object(show, "monotonic", return_value=slot["tick"] + 1020),
        ):
            receipt = guard.finish(observation)
            self.assertEqual(guard.finish(observation), {"status": "stale"})
        self.assertEqual(
            (receipt["status"], receipt["revision"], source.reads), ("confirmed", 3, 3)
        )
        self.assertEqual(show.receipt(self.db, self.grant["event"]), receipt)

    def test_deletion_causes_stop_even_on_recovery(self):
        source, guard = self.connect()
        self.file.unlink()
        self.assertFalse(guard.check(wait_ms=1800))
        self.assertEqual((source.notifications, guard.reason), (1, "unavailable"))
        self.assert_retired()
        self.publish()
        self.assertFalse(guard.check(refresh=True))
        self.assertEqual(source.read()["price"][0], 4)
        self.assert_retired()

    def test_lost_subprocess_invalidates_without_display_confirmation(self):
        source, guard = self.connect()
        source.child.stdin.close()
        self.assertEqual(source.child.wait(timeout=2), 0)
        self.assertFalse(guard.check())
        self.assertEqual(guard.reason, "unavailable")
        self.assert_retired()

    def test_missing_private_ledger_signals_cleanup_failure(self):
        _, guard = self.connect()
        self.db.rename(self.home / "detached.db")
        self.assertFalse(guard.check())
        self.assertTrue(guard.cleanup_failed)
        self.assertEqual(guard.finish(self.observation()), {"status": "stale"})
        self.assertFalse(self.db.exists())

    def remember_shorter_deadline(self):
        self.publish(ttl=4500)
        # The checking host and its MCP subprocess both end before we reopen.
        program = """
import sys, json
app, csv, ledger = sys.argv[1:]
sys.path.insert(0, app)
from tools.offerwatch_renew_sentry_client import Guard, Source
with Source(app, csv) as source:
    gate = Guard(ledger, json.load(sys.stdin), source)
    print(json.dumps([gate.check(), gate.gate.current[0], gate.gate.expires]))
"""
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "-c",
                program,
                self.app,
                self.file,
                self.db,
            ],
            input=json.dumps(self.grant),
            cwd=self.home,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        self.assertEqual(json.loads(result.stdout), [True, 4, self.at + 4500])

    def test_restart_both_processes_rejects_same_amount_older_revision(self):
        self.remember_shorter_deadline()
        self.file.write_text(self.old, encoding="ascii")
        with host.Source(self.app, self.file) as source:
            guard = host.Guard(self.db, self.grant, source)
            self.assertFalse(guard.check())
            self.assertFalse(guard.cleanup_failed)
        self.assert_retired()

    def test_restart_keeps_shortest_deadline_even_on_newer_same_terms(self):
        self.remember_shorter_deadline()
        self.publish(5)
        _, guard = self.connect()
        limit = self.at + 4500
        self.assertEqual(guard.gate.expires, limit)
        with pocket.local(self.db, readonly=True) as d:
            slot = d["display"]
        for now, expected in ((limit - 1, True), (limit, False)):
            with (
                patch.object(pocket, "now", return_value=now),
                patch.object(
                    show, "monotonic", return_value=slot["tick"] + now - slot["started"]
                ),
            ):
                self.assertEqual(guard.check(refresh=True), expected)
        self.assert_retired()

    def test_resource_restart_does_not_reset_running_guard(self):
        with host.Source(self.app, self.file) as source:
            guard = host.Guard(self.db, self.grant, source)
            self.assertTrue(guard.check())
            self.publish()
            self.assertTrue(guard.check(refresh=True))
        self.file.write_text(self.old, encoding="ascii")
        with source:
            self.assertFalse(guard.check(refresh=True))
            self.assertEqual(guard.reason, "unknown")
        self.assert_retired()

    def test_faulty_observer_cannot_acknowledge_another_grant(self):
        _, guard = self.connect()
        wrong = self.observation() | {"owner": "other"}
        self.assertEqual(guard.finish(wrong), {"status": "mismatch"})
        self.assert_retired()
