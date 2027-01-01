import hashlib
import json
import unittest
from collections import Counter
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import turns_evidence as ev
from optional import turns_order as order
from optional.woo import turns as lab
from pao.core import Agent
from pao.demo import offer
from tools.turns_queue import MODES, Queue, plan


class Trials(unittest.TestCase):
    def test_ledger(self):
        raw = lab.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "1191708cf505f2d035965ede01042ba9d419e4daa84f8c264adcadc43e633ec6",
        )
        rows = ev.verify(json.loads(raw))
        for name, key in ev.CASES.items():
            path = lab.source.ROOT / "examples/turns" / (name + ".json")
            self.assertEqual(json.loads(path.read_bytes()), rows[key].log)
        counts = {
            m: sum([rows[s, m].totals() for s in lab.SERIES], Counter())
            for m in lab.METHODS
        }
        self.assertEqual(
            [v["reached_watches"] for v in counts.values()],
            [48, 48, 42, 47, 75, 75, 65, 78],
        )
        self.assertTrue(all(v["eligible_watches"] == 84 for v in counts.values()))
        totals = sum(counts.values(), Counter())
        self.assertEqual(
            [
                totals[k]
                for k in (
                    "saved",
                    "reached_watches",
                    "frames",
                    "unknown_pixels",
                    "checks",
                    "sample",
                    "refresh",
                )
            ],
            [480, 478, 60944, 2, 706, 24, 2],
        )

    def test_reservation_state_and_cancellation(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "watch.db"
            lab.prepare(p)
            a = Agent(p, lab.source.clock)
            jobs = lab.reserve(a, "rotate", ["KR", "JP"], 1, 4)
            self.assertEqual([r[0] for r in jobs], [2, 3, 4, 5])
            b = Agent(p, lab.source.clock)
            self.assertEqual(lab.reserve(b, "rotate", ["KR", "JP"], 1, 4), [])
            lab.cancel(b, 2)
            amount = offer(2, sku="UTC", total=90000)
            self.assertEqual(a.decide(jobs[0][-1], amount, 2, "first"), "inactive")
            self.assertEqual(a.decide(jobs[1][-1], amount, 2, "first"), "recorded")
            self.assertEqual(b.decide(jobs[1][-1], amount, 2, "first"), "inactive")
            self.assertEqual(len(a.receipts()), 1)
            nxt = lab.reserve(b, "rotate", ["KR", "JP"], 2, 4)
            self.assertEqual([r[0] for r in nxt], [6, 7, 8, 9])
            c = Agent(p, lambda: lab.source.clock() + 5000)
            self.assertFalse(lab.reserve(c, "html", ["KR", "JP"], 3, 4))

    def test_independent_replay_rejects_edits(self):
        for kind in ("person", "packet", "state", "score", "totals"):
            data = json.loads(lab.RESULT.read_bytes())
            e = data["events"][0]
            r = e["lanes"]["html"]
            if kind == "person":
                r["checks"][0][1] = 1
            elif kind == "packet":
                e["packet"][0] += 1
            elif kind == "state":
                r["state"][0][1] = "active"
            elif kind == "score":
                e["screens"]["a"]["score"]["confirmed"] = True
            else:
                r["checks"][0][-1]["total"] -= 1
            with self.assertRaises(ValueError):
                ev.verify(data)


class Orders(unittest.TestCase):
    def test_finite_counts_match_all_small_queues(self):
        for n, cap in ((2, 1), (2, 2), (4, 2)):
            size = n * cap
            for seq in order.sequences(n):
                observed = Counter()
                rotated = Counter()
                for ks in combinations(range(2 * size), size):
                    active = ["K" if i in ks else "J" for i in range(2 * size)]
                    rotated[sum(z == seq[i // cap] for i, z in enumerate(active))] += 1
                    for s in seq:
                        active = [z for z in active[:cap] if z != s] + active[cap:]
                    observed[2 * size - len(active)] += 1
                self.assertEqual(order.fifo(seq, size, cap), observed)
                self.assertEqual(order.rotate(size), rotated)

    def test_all_public_replays(self):
        raw = order.RESULT.read_bytes()
        self.assertEqual(order.canonical(order.get()), raw)
        data = json.loads(raw)
        self.assertEqual(data["queue"]["fifo"]["total"], "54083120")
        self.assertEqual(data["queue"]["rotate"]["mean"], "12")
        self.assertEqual(data["rules"]["separate"]["all"]["repeat"]["complete"], 14580)
        self.assertEqual(
            order.random_each("KJ", 1, 1), {2: F(1, 2), 1: F(1, 4), 0: F(1, 4)}
        )

    def test_unseen_intermediate_change(self):
        # During the gap the rule advanced twice, and both public hints lag.
        example = [(("J", 2, 2), ("K", 3))]
        self.assertEqual(order.run(example, "repeat", False)[0], 0)
        self.assertEqual(order.run(example, "refresh", False)[0], 4)
        self.assertEqual(order.run(example, "refresh", True)[0], 3)


class NextChecks(unittest.TestCase):
    def test_recovery_from_old_waiter(self):
        q = Queue([1, 2, 3])
        q.record([1, 2], [], [1], [1])
        self.assertEqual(q.select([2, 3], [], 1, "fresh"), [3])
        self.assertEqual(q.select([2, 3], [], 1, "reserve"), [2])
        q.record([2, 3], [], [2], [])
        self.assertEqual(q.select([2, 3], [], 1, "reserve"), [3])
        q.record([1, 2, 3], [3], [], [])
        self.assertEqual(q.select([1, 2, 3], [], 4, "fresh"), [2])

    def test_dual_limits(self):
        for m in MODES:
            q = Queue([1, 1, 2, 3])
            self.assertEqual(q.select([1, 2, 3, 4], [], 0, m), [])
            first = q.select([4, 2, 3, 1], [], 3, m)
            self.assertEqual(first, [1, 2, 3] if m == "arrival" else [1, 3, 4])
            q.record([1, 2, 3, 4], [], first, [1])
            self.assertNotIn(1, q.select([1, 2, 3, 4], [], 3, m))
            with self.assertRaises(ValueError):
                q.record([1], [], [1], [])
            with self.assertRaises(ValueError):
                q.record([2], [2], [2], [])
            with self.assertRaises(ValueError):
                q.record([2], [], [], [2])

    def test_anonymous_inputs(self):
        doc = json.loads((lab.source.ROOT / "examples/turns/next.json").read_bytes())
        self.assertEqual(plan(doc)["choices"]["fresh"], [7, 8, 9])
        self.assertEqual(plan(doc)["choices"]["reserve"], [4, 7, 8])
        for edit in (
            {"owners": [False]},
            {"limit": False},
            {"limit": -1},
            {"personal": 1},
            {"current": {"public": [1, 1], "withdrawn": []}},
        ):
            with self.assertRaises(ValueError):
                plan(doc | edit)
