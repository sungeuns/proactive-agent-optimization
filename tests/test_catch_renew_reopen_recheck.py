"""Run a fresh offline CLI with the extracted Korean handoff and no root artifacts."""

import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_reopen_plus_app as plus
from optional import catch_renew_sentry_app as sentry
from tools import offerwatch_renew_reopen as app
from tools import offerwatch_renew_sentry_app as seller

KEY = ["PocketLab", "CL-101", "63122"]
ROOT = sentry.ROOT
EXAMPLE = ROOT / "examples/renew-reopen/recheck.py"

# Reproduce the old host on real bundled processes. No database identifier,
# ticket, price or other response fields leave the private subprocess.
BASELINE = """
import json, runpy, sys
from pathlib import Path
root, db, csv=map(Path,sys.argv[1:])
bundle=root/"OfferWatch-Sentry.pyz"
sys.path.insert(0,str(bundle))
import tools
tools.__path__.append(str(root/"OfferWatch-ReopenPlus.pyz"/"tools"))
host=runpy.run_path(str(root/"offerwatch_renew_reopen_watch.py"))
with host["Source"](bundle,csv) as source:
    answer=host["Listen"](db,source).poll()
    print(json.dumps([answer["status"],source.reads]))
"""


class Recheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = {
            "OfferWatch-ReopenPlus.pyz": plus.package(),
            "OfferWatch-Sentry.pyz": sentry.package(),
            "offerwatch_renew_reopen_watch.py": (
                ROOT / "tools/offerwatch_renew_reopen_watch.py"
            ).read_bytes(),
            "recheck.py": EXAMPLE.read_bytes(),
        }
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            for name, body in cls.files.items():
                z.writestr(name, body)
        cls.bundle = stream.getvalue()

    def setUp(self):
        home = tempfile.TemporaryDirectory(prefix="실험 전용 한글 ")
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.kit = self.root / "판매자 비서"
        self.kit.mkdir(mode=0o700)
        with zipfile.ZipFile(io.BytesIO(self.bundle)) as z:
            z.extractall(self.kit)
        self.private = self.root / "나만 보는 기록"
        self.private.mkdir(mode=0o700)
        self.db = self.private / "비공개.sqlite"
        self.csv = self.root / "지역 공개판.csv"

    def launch(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-S", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            cwd=self.root,
            env={**os.environ, "TMPDIR": str(self.root)},
            timeout=8,
            check=False,
        )

    def check(self, expected, *args):
        child = self.launch(self.kit / "recheck.py", *(args or (self.db, self.csv)))
        self.assertEqual(child.stderr, "")
        self.assertEqual(child.stdout, '{"status":"' + expected + '"}\n')
        self.assertEqual(child.returncode, 2 if expected == "hold" else 0)

    def prepare(self, status="ready"):
        # Build a fictional nearly-expired registration at a slightly earlier
        # clock value. All actual CLI and MCP reads below use the real clock.
        t = app.w.now()
        rows = [
            [i, t - 4000 + i * 1000, unit, 4000, True, t + 20000]
            for i, unit in enumerate((95000, 100000, 96000), 1)
        ]
        rows[-1][-1] = t - 1
        with patch.object(app.w, "now", return_value=t - 350):
            app.w.start(self.db, app.r.csv(KEY, rows[:1]), 100000, True)
            self.assertEqual(
                app.defer(self.db, app.page(KEY, rows, "marked"))["status"], "wait"
            )
        self.old = rows[-1]
        self.row = [4, t, 96000, 4000, True, t + 20000]
        seller.publish(self.csv, KEY, self.row)
        if status == "due":
            return
        pending = app.refresh(self.db, app.page(KEY, [self.row], "html"))
        self.assertEqual(pending["status"], "ask")
        self.quote = {
            "op": "quote",
            "cart": {
                "scope": KEY,
                "revision": 4,
                "ticket": pending["ticket"],
                "available": True,
                "unit": 96000,
                "fee": 4000,
                "checked": app.w.now(),
                "until": t + 20000,
            },
        }
        if status == "ready":
            self.assertEqual(app.answer(self.db, self.quote)["status"], "ready")
        self.assertEqual(app.due(self.db)["status"], status)

    def increase(self):
        t = app.w.now()
        seller.publish(self.csv, KEY, [5, t, 96000, 4001, True, t + 20000])

    def baseline(self, expected):
        child = self.launch("-c", BASELINE, self.kit, self.db, self.csv)
        self.assertEqual(child.stderr, "")
        self.assertEqual(child.returncode, 0)
        self.assertEqual(json.loads(child.stdout), [expected, 0])

    def test_same_candidate_survives_multiple_fresh_processes(self):
        self.prepare("ask")
        for name in ("ask", "ready"):
            if name == "ready":
                self.assertEqual(app.answer(self.db, self.quote)["status"], "ready")
            saved = app.due(self.db)
            before = self.csv.read_bytes()
            self.check(name)
            self.check(name)
            self.assertEqual(app.due(self.db), saved)
            self.assertEqual(self.csv.read_bytes(), before)
        self.assertEqual(
            {p.name: p.read_bytes() for p in self.kit.iterdir()}, self.files
        )

    def test_first_poll_reuses_pending_but_cli_cancels_it(self):
        self.prepare("ask")
        self.increase()
        self.baseline("ask")
        self.check("hold")
        self.check("closed")
        with self.assertRaises(ValueError):
            app.answer(self.db, self.quote)
        self.assertEqual(app.w.inbox(self.db), app.w.EMPTY)

    def test_restarted_ready_host_invalidates_old_handle(self):
        self.prepare()
        grant = app.r.show.claim(self.db, 4000)
        self.assertTrue(app.r.show.check(self.db, grant))
        self.increase()
        self.baseline("ready")
        self.check("hold")
        self.assertFalse(app.r.show.check(self.db, grant))
        self.assertEqual(app.w.inbox(self.db), app.w.EMPTY)
        seller.publish(self.csv, KEY, self.row)
        self.check("closed")
        self.assertEqual(app.r.show.claim(self.db), app.w.EMPTY)

    def test_revoke_wins_even_if_the_public_file_is_missing(self):
        self.prepare()
        self.assertEqual(app.w.revoke(self.db)["status"], "revoked")
        self.check("revoked", self.db, self.root / "없는 판.csv")
        self.check("revoked")
        self.assertEqual(app.w.inbox(self.db), app.w.EMPTY)

    def test_unreadable_public_source_invalidates_pending_and_ready(self):
        for state in ("ask", "ready"):
            for issue in (
                "absent",
                "broken",
                "wrong_zone",
                "same_revision",
                "rollback",
                "new_same_price",
                "same_total",
            ):
                with self.subTest(state=state, issue=issue):
                    self.db = self.private / f"{state}-{issue}.db"
                    self.prepare(state)
                    if issue == "absent":
                        self.csv.rename(self.root / f"{state}-removed.csv")
                    elif issue == "broken":
                        self.csv.write_bytes(b"not a price history\n")
                    elif issue == "wrong_zone":
                        seller.publish(self.csv, [*KEY[:2], "04524"], self.row)
                    elif issue == "same_revision":
                        seller.publish(
                            self.csv, KEY, [*self.row[:3], 4001, *self.row[4:]]
                        )
                    elif issue == "rollback":
                        seller.publish(self.csv, KEY, self.old)
                    elif issue == "new_same_price":
                        seller.publish(
                            self.csv, KEY, [5, self.row[1] + 1, *self.row[2:]]
                        )
                    else:
                        seller.publish(
                            self.csv,
                            KEY,
                            [5, self.row[1] + 1, 96001, 3999, *self.row[4:]],
                        )
                    self.check("hold")
                    self.assertEqual(app.due(self.db)["status"], "closed")
                    self.assertEqual(app.w.inbox(self.db), app.w.EMPTY)

    def test_private_ledger_is_never_passed_as_a_public_resource(self):
        self.prepare()
        attempted = []

        def source(*args):
            attempted.append(args)
            raise RuntimeError

        recheck = runpy.run_path(str(EXAMPLE))["recheck"]
        self.assertEqual(recheck(app, source, self.db, self.db), "hold")
        self.assertEqual(attempted, [])
        self.assertEqual(app.due(self.db)["status"], "closed")

    def test_missing_public_process_cannot_leave_active_authority(self):
        self.prepare()
        (self.kit / "OfferWatch-Sentry.pyz").rename(self.root / "이동.pyz")
        self.check("hold")
        self.assertEqual(app.due(self.db)["status"], "closed")

    def test_acknowledged_event_is_not_reopened(self):
        self.prepare()
        show = app.r.show
        grant = show.claim(self.db, 4000)
        # Synthetic acknowledgement only. No desktop or real user.
        with app.w.local(self.db, readonly=True) as state:
            start = state["display"]["started"]
            tick = state["display"]["tick"]
        with (
            patch.object(app.w, "now", return_value=start + 1050),
            patch.object(show, "monotonic", return_value=tick + 1050),
        ):
            receipt = show.finish(self.db, grant, [start + i * 100 for i in range(11)])
        self.assertEqual(receipt["status"], "confirmed")
        self.check("empty")
        self.increase()
        self.check("empty")
        self.assertEqual(show.receipt(self.db, grant["event"]), receipt)

    def test_due_never_starts_an_unrequested_renewal(self):
        self.prepare("due")
        self.check("due")
        self.assertEqual(app.due(self.db)["status"], "due")
        self.assertEqual(app.w.inbox(self.db), app.w.EMPTY)

    def test_invalid_paths_do_not_echo_arguments_or_create_database(self):
        self.check("hold")
        self.check("hold", self.db)
        self.check("hold", self.db, self.csv, "private-ticket")
        self.assertFalse(self.db.exists())

    def test_update_arriving_during_read_stops_the_decision(self):
        self.prepare()

        class Concurrent:
            def __init__(self, _bundle, _csv):
                self.reads = 0

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def read(instance):
                instance.reads += 1
                return {"scope": KEY, "price": self.row}

            def changed(self):
                return self.reads == 1

        recheck = runpy.run_path(str(EXAMPLE))["recheck"]
        self.assertEqual(recheck(app, Concurrent, self.db, self.csv), "hold")
        self.assertEqual(app.due(self.db)["status"], "closed")


if __name__ == "__main__":
    unittest.main()
