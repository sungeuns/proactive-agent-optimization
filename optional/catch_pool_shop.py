"""A common product list, separate guest baskets and per-agent device state."""

import asyncio
import json
import sys
import tempfile
import zlib
from pathlib import Path

from . import catch_pool as live

batch, lab, w, need, exact = live.batch, live.lab, live.w, live.need, live.exact
now = lab.now
pool = live.pool
device = batch.prev.device.device
FILE = live.ROOT / "results/measured/catch-pool-shop.json"
PLAN = live.ROOT / "research/catch-pool-shop-plan.ko.md"
ORDER = [(n, method) for n in (1, 10, 100) for method in ("solo", 0, 180, 500)]
CASES = ORDER + ORDER[::-1]


def sources():
    return {
        "base": live.pins(),
        "extra": [
            batch.prev.trial.digest(f)
            for f in (__file__, live.__file__, PLAN, batch.prev.device.__file__)
        ],
    }


def sku(i):
    return live.SKUS[i % 6]


def enrollment(t, s):
    req = batch.prev.config([], [t])
    req["policy"].update(
        skus=[s], reserve_ms=60000, grace_ms=5000, visits=1, until_ms=t + 70000
    )
    return req


async def run(site, approved, folder, n, mode):
    slots = asyncio.Semaphore(12)
    carts = asyncio.Semaphore(2)
    lists = asyncio.Semaphore(1)
    log = []
    readers = []
    notes = {}
    data = []

    def key():
        return asyncio.current_task().get_name()

    class Observed(pool.PublicGroup):
        async def read(self, *, store, consent, before_ms=None):
            packet = await super().read(
                store=store, consent=consent, before_ms=before_ms
            )
            if packet is not None:
                notes[key()] = [
                    packet.joined_ms,
                    packet.requested_ms,
                    packet.observed_ms,
                ]
            return packet

    async def fetch(path):
        exact(path, live.prior.notice.path(approved))
        async with lists:
            a = now()
            raw = await asyncio.to_thread(site._call, "notice")
            log.append([a, now(), lab.digest(raw.encode())])
            return pool.Origin(live.SHOP, path, raw.encode(), True, 200)

    for _ in range(n if mode == "solo" else 1):
        readers.append(
            Observed(live.SHOP, approved, fetch, wait_ms=0 if mode == "solo" else mode)
        )

    db = [folder / f"host-{i}.db" for i in range(n)]
    t = now() + 500
    for i, path in enumerate(db):
        need(device(path, "start", enrollment(t, sku(i)))["times_ms"] == [t])
    need(now() < t)
    batch.prev.prior.wait(t)
    start = now()
    claims = [device(path, "take") for path in db]
    need(len({c["ticket"] for c in claims}) == n)
    lookup = now()
    discovery = site._call("notice")
    seen = now()
    parsed = w.read(discovery.encode())
    live.prior.notice.snapshot(approved, discovery.encode())
    for i, (path, claim) in enumerate(zip(db, claims, strict=True)):
        chosen = [row for row in parsed if row["sku"] == sku(i)]
        scan = device(
            path,
            "scan",
            {"ticket": claim["ticket"], "products": chosen, "checked_ms": seen},
        )
        exact(scan, {"status": "checkouts", "skus": [sku(i)]})
    admitted = now()

    async def agent(i):
        async with slots:
            async with carts:
                bill = await asyncio.to_thread(site.cart, sku(i))
            path = db[i]
            ticket = {"ticket": claims[i]["ticket"]}
            quote = batch.prev.quote(bill)
            verified = device(path, "quote", ticket | quote)
            need(verified["status"] == "verified")
            ready = now()
            verdict = await pool.check(
                readers[i if mode == "solo" else 0],
                store=live.SHOP,
                product_id=approved[sku(i)],
                consent=lambda: True,
                bill=quote,
                verified=verified,
                guard=lambda: device(path, "guard", ticket),
            )
            return {
                "cart": bill,
                "ready": ready,
                "finished": now(),
                "verdict": verdict,
                "read": notes.get(key()),
            }

    tasks = [asyncio.create_task(agent(i), name=f"client-{i}") for i in range(n)]
    data = await asyncio.gather(*tasks)
    stop = now()
    for group in readers:
        await group.close()
    for path, claim in zip(db, claims, strict=True):
        need(device(path, "cancel")["status"] == "cancelled")
        need(
            device(path, "guard", {"ticket": claim["ticket"]})["status"] == "cancelled"
        )
    return {
        "n": n,
        "mode": mode,
        "at": t,
        "start": start,
        "lookup": lookup,
        "seen": seen,
        "discovery": discovery,
        "admitted": admitted,
        "stop": stop,
        "logs": log,
        "agents": data,
    }


def measure():
    pins = sources()
    with live.store() as site, asyncio.Runner() as loop:
        t = now() // 1000 + 7
        site.seed([(t, t + 900)] * 6)
        batch.prev.prior.wait(t * 1000 + 300)
        jobs = site.tick()
        ids = site._call("pins")
        rows = []
        for n, mode in CASES:
            with tempfile.TemporaryDirectory() as tmp:
                row = loop.run(run(site, ids, Path(tmp), n, mode))
            rows.append(row)
            print(
                n,
                mode,
                len(row["logs"]),
                row["stop"] - row["start"],
                sum(a["verdict"]["status"] == "matched" for a in row["agents"]),
                flush=True,
            )
    return {
        "sources": pins,
        "base": t,
        "jobs": jobs,
        "ids": ids,
        "rows": rows,
        "before": site.before,
        "after": site.after,
        "versions": site.versions,
    }


def check_row(row, t, ids):
    n, mode = row["n"], row["mode"]
    at = row["at"]
    need(
        t * 1000
        < at
        <= row["start"]
        <= row["lookup"]
        <= row["seen"]
        <= row["admitted"]
        <= row["stop"]
        < min(at + 61000, (t + 895) * 1000)
    )
    raw = row["discovery"].encode()
    items = live.prior.notice.snapshot(ids, raw)
    exact(
        items,
        {
            s: {
                "sku": s,
                "unit": batch.prev.price(s) - 4000,
                "status": "timed",
                "start_ms": t * 1000,
                "end_ms": (t + 900) * 1000,
            }
            for s in live.SKUS
        },
    )
    previous = row["admitted"]
    calls = row["logs"]
    for a, b, key in calls:
        need(previous <= a < b <= row["stop"] and key == lab.digest(raw))
        previous = b
    need(1 <= len(calls) <= n)
    used = set()
    delay = []
    for i, v in enumerate(row["agents"]):
        bill, ready, end = v["cart"], v["ready"], v["finished"]
        w.fields(v, "cart", "ready", "finished", "verdict", "read")
        s = sku(i)
        unit = items[s]["unit"]
        exact(
            bill,
            {
                "sku": s,
                "qty": 1,
                "regular": 120000,
                "stored": unit,
                "unit": unit,
                "fee": 4000,
                "on_sale": True,
                "total": unit + 4000,
                "start": bill["start"],
                "end": bill["end"],
            },
        )
        need(
            row["admitted"]
            <= bill["start"]
            < bill["end"]
            <= ready
            <= end
            <= row["stop"]
        )
        result = v["verdict"]
        if v["read"] is not None:
            joined, start, observed = v["read"]
            need(
                ready <= joined <= start < observed <= end
                and observed <= bill["end"] + 1000
            )
            match = [
                j for j, (a, b, _) in enumerate(calls) if start <= a < b <= observed
            ]
            need(match)
            used.add(match[-1])
        if result["status"] == "matched":
            need(v["read"] is not None)
            exact(
                result,
                {
                    "status": "matched",
                    "sku": s,
                    "total": unit + 4000,
                    "remove_by_ms": at + 65001,
                    "start_before_ms": bill["end"] + 1001,
                },
            )
            delay.append(end - bill["end"])
        else:
            need(result["status"] in ("hold", "stale", "too_late"))
    need(len(row["agents"]) == n)
    if len(delay) == n:
        need(len(used) == len(calls) and (mode != "solo" or len(calls) == n))
    return {
        "n": n,
        "mode": mode,
        "elapsed": row["stop"] - row["start"],
        "reads": len(calls),
        "matches": len(delay),
        "total": 1 + n + len(calls),
        "rest": 1 + 3 * n + len(calls),
        "gzip": len(zlib.compress(raw, wbits=31)) * (len(calls) + 1),
        "latency": ([min(delay), max(delay)] if delay else []),
    }


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["after"]["orders"] == 0)
    t = doc["base"]
    exact([j["sku"] for j in doc["jobs"]], list(live.SKUS))
    need(
        all(
            j["edge"] == "start"
            and j["due_ms"] == t * 1000
            and t * 1000 <= j["at"] < doc["rows"][0]["at"]
            for j in doc["jobs"]
        )
    )
    last = 0
    result = []
    for row, (n, mode) in zip(doc["rows"], CASES, strict=True):
        exact([row["n"], row["mode"]], [n, mode])
        need(row["at"] > last)
        last = row["stop"]
        result.append(check_row(row, t, doc["ids"]))
    return result


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        data = measure()
        stats = verify(data)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as out:
                print(w.encode(data), file=out)
    else:
        stats = verify(json.loads(FILE.read_bytes()))
    print(w.encode(stats))
