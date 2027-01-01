"""Replay the delayed Woo responses with one optional, non-initiating wait."""

import asyncio
import json
import random
from collections import Counter

from tools import offerwatch_catch_pool_follow as follow

from . import catch_pool as live

pool, w, need = live.pool, live.w, live.need
EXPECTED = ("matched", "matched", "no_discount", "too_late", "price_changed", "matched")
LAGS = (0, 100, 300, 600, 900, 1001)


async def run(
    doc,
    *,
    join,
    initial=6,
    later=6,
    delay=0,
    invalid=False,
    stopped=(),
    broken=False,
    changed=True,
):
    proof = doc["pool_proof"]
    bodies = [s["raw"].encode() for s in proof["samples"]]
    ids = proof["approved"]
    waiting, release = asyncio.Event(), asyncio.Event()
    clock = doc["stamp"]
    calls = []

    async def fetch(path):
        nonlocal clock
        need(path == pool.notice.path(ids))
        calls.append(path)
        if len(calls) == 1:
            waiting.set()
            await release.wait()
            body = bodies[0]
        else:
            clock += delay
            body = b"[]" if broken else bodies[int(changed)]
        return pool.Origin(live.SHOP, path, body, True, 200)

    cls = follow.FollowGroup if join else pool.PublicGroup
    group = cls(live.SHOP, ids, fetch, clock=lambda: clock)

    async def client(i):
        sku = live.SKUS[i % 6]
        entry = doc["decisions"][sku]["entry"]
        verdict = await pool.check(
            group,
            store=live.SHOP,
            product_id=ids[sku],
            consent=lambda: True,
            guard=lambda: entry["guard"],
            bill=entry["bill"],
            verified=entry["verified"],
        )
        return verdict["status"]

    try:
        first = [asyncio.create_task(client(i)) for i in range(initial)]
        await asyncio.wait_for(waiting.wait(), 2)
        if invalid:
            group.invalidate()
        late = [asyncio.create_task(client(i)) for i in range(later)]
        await asyncio.sleep(0)
        for i in stopped:
            late[i].cancel()
        release.set()
        a = await asyncio.gather(*first)
        b = await asyncio.gather(*late, return_exceptions=True)
        need(len(calls) == 1 + int(later > len(stopped)))
        need(all(isinstance(b[i], asyncio.CancelledError) for i in stopped))
        return a, b, len(calls)
    finally:
        await group.close()


async def compare(doc):
    rng = random.Random(246)
    stats = Counter()
    for i in range(250):
        n = rng.randint(1, 100)
        m = rng.randint(1, 100)
        rng.randint(0, 4)  # Keep the same draw order as the exploratory trial.
        stopped = [j for j in range(m) if rng.random() < 0.1]
        invalidate = i % 2 == 0
        kwargs = {"initial": n, "later": m, "stopped": stopped, "invalid": invalidate}
        old, control, k = await run(doc, join=False, **kwargs)
        new, observed, h = await run(doc, join=True, **kwargs)
        need(k == h == 2)
        stats.update({"cancelled": len(stopped), "calls_per_method": k})
        for j, (a, b) in enumerate(zip(control, observed, strict=True)):
            if j not in stopped:
                need(a == b == EXPECTED[j % 6])
                stats["later"] += 1
        for j, (a, b) in enumerate(zip(old, new, strict=True)):
            if invalidate:
                need(a == b == "hold")
                stats["invalidated"] += 1
            else:
                need(a == "matched" and b == EXPECTED[j % 6])
                stats["early"] += 1
                stats["prior_bad"] += int(b != "matched")
                stats["new_bad"] += int(b == "matched" and EXPECTED[j % 6] != "matched")
                stats["kept"] += int(b == "matched")
    return dict(stats)


async def sweep(doc):
    result = {}
    for changed in (True, False):
        out = []
        for delay in LAGS:
            early, late, calls = await run(doc, join=True, delay=delay, changed=changed)
            base, _, original = await run(doc, join=False, delay=delay, changed=changed)
            need(original == 2 and base == ["matched"] * 6)
            need(calls == 2)
            out.append([delay, early.count("matched"), late.count("matched")])
        result["changed" if changed else "steady"] = out
    return result


async def main():
    live.pair()
    first = json.loads(live.FILE.read_bytes())
    second = json.loads(live.REPEAT.read_bytes())
    return {
        "mixed": await compare(first),
        "lag": [await sweep(d) for d in (first, second)],
    }


if __name__ == "__main__":
    print(w.encode(asyncio.run(main())))
