"""Real-record replay and controlled asynchronous races, no origin or desktop required."""

import asyncio
import contextvars
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_batch_kit as kit
from optional import catch_pool as trials
from optional import catch_pool_round as tail
from optional import catch_pool_shop as store
from optional import catch_pool_wave as followup
from tools import offerwatch_catch_pool as p
from tools import offerwatch_catch_pool_cli as cli
from tools import offerwatch_catch_pool_round as finite
from tools import offerwatch_catch_pool_wave as wave

w = p.w
EXPECTED = ["matched", "matched", "no_discount", "too_late", "price_changed", "matched"]


def demo():
    return trials.prior.example(json.loads(trials.prior.FILE.read_bytes()))


class Live(unittest.TestCase):
    def test_pixels(self):
        for run in trials.pair():
            methods = run["report"]
            self.assertEqual(methods["new_group"], methods["jsonld"])
            self.assertEqual(
                methods["new_group"], {"good": ["WX-1", "WX-2", "WX-6"], "bad": []}
            )
            self.assertEqual(methods["join_running"]["bad"], ["WX-3", "WX-4", "WX-5"])
            self.assertEqual(methods["price"]["bad"], ["WX-4"])

    def test_wrong_timeline_and_identity(self):
        for k in ("joined_ms", "raw", "path"):
            doc = json.loads(trials.FILE.read_bytes())
            first, last = doc["pool_proof"]["samples"]
            last[k] = first[k] if k != "path" else "/another"
            with self.assertRaises((AssertionError, ValueError)):
                trials.verify(doc)

    def test_cost(self):
        for trial, jobs in ((store, 888), (followup, 1332)):
            observed = trial.verify(json.loads(trial.FILE.read_bytes()))
            self.assertEqual(sum(v["matches"] for v in observed), jobs)
            for row in observed:
                self.assertLessEqual(row["latency"][1], 1000)
                self.assertEqual(row["rest"], 1 + row["reads"] + 3 * row["n"])
                self.assertEqual(row["total"], 1 + row["reads"] + row["n"])

    def test_scale_tampering(self):
        doc = json.loads(store.FILE.read_bytes())
        for key in ("verdict", "read", "cart"):
            row = copy.deepcopy(doc["rows"][0])
            row["agents"][0][key] = None if key == "read" else {"status": "changed"}
            with self.assertRaises((ValueError, KeyError, AssertionError)):
                store.check_row(row, doc["base"], doc["ids"])

    def test_last_partial_group(self):
        rows = tail.verify(json.loads(tail.FILE.read_bytes()))
        self.assertEqual(len(rows), 20)
        for row in rows:
            self.assertEqual(row["n"], row["matches"])
            self.assertLessEqual(row["latency"][1], 1000)


class Race(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.doc = demo()
        self.ids = self.doc["approved"]
        self.path = p.notice.path(self.ids)
        self.clock = self.doc["now_ms"]
        self.body = w.encode(self.doc["products"]).encode()
        self.log = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def fetch(self, path):
        self.log.append(path)
        self.entered.set()
        await self.release.wait()
        return p.Origin("lab", path, self.body, True, 200)

    def group(self, fetch=None, cls=p.PublicGroup, **kw):
        g = cls("lab", self.ids, fetch or self.fetch, clock=lambda: self.clock, **kw)
        self.addAsyncCleanup(g.close)
        return g

    async def one(self, g, s="WX-1", **opts):
        entry = self.doc["entries"][s]
        params = {
            "store": "lab",
            "product_id": self.ids[s],
            "bill": entry["bill"],
            "verified": entry["verified"],
            "consent": lambda: True,
            "guard": lambda: entry["guard"],
        }
        return (await p.check(g, **(params | opts)))["status"]

    async def test_same_millisecond_but_separate_dispatches(self):
        g = self.group()
        lead = asyncio.create_task(g.read(store="lab", consent=True))
        await asyncio.wait_for(self.entered.wait(), 2)
        group = [asyncio.create_task(self.one(g, s)) for s in sorted(self.ids)]
        await asyncio.sleep(0)
        self.release.set()
        early = await lead
        self.assertEqual(await asyncio.gather(*group), EXPECTED)
        self.assertEqual(self.log, [self.path] * 2)
        self.assertEqual(early.requested_ms, self.clock)
        self.assertTrue(g.current(early))
        g.invalidate()
        self.assertFalse(g.current(early))

    async def test_100_agents_one_origin_no_context_leak(self):
        personal = contextvars.ContextVar("watch", default=None)
        seen = []

        async def inspect(path):
            seen.append(personal.get())
            return await self.fetch(path)

        g = self.group(inspect)
        self.release.set()

        async def person(i):
            personal.set("private-" + str(i))
            return await self.one(g)

        self.assertEqual(
            await asyncio.gather(*(person(i) for i in range(100))), ["matched"] * 100
        )
        self.assertEqual(seen, [None])
        self.assertEqual(self.log, [self.path])

    async def test_one_cancel_does_not_cancel_the_group(self):
        g = self.group()
        tasks = [asyncio.create_task(self.one(g)) for _ in range(3)]
        await asyncio.wait_for(self.entered.wait(), 2)
        tasks[0].cancel()
        self.release.set()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        self.assertIsInstance(outcomes[0], asyncio.CancelledError)
        self.assertEqual(outcomes[1:], ["matched", "matched"])
        self.assertEqual(self.log, [self.path])

    async def test_close_and_invalidate_during_fetch(self):
        for close in (True, False):
            self.entered.clear()
            self.release.clear()
            g = self.group()
            task = asyncio.create_task(self.one(g))
            await asyncio.wait_for(self.entered.wait(), 2)
            if close:
                await g.close()
            else:
                g.invalidate()
            self.release.set()
            self.assertEqual(await task, "hold")
            self.assertEqual(await self.one(g), "hold" if close else "matched")

    async def test_wrong_inputs_never_start_an_origin_read(self):
        g = self.group()
        self.release.set()
        for bad in (
            {"consent": lambda: 1},
            {"product_id": 42},
            {"store": "other"},
            {"guard": lambda: {"status": "cancelled"}},
        ):
            self.assertEqual(await self.one(g, **bad), "hold")
        self.clock += 1001
        self.assertEqual(await self.one(g), "stale")
        self.assertFalse(self.log)

    async def test_consent_and_guard_after_await(self):
        state = {"status": "current", "until_ms": self.clock + 5000}
        g = self.group()
        flag = [True]
        a = asyncio.create_task(self.one(g, consent=lambda: flag[0]))
        b = asyncio.create_task(self.one(g, guard=lambda: state.copy()))
        await asyncio.wait_for(self.entered.wait(), 2)
        state["status"] = "cancelled"
        flag[0] = False
        self.release.set()
        self.assertEqual(await asyncio.gather(a, b), ["hold", "hold"])

    async def test_failures_and_recovery(self):
        for bad in (
            {"path": "another"},
            {"store": "x"},
            {"status": 304},
            {"fresh": False},
            {"body": b"[bad]"},
        ):

            async def fetch(path, change=bad):
                data = {
                    "store": "lab",
                    "path": path,
                    "status": 200,
                    "fresh": True,
                    "body": self.body,
                }
                return p.Origin(**(data | change))

            self.assertEqual(await self.one(self.group(fetch)), "hold")
        g = self.group(timeout_ms=15)
        self.assertEqual(await self.one(g), "hold")
        self.release.set()
        self.assertEqual(await self.one(g), "matched")

    async def test_time_and_capacity(self):
        g = self.group()
        tasks = [
            asyncio.create_task(g.read(store="lab", consent=True)) for _ in range(257)
        ]
        await asyncio.wait_for(self.entered.wait(), 2)
        self.assertIsNone(await tasks[-1])
        self.clock += 1001
        self.release.set()
        self.assertTrue(all(x is None for x in await asyncio.gather(*tasks)))

    async def test_urgent_late_guest_advances_timer(self):
        g = self.group(wait_ms=500, reserve_ms=100)
        first = asyncio.create_task(g.read(store="lab", consent=True))
        await asyncio.sleep(0.01)
        self.assertFalse(self.entered.is_set())
        second = asyncio.create_task(
            g.read(store="lab", consent=True, before_ms=self.clock + 90)
        )
        await asyncio.wait_for(self.entered.wait(), 0.25)
        self.release.set()
        self.assertTrue(all(g.current(x) for x in await asyncio.gather(first, second)))
        self.assertEqual(len(self.log), 1)

    async def test_wake_at_known_size(self):
        g = self.group(cls=wave.ReadyGroup, release_at=3, wait_ms=500)
        tasks = [asyncio.create_task(self.one(g)) for _ in range(2)]
        await asyncio.sleep(0.01)
        self.assertFalse(self.entered.is_set())
        tasks.append(asyncio.create_task(self.one(g)))
        await asyncio.wait_for(self.entered.wait(), 0.25)
        self.release.set()
        self.assertEqual(await asyncio.gather(*tasks), ["matched"] * 3)

    async def test_receipts_are_read_only_and_local(self):
        self.release.set()
        g = self.group()
        packet = await g.read(store="lab", consent=True)
        self.assertFalse(self.group().current(packet))
        with self.assertRaises(TypeError):
            packet._items["WX-1"]["unit"] = 0

    async def test_partial_wave_and_skip(self):
        g = self.group(cls=finite.RoundGroup, expected=5, release_at=3, wait_ms=500)
        self.release.set()
        self.assertEqual(
            await asyncio.gather(*(self.one(g) for _ in range(3))), ["matched"] * 3
        )
        g.skip()
        self.assertEqual(await asyncio.wait_for(self.one(g), 0.25), "matched")
        self.assertEqual(await self.one(g), "hold")
        self.assertEqual(len(self.log), 2)
        with self.assertRaises(ValueError):
            g.skip()


class Guide(unittest.TestCase):
    def test_guide_code(self):
        code = kit.POOL_GUIDE.read_text().split("```python\n")[1].split("```")[0]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / kit.NAME
            path.write_bytes(kit.package())
            check = (
                code
                + """
import json, zipfile
data=json.loads(zipfile.ZipFile("CheckEnd.pyz").read("notice.json"))
group_time=data["now_ms"]
entries=list(data["entries"].values())
pool.PublicGroup.__init__.__kwdefaults__["clock"]=lambda:group_time
async def fixture(path):
    return pool.Origin("shop",path,json.dumps(data["products"]).encode(),True,200)
out=asyncio.run(review_round(data["approved"],entries,fixture,lambda i:True,lambda i:entries[i]["guard"]))
print(json.dumps([x["status"] for x in out]))
"""
            )
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-c", check],
                cwd=tmp,
                capture_output=True,
                timeout=8,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), EXPECTED)


class Packaged(unittest.TestCase):
    def test_count_reversal(self):
        pages = [["A", "B"], ["C", "D"], ["E"]]
        scarce = cli.estimate(groups=pages, watches=[["A", "C", "E"]])
        self.assertEqual(scarce["shared_reads"], 3)
        self.assertEqual(scarce["individual_reads"], 1)
        popular = cli.estimate(groups=pages, watches=[["A"], ["B"], ["A", "B"]])
        self.assertEqual(popular["shared_reads"], 1)
        self.assertEqual(popular["individual_reads"], 3)
        for groups, watches in (
            ([["A", "a"]], [["A"]]),
            ([["A"], ["A"]], [["A"]]),
            (pages, [["F"]]),
            (pages, [[]]),
        ):
            with self.assertRaises(ValueError):
                cli.estimate(groups=groups, watches=watches)

    def test_cli(self):
        raw = kit.package()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(z.read("POOL.ko.md"), kit.POOL_GUIDE.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / kit.NAME
            path.write_bytes(raw)

            def run(cmd, data=b"", code=0):
                out = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", str(path), "pool", cmd],
                    input=data,
                    check=False,
                    capture_output=True,
                    timeout=10,
                    cwd=tmp,
                )
                self.assertEqual(out.returncode, code, out.stderr)
                self.assertFalse(out.stderr)
                return json.loads(out.stdout)

            result = run("demo")
            self.assertEqual(result["reads"], 1)
            self.assertEqual(result["checks"], EXPECTED)
            example = run("example")
            self.assertEqual(
                run("estimate", w.encode(example).encode()), cli.estimate(**example)
            )
            self.assertEqual(
                run("estimate", b'{"groups":["private"]}', 2), {"status": "hold"}
            )
            self.assertEqual(list(Path(tmp).iterdir()), [path])
