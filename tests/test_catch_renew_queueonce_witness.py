"""An interrupted writer can be recovered only by its original, still-live host."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from tools import offerwatch_renew_queueonce_witness as w

q = w.queue
KEY = {"sku": "OW-A", "event": "H7"}
WON = {"state": "won", "writerAnswered": True}
RECOVERED = {"state": "won", "writerAnswered": False}

# Only this disposable process exits, with a private database and no display.
# Hook the real transaction so the first exit loses both the spend and the mark.
CUT = """
import json, os, sys
from contextlib import contextmanager
from tools import offerwatch_renew_queueonce_witness as w
db,path,cut=sys.argv[1:]
req,mark=json.load(sys.stdin)
original=w.transaction
@contextmanager
def stop(con_db, con_path):
    with original(con_db,con_path) as con:
        yield con
        row=con.execute("SELECT state,token FROM box").fetchone()
        w.need(row == ("spent","host-"+mark))
        if cut=="before":os._exit(73)
    os._exit(74)
if cut in ("before","after"):
    w.transaction=stop
    w.record(db,path,req,mark)
else:
    key={k:req[k] for k in ("sku","event")}
    def commit(*args):
        w.need(w.record(*args))
        if cut=="host":os._exit(75)
        return True
    answer=w.finish(db,path,key,req["token"],commit=commit)
    w.need(answer=={"state":"won","writerAnswered":True})
    os._exit(76)
"""


class Witness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name).resolve() / "device.db"
        self.path = self.db.with_suffix(".json")
        # A long lease tolerates real interpreter startup. Boundary tests move
        # the caller's clock explicitly and use an in-process writer.
        self.now = q.agent.clock()
        self.clock = self.enterContext(
            patch.object(q.agent, "clock", wraps=q.agent.clock)
        )
        self.doc = q.agent.example(self.now)
        self.write()
        self.initial, self.owner = self.reserve(KEY)
        self.token = self.owner["token"]
        self.req = {**KEY, "op": "finish", "verdict": "accept", "token": self.token}

    def write(self, **changes):
        self.doc["watches"][0].update(changes)
        self.path.write_text(json.dumps(self.doc))

    def reserve(self, key):
        def ask(op, **kw):
            return q.request(self.db, self.path, {**key, "op": op, **kw})

        first = ask("claim", ttl=60000)
        self.assertEqual(first["state"], "owner")
        self.assertEqual(
            ask("resolve", token=first["token"], verdict="accept"), {"state": "queued"}
        )
        owner = ask("take", ttl=60000)
        self.assertEqual(owner["state"], "owner")
        return first, owner

    def row(self):
        with closing(sqlite3.connect(self.db)) as con:
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            return con.execute(
                "SELECT state,token FROM box WHERE sku=? AND event=?",
                (KEY["sku"], KEY["event"]),
            ).fetchone()

    def finish(self, commit=w.record):
        return w.finish(self.db, self.path, KEY, self.token, commit=commit)

    def cut(self, where, req, mark):
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-c",
                CUT,
                str(self.db),
                str(self.path),
                where,
            ],
            cwd=Path(__file__).resolve().parents[1],
            input=json.dumps([req, mark]).encode(),
            capture_output=True,
            timeout=12,
            check=False,
        )
        self.assertEqual(
            run.returncode,
            {"before": 73, "after": 74, "host": 75, "spent": 76}[where],
            run.stderr,
        )
        self.assertEqual(run.stdout, b"")

    def test_actual_writer_private_pipe_and_single_consumption(self):
        with patch.object(w.subprocess, "run", wraps=subprocess.run) as child:
            self.assertEqual(w.finish(self.db, self.path, KEY, self.token), WON)
        child.assert_called_once()
        req, nonce = json.loads(child.call_args.kwargs["input"])
        self.assertEqual(req, self.req)
        self.assertRegex(nonce, "^[a-f0-9]{48}$")
        for secret in (nonce, self.token):
            self.assertNotIn(secret, " ".join(child.call_args.args[0]))
        self.assertEqual(self.row(), ("spent", ""))
        self.assertEqual(self.finish(), q.HOLD)
        self.assertEqual(q.request(self.db, self.path, self.req), q.STALE)

    def test_interrupted_before_commit_rolls_back(self):
        def interrupted(db, path, req, mark):
            self.cut("before", req, mark)

        self.assertEqual(self.finish(interrupted), q.HOLD)
        self.assertEqual(self.row(), ("checking", self.token))
        self.assertEqual(self.finish(), WON)

    def test_interrupted_after_commit_is_recoverable(self):
        def interrupted(db, path, req, mark):
            self.cut("after", req, mark)
            self.assertEqual(self.row(), ("spent", "host-" + mark))

        self.assertEqual(self.finish(interrupted), RECOVERED)
        self.assertEqual(self.row(), ("spent", ""))
        self.assertEqual(self.finish(), q.HOLD)

    def test_timeout_after_commit(self):
        def timeout(*args):
            self.assertTrue(w.record(*args))
            raise subprocess.TimeoutExpired("writer", 3)

        self.assertEqual(self.finish(timeout), RECOVERED)
        self.assertEqual(self.row(), ("spent", ""))

    def test_dead_host_leaves_no_replayable_grant(self):
        self.cut("host", self.req, None)
        state, old = self.row()
        self.assertEqual(state, "spent")
        self.assertRegex(old, "^host-[a-f0-9]{48}$")

        def replay(db, path, req, mark):
            self.assertNotEqual("host-" + mark, old)
            return True

        self.assertEqual(self.finish(replay), q.HOLD)
        self.assertEqual(self.finish(), q.HOLD)
        self.assertEqual(self.row(), ("spent", old))
        self.assertEqual(q.request(self.db, self.path, {"op": "list"})["items"], [])

    def test_host_exit_after_grant_still_loses_display(self):
        self.cut("spent", self.req, None)
        self.assertEqual(self.row(), ("spent", ""))
        self.assertEqual(self.finish(), q.HOLD)

    def test_positive_reply_is_not_a_commit(self):
        self.assertEqual(self.finish(lambda *_: True), q.HOLD)
        self.assertEqual(self.row(), ("checking", self.token))
        self.assertEqual(self.finish(), WON)
        self.assertEqual(self.finish(lambda *_: True), q.HOLD)

    def test_wrong_nonce(self):
        def wrong(db, path, req, mark):
            other = ("b" if mark[0] == "a" else "a") + mark[1:]
            self.assertTrue(w.record(db, path, req, other))
            return True

        self.assertEqual(self.finish(wrong), q.HOLD)
        self.assertTrue(self.row()[1].startswith("host-"))
        self.assertEqual(self.finish(), q.HOLD)

    def test_another_presenter_committed_without_a_witness(self):
        def legacy(db, path, req, mark):
            self.assertEqual(q.request(db, path, req), {"state": "won"})
            return True

        self.assertEqual(self.finish(legacy), q.HOLD)
        self.assertEqual(self.row(), ("spent", ""))

    def test_mark_must_also_match_item_and_event(self):
        other = {"sku": "OW-B", "event": "K2"}
        self.doc["watches"][1]["hint"]["reviewAt"] = self.now
        self.write()
        _, worker = self.reserve(other)

        def crossed(db, path, req, mark):
            self.assertTrue(
                w.record(db, path, {**req, **other, "token": worker["token"]}, mark)
            )
            return True

        self.assertEqual(self.finish(crossed), q.HOLD)
        self.assertEqual(self.row(), ("checking", self.token))
        self.assertEqual(self.finish(), WON)

    def test_simultaneous_callers_with_swapped_answers(self):
        # Both start with the same real presenter token. Only one writer spends
        # it. Delay both replies until the two transactions have finished.
        barrier = Barrier(2, timeout=5)

        def caller(_):
            outcomes = []

            def crossed(*args):
                committed = w.record(*args)
                outcomes.append(committed)
                barrier.wait()
                return not committed

            grant = self.finish(crossed)
            self.assertEqual(len(outcomes), 1)
            return outcomes[0], grant

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(caller, range(2)))
        self.assertCountEqual(replies, [(True, RECOVERED), (False, q.HOLD)])
        self.assertEqual(self.row(), ("spent", ""))

    def test_invalid_shapes_and_insufficient_roles(self):
        for key, token in (
            ({**KEY, "extra": 0}, self.token),
            (KEY, None),
            (KEY, "x" * 32),
            (KEY, self.initial["token"]),
            ({**KEY, "event": "K2"}, self.token),
        ):
            with self.subTest(key=key, token_type=type(token)):
                self.assertEqual(
                    w.finish(self.db, self.path, key, token, commit=w.record), q.HOLD
                )
        for req, mark in [
            (self.req, "0" * 47),
            (self.req, "0" * 49),
            (self.req, "A" * 48),
            (dict(self.req, verdict="retry"), "0" * 48),
            (dict(self.req, op="resolve"), "0" * 48),
        ]:
            with self.assertRaises(ValueError):
                w.record(self.db, self.path, req, mark)
        self.assertEqual(self.row(), ("checking", self.token))

    def test_writer_rejects_ambiguous_and_oversize_pipe_input(self):
        valid = json.dumps([self.req, "f" * 48]).encode()
        duplicate = valid.replace(b"{", b'{"verdict":"reject",', 1)
        for raw in (duplicate, valid.ljust(4097)):
            child = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "-m",
                    w.__name__,
                    str(self.db),
                    str(self.path),
                ],
                cwd=Path(__file__).resolve().parents[1],
                input=raw,
                capture_output=True,
                timeout=12,
                check=True,
            )
            self.assertEqual(child.stdout, b"hold\n")
            self.assertEqual(child.stderr, b"")
            self.assertEqual(self.row(), ("checking", self.token))

    def test_expired_lease_requires_new_presenter(self):
        self.clock.return_value = self.owner["until"]
        self.assertEqual(self.finish(), q.HOLD)
        new = q.request(self.db, self.path, {**KEY, "op": "take", "ttl": 500})
        self.assertEqual(new["state"], "owner")
        self.assertEqual(self.finish(), q.HOLD)
        self.assertEqual(
            w.finish(self.db, self.path, KEY, new["token"], commit=w.record), WON
        )

    def test_consumption_after_lease_before_event_deadline(self):
        self.clock.return_value = self.owner["until"] - 1

        def delayed(*args):
            self.assertTrue(w.record(*args))
            self.clock.return_value += 1

        self.assertEqual(self.finish(delayed), RECOVERED)

    def test_deadline_after_writer_commit(self):
        def late(*args):
            self.assertTrue(w.record(*args))
            self.clock.return_value = self.doc["watches"][0]["until"]

        self.assertEqual(self.finish(late), q.HOLD)
        self.assertTrue(self.row()[1].startswith("host-"))

    def test_clock_before_commit_cannot_consume(self):
        self.clock.return_value = self.owner["until"] - 100

        def back(*args):
            self.assertTrue(w.record(*args))
            self.clock.return_value -= 1

        self.assertEqual(self.finish(back), q.HOLD)
        self.assertTrue(self.row()[1].startswith("host-"))

    def test_consent_withdrawal_after_commit(self):
        def revoke(*args):
            self.assertTrue(w.record(*args))
            self.write(state="revoked")
            return True

        self.assertEqual(self.finish(revoke), q.HOLD)
        self.write(state="active")
        self.assertEqual(self.finish(), q.HOLD)

    def test_withdrawal_immediately_after_consumption(self):
        original = w.transaction

        @contextmanager
        def withdraw(db, path):
            with original(db, path) as con:
                yield con
                state, token = con.execute("SELECT state,token FROM box").fetchone()
            if state == "spent" and token == "":
                self.write(state="revoked")

        with patch.object(w, "transaction", withdraw):
            self.assertEqual(self.finish(), q.HOLD)
        self.assertEqual(self.row(), ("spent", ""))
        self.write(state="active")
        self.assertEqual(self.finish(), q.HOLD)

    def test_revoked_before_call_never_invokes_writer(self):
        def unexpected(*args):
            self.fail("writer ran for a revoked watch")

        self.write(state="revoked")
        self.assertEqual(self.finish(unexpected), q.HOLD)
        self.assertEqual(self.row(), ("checking", self.token))

    def test_revision_change_after_commit(self):
        def replace(*args):
            self.assertTrue(w.record(*args))
            self.write(cost=601)
            return True

        self.assertEqual(self.finish(replace), q.HOLD)
        self.assertTrue(self.row()[1].startswith("host-"))

    def test_non_private_database_is_refused(self):
        self.db.chmod(0o644)
        self.assertEqual(self.finish(), q.HOLD)
        self.db.chmod(0o600)
        self.assertEqual(self.row(), ("checking", self.token))
        self.assertEqual(self.finish(), WON)
