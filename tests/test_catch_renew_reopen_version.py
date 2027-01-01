"""Check the reported I/O tradeoff and exercise the missing-signal fallback."""

import json
import os
import runpy
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

from optional import catch_renew_reopen_version as lab
from tools import offerwatch_renew_reopen_watch as host

app, w = host.app, host.w
listen = runpy.run_path(str(lab.ROOT / "examples/renew-reopen/wait_changed.py"))[
    "wait_changed"
]


class Cost(unittest.TestCase):
    def test_sqlite_counters(self):
        rows = lab.verified()
        self.assertEqual(len(rows), 48)
        stats = lab.totals(rows)
        self.assertEqual([x["opens"] for x in stats.values()], [1319, 249, 135, 66])
        self.assertEqual([x["sql"] for x in stats.values()], [5280, 1000, 544, 458])
        self.assertEqual({x["reads"] for x in stats.values()}, {16})
        self.assertEqual({x["inbox"] for x in rows}, {"empty"})
        self.assertEqual(
            sorted(
                x["latency"]
                for x in rows
                if x["mode"] == "wake" and x["scene"] == "miss"
            ),
            [68, 71],
        )

    def test_reject_mismatched_counters_and_events(self):
        for i, m, k, value in (
            (0, "demo", "sql", 0),
            (2, "wait", "reads", 1),
            (5, "wake", "status", "ask"),
            (4, "wake", "opens", 1),
        ):
            d = json.loads(lab.OUT.read_bytes())["main"]
            d["cases"][i]["results"][m][k] = value
            with self.assertRaises(ValueError):
                lab.analyze(d)

    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.db = tmp / "test.db"
        key = ["PocketLab", "CL-101", "63122"]
        t = w.now()
        rows = [
            [1, t - 2500, 95000, 4000, True, t + 20000],
            [2, t - 2000, 100000, 4000, True, t + 20000],
            [3, t - 1500, 96000, 4000, True, t + 250],
        ]
        w.start(self.db, app.r.csv(key, rows[:1]), 100000, True)
        app.defer(self.db, app.page(key, rows, "marked"))
        self.wake, self.fire = os.pipe()
        inp, out = os.pipe()
        for fd in [inp, out, self.wake, self.fire]:
            self.stack.callback(os.close, fd)
        source = SimpleNamespace(
            child=SimpleNamespace(stdout=inp),
            changed=lambda: False,
            read=lambda: {"scope": key, "price": rows[-1]},
        )
        self.job = host.Listen(self.db, source)
        threading.Event().wait(max(0, (t + 252 - w.now()) / 1000))

    def test_committed_revocation_without_a_signal(self):
        timer = threading.Timer(0.08, lambda: w.revoke(self.db))
        timer.start()
        try:
            self.assertEqual(listen(self.job, self.wake), {"status": "revoked"})
        finally:
            timer.join()
        self.assertEqual(w.inbox(self.db), w.EMPTY)

    def test_spurious_signal_is_not_permission(self):
        os.write(self.fire, b"1")
        self.assertEqual(listen(self.job, self.wake), {"status": "recheck"})
        self.assertEqual(app.due(self.db)["status"], "due")
        self.assertEqual(w.inbox(self.db), w.EMPTY)

    def test_reject_a_waiter_that_already_read_the_base(self):
        self.assertIsNone(self.job.poll())
        self.assertEqual(listen(self.job), {"status": "recheck"})
