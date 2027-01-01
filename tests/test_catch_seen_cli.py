"""The display-history CLI is a closed simulation with a disposable device store."""

import io
import json
import sqlite3
import subprocess
import sys
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import catch_batch_kit as kit
from tools import offerwatch_catch_seen_cli as cli


class SeenCommand(unittest.TestCase):
    def invoke(self, *args, code=0):
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["CheckEnd.pyz", "seen-demo", *args]),
            patch.object(sys, "stdin", None),
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            self.assertEqual(cli.main(), code)
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        result = json.loads(output.getvalue())
        if code:
            self.assertEqual(result, {"status": "hold"})
        return result

    def test_demo_only_retries_proven_misses(self):
        result = self.invoke()
        self.assertEqual(
            result,
            {
                "simulation": True,
                "orders": 0,
                "sent": 0,
                "first": {
                    "check": ["WX-3", "WX-2", "WX-1", "WX-6", "WX-5", "WX-4"],
                    "visible": 3,
                    "missed": 2,
                    "unknown": 1,
                    "remaining": 2,
                },
                "without_history": ["WX-3", "WX-2"],
                "second": {
                    "check": ["WX-5", "WX-4"],
                    "visible": 2,
                    "missed": 0,
                    "unknown": 0,
                    "remaining": 0,
                },
                "summary": {
                    "visible": 5,
                    "blocked": 1,
                    "pending": False,
                    "remaining": 0,
                },
            },
        )
        self.assertEqual(self.invoke(), result)

    def test_standalone_zipapp_runs_offline_and_removes_its_ledger(self):
        with TemporaryDirectory() as folder:
            app = Path(folder, "CheckEnd.pyz")
            app.write_bytes(kit.package())
            with zipfile.ZipFile(app) as archive:
                self.assertEqual(
                    archive.read("SEEN.ko.md"), kit.SEEN_GUIDE.read_bytes()
                )

            def run(*args, code=0):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", app.name, *args],
                    input=b"",
                    cwd=folder,
                    env={"TMPDIR": folder},
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual((proc.returncode, proc.stderr), (code, b""))
                self.assertEqual(list(app.parent.iterdir()), [app])
                return json.loads(proc.stdout)

            self.assertEqual(run("seen-demo"), self.invoke())
            self.assertEqual(run("seen-demo", "real.db", code=2), {"status": "hold"})
            self.assertEqual(run("echo-demo"), cli.original.demo())

    def test_four_public_reads_and_one_local_guard_per_attempt(self):
        with (
            patch.object(cli.echo, "read", wraps=cli.echo.read) as read,
            patch.object(cli.seen, "guard", wraps=cli.seen.guard) as guard,
        ):
            result = self.invoke()
        self.assertEqual(read.call_count, 4)
        for attempt in read.call_args_list:
            self.assertEqual(
                set(attempt.kwargs["approved"]), set(result["first"]["check"])
            )
        guarded = [attempt.kwargs["sku"] for attempt in guard.call_args_list]
        self.assertEqual(guarded, result["first"]["check"] + result["second"]["check"])

    def test_temporary_database_is_cancelled_then_removed(self):
        cancel = cli.seen.cancel
        summaries = []

        def observe(path, **context):
            summaries.append(cli.seen.status(path, **context))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            result = cancel(path, **context)
            with self.assertRaises(ValueError):
                cli.seen.status(path, **context)
            return result

        with (
            TemporaryDirectory() as root,
            patch.object(
                cli,
                "TemporaryDirectory",
                side_effect=lambda: TemporaryDirectory(dir=root),
            ),
            patch.object(cli.seen, "cancel", side_effect=observe),
        ):
            result = self.invoke()
            self.assertEqual(summaries, [result["summary"]])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_deny_external_arguments_before_opening_a_database(self):
        with patch.object(cli.seen, "open_watch") as start:
            self.invoke("real.db", code=2)
            self.invoke("--send", code=2)
            start.assert_not_called()

    def test_transport_or_guard_failure_cannot_claim_success(self):
        with patch.object(cli.seen, "finish") as finish:
            with patch.object(cli.echo, "read", return_value=None):
                self.invoke(code=2)
            with patch.object(cli.seen, "guard", return_value=False):
                self.invoke(code=2)
            finish.assert_not_called()

    def test_invalid_screen_evidence_cannot_report_a_success(self):
        finish = cli.seen.finish

        def shorten(*args, **kwargs):
            row = kwargs["outcomes"]["WX-1"]
            row["last_ms"] = row["first_ms"] + 2999
            return finish(*args, **kwargs)

        def unwithdrawn(*args, **kwargs):
            kwargs["outcomes"]["WX-4"]["withdrawn"] = False
            return finish(*args, **kwargs)

        for invalid in (shorten, unwithdrawn):
            with patch.object(cli.seen, "finish", side_effect=invalid):
                self.invoke(code=2)

    def test_storage_error_does_not_leak_or_leave_the_temporary_store(self):
        with (
            TemporaryDirectory() as root,
            patch.object(
                cli,
                "TemporaryDirectory",
                side_effect=lambda: TemporaryDirectory(dir=root),
            ),
            patch.object(
                cli.seen,
                "finish",
                side_effect=sqlite3.OperationalError("private demo ticket"),
            ),
        ):
            self.invoke(code=2)
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_previous_commands_delegate_with_untouched_arguments(self):
        for args in (
            [],
            ["echo-demo"],
            ["echo-plan"],
            ["fare-demo"],
            ["notice", "demo"],
            ["pool", "demo"],
        ):
            with (
                patch.object(sys, "argv", ["CheckEnd.pyz", *args]),
                patch.object(cli.original, "main", return_value=17) as run,
            ):
                self.assertEqual(cli.main(), 17)
                run.assert_called_once_with()
                self.assertEqual(sys.argv[1:], args)
