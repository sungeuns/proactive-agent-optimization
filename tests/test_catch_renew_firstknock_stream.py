"""Mutation and coalescing tests for the stream, fallback and grouped agent."""

import copy
import itertools
import random
import unittest

from optional import catch_renew_firstknock_stream as s
from tools import offerwatch_renew_firstknock_group as api


class Stream(unittest.TestCase):
    def test_deadline(self):
        r = s.check()
        self.assertEqual(
            [r["summary"][k]["timely"] for k in s.flow.MODES], [10, 10, 6, 8, 10]
        )
        self.assertEqual(sum(r["summary"][k]["unwanted"] for k in s.flow.MODES), 0)
        self.assertEqual(r["summary"]["backup1"]["withTimeLeft"]["1"], 7)
        self.assertEqual([x["events"] for x in r["connections"]], [24, 24])

    def test_changed_records(self):
        data = s.base.read(s.TRACE, s.PIN)
        for path, val in [
            (("received", 1, "at"), 0),
            (("traffic", 1, "body"), ""),
            (("trials", 0, "events", 0, "kind"), "lost"),
            (("trials", 0, "checks", 0, "quote", "currency"), "EUR"),
            (("trials", 0, "screen", 0, "text"), "invalid"),
            (("trials", 1, "restored"), "bad"),
            (("trials", 2, "cart", "status"), 500),
        ]:
            x = copy.deepcopy(data)
            o = x["shops"][0]
            for key in path[:-1]:
                o = o[key]
            o[path[-1]] = val
            with self.subTest(path=path), self.assertRaises(ValueError):
                s.verify(x)


class Pending(unittest.TestCase):
    def test_demo(self):
        self.assertEqual(
            api.demo(),
            {
                "watches": 640,
                "rechecks": 10,
                "extraWhileWaiting": 0,
                "usableAfterNewChange": 0,
                "waitingAfterNewChange": 10,
            },
        )

    def test_fifo(self):
        q = api.Pending([1, 65, 3, 2])
        q.mark("b1 " + "1" * 512 + "\n")
        self.assertEqual(q.begin(2), (1, 65))
        q.remove(1)
        self.assertEqual(q.finish([1]), ())
        self.assertEqual(q.begin(), (3, 2, 65))
        self.assertEqual(q.finish([3, 65]), (3, 65))
        q.mark(None)
        self.assertEqual(q.begin(), (2, 65, 3))

    def test_control(self):
        q = api.Pending([1])
        q.begin()
        with self.assertRaises(ValueError):
            q.begin()
        with self.assertRaises(ValueError):
            q.finish([2])
        q.remove(1)
        q.add(1)
        self.assertEqual(q.finish([1]), ())
        self.assertEqual(q.begin(), (1,))
        q.finish([1])
        self.assertEqual(q.begin(), ())

    def test_real_markers(self):
        data = s.base.read(s.base.PROBE, s.base.PINS["probe"])
        for shop in data:
            stamps = shop["stamps"][1:]
            q = api.Pending(range(1, 641))
            q.mark(stamps[0])
            while group := q.begin():
                q.finish(group)
            for i, j in itertools.pairwise(stamps):
                expected = {
                    p for p in range(1, 641) if api.app.tag(i, p) != api.app.tag(j, p)
                }
                self.assertEqual(q.mark(j), len(expected))
                self.assertEqual(q.mark(j), 0)
                actual = set()
                while group := q.begin():
                    actual.update(q.finish(group))
                self.assertEqual(actual, expected)

    def test_changes(self):
        rng = random.Random(356)
        q = api.Pending(range(1, 1001))
        body = "b1 " + "0" * 512 + "\n"
        q.mark(body)
        expected = set(range(1, 1001))
        for _ in range(200):
            index = rng.randrange(64)
            offset = 3 + 8 * index
            body = (
                body[:offset] + format(rng.getrandbits(32), "08x") + body[offset + 8 :]
            )
            q.mark(body)
            expected.update(i for i in range(1, 1001) if i % 64 == index)
            self.assertEqual(set(q.ready), expected)
            batch = q.begin(rng.randint(1, 100))
            self.assertTrue(all(n in expected for n in batch))
            self.assertEqual(q.finish(batch), batch)
            expected.difference_update(batch)
