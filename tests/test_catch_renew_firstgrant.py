"""Check exactness, state transitions, duplicate suppression and deadline-aware dispatch."""

import itertools
import json
import random
import select
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from optional import catch_renew_firstgrant as cards
from optional import catch_renew_firstgrant_queue as rolling
from optional import catch_renew_firstgrant_race as race
from optional import catch_renew_firstgrant_time as timing
from tools import offerwatch_renew_firstgrant_queue as queue

core, db, offers = queue.core, queue.db, queue.offers
ROOT = Path(__file__).resolve().parents[1]
ROWS = offers.cli.SAMPLE["requests"]
KIND = [(1, 0), (0, 1), (1, 1)]


def brute(rows, cap, x, y):
    sizes = [sum((a, b) == k for a, b, _ in rows) for k in KIND]
    full = fair = None
    for n in range(len(rows) + 1):
        for ids in itertools.combinations(range(len(rows)), n):
            picked = [rows[i] for i in ids]
            counts = [sum((a, b) == k for a, b, _ in picked) for k in KIND]
            if counts[0] + counts[2] > x or counts[1] + counts[2] > y:
                continue
            cost = sum(t[2] for t in picked)
            if cost > cap:
                continue
            rates = [Fraction(s, t) for s, t in zip(counts, sizes, strict=True) if t]
            key = (-n, cost, ids)
            other = (-min(rates, default=0), *key)
            if full is None or key < full:
                full = key
            if fair is None or other < fair:
                fair = other
    return list(full[-1]), list(fair[-1])


def grouped(rows, cap, x, y):
    singles = sorted((r[2], i, r[0]) for i, r in enumerate(rows) if r[0] + r[1] == 1)
    pairs = sorted((r[2], i) for i, r in enumerate(rows) if r[0] + r[1] == 2)
    best = (0, 0, [])
    for p in range(min(len(pairs), x, y) + 1):
        cost = sum(c for c, _ in pairs[:p])
        if cost > cap:
            break
        chosen = [i for _, i in pairs[:p]]
        left = [y - p, x - p]
        for c, i, a in singles:
            if cost + c > cap:
                break
            if left[a]:
                chosen.append(i)
                cost += c
                left[a] -= 1
        best = min(best, (-len(chosen), cost, sorted(chosen)))
    return best[2]


class Rules(unittest.TestCase):
    def test_all_subsets(self):
        rng = random.Random(371)
        for _ in range(1200):
            n = rng.randrange(10)
            rows = [[*rng.choice(KIND), rng.randrange(8)] for _ in range(n)]
            cap, x, y = rng.randrange(27), rng.randrange(n + 1), rng.randrange(n + 1)
            exact, fair = brute(rows, cap, x, y)
            self.assertEqual(core.plan(cap, x, y, rows), exact)
            self.assertEqual(core.plan(cap, x, y, rows, "balanced"), fair)

    def test_medium(self):
        rng = random.Random(49)
        for n in (23, 94, 370, 1820, 3456):
            rows = [[*rng.choice(KIND), rng.randrange(5001)] for _ in range(n)]
            for k in (3, 5, 17):
                cap, x, y = 1912 * n // k, n // k, 2 * n // k
                self.assertEqual(core.plan(cap, x, y, rows), grouped(rows, cap, x, y))

    def test_large(self):
        requests = [[1, 1, 0]] * 50000 + [[1, 0, 2]] * 25000 + [[0, 1, 2]] * 25000
        result = core.plan(100000, 25000, 25000, requests)
        self.assertEqual(result, list(range(50000, 100000)))
        with self.assertRaises(ValueError):
            core.plan(0, 0, 0, requests + requests[:1])

    def test_foreign_data(self):
        for item in [
            [0, 0, 1],
            [1, 1, 1.0],
            [True, 1, 1],
            [1, -1, 1],
            [1, 2, 1],
            [1, 0, -1],
            [1, 1, 10**9],
        ]:
            with self.assertRaises(ValueError):
                core.plan(10, 2, 2, [item])
        with self.assertRaises(ValueError):
            core.compare(offers.cli.SAMPLE | {"unknown": 2})
        with self.assertRaises(ValueError):
            core.plan(1, 1, 1, ROWS, "default")

    def test_browser(self):
        data = subprocess.check_output(
            ["node", "tests/renew-firstgrant-browser.cjs", "--cases"],
            cwd=ROOT,
            timeout=30,
        )
        lines = data.splitlines()
        self.assertEqual(len(lines), 3456)
        for line in lines:
            cap, x, y, rows, *expected = json.loads(line)
            self.assertEqual(
                [
                    core.plan(cap, x, y, rows, k)
                    for k in ("arrival", "cheapest", "maximum")
                ],
                expected,
            )

    def test_offers(self):
        info = offers.report(offers.SAMPLE)
        self.assertEqual([s["count"] for s in info["policies"].values()], [2, 3, 4, 3])
        rows = [
            ["a", 1, 0, 110000, 110001],
            ["b", 0, 1, 110000, 110000],
            ["c", 1, 1, 110000, 118000],
        ]
        d = offers.SAMPLE | {"requests": rows, "threshold": 110001, "fee": 3000}
        self.assertEqual(offers.report(d)["offers"], {"a": 3001, "b": 3000})
        self.assertEqual(
            offers.report(d | {"before": True})["offers"], {"a": 1, "b": 3000}
        )
        self.assertEqual(
            offers.report(d | {"threshold": 110000})["omitted"],
            {"c": "unavailable", "b": "already_within"},
        )
        with self.assertRaises(ValueError):
            offers.report(d | {"requests": rows + rows})

    def test_notice(self):
        board = offers.gap.shipping.cli.demo()
        for html in [True, False]:
            raw = offers.note(board, html)
            self.assertTrue(offers.discover(raw, board))
            self.assertFalse(offers.discover(raw, board | {"shop": "next"}))
            self.assertFalse(offers.discover(raw + b"!", board))


class Campaign(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "seller.db"
        self.t = 1000
        self.clock = lambda: self.t
        db.create(self.path, 5000, 2, 2, 7000, 2000, self.clock)
        self.records = [[f"C{i}", *r, 7000] for i, r in enumerate(ROWS)]
        self.sent = []

    def run_op(self, op, body):
        return db.transact(self.path, op, body, self.clock)

    def batch(self, rows=None):
        return self.run_op(
            "batch",
            {"entries": self.records if rows is None else rows, "policy": "maximum"},
        )

    def apply(self, op, i=2):
        return self.run_op(op, {"cart": f"C{i}"})

    def report(self):
        return self.run_op("report", {})["campaign"]

    def revise(self, a=1, b=1, rev=0, amount=5000):
        return self.run_op(
            "revise", {"budget": amount, "stockA": a, "stockB": b, "revision": rev}
        )

    def test_once(self):
        rows = self.batch()["results"]
        self.assertEqual(self.batch()["results"], rows)
        self.assertEqual(self.report()["counts"], {"held": 4, "denied": 2})
        self.assertFalse(self.apply("take", 0)["transition"])
        self.assertFalse(self.apply("use")["transition"])
        self.assertTrue(self.apply("take")["transition"])
        self.assertFalse(self.apply("take")["transition"])
        self.assertTrue(self.apply("use")["transition"])
        self.assertFalse(self.apply("use")["transition"])
        self.assertFalse(self.apply("withdraw")["transition"])

    def test_identity(self):
        self.batch()
        old = self.report()
        for rows in [
            [["C7", 1, 0, 1, 900], ["C0", 1, 0, 999, 7000]],
            self.records * 2,
            [["C2", 1, 0, 1000, 7001]],
        ]:
            with self.assertRaises(ValueError):
                self.batch(rows)
            self.assertEqual(self.report(), old)

    def test_race_boundary(self):
        self.batch()
        values = iter([2999, 3000])
        with self.assertRaises(ValueError):
            db.transact(self.path, "take", {"cart": "C2"}, lambda: next(values))
        self.t = 3000
        self.assertEqual(self.apply("take")["grant"]["state"], "expired")
        self.assertEqual(self.report()["budgetLeft"], 5000)
        self.assertEqual(
            self.batch([["C8", 1, 1, 5000, 7000]])["results"][0]["state"], "held"
        )

    def test_end(self):
        self.t = 6999
        self.batch()
        self.apply("take")
        self.t = 7000
        self.assertFalse(self.apply("use")["transition"])
        self.assertEqual(self.report()["leftA"], 2)
        self.assertEqual(
            self.batch([["C9", 1, 0, 0, 9000]])["results"][0]["state"], "expired"
        )

    def test_clock_reversal(self):
        self.batch()
        self.t = 999
        with self.assertRaises(ValueError):
            self.apply("take")

    def test_revision(self):
        self.batch()
        self.apply("take", 4)
        self.apply("use", 4)
        self.assertEqual(self.revise()["revoked"], ["C5", "C2"])
        with self.assertRaises(ValueError):
            self.revise()
        with self.assertRaises(ValueError):
            self.revise(0, 0, 1, 0)
        self.assertEqual(self.report()["revision"], 1)
        self.assertEqual(self.apply("get", 4)["grant"]["state"], "used")
        self.t = 4000
        self.assertEqual(self.report()["budgetLeft"], 3900)

    def test_cancel(self):
        self.batch()
        self.apply("take")
        self.assertTrue(self.apply("withdraw")["transition"])
        self.assertFalse(self.apply("withdraw")["transition"])
        self.assertFalse(self.apply("use")["transition"])
        self.assertEqual(self.report()["budgetLeft"], 1400)

    def test_queue(self):
        q = queue.Queue(
            self.path, self.sent.append, clock=self.clock, wait=5000, reserve=600
        )
        q.push(1, b'["C2",1,0,1000,2500]')
        q.push(2, b'["C2",1,0,1000,2500]')
        q.push(3, b'["C2",0,1,1000,2500]')
        self.assertEqual(self.sent, [{"line": 3, "action": "hold"}])
        self.assertEqual(q.close, 1874)
        self.t = 1874
        q.tick()
        self.assertEqual(self.sent[1]["grant"], self.sent[2]["grant"])
        self.assertEqual(self.report()["counts"], {"held": 1})
        self.t = 1900
        q.push(4, b'["C3",1,0,1000,2500]')
        self.assertEqual(self.sent[-1]["action"], "late")

    def test_queue_earlier(self):
        q = queue.Queue(
            self.path, self.sent.append, clock=self.clock, wait=5000, reserve=600
        )
        q.push(1, b'["C2",1,0,1000,6700]')
        self.assertEqual(q.close, 6000)
        q.push(2, b'["C3",0,1,1000,1800]')
        self.assertEqual(q.close, 1174)
        q.push(3, b'{"cart":"bad"}')
        self.t = 1200
        q.tick()
        self.assertEqual([x["action"] for x in self.sent], ["hold", "review", "late"])

        self.assertEqual(self.report()["counts"], {"held": 1})
        self.assertEqual(self.sent[-1], {"action": "late", "line": 2})

    def test_queue_margin(self):
        q = queue.Queue(
            self.path, self.sent.append, clock=self.clock, reserve=600, margin=0
        )
        q.push(1, b'["C2",1,0,1000,1700]')
        self.assertEqual(q.close, 1099)
        self.t = 1100
        q.tick()
        self.assertEqual(self.sent, [{"line": 1, "action": "late"}])
        self.assertEqual(self.report()["counts"], {})
        for v in (-1, True, 60001):
            with self.assertRaises(ValueError):
                queue.Queue(self.path, self.sent.append, clock=self.clock, margin=v)

    def test_close_now_inside_margin(self):
        q = queue.Queue(
            self.path, self.sent.append, clock=self.clock, reserve=600, margin=100
        )
        q.push(1, b'["C2",1,0,1000,1650]')
        self.assertIsNone(q.close)
        self.assertEqual(self.sent[0]["action"], "review")
        self.t = 1050
        q.push(2, b'["C2",1,0,1000,1650]')
        self.assertEqual(self.sent[-1]["action"], "late")
        self.assertEqual(self.report()["counts"], {"held": 1})

    def test_real_pipe(self):
        p = self.path.with_name("live.db")
        until = db.now() + 30000
        db.create(p, 5000, 2, 2, until)
        with subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-S",
                "-m",
                queue.__name__,
                "queue",
                "--db",
                str(p),
                "--wait-ms",
                "50",
            ],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                proc.stdin.write(json.dumps(["C", 1, 0, 1000, until]) + "\n")
                proc.stdin.flush()
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                self.assertEqual(json.loads(proc.stdout.readline())["action"], "review")
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=5), 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()


class Measured(unittest.TestCase):
    def test_totals(self):
        self.assertEqual(cards.check()["total"]["json-path/maximum"]["honoured"], 8)
        self.assertEqual(race.check()["total"]["used"], 48)
        self.assertEqual(timing.check()["total"]["batch-unique"]["n"], 72)

    def test_rolling(self):
        outcomes = rolling.check()["total"]
        self.assertEqual(
            [
                outcomes[f"short/{k}"]["usable"]
                for k in ("now", "edge", "early", "earliest")
            ],
            [8, 0, 16, 12],
        )
        for field in ("inputs", "replies", "ledger"):
            data = rolling.frozen()
            first = data["trials"][0][field]
            if field == "ledger":
                first["leftA"] += 1
            else:
                first[0][0] = 0
            with self.assertRaises(ValueError):
                rolling.summarize(data)

    def test_card(self):
        data = cards.frozen()
        data["runs"][5]["seen"][2]["text"] = "stale"
        with self.assertRaises(ValueError):
            cards.summarize(data)

    def test_reply(self):
        data = timing.frozen()
        data["trials"][0]["clocks"][0][2]["amount"] = 1
        with self.assertRaises(ValueError):
            timing.summarize(data)

    def test_retry(self):
        data = race.frozen()
        data["killed"][0]["retry"]["counts"] = {}
        with self.assertRaises(ValueError):
            race.summarize(data)
