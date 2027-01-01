"""Reproduce withdrawal and clock faults, and grade both host traces offline."""

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from optional import catch_renew_roster as audit
from optional import catch_renew_roster_kit as kit
from tests.test_catch_renew_roster_device import (
    DeviceFixture,
    T,
    checked,
    device,
    line,
    rpc,
)
from tools import offerwatch_renew_cartchecks as guarded


def load(name):
    spec = importlib.util.spec_from_file_location(name, audit.EXAMPLES / (name + ".py"))
    src = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(src)
    return src


class Overlap(DeviceFixture):
    def ready(self):
        self.enroll()
        self.both()
        self.assertEqual(self.read(), checked("A", "B"))

    def withdraw(self, cls):
        self.ready()
        session = cls(self.db, self.sheet)
        before = session.stamps
        i = 0

        def both():
            nonlocal i
            i += 1
            if i == 2:
                device.revoke(self.db, "A")
            return before()

        with patch.object(session, "stamps", both):
            data = json.loads(session.read())
        self.assertEqual(json.loads(session.read()), checked("B"))
        return data

    def test_baseline_withdrawal(self):
        self.assertEqual(self.withdraw(device.Session), checked("A", "B"))

    def test_checked_withdrawal(self):
        self.assertEqual(self.withdraw(guarded.Session), checked("B"))

    def test_revoke_on_last_sample_never_returns_old_row(self):
        self.ready()
        session = guarded.Session(self.db, self.sheet)
        before = session.stamps

        def change():
            if session.stamp is not None:
                device.revoke(self.db, "A")
            return before()

        with patch.object(session, "stamps", change):
            error = rpc(session, "resources/read", uri=device.URI)
        self.assertEqual(error["error"]["code"], -32603)
        self.assertIsNone(session.text)
        self.assertEqual(json.loads(session.read()), checked("B"))

    def test_old_clock_without_recheck(self):
        self.ready()
        self.clock.side_effect = [T, T - 1000]
        self.assertEqual(self.read(), checked("A", "B"))

    def test_new_clock_during_read(self):
        self.ready()
        session = guarded.Session(self.db, self.sheet)
        for n in range(1, 4):
            self.clock.side_effect = [T] * n + [T - 1000] * (4 - n)
            with self.assertRaises(ValueError):
                session.read()
        self.clock.side_effect = None
        self.assertEqual(json.loads(session.read()), checked("A", "B"))

    def test_invalidate_snapshot_on_replacement_and_read_failure(self):
        self.ready()
        session = guarded.Session(self.db, self.sheet)
        with patch.object(device, "parse", wraps=device.parse) as parse:
            self.assertEqual(json.loads(session.read()), checked("A", "B"))
            device.revoke(self.db, "A")
            self.assertEqual(json.loads(session.read()), checked("B"))
            self.assertEqual(parse.call_count, 1)
            self.publish(line("A", 3), line("B", 4, fee=4001, observed=T + 1))
            self.clock.return_value = T + 1
            self.assertFalse(json.loads(session.read())["items"])
            self.assertEqual(parse.call_count, 2)
            self.sheet.unlink()
            with self.assertRaises(ValueError):
                session.read()
            self.assertIsNone(session.snapshot)

    def test_guarded_equivalence_and_revocation_wake(self):
        self.enroll()
        session = guarded.Session(self.db, self.sheet)
        self.assertIn(
            "method",
            rpc(
                session,
                "subscriptions/listen",
                notifications={"resourceSubscriptions": [device.URI]},
            ),
        )
        self.both()
        self.assertEqual(len(session.updates()), 1)
        self.assertEqual(json.loads(session.read()), checked("A", "B"))
        self.assertFalse(session.updates())
        device.revoke(self.db, "B")
        self.assertEqual(len(session.updates()), 1)
        self.assertEqual(json.loads(session.read()), checked("A"))
        self.clock.return_value = T + 29001
        self.assertTrue(session.updates())
        self.assertFalse(json.loads(session.read())["items"])

    def test_restart_and_cache(self):
        self.ready()
        monitor = load("watch")
        with patch.object(device, "stable", wraps=device.stable) as reads:
            for _ in range(2):
                instance = monitor.observer(device, self.db, self.sheet)
                self.assertTrue(instance.updates())
                self.assertFalse(instance.updates())
            self.assertEqual(reads.call_count, 2)
            device.revoke(self.db, "A")
            self.assertTrue(instance.updates())
            self.assertEqual(reads.call_count, 2)
            self.assertEqual(json.loads(instance.text), checked("B")["items"])


class Study(unittest.TestCase):
    def test_one_retry(self):
        host = load("relay").Retry()
        self.assertEqual(host.advance(0, True, set()), 1)
        self.assertIsNone(host.advance(0.149, False, set()))
        self.assertEqual(host.advance(0.151, False, {0}), 1)
        self.assertIsNone(host.advance(0.31, False, set()))
        self.assertEqual(host.advance(0.4, True, set()), 2)
        self.assertIsNone(host.advance(0.55, False, {2}))

    def test_old_ack_is_ignored_when_new_state_arrives(self):
        host = load("relay").Retry()
        self.assertEqual(host.advance(0, True, set()), 1)
        self.assertEqual(host.advance(0.1, True, {1, 2}), 2)
        self.assertEqual(host.advance(0.251, False, {1}), 2)

    def test_monitor_and_example_from_unpacked_zip(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(kit.APP.name), kit.guarded())
            z.extractall(directory)
            cmd = [sys.executable, "-I", "-B", "-S"]
            for app in [["try.py"], [kit.APP.name, "demo"]]:
                data = json.loads(
                    subprocess.check_output([*cmd, *app], cwd=directory, timeout=12)
                )
                self.assertEqual(data["orders"], 0)
                self.assertEqual(data["alerts"], 0)
                if len(app) == 1:
                    self.assertEqual(
                        [x["check"] for x in data["steps"]], [[], ["Mug"], []]
                    )
            self.assertEqual(kit.PAGE.read_bytes(), kit.screen())

    def test_all_trials(self):
        stats = audit.summary()
        self.assertEqual(stats["host"], {"current": 24, "history": 32, "observed": 32})
        self.assertEqual(
            [stats["retry"][a]["hits"] for a in ("loss", "signal", "tight")],
            [8, 12, 12],
        )

    def test_changed_evidence_rejected(self):
        d = audit.read("host")
        d["resume"]["current"]["ids"].append("R0003")
        with self.assertRaises(ValueError):
            audit.check_host(d)
        d = audit.read("sdk")
        d["tests"][0]["arms"][2]["held"][-1] = []
        with self.assertRaises(ValueError):
            audit.check_sdk(d)
        d = audit.read("retry")
        sample = next(x for x in d["tests"][0]["samples"]["signal"] if x[2])
        sample[2][0][2] += 1
        with self.assertRaises(ValueError):
            audit.timed(d, True)
