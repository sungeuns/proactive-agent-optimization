"""Replay the real seller series, including skipped prices and independent withdrawal."""

import concurrent.futures
import itertools
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_dropline as x
from tools import offerwatch_renew_dropline as tool

NOW = 1780000000000


def change(i, amount, at):
    return tool.CHANNEL | {"rev": i, "amount": amount, "at": at}


class Local(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.shop = self.root / "seller.db"
        self.client = self.root / "agent.db"
        self.t = NOW
        self.base = self.call("seller", change(0, 120000, self.t))
        self.config = {"frame": self.base, "cap": 110000}
        self.call("enroll", self.config)
        self.t += 50

    def call(self, name, row=None):
        p = self.shop if name in ("seller", "current", "publish") else self.client
        return tool.transact(p, name, row, lambda: self.t)

    def test_restart_and_withdraw(self):
        self.assertEqual(self.client.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.call("enroll", self.config)
        low = self.call("publish", change(1, 110000, self.t))
        self.assertEqual(low, self.call("publish", change(1, 110000, self.t)))
        self.assertEqual(self.call("listen", low)["status"], "check")
        self.t += 100
        self.call("publish", change(2, 120000, self.t))
        self.t += 100
        self.call("publish", change(3, 110000, self.t))
        self.assertEqual(self.call("listen", self.call("current"))["rev"], 3)
        with self.assertRaises(ValueError):
            self.call("listen", low)
        with self.assertRaises(ValueError):
            self.call("quote", change(1, 110000, self.t) | {"until": self.t + 300})
        self.assertEqual(self.call("retire")["status"], "retired")
        self.assertEqual(
            self.call("quote", change(3, 110000, self.t) | {"until": self.t + 300}),
            {"status": "retired"},
        )
        self.assertEqual(self.call("listen", low), {"status": "retired"})
        self.assertEqual(self.call("status"), {"status": "retired"})

    def test_reject_conflicts(self):
        for bad in [
            {"rev": True},
            {"rev": 4},
            {"sku": "changed"},
            {"at": self.t + 1},
            {"amount": 120000},
            {"amount": True},
        ]:
            with self.assertRaises(ValueError):
                self.call("publish", change(1, 101000, self.t) | bad)
        self.assertEqual(self.call("current"), self.base)
        event = self.call("publish", change(1, 101000, self.t))
        for bad in [
            {"peaks": []},
            {"peaks": [[0, 140000]]},
            {"at": self.t + 1},
            {"shop": "Other"},
        ]:
            with self.assertRaises(ValueError):
                self.call("listen", event | bad)
        with self.assertRaises(ValueError):
            tool.decode(b'{"rev":2,"rev":3}')
        self.assertNotIn("cap", self.call("listen", event))
        q = change(1, 101000, self.t) | {"until": self.t + 500}
        for bad in [
            {"sku": "X"},
            {"amount": 103000},
            {"at": self.t - 1},
            {"until": self.t + 1001},
            {"until": self.t},
        ]:
            with self.assertRaises(ValueError):
                self.call("quote", q | bad)
        self.assertEqual(self.call("quote", q)["entry"], 1)
        self.assertEqual(self.call("listen", event)["status"], "quiet")

    def test_serial(self):
        e = self.call("publish", change(1, 105000, self.t))
        self.call("listen", e)
        q = change(1, 105000, self.t) | {"until": self.t + 500}

        def run(_):
            try:
                return self.call("quote", q)["status"]
            except ValueError:
                return "held"

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(run, range(8)))
        self.assertEqual(result.count("reserved"), 1)
        self.assertEqual(result.count("held"), 7)

    def test_edited_while_quote_pending(self):
        first = self.call("publish", change(1, 109000, self.t))
        self.call("listen", first)
        self.t += 60
        second = self.call("publish", change(2, 104000, self.t))
        self.call("listen", second)
        with self.assertRaises(ValueError):
            self.call("quote", change(1, 109000, self.t) | {"until": self.t + 500})
        self.assertEqual(
            self.call("quote", change(2, 104000, self.t) | {"until": self.t + 500})[
                "entry"
            ],
            1,
        )

    def test_permissions(self):
        with self.assertRaises(ValueError):
            tool.transact(self.client, "current", clock=lambda: self.t)
        os.link(self.client, self.root / "extra")
        with self.assertRaises(ValueError):
            self.call("status")
        self.shop.chmod(0o644)
        with self.assertRaises(ValueError):
            self.call("current")

    def test_compare_js(self):
        jobs = []
        for nums in itertools.product((1, 2, 3, 4, 5), repeat=5):
            if any(a == b for a, b in itertools.pairwise(nums)):
                continue
            state = None
            for i, amount in enumerate(nums):
                state = tool.publish(state, change(i, amount, NOW + i), NOW + i)
            answers = []
            for cap in range(1, 6):
                value = None
                for j in range(1, len(nums)):
                    if nums[j] > cap:
                        value = None
                    elif nums[j - 1] > cap:
                        value = j
                answers.append(value)
            jobs.append([nums, state["peaks"], answers])
        js = """const fs=require("fs"),api=require(process.argv[1]),assert=require("node:assert/strict");
        for(const [a,p,out] of JSON.parse(fs.readFileSync(0,"utf8"))){
          let r=api.baseline(a[0]); for(const amount of a.slice(1))r=api.advance(r,amount);
          assert.deepEqual(r.peaks,p);
          assert.deepEqual([1,2,3,4,5].map(c=>api.current(r,c)),out);
        }"""
        self.assertEqual(len(jobs), 1280)
        subprocess.run(
            ["node", "-e", js, str(x.live.LIB)],
            input=tool.encode(jobs),
            check=True,
            timeout=10,
        )

    def test_actual_quotes_replay(self):
        doc = x.frozen()
        frames = doc["frames"]
        for f in frames[1:]:
            self.t = f["end"]
            row = self.call("publish", change(f["rev"], f["amount"], self.t))
            action = self.call("listen", row)["status"]
            if f["amount"] > 110000:
                self.assertEqual(action, "high")
            elif frames[f["rev"] - 1]["amount"] <= 110000:
                self.assertEqual(action, "quiet")
            else:
                self.assertEqual(action, "check")
                seen = next(
                    r
                    for r in doc["checks"]
                    if r["rev"] == f["rev"] and r["mode"] == "notice"
                )
                q = doc["quotes"][seen["id"] - 1]
                self.t = seen["gate"]
                view = self.call(
                    "quote",
                    change(f["rev"], q["amount"], q["end"])
                    | {"until": q["end"] + 1000},
                )
                self.assertEqual(view["status"], "reserved")
                self.assertEqual(view["entry"], f["rev"])
