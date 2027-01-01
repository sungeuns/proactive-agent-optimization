"""Adversarial timing, interrupted listings and local path checks for Scout."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from optional import catch_scout_trial as trial
from optional.catch_kit import scout_app
from tools import offerwatch_catch_scout as scout

wake = scout.wake
device = wake.device


def catalog(*prices):
    tables = []
    lines = []
    for t, price in enumerate(prices, 100):
        prices_at_t = {"PEN": 750}
        if price is not None:
            prices_at_t["BOOK"] = price
        tables.append([t, prices_at_t])
        lines.append(wake.ring.pages.publish("Store", tables[-2:]))
    return b"\n".join(lines) + b"\n"


class Clock:
    def __init__(self):
        self.at = 101.980

    def monotonic(self):
        return self.at

    def millis(self):
        return round(1000 * self.at)

    def sleep(self, delay):
        if delay < 0 or delay > 2:
            raise AssertionError("unexpected wait")
        self.at += delay


class Scout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.public = self.root / "public.jsonl"
        self.first = self.root / "a.db"
        self.second = self.root / "b.db"
        user = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 500}
        for db in [self.first, self.second]:
            device.handle(db, ["arm", 99900], user)
        self.guard = scout.Guard("Store", self.public)
        self.publish(120000)

    def replace(self, body):
        new = self.root / "staged"
        new.write_bytes(body)
        new.replace(self.public)

    def publish(self, *prices):
        self.replace(catalog(*prices))

    def state(self, db):
        with closing(sqlite3.connect(db)) as conn:
            return json.loads(conn.execute("SELECT state FROM device").fetchone()[0])

    def read(self, at):
        _, end, body = self.guard.pair(scout.now() + 3)
        snap = wake.Snapshot("Store", end, body)
        return wake.consume(self.first, snap, lambda: at)["status"]

    def test_replacement_with_identical_bytes_causes_no_new_decision(self):
        card, _, _ = self.guard.pair(scout.now() + 2)
        self.publish(120000)
        self.guard.due = scout.now()
        self.assertTrue(self.guard.wait(scout.now() + 1))
        self.assertIsNone(self.guard.pair(scout.now() + 1, card))
        self.assertEqual(self.guard.stats["changes"], 1)

    def test_race_before_final_stat_does_not_acknowledge_wrong_file(self):
        self.assertEqual(self.read(100040), "waiting")
        previous = self.guard.seen
        self.publish(120000, 99000)
        load = scout.source.load

        def race(path):
            observed = load(path)
            old = path.stat()
            self.publish(120000, 98000)
            # Same path, size and mtime. Atomic replacement still matters.
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
            return observed

        with (
            patch.object(scout.source, "load", race),
            self.assertRaises(scout.wire.Refresh),
        ):
            self.guard.pair(scout.now() + 3)
        self.assertEqual(self.guard.seen, previous)
        self.assertIsNone(self.state(self.first)["active"]["claimed"])
        self.assertEqual(self.read(101060), "fetch")
        self.assertEqual(self.state(self.first)["active"]["board"]["BOOK"], 98000)

    def test_notice_during_no_change_response_still_forces_refresh(self):
        card, _, _ = self.guard.pair(scout.now() + 3)

        class Client:
            series = "Store"

            def pair(_, until, previous):
                self.assertEqual(previous, card)
                self.publish(120000, 99000)

        guard = scout.Guard("Store", self.public, Client())
        with self.assertRaises(scout.wire.Refresh):
            guard.pair(scout.now() + 3, card)
        self.assertIsNone(guard.seen)

    def test_late_read_does_not_advance_guard(self):
        with self.assertRaises(TimeoutError):
            self.guard.pair(scout.now() - 1)
        self.assertIsNone(self.guard.seen)
        with self.assertRaises(ValueError):
            scout.Guard("Other", self.public, self.guard)

    def test_half_written_and_gapped_history_do_not_claim_on_recovery(self):
        self.assertEqual(self.read(100080), "waiting")
        old = self.state(self.first)
        body = catalog(120000, None, 99000)
        first, _, last = body.splitlines(keepends=True)
        for bad in [b"", body[:-1], first + last, body.replace(b'"Store"', b'"Other"')]:
            self.replace(bad)
            with self.assertRaises(ValueError):
                self.read(102020)
            self.assertEqual(self.state(self.first), old)
        self.public.unlink()
        with self.assertRaises(FileNotFoundError):
            self.read(102025)
        self.assertEqual(self.state(self.first), old)
        self.replace(body)
        self.assertEqual(self.read(102030), "waiting")
        self.publish(120000, None, 99000, 120000, 100000)
        self.assertEqual(self.read(104030), "fetch")

    def test_missing_initial_sku_appears_during_disconnect(self):
        self.publish(None)
        self.assertEqual(self.read(100060), "waiting")
        self.publish(None, 119000, 99000)
        self.assertEqual(self.read(102060), "fetch")
        self.assertEqual(self.read(102061), "claimed")

    def test_missing_initial_listing_does_not_backdate_consent(self):
        self.publish(None, 119000, 99000)
        _, end, body = self.guard.pair(scout.now() + 3)
        snap = wake.Snapshot("Store", end, body)
        user = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 500}
        # The first appearance and the enrollment are in the same second.
        # The device cannot prove the observed high followed consent.
        db = self.root / "later.db"
        device.handle(db, ["arm", 101200], user)
        result = wake.consume(db, snap, lambda: 102060)
        self.assertEqual(result, device.view("waiting"))
        self.assertIsNone(self.state(db)["active"]["claimed"])

    def test_future_catalog_never_advances_or_consumes_a_watch(self):
        self.assertEqual(self.read(100060), "waiting")
        old = self.state(self.first)
        self.publish(120000, 99000)
        with self.assertRaises(ValueError):
            self.read(100999)
        self.assertEqual(self.state(self.first), old)
        self.assertEqual(self.read(101020), "fetch")

    def test_deletion_during_last_stat_leaves_previous_observation_intact(self):
        self.assertEqual(self.read(100060), "waiting")
        old = self.state(self.first)
        self.publish(120000, 99000)
        load = scout.source.load

        def delete_after_read(path):
            observed = load(path)
            path.unlink()
            return observed

        with (
            patch.object(scout.source, "load", delete_after_read),
            self.assertRaises(FileNotFoundError),
        ):
            self.read(101060)
        self.assertEqual(self.state(self.first), old)
        self.publish(120000, 99000, None)
        self.assertEqual(self.read(102060), "waiting")

    def test_spike_ending_above_cap_or_missing_never_grants_check(self):
        self.publish(120000, 99000, 120000)
        self.assertEqual(self.read(102040), "waiting")
        self.publish(120000, 99000, 120000, 99000, None)
        self.assertEqual(self.read(104050), "waiting")
        self.assertIsNone(self.state(self.first)["active"]["claimed"])

    def test_rewrite_after_new_subscription_closes_even_with_same_final_row(self):
        self.publish(120000, 110000)
        self.assertEqual(self.read(101030), "waiting")
        self.guard = scout.Guard("Store", self.public)
        self.publish(98000, 110000, 99000)
        self.assertEqual(self.read(102040), "conflict")
        self.publish(120000, 110000, 99000)
        self.assertEqual(self.read(102060), "conflict")

    def test_recovered_drop_one_millisecond_too_late_saves_check(self):
        self.publish(120000, 99000)
        self.assertEqual(self.read(102370), "too_late")
        self.assertIsNone(self.state(self.first)["active"]["claimed"])
        self.publish(120000, 99000, 98000)
        self.assertEqual(self.read(103369), "fetch")

    def change_between_two_watches(self, baseline=False, withdraw=False):
        # The first report reaches the host at 101.980s. Before it returns,
        # the seller raises the price or the second user revokes consent.
        self.publish(120000, 99000)
        clock = Clock()
        events = []
        original = wake.consume

        def consume(path, snap):
            return original(path, snap, clock.millis)

        def report(row):
            events.append(row)
            if row.get("index") == 0:
                self.assertEqual(
                    (row["status"], row["end"], row["claimed_ms"]),
                    ("fetch", 101, 101980),
                )
                clock.at = 102.010
                if withdraw:
                    device.handle(self.second, ["withdraw"])
                else:
                    self.publish(120000, 99000, 120000)

        with (
            patch.object(scout, "now", clock.monotonic),
            patch.object(scout, "time", clock),
            patch.object(scout, "millis", clock.millis),
            patch.object(wake, "time", clock),
            patch.object(wake, "consume", consume),
        ):
            if baseline:
                guard = scout.Guard("Store", self.public)
                wake.session(
                    guard,
                    {0: self.first, 1: self.second},
                    clock.monotonic() + 1,
                    report,
                )
            else:
                scout.listen(
                    "Store",
                    self.public,
                    1,
                    [self.first, self.second],
                    direct=True,
                    report=report,
                )
        return events

    def test_wake_baseline_old_claim_still_requires_fresh_verification(self):
        events = self.change_between_two_watches(baseline=True)
        self.assertEqual([e["index"] for e in events if e["status"] == "fetch"], [0, 1])
        reply = device.handle(
            self.second,
            ["verify", 102100, 102005, 112000, True, self.public.read_text()],
        )
        self.assertEqual(reply, device.view("empty"))

    def test_scout_rechecks_source_before_spending_second_watch(self):
        events = self.change_between_two_watches()
        self.assertEqual([e["index"] for e in events if e["status"] == "fetch"], [0])
        state = self.state(self.second)["active"]
        self.assertIsNone(state["claimed"])
        self.assertEqual(state["latest"], 102)
        self.assertEqual(state["board"]["BOOK"], 120000)
        self.assertEqual(events[-1], {"status": "paused", "remaining": 1})

    def test_withdrawal_between_reports_cannot_reuse_cached_permission(self):
        events = self.change_between_two_watches(withdraw=True)
        result = [(e["index"], e["status"]) for e in events if "index" in e]
        self.assertEqual(result, [(0, "fetch"), (1, "withdrawn")])

    def cli(self, *args):
        app = self.root / "Scout.pyz"
        if not app.exists():
            app.write_bytes(scout_app())
        return subprocess.run(
            [sys.executable, "-I", "-B", "-S", app, *args],
            cwd=self.root,
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=8,
        )

    def test_cli_rejects_aliased_and_nonprivate_paths(self):
        pub_link = self.root / "mirror"
        pub_link.symlink_to(self.public)
        db_link = self.root / "link.db"
        db_link.symlink_to(self.first)
        alias = self.root / "duplicate.db"
        os.link(self.second, alias)
        original = self.first.read_bytes()
        for mode in ["local", "scout"]:
            for args in [
                (pub_link, "1", self.first),
                (self.public, "1", db_link),
                (self.public, "1", alias),
                (self.public, "1", self.public),
                (self.public, "1", self.first, self.first),
                (self.public, "0", self.first),
            ]:
                with self.subTest(mode=mode, args=args):
                    run = self.cli(mode, "Store", *args)
                    self.assertEqual(
                        (run.returncode, run.stderr, run.stdout), (2, b"hold\n", b"")
                    )
        self.first.chmod(0o640)
        run = self.cli("local", "Store", self.public, "1", self.first)
        self.assertEqual((run.returncode, run.stderr, run.stdout), (2, b"hold\n", b""))
        self.assertEqual(self.first.read_bytes(), original)

    def test_cli_missing_mirror_fails_closed(self):
        self.public.unlink()
        original = self.first.read_bytes()
        run = self.cli("local", "Store", self.public, "1", self.first)
        self.assertEqual((run.returncode, run.stderr, run.stdout), (2, b"hold\n", b""))
        self.assertEqual(original, self.first.read_bytes())

    def test_cli_both_modes_observe_revocation_in_private_db(self):
        self.assertEqual(self.cli("withdraw", self.first).returncode, 0)
        for mode in ["local", "scout"]:
            run = self.cli(mode, "Store", self.public, "3", self.first)
            self.assertEqual((run.returncode, run.stderr), (0, b""))
            self.assertEqual(
                [json.loads(row) for row in run.stdout.splitlines()],
                [
                    device.view("withdrawn") | {"index": 0},
                    {"end": 100, "remaining": 0, "status": "synced"},
                ],
            )

    def test_cli_demo_recovers_without_automatic_display(self):
        run = self.cli("demo")
        self.assertEqual((run.returncode, run.stderr), (0, b""))
        report = json.loads(run.stdout)
        self.assertEqual(report["status"], "demo")
        self.assertTrue(report["synthetic"])
        self.assertFalse(report["displayed"])
        self.assertEqual((report["active"], report["optout"]), ("fetch", "withdrawn"))
        self.assertGreaterEqual(report["file_changes"], 2)


class ScoutReceipts(unittest.TestCase):
    def test_receipts_ensure_both_negative_controls_were_exercised(self):
        for path in (trial.FILE, trial.REPEAT, trial.FINAL):
            with self.subTest(path=path.name):
                doc = trial.read(path)
                for arm in trial.ARMS:
                    self.assertEqual(doc["summary"][arm]["false"], 0)
                for case in doc["cases"]:
                    kind, _ = case["case"]
                    for arm in trial.ARMS:
                        reports = case["arms"][arm]["events"]
                        statuses = [r["event"]["status"] for r in reports]
                        self.assertNotIn("hold", statuses)
                        if kind == "above":
                            self.assertEqual(statuses, ["synced", "synced"])
                            self.assertEqual(
                                reports[-1]["event"]["end"], case["saved"]["end"]
                            )
                        if kind == "withdraw":
                            self.assertEqual(statuses.count("withdrawn"), 1)
                        for report in reports:
                            event = report["event"]
                            if event["status"] == "synced":
                                continue
                            for flag in ("sent", "scheduled", "may_display"):
                                self.assertIs(event[flag], False)
                            if event["status"] == "fetch":
                                self.assertEqual(event["end"], case["saved"]["end"])
                                self.assertLessEqual(event["claimed_ms"], report["at"])
                                # A pre-commit timestamp alone cannot show that
                                # the host actually received the check in time.
                                self.assertLess(
                                    report["at"], event["end"] * 1000 + 1370
                                )

    def test_audit_refuses_duplicate_or_out_of_window_claim(self):
        for error in ["early", "late", "duplicate"]:
            with self.subTest(error=error):
                cases = trial.read(trial.FILE)["cases"]
                row = cases[0]
                reports = row["arms"]["scout"]["events"]
                claim = next(e for e in reports if e["event"]["status"] == "fetch")
                if error == "duplicate":
                    reports.insert(1, claim.copy())
                elif error == "early":
                    claim["event"]["claimed_ms"] = row["saved"]["observed_ms"] - 1
                else:
                    claim["event"]["claimed_ms"] = row["saved"]["end"] * 1000 + 1370
                with self.assertRaises(ValueError):
                    trial.audit(cases)

    def test_audit_records_a_false_claim_in_a_control(self):
        cases = trial.read(trial.FILE)["cases"]
        row = next(c for c in cases if c["case"][0] == "above")
        reports = row["arms"]["scout"]["events"]
        event = device.view(
            "fetch",
            index=0,
            end=row["saved"]["end"],
            claimed_ms=row["saved"]["observed_ms"],
        )
        reports.insert(1, reports[-1] | {"event": event})
        summary = trial.audit(cases)
        self.assertEqual(summary["scout"]["false"], 1)
        self.assertEqual(summary["local"]["false"], 0)

    def test_audit_rejects_missing_or_backdated_measurements(self):
        cases = trial.read(trial.REPEAT)["cases"]
        with self.assertRaises(ValueError):
            trial.audit(cases[:-1])
        row = cases[0]
        row["saved"]["observed_ms"] = row["saved"]["end"] * 1000 + row["case"][1] - 1
        with self.assertRaises(ValueError):
            trial.audit(cases)
