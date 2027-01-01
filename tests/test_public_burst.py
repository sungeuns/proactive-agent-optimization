"""Replay public HTTP observations offline. No sockets or WordPress needed here."""

import asyncio
import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from optional.woo import public_burst as lab


class PublicBurstReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.REPORT.read_bytes())
        cls.trials = cls.data["trials"]

    def test_inputs_and_controls(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(self.data["workers"], 3)
        self.assertEqual(self.data["readers"], 100)
        self.assertEqual(self.data["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(
            self.data["plugin_sha256"], hashlib.sha256(lab.price_package()).hexdigest()
        )
        items = self.data["catalog"]
        self.assertEqual(len({row[0] for row in items}), 100)
        self.assertEqual(
            [row[1:] for row in items],
            [[f"OW-{n}", 120000 + n, 1] for n in range(99)] + [["UTC", 100000, 1]],
        )
        expected = [
            (0, False, False),
            (2000, True, True),
            (0, True, True),
            (2000, False, False),
            (20000, False, True),
        ]
        self.assertEqual(len(self.trials), len(expected) * 3)
        for i, (spread, before, reverse) in enumerate(expected):
            modes = ["direct", "waiting", "gather50"]
            group = self.trials[i * 3 : i * 3 + 3]
            self.assertEqual(
                [t["mode"] for t in group], modes[::-1] if reverse else modes
            )
            for t in group:
                self.assertEqual(t["spread_ms"], spread)
                self.assertEqual(
                    t["terms"],
                    {"minimum": 100000, "fee": 15000, "before_coupon": before},
                )
                self.assertEqual(t["control_total"], 90000 if before else 105000)
                self.assertEqual(
                    [r["due_us"] for r in t["requests"]],
                    [n * spread * 1000 // 99 for n in range(100)],
                )

    def test_full_body_and_acquisition_boundaries(self):
        for t in self.trials:
            jobs = t["jobs"]
            # Rebuild all bytes from independent field expectations.
            events = []
            for job in jobs:
                doc = {
                    "format": "ow-lab/1",
                    "currency": "KRW",
                    "market": "lab-kr",
                    "items": self.data["catalog"],
                    "observed": job["observed"],
                    "until": job["observed"] + 30,
                }
                self.assertEqual(job["until"], doc["until"])
                body = {"public": doc, "terms": t["terms"]}
                raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
                self.assertEqual(job["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(job["size"], len(raw))
                self.assertGreater(job["sql"], 0)
                self.assertGreater(job["cpu_us"], 0)
                self.assertGreater(job["finish_us"], job["start_us"])
                # Woo records integer epoch seconds. That second must
                # overlap the measured acquisition interval.
                observed = job["observed"] * 10**6 - t["epoch_us"]
                self.assertLess(observed, job["finish_us"] + 10000)
                self.assertGreater(observed + 10**6, job["start_us"] - 10000)
                events.extend([(job["start_us"], 1), (job["finish_us"], -1)])
            active = 0
            for _, change in sorted(events):
                active += change
                self.assertIn(active, range(4))
            self.assertEqual(active, 0)
            seen = set()
            for r in t["requests"]:
                seen.add(r["job"])
                j = jobs[r["job"]]
                self.assertEqual(r["sha256"], j["sha256"])
                timeline = [
                    r["due_us"],
                    r["sent_us"],
                    r["arrived_us"],
                    j["start_us"],
                    j["finish_us"],
                    r["done_us"],
                ]
                self.assertEqual(timeline, sorted(timeline))
                age = t["epoch_us"] + r["done_us"] - j["observed"] * 10**6
                # Monotonic vs wall clock and two calls to read the clocks.
                self.assertAlmostEqual(age, r["age_us"], delta=10000)
                self.assertTrue(0 <= r["age_us"] < 30_000_000)
            self.assertEqual(seen, set(range(len(jobs))))
            if t["mode"] == "direct":
                self.assertEqual(len(jobs), 100)

    def test_metrics_from_raw_requests(self):
        for t in self.trials:
            jobs, clients = t["jobs"], t["requests"]
            latency = sorted(r["done_us"] - r["sent_us"] for r in clients)
            self.assertEqual(t["summary"], lab.summarize(t))
            self.assertEqual(
                t["summary"],
                {
                    "calls": len(jobs),
                    "sql": sum(j["sql"] for j in jobs),
                    "cpu_us": sum(j["cpu_us"] for j in jobs),
                    "bytes": sum(jobs[r["job"]]["size"] for r in clients),
                    "p50_us": latency[49],
                    "p95_us": latency[94],
                    "max_us": latency[99],
                    "max_age_us": max(r["age_us"] for r in clients),
                    "max_queue_us": max(
                        jobs[r["job"]]["start_us"] - r["arrived_us"] for r in clients
                    ),
                    "before_ms": {
                        str(ms): len([r for r in clients if r["done_us"] < ms * 1000])
                        for ms in (1000, 3000, 10000, 30000)
                    },
                },
            )

    def test_rejects_late_join_or_substitution(self):
        trial = self.trials[1]
        first = trial["requests"][0]
        job = trial["jobs"][first["job"]]
        for change in ({"arrived_us": job["start_us"] + 1}, {"sha256": "wrong"}):
            with self.assertRaises(RuntimeError):
                lab.summarize(trial | {"requests": [first | change]})

    def test_response_headers(self):
        self.assertIn(b"Cache-Control: private, no-store\r\n", lab.header(1, 2, 100))


def row(value):
    return {
        "public": {"observed": value, "until": value + 30},
        "terms": {"fee": value},
        "cpu_us": 20,
        "sql": 2,
        "private": "never pass this through",
    }


class WaitingOnly(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Emulate the executor inside the event loop so that the interleaving
        # is controllable, without clocks, worker threads or a live store.
        async def invoke(pool, read):
            result = read()
            return await result if asyncio.isfuture(result) else result

        self.pool = None
        stub = patch.object(asyncio.get_running_loop(), "run_in_executor", invoke)
        stub.start()
        self.addCleanup(stub.stop)

    async def test_shared_only_before_start_and_inside_same_scope(self):
        first = Mock(side_effect=[row(1), row(2)])
        second = Mock(return_value=row(3))
        a = lab.Waiting("waiting", first, self.pool, lab.clock())
        b = lab.Waiting("waiting", second, self.pool, lab.clock())
        x, y, z = await asyncio.gather(a.request(), a.request(), b.request())
        self.assertEqual(x[1:], y[1:])
        self.assertNotEqual(x[2], z[2])
        self.assertNotIn(b"private", x[2])
        self.assertIsNone(a.pending)
        self.assertNotEqual((await a.request())[2], x[2])
        self.assertEqual(first.call_count, 2)
        self.assertEqual(second.call_count, 1)

    async def test_late_arrival_and_cancellation(self):
        ready = asyncio.Event()
        release = asyncio.get_running_loop().create_future()

        def hold_first():
            ready.set()
            return release

        reader = Mock(side_effect=hold_first)
        seller = lab.Waiting("waiting", reader, self.pool, lab.clock())
        first = asyncio.create_task(seller.request())
        cancelled = asyncio.create_task(seller.request())
        try:
            await asyncio.wait_for(ready.wait(), 2)
            cancelled.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await cancelled
            reader.side_effect = [row(2)]
            late = await asyncio.wait_for(seller.request(), 2)
            self.assertEqual(late[1], 1)
        finally:
            release.set_result(row(1))
        result = await first
        self.assertEqual(result[1], 0)
        self.assertNotEqual(result[2], late[2])
        self.assertEqual(reader.call_count, 2)

    async def test_read_error_never_reuses_old_value(self):
        read = Mock(side_effect=[row(1), ValueError("closed"), row(2)])
        seller = lab.Waiting("waiting", read, self.pool, lab.clock())
        original = await seller.request()
        pair = await asyncio.gather(
            seller.request(), seller.request(), return_exceptions=True
        )
        self.assertTrue(all(isinstance(r, ValueError) for r in pair))
        self.assertIsNone(seller.pending)
        self.assertNotEqual((await seller.request())[2], original[2])
        self.assertEqual(read.call_count, 3)

    async def test_saturated_workers_leave_only_queued_requests_open(self):
        loop = asyncio.get_running_loop()
        held = [loop.create_future() for _ in range(3)]
        reader = Mock(side_effect=[*held, row(4)])
        seller = lab.Waiting("waiting", reader, self.pool, lab.clock())
        tasks = []
        for index in range(5):
            tasks.append(asyncio.create_task(seller.request()))
            # One turn to accept, one turn to try acquiring a PHP worker.
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.assertEqual(reader.call_count, min(index + 1, 3))
        for n, pending in enumerate(held):
            pending.set_result(row(n))
        jobs = [r[1] for r in await asyncio.gather(*tasks)]
        self.assertEqual(jobs, [0, 1, 2, 3, 3])
        self.assertEqual(reader.call_count, 4)
