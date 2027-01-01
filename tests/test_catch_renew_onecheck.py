"""Single-device admission, explicit recovery and a no-upload estimate."""

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_onecheck as gate
from tools import offerwatch_renew_onecheck_inbox as inbox
from tools import offerwatch_renew_onecheck_measure as estimate

NOW = 1800000000000
KEY = {"sku": "OW-A", "event": "H7"}


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.db = root / "기기 ?#.db"
        self.path = root / "watch.json"
        self.doc = gate.agent.example(NOW)
        self.row = self.doc["watches"][0]
        self.publish()
        end = patch.object(gate.agent, "clock", return_value=NOW)
        self.clock = end.start()
        self.addCleanup(end.stop)

    def publish(self, **kw):
        self.row.update(kw)
        self.path.write_text(json.dumps(self.doc))

    def call(self, req):
        return gate.request(self.db, self.path, req)

    def claim(self, **kw):
        return self.call({**KEY, "op": "claim", "ttl": 600, **kw})

    def finish(self, t, verdict="accept", **kw):
        return self.call(
            {**KEY, "op": "resolve", "token": t["token"], "verdict": verdict, **kw}
        )["state"]

    def inspect(self):
        return inbox.read(self.db, self.path)

    def test_race(self):
        with ThreadPoolExecutor(max_workers=12) as pool:
            claims = list(pool.map(lambda _: self.claim(), range(12)))
            self.assertEqual(
                sorted(r["state"] for r in claims), ["owner"] + ["wait"] * 11
            )
            (winner,) = [c for c in claims if "token" in c]
            answers = list(pool.map(self.finish, [winner] * 12))
        self.assertEqual(sorted(answers), ["stale"] * 11 + ["won"])
        self.assertEqual(self.db.stat().st_mode & 0o077, 0)
        self.assertEqual(self.claim(), {"state": "done"})
        self.assertEqual(self.inspect(), {"state": "ready", "items": [KEY]})

    def test_boundaries(self):
        old = self.claim()
        self.clock.return_value = NOW + 599
        self.assertEqual(self.claim(), {"state": "wait", "until": NOW + 600})
        self.clock.return_value += 1
        self.assertEqual(self.finish(old), "stale")
        new = self.claim()
        self.assertNotEqual(old["token"], new["token"])
        self.assertEqual(self.finish(old), "stale")
        self.assertEqual(self.finish(new), "won")

    def test_permission_changed(self):
        old = self.claim()
        self.publish(state="revoked")
        self.assertEqual(self.finish(old), "stale")
        self.assertEqual(self.claim(), gate.HOLD)
        self.clock.return_value += 1
        self.publish(state="active", receivedAt=NOW + 1, hint={"reviewAt": NOW + 1})
        self.assertEqual(self.claim(receivedAt=NOW), gate.HOLD)
        new = self.claim(receivedAt=NOW + 1)
        self.assertEqual(self.finish(old), "stale")
        self.assertEqual(self.finish(new), "won")

    def test_defer(self):
        self.assertEqual(self.claim(sku="OW-B"), gate.HOLD)
        self.assertEqual(self.claim(sku="OW-C"), gate.HOLD)
        self.clock.return_value = NOW + 599400
        self.assertEqual(self.claim(), gate.HOLD)
        self.clock.return_value -= 1
        claim = self.claim(ttl=5000)
        self.assertEqual(claim["until"], NOW + 600000)
        self.clock.return_value = claim["until"]
        self.assertEqual(self.finish(claim), "stale")

    def test_retry_then_reject(self):
        old = self.claim()
        self.assertEqual(self.finish(old, "retry"), "retry")
        self.assertEqual(self.finish(old), "stale")
        self.assertEqual(self.finish(self.claim(), "reject"), "rejected")
        self.assertEqual(self.claim()["state"], "done")
        self.publish(cost=601)
        self.assertEqual(self.finish(self.claim()), "won")
        self.publish(cost=602)
        self.assertEqual(self.claim()["state"], "done")
        self.assertEqual(self.inspect(), {"state": "ready", "items": []})

    def test_disappear(self):
        self.assertEqual(self.inspect()["state"], "hold")
        self.assertFalse(self.db.exists())
        job = self.claim()
        self.assertEqual(self.inspect()["items"], [])
        self.assertEqual(self.finish(job), "won")
        for state in ["active", "checked", "revoked"]:
            self.publish(state=state)
            self.assertEqual(
                self.inspect(),
                {"state": "ready", "items": [KEY] if state == "active" else []},
            )
        self.publish(state="active")
        self.clock.return_value = NOW + 599400
        self.assertEqual(self.inspect()["items"], [])

    def test_ambiguous(self):
        for e in ["H7", "K2"]:
            self.assertEqual(self.finish(self.claim(event=e), event=e), "won")
        self.assertEqual(self.inspect(), {"state": "hold", "items": []})

    def test_rollback(self):
        self.clock.return_value += 20
        token = self.claim()
        self.clock.return_value -= 1
        self.assertEqual(self.finish(token), "stale")
        self.assertEqual(self.claim(), gate.HOLD)

    def test_wrong(self):
        for req in [None, {}, dict(KEY), [], 0]:
            self.assertEqual(self.call(req), gate.HOLD)
        for kwargs in [
            {"ttl": True},
            {"ttl": 49},
            {"ttl": 60001},
            {"event": "x/y"},
            {"unknown": 1},
            {"receivedAt": True},
            {"op": "accept"},
        ]:
            self.assertEqual(self.claim(**kwargs), gate.HOLD)
        self.assertFalse(self.db.exists())
        self.path.write_text('{"watches":[],"watches":[]}')
        self.assertEqual(self.claim(), gate.HOLD)
        self.assertEqual(self.inspect()["state"], "hold")

    def test_foreign_db(self):
        with sqlite3.connect(self.db) as con:
            con.execute("create table unrelated(x)")
        con.close()
        self.db.chmod(0o600)
        self.assertEqual(self.claim(), gate.HOLD)
        self.assertEqual(self.inspect()["state"], "hold")

    def test_folder(self):
        self.db.parent.chmod(0o755)
        self.assertEqual(self.claim(), gate.HOLD)
        self.assertFalse(self.db.exists())
        self.db.parent.chmod(0o700)
        self.db.symlink_to(self.path)
        self.assertEqual(self.claim(), gate.HOLD)
        self.assertEqual(self.inspect()["state"], "hold")
        self.assertEqual(json.loads(self.path.read_bytes()), self.doc)

    def test_rpc(self):
        self.finish(self.claim())
        m = {
            "jsonrpc": "2.0",
            "method": "resources/read",
            "params": {"uri": inbox.URI},
            "id": 2,
        }

        def run(**kw):
            return inbox.rpc(self.db, self.path, {**m, **kw})

        self.assertEqual(
            json.loads(run()["result"]["contents"][0]["text"])["items"], [KEY]
        )
        self.assertIn("error", run(method="tools/call"))
        self.assertIn("error", run(params={"uri": inbox.URI, "scope": "all"}))
        self.assertNotIn(str(self.db), json.dumps(run()))


class Estimates(unittest.TestCase):
    def calc(self, s):
        return estimate.calculate(
            ("revision,event,accept,reject,unknown\n" + s).encode()
        )

    def test_no_gain(self):
        d = self.calc("1,E,0,1,0\n2,E,1,0,0")
        self.assertEqual(d["ifOnePerApprovedEvent"], 2)
        self.assertEqual(d["consistentEventsWithApproval"], 1)
        self.assertFalse(d["tenfoldVsIndependent"])

    def test_incomplete(self):
        for unsafe in ("1,2,0", "2,0,1", "0,0,3"):
            d = self.calc("1,E,12,0,0\n2,X,10,0,0\n3,E," + unsafe)
            self.assertEqual(
                (
                    d["checks"],
                    d["ifOnePerApprovedEvent"],
                    d["unresolvedEvents"],
                    d["maxSavedBySingleEvent"],
                ),
                (25, 16, 1, 9),
            )

    def test_strong_baseline(self):
        d = self.calc("1,E,12,0,0\n2,E,12,0,0\n3,K,12,0,0")
        self.assertEqual(
            (d["checks"], d["ifOnePerRevision"], d["ifOnePerApprovedEvent"]), (36, 3, 2)
        )
        self.assertTrue(d["tenfoldVsIndependent"])
        self.assertFalse(d["tenfoldVsRevision"])

    def test_nonpositive_or_repeated(self):
        for s in (
            "",
            "0,X,1,0,0",
            "1,X,0,0,0",
            "1,E,1,0,0\n1,E,2,0,0",
            "1,E,01,0,0",
            "1,E,999999,1,0",
            "1,x@y,1,0,0",
            "1,E,0,0,-2",
            "1,E,0,0,1,other",
        ):
            with self.assertRaises(ValueError):
                self.calc(s)
