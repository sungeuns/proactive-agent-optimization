"""Offline boundaries for the archived Reopen receiver and its one-job listener."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from optional import catch_renew_reopen_app as bundle
from tools import offerwatch_renew_reopen as app
from tools.offerwatch_renew_reopen_watch import Listen

w, show = app.w, app.r.show
KEY = ["PocketLab", "CL-101", "04524"]
T = 100000
CUT = T + 500
END = CUT + 5000
FIRST = [1, T - 3000, 95000, 4000, True, T + 20000]
HIGH = [2, T - 2000, 100000, 4000, True, T + 20000]
NEAR = [3, T - 1000, 96000, 4000, True, CUT]
FRESH = [4, CUT, 96000, 4000, True, T + 20000]
DEAR = [5, CUT + 1, 96000, 4001, True, T + 20000]


def page(row, scope=KEY):
    return app.page(scope, [row], "html")


def public(row):
    return {"scope": KEY.copy(), "price": row.copy()}


class Reopening(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.clock = self.enterContext(patch.object(w, "now", return_value=T))
        self.tick = self.enterContext(
            patch.object(show, "monotonic", return_value=10000)
        )
        self.db = self.register("private.db")

    def register(self, name):
        self.at(T)
        path = self.home / name
        w.start(path, app.r.csv(KEY, [FIRST]), 100000, True)
        return path

    def at(self, now):
        self.clock.return_value = now
        self.tick.return_value = now - T + 10000

    def call(self, op, **args):
        return app.answer(self.db, {"op": op, **args})

    def schedule(self, kind="marked"):
        return self.call("defer", docs=app.page(KEY, [FIRST, HIGH, NEAR], kind))

    def ask(self):
        self.assertEqual(self.schedule()["status"], "wait")
        self.at(CUT)
        ticket = app.refresh(self.db, page(FRESH))
        self.assertEqual(ticket["status"], "ask")
        return ticket

    def quote(self, ticket, **updates):
        cart = {
            "ticket": ticket["ticket"],
            "scope": KEY.copy(),
            "revision": ticket["revision"],
            "checked": self.clock.return_value,
            "unit": 96000,
            "fee": 4000,
            "available": True,
            "until": T + 20000,
        }
        return self.call("quote", cart=cart | updates)

    def test_defer_one_second_window_and_observation_age(self):
        for remaining in (-1, 0, 1, 1000, 1001):
            path = self.register(f"{remaining}.db")
            doc = page([*NEAR[:-1], T + remaining])
            if 1 <= remaining <= 1000:
                self.assertEqual(
                    app.defer(path, doc),
                    {
                        "status": "wait",
                        "at": T + remaining,
                        "until": T + remaining + 5000,
                    },
                )
            else:
                with self.assertRaises(ValueError):
                    app.defer(path, doc)
                self.assertEqual(app.due(path), w.EMPTY)
        self.at(T + 29001)
        with self.assertRaises(ValueError):
            app.defer(self.db, page([*NEAR[:-1], T + 29500]))
        self.at(T + 29000)
        self.assertEqual(
            app.defer(self.db, page([*NEAR[:-1], T + 29500]))["status"], "wait"
        )

    def test_bad_documents_do_not_create_a_job(self):
        for doc in (
            [],
            page(NEAR) * 2,
            page(NEAR, ["Other", "CL-101", "04524"]),
            page(NEAR, ["PocketLab", "CL-102", "04524"]),
            page(NEAR, ["PocketLab", "CL-101", "63122"]),
            page([3, T + 1, 96000, 4000, True, CUT]),
            page([3, T - 1, 96000, 4001, True, CUT]),
            page([3, T - 1, 96000, 4000, False, CUT]),
            [page(NEAR)[0] | {"revision": True}],
            [page(NEAR)[0] | {"time": 1.0}],
        ):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                app.defer(self.db, doc)
            self.assertEqual(self.call("due"), w.EMPTY)
        self.assertEqual(self.call("defer", docs=page(NEAR), budget=1), app.r.HOLD)
        self.assertEqual(self.call("due"), w.EMPTY)

    def test_repeated_defer_and_same_revision_retry_have_one_deadline(self):
        wait = self.schedule()
        self.assertEqual(wait, {"status": "wait", "at": CUT, "until": END})
        self.at(CUT - 1)
        self.assertEqual(self.schedule(), wait)
        self.assertEqual(app.refresh(self.db, page(FRESH)), wait)
        self.at(CUT)
        self.assertEqual(self.call("due"), wait | {"status": "due"})
        again = app.refresh(self.db, page(NEAR))
        self.assertEqual(again, wait | {"at": CUT + 800})
        self.at(CUT + 799)
        self.assertEqual(app.refresh(self.db, page(NEAR)), again)
        self.at(CUT + 800)
        self.assertEqual(app.refresh(self.db, page(NEAR)), {"status": "closed"})
        self.assertEqual(app.refresh(self.db, page(FRESH)), {"status": "closed"})
        self.assertEqual(self.call("read"), w.EMPTY)

    def test_remaining_time_bounds_new_asks_and_cart_confirmation(self):
        for left, status in ((1001, "ask"), (1000, "hold"), (1, "hold"), (0, "closed")):
            self.db = self.register(f"left{left}.db")
            self.schedule()
            self.at(END - left)
            q = app.refresh(self.db, page(FRESH))
            self.assertEqual(q["status"], status)
            if status == "ask":
                self.assertEqual(self.quote(q)["until"], END)
            else:
                self.assertEqual(self.call("claim", ttl=2000), w.EMPTY)
        self.db = self.register("later.db")
        q = self.ask()
        self.at(END - 1000)
        self.assertEqual(self.call("due"), {"status": "closed"})
        with self.assertRaises(ValueError):
            self.quote(q)

    def test_public_and_cart_failures_do_not_create_a_ready_item(self):
        for j, (kwargs, status) in enumerate(
            (
                ({"available": False}, "skip"),
                ({"fee": 4001}, "skip"),
                ({"fee": 3999}, "refresh"),
                ({"revision": True}, "hold"),
                ({"checked": CUT - 1}, "hold"),
                ({"checked": CUT + 1}, "hold"),
                ({"scope": ["Other", "CL-101", "04524"]}, "hold"),
                ({"until": CUT + 1000}, "hold"),
                ({"available": 1}, "hold"),
            )
        ):
            self.db = self.register(f"quote{j}.db")
            q = self.ask()
            self.assertEqual(self.quote(q, **kwargs)["status"], status)
            self.assertEqual(self.call("read"), w.EMPTY)
            with self.assertRaises(ValueError):
                self.quote(q)

    def test_expired_jobs_cannot_supply_next_quote(self):
        for ready in (False, True):
            self.db = self.register(f"expired{ready}.db")
            q = self.ask()
            if ready:
                self.quote(q)
                grant = self.call("claim", ttl=5500)
                self.assertEqual(grant["lease_until"], END)
            candidate = [5, END - 50, 96000, 4000, True, END + 500]
            self.at(END - 1 if ready else END - 1001)
            self.assertEqual(app.defer(self.db, page(candidate)), {"status": "busy"})
            self.at(END)
            self.assertEqual(self.call("due"), {"status": "closed"})
            self.assertEqual(app.defer(self.db, page(candidate))["at"], END + 500)
            if ready:
                self.assertEqual(self.call("check", handle=grant), {"status": "stale"})
            self.at(END + 500)
            next_q = app.refresh(self.db, page([6, END + 500, *FRESH[2:]]))
            self.assertEqual(next_q["status"], "ask")
            self.assertNotEqual(next_q["ticket"], q["ticket"])
            with self.assertRaises(ValueError):
                self.quote(q)
            self.assertEqual(self.call("due"), next_q)
            self.assertEqual(self.quote(next_q)["revision"], 6)

    def test_conflicting_report_aborts_pending_or_claimed_offer(self):
        for ready in (False, True):
            self.db = self.register(f"conflict{ready}.db")
            q = self.ask()
            self.assertEqual(app.refresh(self.db, page(FRESH)), q)
            if ready:
                msg = self.quote(q)
                self.assertEqual(app.refresh(self.db, page(FRESH)), msg)
                grant = self.call("claim", ttl=2400)
                self.assertEqual(self.call("claim", ttl=2400), {"status": "busy"})
            changed = [4, CUT, 95999, 4001, True, T + 20000]
            self.assertEqual(app.refresh(self.db, page(changed)), app.r.HOLD)
            self.assertEqual(self.call("read"), w.EMPTY)
            self.assertEqual(app.refresh(self.db, page(FRESH)), {"status": "closed"})
            with self.assertRaises(ValueError):
                self.quote(q)
            if ready:
                self.assertEqual(
                    self.call("seen", handle=grant, times=[]), {"status": "stale"}
                )

    def test_confirmation_consumes_only_this_return_and_its_past(self):
        self.quote(self.ask())
        old = self.call("claim", ttl=2000)
        self.assertEqual(self.call("release", handle=old), {"status": "released"})
        new = self.call("claim", ttl=2000)
        self.assertNotEqual(old["owner"], new["owner"])
        self.assertEqual(old["event"], new["event"])
        self.at(CUT + 1000)
        samples = list(range(CUT, CUT + 1001, 100))
        self.assertEqual(
            self.call("seen", handle=old, times=samples), {"status": "stale"}
        )
        self.assertEqual(
            self.call("seen", handle=new, times=[CUT, CUT + 1000]),
            {"status": "insufficient"},
        )
        ack = self.call("seen", handle=new, times=samples)
        self.assertEqual(ack["status"], "confirmed")
        self.assertEqual(self.call("receipt", event=new["event"]), ack)
        self.assertEqual(self.call("due"), w.EMPTY)
        expiry = CUT + 1500
        rows = [FIRST, HIGH, NEAR, FRESH, [5, CUT + 1000, 96000, 4000, True, expiry]]
        self.assertEqual(
            app.defer(self.db, app.page(KEY, rows, "marked"))["at"], expiry
        )
        self.at(expiry)
        self.assertEqual(
            app.refresh(self.db, page([6, expiry, *FRESH[2:]])), {"status": "skip"}
        )
        self.assertEqual(self.call("read"), w.EMPTY)

    def test_missing_history_and_an_explicit_earlier_observation(self):
        for remembered in (False, True):
            self.db = self.register(f"memory{remembered}.db")
            if remembered:
                self.assertEqual(
                    self.call("remember", docs=page(HIGH)), {"status": "stored"}
                )
            self.schedule("html")
            with self.assertRaises(ValueError):
                self.call("remember", docs=page(HIGH))
            self.at(CUT)
            result = app.refresh(self.db, page(FRESH))
            self.assertEqual(result["status"], "ask" if remembered else "incomplete")

    def test_listener_reads_expired_row_once_then_only_on_update(self):
        self.schedule()
        source = Mock()
        source.read.side_effect = [public(NEAR), public(FRESH)]
        source.changed.side_effect = [False, True]
        listener = Listen(self.db, source)
        self.assertIsNone(listener.poll())
        source.read.assert_not_called()
        self.at(CUT)
        self.assertIsNone(listener.poll())
        self.at(CUT + 801)
        self.assertIsNone(listener.poll())
        self.assertEqual(source.read.call_count, 1)
        q = listener.poll()
        self.assertEqual(q["status"], "ask")
        self.assertIsNone(listener.poll())
        self.assertEqual(source.read.call_count, 2)
        self.assertEqual(source.changed.call_count, 2)

    def test_listener_rejects_untrusted_inputs_and_read_failure(self):
        self.schedule()
        self.at(CUT)
        for bad in (
            None,
            public(HIGH),
            public(NEAR) | {"price": [*NEAR[:-1], CUT + 1]},
            public(FRESH) | {"scope": ["Other", "CL-101", "04524"]},
            public(FRESH) | {"raw": True},
            public([4, CUT, 96000, 4000, 1, T + 20000]),
            public([4, CUT + 1, *FRESH[2:]]),
            OSError("no public file"),
        ):
            source = Mock()
            source.read.side_effect = [bad]
            listen = Listen(self.db, source)
            self.assertEqual(listen.poll(), app.r.HOLD)
            self.assertIsNone(listen.poll())
            self.assertEqual(self.call("read"), w.EMPTY)

    def test_revoked_jobs_cannot_be_restarted_or_displayed(self):
        q = self.ask()
        self.quote(q)
        grant = self.call("claim", ttl=2500)
        self.assertEqual(self.call("revoke"), {"status": "revoked"})
        source = Mock()
        self.assertEqual(Listen(self.db, source).poll(), {"status": "revoked"})
        source.read.assert_not_called()
        self.assertEqual(self.schedule(), {"status": "revoked"})
        self.assertEqual(app.refresh(self.db, page(FRESH)), {"status": "revoked"})
        self.assertEqual(self.call("check", handle=grant), {"status": "stale"})
        self.assertEqual(self.call("read"), w.EMPTY)

    def test_resuming_finished_job_is_not_a_live_price_check(self):
        # Negative control: an already assigned ticket is replayed without a
        # source read. The host must invalidate stale terms before display.
        q = self.ask()
        self.at(CUT + 1)
        source = Mock()
        source.read.return_value = public(DEAR)
        self.assertEqual(Listen(self.db, source).poll(), q)
        previous = self.quote(q, checked=CUT)
        self.assertEqual(previous["status"], "ready")
        self.assertEqual(Listen(self.db, source).poll(), previous)
        source.read.assert_not_called()
        self.assertEqual(app.refresh(self.db, page(DEAR)), app.r.HOLD)
        self.assertEqual(self.call("claim", ttl=2300), w.EMPTY)


class IsolatedCLI(unittest.TestCase):
    def setUp(self):
        self.home = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="새 판 "))
        ).resolve()
        self.app = self.home / "Reopen.pyz"
        self.app.write_bytes(bundle.package())

    def run_process(self, *args, data="", status=0, usage_error=False):
        child = subprocess.run(
            [sys.executable, "-I", "-S", "-B", self.app, *args],
            cwd=self.home,
            input=data,
            text=True,
            capture_output=True,
            timeout=6,
            check=False,
        )
        self.assertEqual(child.returncode, status, child.stderr)
        if usage_error:
            self.assertIn("--consent", child.stderr)
        else:
            self.assertEqual(child.stderr, "")
        return [json.loads(line) for line in child.stdout.splitlines()]

    def test_demo_restarts_and_requires_a_fresh_quote(self):
        self.assertEqual(
            self.run_process("demo"),
            [
                {
                    "expired": 3,
                    "restarted": True,
                    "renewal": 4,
                    "cart": "simulated",
                    "total": 100000,
                    "candidate": "ready",
                    "alerts": 0,
                    "orders": 0,
                }
            ],
        )

    def test_invalid_wire_frames_do_not_change_consent(self):
        db = self.home / "기기.db"
        first = self.home / "공개.csv"
        now = w.now()
        row = [1, now, 95000, 4000, True, now + 25000]
        first.write_text(app.r.csv(KEY, [row]), encoding="ascii")
        self.assertEqual(self.run_process("page", first, "html"), [page(row)])
        self.assertEqual(
            self.run_process("start", db, first, "100000", status=2, usage_error=True),
            [],
        )
        self.assertFalse(db.exists())
        self.assertEqual(
            self.run_process("start", db, first, "100000", "--consent"),
            [{"status": "watching", "revision": 1}],
        )
        bad = '{"op":"read","op":"revoke"}\n{"op":"revoke","extra":1}\n{"op":"claim","ttl":2.0}\n'
        self.assertEqual(
            self.run_process("listen", db, data=bad + '{"op":"due"}\n'),
            [app.r.HOLD] * 3 + [w.EMPTY],
        )
        self.assertEqual(
            self.run_process("listen", db, data='{"op":"revoke"}', status=2),
            [app.r.HOLD],
        )
        self.assertEqual(
            self.run_process("listen", db, data='{"op":"due"}\n'), [w.EMPTY]
        )
