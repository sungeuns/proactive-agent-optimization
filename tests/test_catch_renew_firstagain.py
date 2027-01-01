"""Clock, store scope, restart, missed rows, actual displays and bounded publisher tests."""

import copy
import itertools
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstagain as core
from optional import catch_renew_firstagain_area as area
from optional import catch_renew_firstagain_compact as compact
from optional import catch_renew_firstagain_peaks as peaks
from tools import offerwatch_renew_firstagain as app
from tools import offerwatch_renew_firstagain_totals as totals


class Return(unittest.TestCase):
    def setUp(self):
        self.watch, self.a, self.b = app.sample()
        self.prev = self.a["extensions"][app.EXT]["rows"][0]
        self.t = self.b["checked_ms"]
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.db = Path(td.name) / "local.sqlite"

    def read(self, op, delta=0, **kwargs):
        return app.transact(self.db, op, kwargs, self.t + delta)

    def test_restart_and_confirmation(self):
        self.assertEqual(self.read("check", cart=self.b)["action"], "inactive")
        self.read("register", -2000, watch=self.watch, cart=self.a)
        self.assertEqual(self.read("check", cart=self.a)["action"], "seen")
        self.assertEqual(self.read("check", cart=self.b)["lastAbove"], 2)
        with self.assertRaises(ValueError):
            self.read("shown", 10, seq=1, shown_ms=self.t)
        self.assertEqual(self.read("check", 15, cart=self.b)["action"], "candidate")
        with self.assertRaises(ValueError):
            self.read("shown", 21, seq=3, shown_ms=self.t + 24)
        self.read("shown", 35, seq=3, shown_ms=self.t + 20)
        self.assertEqual(self.read("check", 50, cart=self.b)["action"], "seen")
        with self.assertRaises(ValueError):
            self.read("check", 50, cart=self.a)
        self.read("cancel", 60)
        self.assertEqual(self.read("check", 70, cart=self.b)["action"], "inactive")

    def test_clock(self):
        check = lambda t: app.evaluate(self.watch, self.prev, self.b, t)
        self.assertEqual(check(self.t + 2499)["action"], "candidate")
        for at in (self.t - 1, self.t + 2500):
            with self.assertRaises(ValueError):
                check(at)
        self.b["extensions"][app.EXT]["rows"][-1][-1] = self.t // 1000 + 1
        with self.assertRaises(ValueError):
            check(self.t + 1000)
        self.assertEqual(check(self.t + 999)["before_ms"], self.t + 1000)

    def test_no_cross_cart(self):
        for change in [
            {"currency": "EUR"},
            {"shop": "other"},
            {"sku": "wrong"},
            {"quantity": True},
            {"price": 95001},
            {"fee": 5001},
            {"stock": 1},
            {"total": 99999},
            {"errors": ["address"]},
            {"extensions": {}},
        ]:
            with self.assertRaises(ValueError):
                app.evaluate(self.watch, self.prev, self.b | change, self.t)
        for key, x in [("enabled", False), ("until", self.t // 1000), ("limit", True)]:
            with self.assertRaises(ValueError):
                app.evaluate(self.watch | {key: x}, self.prev, self.b, self.t)

    def test_ambiguous_gap(self):
        rows = self.b["extensions"][app.EXT]["rows"]
        rows[0][3] += 1
        with self.assertRaises(ValueError):
            app.evaluate(self.watch, self.prev, self.b, self.t)
        rows.pop(0)
        for r in rows:
            r[0] += 5
        self.assertEqual(
            app.evaluate(self.watch, self.prev, self.b, self.t)["action"], "candidate"
        )
        rows.pop(0)
        self.assertEqual(
            app.evaluate(self.watch, self.prev, self.b, self.t)["action"], "gap"
        )

    def test_consecutive(self):
        for x in [True, 0, 3, 4, "2"]:
            b = copy.deepcopy(self.b)
            b["extensions"][app.EXT]["rows"][1][0] = x
            with self.assertRaises(ValueError):
                app.evaluate(self.watch, self.prev, b, self.t)
        with self.assertRaises(ValueError):
            app.unique([("fee", 20), ("fee", 30)])

    def test_ledger_equivalence(self):
        # Exhaust all 5-step histories near a threshold. Include every possible start.
        t = self.t // 1000
        for path in itertools.product((4999, 5000, 5001), repeat=5):
            seq = [[i + 1, t, 95000, cost, t + 60] for i, cost in enumerate(path)]
            for start in range(4):
                prev = seq[start]
                expect = path[-1] <= 5000 and max(path[start:-1]) > 5000
                q = self.b | {"fee": path[-1], "total": 95000 + path[-1]}
                rows = []
                for item in seq:
                    rows = totals.publish(rows, item)
                doc = {"currency": "KRW", "sku": "INBOX-0", "rows": rows}
                result = totals.review(
                    self.watch, prev, q | {"extensions": {totals.EXT: doc}}, self.t
                )
                self.assertEqual(result["action"] == "candidate", expect)
                doc["rows"] = seq
                self.assertEqual(
                    app.evaluate(
                        self.watch, prev, q | {"extensions": {app.EXT: doc}}, self.t
                    )["action"]
                    == "candidate",
                    expect,
                )

    def test_sparse_bounds(self):
        doc = totals.demo()["summary"]
        q = self.b | {"extensions": {totals.EXT: doc}}
        self.assertEqual(totals.review(self.watch, self.prev, q, self.t)["above"], 2)
        for pair in ([1, 100001], [2, 100000], [3, 100002], [2, False], [2, 100000, 1]):
            doc["rows"][0] = pair
            with self.assertRaises(ValueError):
                totals.review(self.watch, self.prev, q, self.t)


class Observed(unittest.TestCase):
    def test_observations(self):
        data = core.check()
        self.assertEqual(data["total"]["json"]["misfires"], 0)
        self.assertEqual(data["total"]["html"]["shown"], data["total"]["json"]["shown"])
        self.assertEqual(peaks.check()["total"]["anchor"]["requests"], 6)
        self.assertEqual(area.check()["total"]["thinArea"]["shown"], 0)
        self.assertEqual(compact.check()["total"]["shown"], 5)

    def test_corruptions(self):
        original = core.frozen()

        def reject(f):
            raw = copy.deepcopy(original)
            f(next(x for x in raw["stores"][0]["runs"] if x["case"] == "fee"))
            with self.assertRaises(ValueError):
                core.summarize(raw)

        reject(lambda r: r["missed"][0]["truth"][5][0].__setitem__(2, 5000))
        reject(lambda r: r["fetch"]["raw"][6]["rows"][0].__setitem__(0, 1))
        reject(lambda r: r["decisions"]["json"]["screen"].update(shown=0))
        reject(lambda r: r["ack"]["value"].update(seq=4))
        reject(lambda r: r["again"]["value"].update(action="candidate"))
