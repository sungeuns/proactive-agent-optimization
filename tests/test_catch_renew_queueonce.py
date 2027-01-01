"""Faults on each side of a queue commit and of the irreversible grant."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_queueonce as q

KEY = {"sku": "OW-A", "event": "H7"}
NOW = 1800000000000


class Device(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name).resolve() / "local.db"
        self.path = self.db.with_suffix(".json")
        self.doc = q.agent.example(NOW)
        self.row = self.doc["watches"][0]
        self.write()
        p = patch.object(q.agent, "clock", return_value=NOW)
        self.clock = p.start()
        self.addCleanup(p.stop)

    def write(self, **kw):
        self.row.update(kw)
        self.path.write_text(json.dumps(self.doc))

    def ask(self, op, **kw):
        return q.request(self.db, self.path, {"op": op, **KEY, **kw})

    def pending(self):
        return q.request(self.db, self.path, {"op": "list"})

    def commit(self, owner, verdict="accept", step="resolve", **kw):
        return self.ask(step, token=owner["token"], verdict=verdict, **kw)["state"]

    def stage(self):
        owner = self.ask("claim", ttl=600, receivedAt=self.clock.return_value)
        self.assertEqual(owner["state"], "owner")
        self.assertEqual(self.commit(owner), "queued")
        return owner

    def take(self):
        return self.ask("take", ttl=500)

    def replace(self):
        self.clock.return_value += 1
        when = self.clock.return_value
        self.write(receivedAt=when, hint={"reviewAt": when})

    def test_roles(self):
        self.assertEqual(self.pending(), q.HOLD)
        self.assertFalse(self.db.exists())
        initial = self.stage()
        self.assertEqual(self.ask("claim", ttl=100), q.DONE)
        self.assertEqual(self.pending(), {"state": "ready", "items": [KEY]})
        owner = self.take()
        self.assertEqual(self.commit(initial, step="finish"), "stale")
        self.assertEqual(self.commit(owner), "stale")
        self.assertEqual(self.commit(owner, step="finish"), "won")
        self.assertEqual(self.pending(), {"state": "ready", "items": []})
        self.assertEqual(self.take(), q.DONE)
        self.assertEqual(self.commit(owner, step="finish"), "stale")

    def test_exclusive(self):
        self.stage()
        with ThreadPoolExecutor(max_workers=12) as pool:
            jobs = list(pool.map(lambda _: self.take(), range(12)))
            self.assertEqual(
                sorted(t["state"] for t in jobs), ["owner"] + ["wait"] * 11
            )
            (claim,) = [t for t in jobs if "token" in t]
            self.assertEqual(self.pending()["items"], [KEY])
            answers = list(
                pool.map(lambda _: self.commit(claim, step="finish"), range(12))
            )
        self.assertEqual(sorted(answers), ["stale"] * 11 + ["won"])

    def test_revocation(self):
        self.stage()
        owner = self.take()
        self.write(state="revoked")
        self.assertEqual(self.pending()["items"], [])
        self.assertEqual(self.take(), q.HOLD)
        self.assertEqual(self.commit(owner, step="finish"), "stale")

    def test_newer_revision(self):
        self.stage()
        old = self.take()
        self.replace()
        self.assertEqual(self.take(), q.HOLD)
        self.assertEqual(self.pending()["items"], [])
        self.assertEqual(self.ask("claim", ttl=600, receivedAt=NOW), q.DONE)
        self.stage()
        self.assertEqual(self.commit(old, step="finish"), "stale")
        self.assertEqual(self.commit(self.take(), step="finish"), "won")
        self.replace()
        self.assertEqual(self.ask("claim", ttl=600, receivedAt=NOW + 2), q.DONE)
        self.assertEqual(self.pending()["items"], [])

    def test_reject_and_retry(self):
        owner = self.ask("claim", ttl=700)
        self.assertEqual(self.commit(owner, "retry"), "retry")
        self.stage()
        self.assertEqual(self.commit(self.take(), "retry", "finish"), "retry")
        self.assertEqual(self.commit(self.take(), "reject", "finish"), "rejected")
        self.assertEqual(self.take(), q.DONE)
        self.assertEqual(self.pending()["items"], [])
        self.replace()
        self.stage()

    def test_no_shadow_grant(self):
        self.stage()
        other = self.ask("claim", event="K2", ttl=600)
        self.assertEqual(self.commit(other, event="K2"), "hold")
        self.assertEqual(self.pending()["items"], [KEY])
        self.assertEqual(self.ask("take", event="K2", ttl=900), q.HOLD)
        self.replace()
        other = self.ask("claim", event="K2", ttl=600)
        self.assertEqual(self.commit(other, event="K2"), "queued")
        self.assertEqual(self.pending()["items"], [{**KEY, "event": "K2"}])

    def test_expiry_and_old_token(self):
        self.stage()
        owner = self.take()
        self.clock.return_value = NOW + 499
        self.assertEqual(self.take(), {"state": "wait", "until": NOW + 500})
        self.clock.return_value += 1
        self.assertEqual(self.commit(owner, step="finish"), "stale")
        newest = self.take()
        self.assertEqual(self.commit(owner, step="finish"), "stale")
        self.assertEqual(self.commit(newest, step="finish"), "won")

    def test_check_cost(self):
        self.stage()
        self.clock.return_value = NOW + 599400
        self.assertEqual(self.take(), q.HOLD)
        self.assertEqual(self.pending()["items"], [])

    def test_clock_regression(self):
        self.clock.return_value += 2
        self.replace()
        self.stage()
        self.clock.return_value += 7
        owner = self.take()
        self.clock.return_value -= 1
        self.assertEqual(self.pending(), q.HOLD)
        self.assertEqual(self.take(), q.HOLD)
        self.assertEqual(self.commit(owner, step="finish"), "stale")

    def test_response_only(self):
        req = {**KEY, "op": "claim", "ttl": 500}
        old = q.gate.request(self.db, self.path, req)
        self.assertEqual(old["state"], "owner")
        self.assertEqual(self.pending(), q.HOLD)
        self.assertEqual(self.take(), q.HOLD)
        self.assertEqual(self.ask("claim", ttl=500), q.HOLD)

    def test_old_app(self):
        self.stage()
        self.assertEqual(
            q.gate.request(self.db, self.path, {**KEY, "op": "claim", "ttl": 500}),
            q.HOLD,
        )

    def test_invalid(self):
        for request in (
            None,
            [],
            "list",
            {"op": "list", "extra": 0},
            {**KEY, "op": "take", "ttl": True},
            {**KEY, "op": "claim", "ttl": 50, "receivedAt": False},
            {**KEY, "op": "take", "ttl": 100, "receivedAt": NOW},
            {**KEY, "op": "finish", "token": "?"},
        ):
            self.assertEqual(q.request(self.db, self.path, request), q.HOLD)
        self.assertFalse(self.db.exists())

    def test_damaged(self):
        self.stage()
        self.path.write_text('{"format":0,"format":1}')
        self.assertEqual(self.pending(), q.HOLD)
        self.write()
        self.db.write_bytes(b"bad file")
        self.assertEqual(self.pending(), q.HOLD)
        self.assertEqual(self.take(), q.HOLD)


# The callback kills only the isolated test worker, without connection cleanup.
KILL = """
import os,sys,json,sqlite3
from tools import offerwatch_renew_queueonce as q
db,watch,boundary=sys.argv[1:]
req=json.load(sys.stdin)
con=sqlite3.connect(db,isolation_level=None)
q.initialize(con)
def checkpoint(sql):
 if boundary=='middle' and sql.startswith("INSERT INTO box"):os._exit(73)
con.set_trace_callback(checkpoint)
result=(q.stage if req["op"]=="resolve" else q.present)(con,watch,req)
q.need(result["state"] in ("queued","won"))
if boundary=="uncommitted":os._exit(74)
con.commit()
os._exit(75)
"""


class PowerCut(unittest.TestCase):
    def test_at_commit(self):
        for step in ("resolve", "finish"):
            for cut in ("middle", "uncommitted", "committed"):
                if step == "finish" and cut == "middle":
                    continue
                with (
                    self.subTest(step=step, cut=cut),
                    tempfile.TemporaryDirectory() as td,
                ):
                    root = Path(td).resolve()
                    db = root / "queue.db"
                    watch = root / "r.json"
                    watch.write_text(json.dumps(q.agent.example(q.agent.clock())))
                    job = q.request(db, watch, {**KEY, "op": "claim", "ttl": 60000})
                    req = {
                        **KEY,
                        "op": "resolve",
                        "token": job["token"],
                        "verdict": "accept",
                    }
                    if step == "finish":
                        self.assertEqual(q.request(db, watch, req)["state"], "queued")
                        job = q.request(db, watch, {**KEY, "op": "take", "ttl": 60000})
                        req.update(op="finish", token=job["token"])
                    child = subprocess.run(
                        [
                            sys.executable,
                            "-B",
                            "-S",
                            "-c",
                            KILL,
                            str(db),
                            str(watch),
                            cut,
                        ],
                        input=json.dumps(req).encode(),
                        timeout=15,
                        check=False,
                        cwd=Path(__file__).resolve().parents[1],
                    )
                    self.assertEqual(
                        child.returncode,
                        {"middle": 73, "uncommitted": 74, "committed": 75}[cut],
                    )
                    with sqlite3.connect(db) as con:
                        self.assertEqual(
                            con.execute("PRAGMA integrity_check").fetchone(), ("ok",)
                        )
                        phase = con.execute("SELECT phase FROM work").fetchone()[0]
                        queue = con.execute("SELECT state FROM box").fetchall()
                    con.close()
                    accepted = step == "finish" or cut == "committed"
                    self.assertEqual(phase, "accepted" if accepted else "open")
                    expected = (
                        [("queued",)]
                        if step == "resolve"
                        else [("spent" if cut == "committed" else "checking",)]
                    )
                    self.assertEqual(queue, expected if accepted else [])
                    self.assertEqual(
                        q.request(db, watch, req)["state"],
                        "stale"
                        if cut == "committed"
                        else "queued"
                        if step == "resolve"
                        else "won",
                    )
