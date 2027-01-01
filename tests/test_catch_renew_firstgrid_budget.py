"""A slow independent scheduler and rejection tests for the fixed-budget replay."""

import json
import random
import shutil
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from optional import catch_renew_firstgrid_budget as b

N = 443
TICKS = 24


def fixture():
    rng = random.Random(193)
    active = set()
    prices = {}
    locked = defaultdict(int)
    rows = []
    for tick in range(TICKS):
        now = 300 * tick - (rng.randint(0, 299) if tick else 0)
        free = [i for i in range(1, N + 1) if locked[i] <= now]
        for i in rng.sample(free, min(len(free), 37 if tick else 428)):
            if i in active:
                active.remove(i)
                rows.append((now, "-", i, 0, 0))
            else:
                active.add(i)
                rows.append((now, "+", i, 0, 0))
        amount = rng.choice([0, 22, 67, 144, 311])
        changed = rng.sample(free, min(len(free), amount if tick else N))
        for i in changed:
            down = prices.get(i) == 118000
            price = 105000 if down else 118000
            prices[i] = price
            rows.append((now, "P", i, price, 0))
            if down:
                rows.append((now, "D", i, price, 0))
                if i in active:
                    for _ in range(rng.choice([1, 1, 2])):
                        high = min(rng.randint(1, 1200), 300 * TICKS - now)
                        low = rng.randint(1, high)
                        rows.append((now, "W", i, low, high))
                        locked[i] = max(locked[i], now + high)
    return sorted(rows, key=lambda v: (v[0], "-+PDW".index(v[1]), v[2]))


def frames(rows):
    active = set()
    by_tick = defaultdict(list)
    for row in rows:
        by_tick[(row[0] + 299) // 300].append(row)
    for tick in range(TICKS):
        windows = []
        updated = []
        for at, k, i, x, y in by_tick[tick]:
            if k == "+":
                active.add(i)
            if k == "-":
                active.remove(i)
            if k == "W":
                windows.append((i, tick, at + x, at + y))
            if k == "P" and tick:
                updated.append(i)
        yield tick, active, windows, updated


class Reader:
    """Store exactly one list of outstanding work between checks."""

    def __init__(self, mode, cap):
        self.mode = mode
        self.cap = cap
        self.cursor = 0
        self.work = []
        self.changes = []
        self.row = dict.fromkeys(b.SCHEDULE, 0)
        self.windows = []

    def step(self, tick, active, windows, updated):
        self.windows.extend(windows)
        self.changes.extend(updated)
        allowance = self.cap
        polled = False
        checked = set()
        while True:
            if not self.work:
                if polled or not allowance:
                    break
                polled = True
                allowance -= 1
                self.row["heads"] += 1
                end = len(self.changes)
                if self.cursor == end:
                    break
                first = end - (64 if self.mode == "tailParts" else 0)
                pages = sorted({pos // 64 for pos in range(self.cursor, first)})
                self.work = [("page", p) for p in pages] + [
                    ("filter", end),
                    ("commit", end),
                ]
            op, value = self.work[0]
            if op == "commit":
                self.cursor = value
                self.work.pop(0)
            elif op == "filter":
                changed = sorted(active.intersection(self.changes[self.cursor : value]))
                self.work[0:1] = [("price", pid) for pid in changed]
            elif not allowance:
                break
            elif op == "page":
                self.work.pop(0)
                allowance -= 1
                self.row["parts"] += 1
            else:
                batch = []
                while self.work[0][0] == "price" and len(batch) < 100:
                    pid = self.work.pop(0)[1]
                    if pid in active:
                        batch.append(pid)
                if batch:
                    allowance -= 1
                    self.row["priceCalls"] += 1
                    checked.update(batch)
        self.row["high"] = max(self.row["high"], self.cap - allowance)
        self.row["calls"] += self.cap - allowance
        self.row["unread"] = len(self.changes) - self.cursor
        record(self.row, tick, self.windows, checked, set())


def record(row, tick, pending, found, masked):
    keep = []
    for i, first, s, late in pending:
        if i in found:
            for key, stop in (("short", s), ("long", late)):
                if tick * 300 < stop:
                    row[key] += 1
                    row[key + "Outside"] += 1
                    row["first" + key.title()] += int(first == tick)
                    row["clip" + key.title()] += int(i not in masked)
        else:
            keep.append((i, first, s, late))
    pending[:] = keep


def reference(rows, mode, cap, split, slots):
    pack = 100 if mode == "include100" else 1
    width = (
        24 if mode.endswith("24") else 100 if mode.endswith("100") and pack == 1 else 1
    )
    last = defaultdict(lambda: -1)
    pending = []
    result = dict.fromkeys(b.SCHEDULE, 0)
    for tick, active, new, _ in frames(rows):
        clients = defaultdict(lambda: defaultdict(set))
        masked = set()
        pending.extend(new)
        checked = set()
        for i in active:
            idx = i - 1
            if mode.startswith("spread"):
                idx = (40503 * idx + 2777) % 65536
            clients[slots[i - 1] % split][idx // width].add(i)
            if width == 24 and idx % width >= 6:
                masked.add(i)
        for shard, pages in clients.items():
            order = sorted(pages, key=lambda p: (p <= last[shard], p))
            read = order[: pack * cap]
            last[shard] = read[-1]
            calls = (len(read) + pack - 1) // pack
            result["high"] = max(result["high"], calls)
            result["priceCalls"] += calls
            result["calls"] += calls
            for page in read:
                checked.update(pages[page])
        record(result, tick, pending, checked, masked)
    return result


def write(path, rows):
    path.write_text("".join(" ".join(map(str, row)) + "\n" for row in rows))


@unittest.skipUnless(shutil.which("g++"), "Optional GCC C++17 replay")
class Tiny(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "replay"
        cls.path = Path(tmp.name) / "sample.tsv"
        b.compile_replay(cls.exe)
        cls.slots = b.slots(N)
        cls.rows = fixture()
        write(cls.path, cls.rows)
        cls.raw = b.run(cls.exe, cls.path, TICKS, cls.slots)

    def test_rotations(self):
        for split in (1, 64):
            for mode in b.BASIC:
                for cap in (1, 3, 8, 100):
                    with self.subTest(split=split, mode=mode, cap=cap):
                        expected = reference(self.rows, mode, cap, split, self.slots)
                        self.assertEqual(
                            expected,
                            self.raw["comparisons"][str(split)][mode][str(cap)],
                        )

    def test_paid_work(self):
        for mode in b.SIGNALS:
            for cap in b.CAPS:
                with self.subTest(mode=mode, cap=cap):
                    agent = Reader(mode, cap)
                    for frame in frames(self.rows):
                        agent.step(*frame)
                    self.assertEqual(
                        agent.row, self.raw["comparisons"]["1"][mode][str(cap)]
                    )

    def test_no_future_inputs(self):
        write(self.path, (r for r in self.rows if r[1] != "W"))
        no_windows = b.run(self.exe, self.path, TICKS, self.slots)
        for k in ("comparisons", "current"):
            for group, methods in self.raw[k].items():
                for mode, scores in methods.items():
                    for cap, r in scores.items():
                        shifted = no_windows[k][group][mode][cap]
                        for name in (
                            "calls",
                            "heads",
                            "parts",
                            "priceCalls",
                            "rows",
                            "peakSpan",
                            "high",
                            "unread",
                            "abandoned",
                            "pending",
                        ):
                            self.assertEqual(shifted.get(name), r.get(name))
                        self.assertEqual(shifted["long"], 0)

    def test_change_order(self):
        rows = [(0, "+", 1, 0, 0), (0, "P", 1, 110, 0)]
        rows.extend((1, "P", i, 100, 0) for i in range(1, 26))
        rows.extend((1, "D", i, 100, 0) for i in range(1, 26))
        rows.append((1, "W", 1, 299, 600))
        rows.append((1, "W", 1, 300, 600))
        write(self.path, rows)
        offers = b.run(self.exe, self.path, 3, [0] * 25)["current"]["price"]
        self.assertEqual(offers["discard24"]["1"]["long"], 0)
        self.assertEqual(offers["repair24"]["1"]["firstLong"], 0)
        self.assertEqual(offers["repair24"]["1"]["long"], 2)
        self.assertEqual(offers["repair24"]["1"]["short"], 0)
        self.assertEqual(offers["fifo24"]["1"]["short"], 1)
        self.assertEqual(offers["fifo24"]["1"]["long"], 2)

    def test_retention(self):
        rows = [(0, "+", 1, 0, 0)]
        rows.extend((1, "D", i, 100, 0) for i in range(1, 4098))
        rows.append((1, "W", 1, 601, 601))
        write(self.path, rows)
        first = b.run(self.exe, self.path, 3, [0] * 4097)["comparisons"]["1"]
        for mode in b.SIGNALS:
            self.assertEqual(first[mode]["2"]["fallback"], 1)
            self.assertEqual(first[mode]["2"]["firstShort"], 1)
            self.assertEqual(first[mode]["2"]["parts"], 0)


class Ledger(unittest.TestCase):
    def test_pinned(self):
        data = b.frozen()
        self.assertEqual(data["metadata"]["eligible"], 104517)
        self.assertEqual(data["profiles"]["1024"]["p50"], 20)

    def test_dedup(self):
        grid = b.latest.Grid()
        grid.add([1] + [2] * 24, [(1, 1, 301, 400)], 300)
        report = grid.result()
        self.assertEqual(report["distinct"], 2)
        self.assertEqual(report["scores"]["24"]["gainShortOne"], 1)
        self.assertEqual(report["scores"]["100"]["gainShortOne"], 0)
        self.assertEqual(report["scores"]["24"]["caps"]["1"]["calls"], 1)

    def test_reject_excess(self):
        data = json.loads(b.OUT.read_bytes())
        data["comparisons"]["1"]["single"]["1"]["high"] = 2
        with self.assertRaises(ValueError):
            b.validate(data)

    def test_reject_logged_lookahead(self):
        data = json.loads(b.OUT.read_bytes())
        data["current"]["price"]["fifo100"]["1"]["firstShort"] = 97770
        with self.assertRaises(ValueError):
            b.validate(data)

    def test_reject_unpaid_prices(self):
        data = json.loads(b.OUT.read_bytes())
        data["comparisons"]["64"]["tailParts"]["2"]["priceCalls"] -= 1
        with self.assertRaises(ValueError):
            b.validate(data)

    def test_reject_unaccounted_overflow(self):
        data = json.loads(b.OUT.read_bytes())
        data["current"]["state"]["repair24"]["1"]["pending"] -= 1
        with self.assertRaises(ValueError):
            b.validate(data)

    def test_reject_duplicate_result(self):
        line = "H 1 123 2 4 0 1 2"
        with self.assertRaises(ValueError):
            b.parse("A 1 2 3 4 5\n" + line + "\n" + line)
