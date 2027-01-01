"""Stress only. Initial observations and unknown prices also occupy save slots."""

from collections import Counter
from hashlib import sha256

from . import catch_renew_firstlist_cost_replay as sim


def replay(path, step, end):
    groups = [0] * 64
    active = set()
    audit = Counter()
    ledger = {k: Counter() for k in ("mod64", "tailFull", sim.HEAD)}
    pending = []
    prior = []
    deadline = 0
    offset = 0

    def tick():
        nonlocal offset, prior
        n = len(pending)
        after = offset + n
        fresh = set(pending)
        affected = len(fresh & active)
        cluster = sum(groups[g] for g in {i % 64 for i in fresh})
        force = n > 64
        tail = (prior + pending)[-64:]
        current = prior[-(offset % 64) :] if offset % 64 else []
        current.extend(pending)
        pages = (len(current) + 63) // 64 if n else 0
        repair = pages > 64
        total = 0
        if not repair and n:
            for start in range(0, len(current), 64):
                series = current[start : start + 64]
                total += len(
                    sim.body(offset - offset % 64 + start + len(series), series)
                )
        ledger["mod64"].update(sim.bill(516, (cluster, 0)))
        ledger["tailFull"].update(
            sim.bill(
                len(sim.body(after, tail)),
                (len(active) if force else affected, 0),
                (0, 0, force),
            )
        )
        ledger[sim.HEAD].update(
            sim.bill(
                len(sim.body(after)),
                (len(active) if repair else affected, 0),
                (0 if repair else pages, total, repair),
            )
        )
        if n:
            audit["changed"] += 1
            audit["allReads"] += len(active)
            audit["allPriceRequests"] += (len(active) + 99) // 100
            audit["peak"] = max(audit["peak"], n)
            audit["peakAfterZero" if deadline else "initial"] = max(
                audit["peakAfterZero" if deadline else "initial"], n
            )
        offset = after
        prior = tail
        pending.clear()

    with path.open("rb") as file:
        for line in file:
            t, kind, key, _, _ = line.split()
            now = int(t)
            while now > deadline and deadline < end:
                tick()
                deadline += step
            item = int(key)
            if kind == b"P":
                pending.append(item)
            elif kind in (b"+", b"-"):
                delta = 1 if kind == b"+" else -1
                groups[item % 64] += delta
                if delta == 1:
                    active.add(item)
                else:
                    active.remove(item)
    while deadline < end:
        tick()
        deadline += step
    audit.update(polled=offset, records=offset + len(pending))
    return {
        "audit": dict(audit),
        "pooled": {
            k: {**sim.cost(v), "fullRepairs": v["fullRepairs"]}
            for k, v in ledger.items()
        },
    }


def measure(path):
    ref = sim.sim.source.frozen()
    sim.need(sha256(path.read_bytes()).hexdigest() == ref["sha256"])
    return {str(step): replay(path, step, sim.sim.END) for step in sim.sim.STEPS}
