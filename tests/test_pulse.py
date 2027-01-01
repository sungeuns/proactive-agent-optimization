"""Offline marker, signal and scheduling checks. No network or real waits."""

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from tools import pulse
from tools.woo_watch import Invalid

NOW = 1798282000
SECRET = "a" * 32
ORIGIN = "https://shop.invalid"


class PulseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.private = self.root / "private"
        self.public = self.root / "public"
        self.private.mkdir(mode=0o700)
        self.public.mkdir()
        self.path = self.private / "pulse.json"
        self.out = self.public / pulse.NAME
        self.board = self.public / pulse.board.NAME
        self.marker = {
            "version": "ow-pulse-1",
            "at": NOW - 10,
            "until": NOW + 3600,
            "next": 0,
            "ids": [3, 7],
            "tag": SECRET,
        }
        self.write()
        self.now = NOW
        self.shipping = 3000
        self.reader = Mock(side_effect=self.fetch)
        clock = patch.object(pulse.time, "time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def write(self, **edits):
        self.path.write_text(json.dumps({**self.marker, **edits}))
        self.path.chmod(0o600)

    def fetch(self, ids):
        self.assertEqual(ids, "3,7")
        return {
            "format": "offerwatch-kr-1",
            "origin": ORIGIN,
            "read": self.now,
            "rows": [[3, "LIGHT-3", 97000, self.shipping, self.marker["until"]]],
        }

    def worker(self):
        return pulse.Publisher(self.private, self.public, self.reader)

    def signal(self):
        return json.loads(self.out.read_bytes())

    def test_dedicated_folders_and_links(self):
        nested = self.private / "inner"
        nested.mkdir()
        link = self.root / "alias"
        link.symlink_to(self.private, target_is_directory=True)
        for a, b in [
            (self.public, self.public),
            (self.private, nested),
            (nested, self.private),
            (link, self.public),
            (self.public, link),
            (self.public, self.root / "missing"),
        ]:
            with self.subTest(paths=(a, b)), self.assertRaises(Invalid):
                pulse.dedicated(a, b)
        bad = self.public / "extra.txt"
        bad.write_text(SECRET)
        with self.assertRaises(Invalid):
            self.worker()
        bad.unlink()
        self.out.symlink_to(self.path)
        with self.assertRaises(Invalid):
            self.worker()
        with self.assertRaises(Invalid):
            pulse.emit(self.public, {})
        self.assertEqual(json.loads(self.path.read_bytes()), self.marker)
        self.out.unlink()
        os.link(self.path, self.board)
        with self.assertRaises(Invalid):
            self.worker()

    def test_marker_permissions_type_size_and_alias(self):
        self.assertEqual(pulse.marker(self.private, NOW), self.marker)
        for path, mode in [(self.private, 0o755), (self.path, 0o644)]:
            old = stat.S_IMODE(path.stat().st_mode)
            path.chmod(mode)
            with self.assertRaises(Invalid):
                pulse.marker(self.private, NOW)
            path.chmod(old)
        spare = self.private / "other"
        os.link(self.path, spare)
        with self.assertRaises(Invalid):
            pulse.marker(self.private, NOW)
        self.path.unlink()
        self.path.symlink_to(spare)
        with self.assertRaises(Invalid):
            pulse.marker(self.private, NOW)
        self.path.unlink()
        self.write()
        valid = json.dumps(self.marker)
        for text in [
            valid + " " * 4096,
            valid.replace('{"version"', '{"at":1,"version"'),
            "[",
            "null",
        ]:
            self.path.write_text(text)
            with self.assertRaises(Invalid):
                pulse.marker(self.private, NOW)

    def test_marker_schema_approval_and_schedule_bounds(self):
        for changes in [
            {"version": "unknown"},
            {"tag": "G" * 32},
            {"tag": "b" * 31},
            {"tag": None},
            {"at": NOW + 1},
            {"at": True},
            {"until": NOW},
            {"until": NOW + 86400},
            {"until": 0},
            {"next": NOW - 10},
            {"next": 10**12 + 1},
            {"next": False},
            {"extra": SECRET},
            *(
                {"ids": v}
                for v in [
                    [],
                    [7, 3],
                    [1, 1],
                    [0],
                    [True],
                    ["3"],
                    [10**12],
                    list(range(1, 102)),
                ]
            ),
        ]:
            self.write(**changes)
            with self.subTest(changes=changes), self.assertRaises(Invalid):
                pulse.marker(self.private, NOW)
        self.write(at=NOW, until=NOW + 86400, ids=list(range(1, 101)), next=NOW + 1)
        self.assertEqual(len(pulse.marker(self.private, NOW)["ids"]), 100)

    def test_quiet_ticks_exact_audit_and_public_tag_lifetime(self):
        w = self.worker()
        self.assertEqual(w.tick(), "refresh")
        initial = self.signal()
        public_tag = initial["tag"]
        self.assertRegex(public_tag, "^[0-9a-f]{32}$")
        self.assertNotEqual(public_tag, SECRET)
        self.assertEqual(
            initial,
            {
                "format": "ow-signal-1",
                "at": NOW,
                "read": NOW,
                "origin": ORIGIN,
                "tag": public_tag,
            },
        )
        self.assertEqual({p.name for p in self.public.iterdir()}, pulse.FILES)
        for path in self.public.iterdir():
            self.assertNotIn(SECRET, path.read_text())
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        published = self.board.read_bytes()
        self.assertEqual(json.loads(published)["tag"], public_tag)
        self.now += 299
        self.assertEqual(w.tick(), "quiet")
        self.assertEqual(self.board.read_bytes(), published)
        self.assertEqual(self.signal(), dict(initial, at=self.now))
        self.reader.assert_called_once_with("3,7")
        self.now += 1
        self.assertEqual(w.tick(), "audit")
        self.assertEqual(self.signal(), dict(initial, at=self.now, read=self.now))
        self.write(tag="b" * 32)
        self.assertEqual(w.tick(), "audit")
        self.assertEqual(self.signal()["tag"], public_tag)
        self.shipping = 4000
        self.write(tag="c" * 32)
        self.assertEqual(w.tick(), "refresh")
        self.assertNotEqual(self.signal()["tag"], public_tag)
        self.assertEqual(json.loads(self.board.read_bytes())["rows"][0][3], 4000)
        self.assertEqual(self.reader.call_count, 4)

    def test_signal_refuses_stale_or_future_read_even_before_emit(self):
        value = {**self.fetch("3,7"), "tag": "c" * 32}
        self.assertEqual(pulse.signal(value, NOW + 299)["read"], NOW)
        for when in [NOW - 1, NOW + 300]:
            with self.assertRaises(Invalid):
                pulse.signal(value, when)

    def test_marker_change_during_fetch_retries_before_publishing(self):
        worker = self.worker()

        def race(ids):
            self.write(tag="b" * 32)
            return self.fetch(ids)

        self.reader.side_effect = race
        self.assertEqual(worker.tick(), "retry")
        self.assertEqual(self.signal(), {})
        self.assertFalse(self.board.exists())
        self.reader.side_effect = self.fetch
        self.assertEqual(worker.tick(), "refresh")
        self.assertEqual(self.reader.call_count, 2)

    def test_marker_change_during_publication_keeps_signal_empty(self):
        w = self.worker()
        replace = pulse.publish_board.replace

        def race(folder, value):
            replace(folder, value)
            self.write(tag="b" * 32)

        with patch.object(pulse.publish_board, "replace", side_effect=race):
            self.assertEqual(w.tick(), "retry")
        self.assertEqual(self.signal(), {})
        self.assertEqual(w.tick(), "audit")
        self.assertEqual(self.reader.call_count, 2)
        self.assertEqual(
            self.signal()["tag"], json.loads(self.board.read_bytes())["tag"]
        )

    def test_unavailable_or_unapproved_quotes_cannot_leave_a_live_signal(self):
        w = self.worker()
        w.tick()
        for error in [
            OSError(SECRET),
            ValueError(SECRET),
            pulse.http.client.HTTPException(SECRET),
        ]:
            self.write(tag="b" * 32)
            self.reader.side_effect = error
            with self.assertRaises(type(error)):
                w.tick()
            self.assertEqual(self.signal(), {})
        self.reader.side_effect = None
        for idx, bad in [(0, 99), (4, self.marker["until"] + 1)]:
            answer = self.fetch("3,7")
            answer["rows"][0][idx] = bad
            self.reader.return_value = answer
            with self.assertRaises(Invalid):
                w.tick()
            self.assertEqual(self.signal(), {})
        self.reader.side_effect = self.fetch
        self.assertEqual(w.tick(), "audit")
        self.path.unlink()
        with self.assertRaises(OSError):
            w.tick()
        self.assertEqual(self.signal(), {})

    def test_schedule_cutoff_recovery_and_approval_edge(self):
        w = self.worker()
        self.write(next=NOW + 91)
        self.assertEqual(w.tick(), "refresh")
        self.now += 1
        self.assertEqual(w.tick(), "edge")
        self.assertEqual(self.signal(), {})
        self.now = NOW + 91
        self.assertEqual(w.tick(), "edge")
        self.reader.assert_called_once()
        self.now += 1
        self.assertEqual(w.tick(), "retry")
        self.assertEqual(self.signal(), {})
        self.write(tag="b" * 32, next=0)
        self.assertEqual(w.tick(), "audit")
        self.now = self.marker["until"] - 65
        self.assertEqual(w.tick(), "audit")
        self.now += 1
        self.assertEqual(w.tick(), "edge")
        self.assertEqual(self.signal(), {})
        self.now = self.marker["until"]
        with self.assertRaises(Invalid):
            w.tick()
        self.assertEqual(self.signal(), {})

    def test_fetch_enters_schedule_exclusion_zone(self):
        self.write(next=NOW + 91)

        def slow(ids):
            self.now += 1
            return self.fetch(ids)

        self.reader.side_effect = slow
        self.assertEqual(self.worker().tick(), "retry")
        self.assertEqual(self.signal(), {})
        self.assertFalse(self.board.exists())

    def test_approval_runs_short_during_fetch_or_replace(self):
        real_replace = pulse.publish_board.replace
        for stage in ("fetch", "replace"):
            with self.subTest(stage=stage):
                self.now = self.marker["until"] - 65

                def slow_read(ids, stage=stage):
                    if stage == "fetch":
                        self.now += 3
                    return self.fetch(ids)

                def slow_replace(folder, value):
                    real_replace(folder, value)
                    self.now += 3

                self.reader.reset_mock()
                self.reader.side_effect = slow_read
                w = self.worker()
                with patch.object(
                    pulse.publish_board, "replace", side_effect=slow_replace
                ) as replace:
                    self.assertEqual(w.tick(), "retry")
                    self.assertEqual(replace.call_count, int(stage == "replace"))
                self.assertEqual(self.signal(), {})
                self.assertEqual(w.tick(), "edge")
                self.assertEqual(self.signal(), {})
                self.reader.assert_called_once_with("3,7")

    def test_unchanged_private_marker_still_audits_a_missed_shipping_change(self):
        w = self.worker()
        self.assertEqual(w.tick(), "refresh")
        first = self.signal()["tag"]
        self.shipping = 0
        self.now = NOW + 299
        self.assertEqual(w.tick(), "quiet")
        self.assertEqual(self.signal()["tag"], first)
        self.now += 1
        self.assertEqual(w.tick(), "refresh")
        self.assertNotEqual(self.signal()["tag"], first)
        self.assertEqual(json.loads(self.board.read_bytes())["rows"][0][3], 0)
        self.assertEqual(self.reader.call_count, 2)
        self.now -= 1
        self.assertEqual(w.tick(), "audit")
        self.assertEqual(self.reader.call_count, 3)

    def test_failed_write_and_stale_source_hold_the_signal(self):
        w = self.worker()
        w.tick()
        previous = self.board.read_bytes()
        self.write(tag="d" * 32)
        with (
            patch.object(pulse.publish_board, "replace", side_effect=OSError(SECRET)),
            self.assertRaises(OSError),
        ):
            w.tick()
        self.assertEqual(self.signal(), {})
        self.assertEqual(self.board.read_bytes(), previous)
        self.reader.side_effect = None
        self.reader.return_value = dict(self.fetch("3,7"), read=NOW - 16)
        with self.assertRaises(Invalid):
            w.tick()
        self.assertEqual(self.signal(), {})
        self.assertEqual(self.board.read_bytes(), previous)
        self.assertEqual({p.name for p in self.public.iterdir()}, pulse.FILES)

    def cli(self, reader, *args):
        argv = ["pulse", "shop.invalid", str(self.private), str(self.public), *args]
        stdout, stderr = io.StringIO(), io.StringIO()
        code = 0
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            patch.object(sys, "argv", argv),
            patch.object(pulse.publish_board, "read_once", reader),
            patch.object(pulse.time, "sleep") as sleep,
            patch.object(pulse.time, "monotonic", side_effect=[0, 0.25, 2, 5, 5]),
        ):
            try:
                pulse.main()
            except SystemExit as exc:
                code = exc.code
        for secret in [
            SECRET,
            str(self.private),
            str(self.public),
            "LIGHT-3",
            "Traceback",
        ]:
            self.assertNotIn(secret, stdout.getvalue() + stderr.getvalue())
        return (
            code,
            [json.loads(s) for s in stdout.getvalue().splitlines()],
            stderr.getvalue(),
            sleep.call_args_list,
        )

    def test_cli_recovers_without_burst_and_only_prints_states(self):
        reader = Mock(side_effect=[OSError(SECRET), self.fetch("3,7")])
        code, states, errors, sleeps = self.cli(
            reader, "--rounds", "3", "--port", "8443", "--ca", "demo.pem"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            states,
            [
                {"round": 1, "state": "unavailable"},
                {"round": 2, "state": "refresh"},
                {"round": 3, "state": "quiet"},
            ],
        )
        self.assertEqual(errors, "")
        self.assertEqual(sleeps, [call(1.75), call(0)])
        self.assertEqual(
            reader.call_args_list,
            [call("shop.invalid", "3,7", 8443, Path("demo.pem"))] * 2,
        )

    def test_cli_rejects_bad_input_and_fails_when_final_signal_unavailable(self):
        reader = Mock(side_effect=OSError(SECRET))
        for args in [
            ("--rounds", "0"),
            ("--rounds", "1801"),
            ("--rounds", SECRET),
            ("--rou", "1"),
            (SECRET,),
        ]:
            code, states, errors, sleeps = self.cli(reader, *args)
            self.assertEqual((code, states, sleeps), (2, [], []))
            self.assertTrue(errors)
        reader.assert_not_called()
        code, states, errors, _ = self.cli(reader)
        self.assertEqual((code, states), (1, [{"round": 1, "state": "unavailable"}]))
        self.assertTrue(errors)
        self.assertEqual(self.signal(), {})
        self.write(next=NOW + 90)
        code, states, _, _ = self.cli(reader)
        self.assertEqual((code, states), (1, [{"round": 1, "state": "edge"}]))
        self.assertEqual(self.signal(), {})
        reader.assert_called_once_with("shop.invalid", "3,7", 443, None)

    def test_cli_retry_is_unsuccessful_until_rechecked(self):
        def change_during_read(host, ids, port, ca):
            self.write(tag="f" * 32)
            return self.fetch(ids)

        code, states, errors, _ = self.cli(Mock(side_effect=change_during_read))
        self.assertEqual((code, states), (1, [{"round": 1, "state": "retry"}]))
        self.assertTrue(errors)
        self.assertEqual(self.signal(), {})
        self.assertFalse(self.board.exists())

    def test_failed_signal_rename_never_leaves_a_partial_file(self):
        pulse.emit(self.public, {})
        with (
            patch.object(pulse.os, "replace", side_effect=OSError(SECRET)),
            self.assertRaises(OSError),
        ):
            pulse.emit(self.public, {"at": NOW})
        self.assertEqual(self.signal(), {})
        self.assertEqual(list(self.public.iterdir()), [self.out])
