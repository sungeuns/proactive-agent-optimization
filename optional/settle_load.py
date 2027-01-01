"""Finite anonymous loopback HTTP experiment. No platform or Woo calls."""

import argparse
import asyncio
import json
import secrets
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "results/settle-load.json"
WAIT = 314000
US = (47000, 97000, 54000, 57000, 8000)
MODES = (
    "hold",
    "d25",
    "d50",
    "d75",
    "device",
    "async",
    "retry",
    "spread",
    "now",
    "guest",
)
NDEV = dict(zip(MODES[:5], (0, 2, 4, 6, 8), strict=True))
DUE = (600, 950, 1600)
EXPLORATORY = (850, 900, 925, 950, 975, 1000, 1050)


def check(value):
    if not value:
        raise ValueError("inconsistent local HTTP trace")


def calibration():
    source = json.loads((ROOT / "results/notice-window.json").read_text())
    rows = [r for b in source["batches"] for r in b["rows"]]
    costs = []
    saves = []
    for r in rows:
        if r["case"] in ("raise", "waive"):
            saves.append(r["events"][-1]["sent"] - r["origin"] - 100)
        if len(r["traffic"]) == 5 and r.get("attempt"):
            a, b, c, d, e = (call["time"] for call in r["traffic"])
            costs.append([b - a, c - r["gates"][0][-1], d - c, e - d, r["attempt"] - e])
    med = [int(statistics.median(t)) for t in zip(*costs, strict=True)]
    check(med == [47, 97, 54, 57, 163] and statistics.median(saves) == 314)
    return {"ms": med, "n": len(costs), "ready_to_save": saves}


def design():
    for r in range(3):
        for group, slots in (
            ("base", 1),
            ("base", 4),
            ("base", 12),
            ("quiet", 4),
            ("late", 4),
        ):
            order = MODES if group == "base" else ("hold", "device", "spread", "now")
            offset = (3 * r + slots) % len(order)
            for mode in order[offset:] + order[:offset]:
                yield (group, slots, mode, r)


def launch(mode, r, i):
    if i >= 8:
        return 20000 + 40000 * (i - 8)
    j = (i + 3 * r) % 8
    if mode == "spread":
        return WAIT + j * 40000
    return WAIT if j < NDEV.get(mode, 0) else 0


async def until(clock, target):
    while (remain := target - clock()) > 0:
        await asyncio.sleep(remain / 1e6)


class Shop:
    """One FIFO application queue. TCP clients do not occupy a slot by themselves."""

    async def handle(self, reader, writer):
        try:
            line = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            method, target, proto = line.split(b"\r\n", 1)[0].decode("ascii").split()
            _, nonce, client, job = target.split("/")
            check(nonce == self.key and proto == "HTTP/1.0")
            i, j = int(client), int(job)
            check(
                0 <= i < 20
                and 0 <= j <= 3
                and method == ("GET" if j in (0, 3) else "POST")
            )
            clock = self.clock
            arrived = clock()
            if self.mode == "async" and j == 1:
                await until(clock, WAIT)
            async with self.slots:
                admitted = clock()
                if j == 1 and self.mode in NDEV:
                    await until(clock, WAIT)
                began = clock()
                if j == 1 and self.mode == "retry" and began < WAIT:
                    j = 4
                await until(clock, began + US[j])
                finish = clock()
            cost = 0 if j in (0, 4) else (100000 if finish >= self.cut else 102200)
            code = b"409 Conflict" if j == 4 else b"200 OK"
            payload = json.dumps(
                [i, j, arrived, admitted, began, finish, cost]
            ).encode()
            writer.write(
                b"HTTP/1.0 "
                + code
                + b"\r\nContent-Length: "
                + str(len(payload)).encode()
                + b"\r\n\r\n"
                + payload
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def call(self, i, j):
        sent = self.clock()
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        verb = "GET" if j in (0, 3) else "POST"
        try:
            writer.write(
                f"{verb} /{self.key}/{i}/{j} HTTP/1.0\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n".encode()
            )
            await writer.drain()
            head, body = (await reader.read()).split(b"\r\n\r\n")
            done = self.clock()
            k, stage, *times, cost = json.loads(body)
            check(k == i and (stage == j or (stage, j) == (4, 1)))
            check(head.split()[1] == (b"409" if stage == 4 else b"200"))
            self.rows.append([k, stage, sent, *times, done, cost])
            return stage, cost
        finally:
            writer.close()
            await writer.wait_closed()

    async def visit(self, i, r):
        await until(self.clock, launch(self.mode, r, i))
        if i >= 8:
            await self.call(i, 0)
            return
        stage, cost = await self.call(i, 1)
        if stage == 4:
            await until(self.clock, WAIT)
            stage, cost = await self.call(i, 1)
        if stage == 1 and cost <= 100000:
            await self.call(i, 2)
            await self.call(i, 3)

    async def trial(self, group, slots, mode, r):
        self.mode, self.key, self.rows = mode, secrets.token_hex(16), []
        self.slots = asyncio.Semaphore(slots)
        self.cut = WAIT + (150000 if group == "late" else 0)
        start = time.monotonic_ns() + 15000000
        self.clock = lambda: (time.monotonic_ns() - start) // 1000
        clients = range(8 if mode == "guest" else 0, 8 if group == "quiet" else 20)
        await asyncio.wait_for(asyncio.gather(*(self.visit(i, r) for i in clients)), 8)
        return sorted(self.rows, key=lambda x: x[2])


async def run():
    out = {"calibration": calibration(), "traces": []}
    shop = Shop()
    async with await asyncio.start_server(
        shop.handle, "127.0.0.1", 0, limit=1024
    ) as server:
        shop.port = server.sockets[0].getsockname()[1]
        for ix, params in enumerate(design()):
            rows = await shop.trial(*params)
            out["traces"].append([*params, rows])
            if ix % 10 == 0:
                print(ix + 1, params, rows[-1][7], flush=True)
    return out


def inspect_trial(group, slots, mode, r, rows):
    """Audit server and client clocks, transient busy limits and each state chain."""
    check(type(rows) is list and 8 <= len(rows) <= 44)
    clients = range(8 if mode == "guest" else 0, 8 if group == "quiet" else 20)
    paths = {i: [] for i in clients}
    events = []
    prev = 0
    for row in rows:
        check(type(row) is list and len(row) == 9 and all(type(x) is int for x in row))
        i, j, sent, arrived, admit, start, end, recv, cost = row
        check(i in paths and 0 <= j <= 4)
        check(prev <= sent <= arrived <= admit <= start < end <= recv < 8100000)
        prev = sent
        check(end - start >= US[j])
        if mode == "async" and j == 1:
            check(admit >= WAIT)
        if mode in NDEV and j == 1:
            check(start >= WAIT)
        if mode == "retry" and j in (4, 1):
            check((j == 4) == (start < WAIT))
        else:
            check(j != 4)
        cut = WAIT + 150000 * (group == "late")
        check(cost == (0 if j in (0, 4) else (102200 if end < cut else 100000)))
        events.extend([(admit, 1), (end, -1)])
        seq = paths[i]
        if seq:
            check(sent >= seq[-1][7])
            if seq[-1][1] == 4:
                check(sent >= WAIT)
        else:
            check(sent >= launch(mode, r, i))
        seq.append(row)
    busy = 0
    for _, change in sorted(events):
        busy += change
        check(0 <= busy <= slots)
    check(busy == 0)
    for i, seq in paths.items():
        check(bool(seq))
        stages = [q[1] for q in seq]
        if i >= 8:
            check(stages == [0])
        else:
            first = int(stages[0] == 4)
            check(first < len(stages))
            need = [4] * first + [1]
            if seq[first][-1] == 100000:
                need += [2, 3]
            check(stages == need)


def p95_ms(us):
    if not us:
        return None
    return round(sorted(us)[(95 * len(us) - 1) // 100] / 1000, 2)


def hits(rows, deadline):
    return sum(
        row[1] == 3 and row[8] <= 100000 and row[7] + 163000 < deadline * 1000
        for row in rows
    )


def metrics(trials):
    rows = [row for trial in trials for row in trial]
    guests = [row for row in rows if row[1] == 0]
    steps = [sum(row[7] < 1000000 for row in trial) for trial in trials]
    hit_counts = [[hits(t, d) for t in trials] for d in DUE]
    hold = sum(max(0, WAIT - row[4]) for row in rows if row[1] == 1 and row[5] >= WAIT)
    return {
        "n": sum(row[1] == 1 for row in rows),
        "hits": [sum(h) for h in hit_counts],
        "exploratory": {str(d): hits(rows, d) for d in EXPLORATORY},
        "range950": [min(hit_counts[1]), max(hit_counts[1])],
        "guests": len(guests),
        "guests_by_314": sum(row[7] < WAIT for row in guests),
        "guest_p95_ms": p95_ms([row[7] - row[2] for row in guests]),
        "guest_queue_p95_ms": p95_ms([row[4] - row[3] for row in guests]),
        "address_queue_p95_ms": p95_ms(
            [row[4] - row[3] for row in rows if row[1] == 1]
        ),
        "slot_wait_ms": round(hold / 1000 / len(trials), 2),
        "request_ms": round(
            sum(row[7] - row[2] for row in rows) / 1000 / len(trials), 2
        ),
        "raw_confirm": [
            sum(row[1] == 3 and row[7] < d * 1000 for row in rows) for d in DUE
        ],
        "slot_ms": round(sum(row[6] - row[4] for row in rows) / 1000 / len(trials), 2),
        "last_ms": round(
            statistics.mean(max(row[7] for row in t) for t in trials) / 1000, 2
        ),
        "calls": len(rows),
        "by_second": sum(steps),
        "retries": sum(row[1] == 4 for row in rows),
        "early_price": sum(row[1] == 1 and row[8] > 100000 for row in rows),
    }


def summarize(data):
    check(data["calibration"] == calibration())
    check(len(data["traces"]) == len(list(design())))
    grouped = {}
    for params, trace in zip(design(), data["traces"], strict=True):
        check(type(trace) is list and len(trace) == 5)
        group, slots, mode, r, rows = trace
        check(type(r) is int and (group, slots, mode, r) == params)
        inspect_trial(group, slots, mode, r, rows)
        grouped.setdefault(f"{group}/{slots}/{mode}", []).append(rows)
    return {key: metrics(value) for key, value in sorted(grouped.items())}


def verify(data):
    check(set(data) == {"calibration", "traces", "summary"})
    summary = summarize(data)
    check(
        json.dumps(summary, sort_keys=True)
        == json.dumps(data["summary"], sort_keys=True)
    )
    return summary


def save(data):
    data["summary"] = summarize(data)
    verify(data)
    PATH.write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        save(asyncio.run(run()))
    summary = verify(json.loads(PATH.read_text()))
    print(
        "verified",
        len(summary),
        "cells,",
        sum(s["calls"] for s in summary.values()),
        "HTTP requests",
    )
