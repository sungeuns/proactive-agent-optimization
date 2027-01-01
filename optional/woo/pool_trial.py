"""Independent checkouts under a fixed shopping-agent budget, one public input each."""

import argparse
import json
import random
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import estimate, verify_quote
from tools.zone_offer import COUNTRIES, block, render

from .reader import CEILING, SKU, page
from .runtime import ROOT
from .zone_reader import adapt, visible
from .zones import guest, snapshot

N = 100000
K = 12
SEED = 3101
RESULT = ROOT / "results/pool-trial.json"
PROGRESS = ROOT / "artifacts/pool-trial.json"
LANES = ("html", "markup", "balanced", "text", "block", "pair", "audit")
# Number in JP, actual shipping rules, published rules. K and J denote free shipping.
CASES = (
    (1000, "J", "J"),
    (1000, "K", "K"),
    (1000, "JK", "JK"),
    (1000, "", ""),
    (1000, "J", "K"),
    (1000, "K", "J"),
    (50000, "J", "J"),
    (50000, "J", "K"),
)


def clock():
    return int(time.time())


class Enrollment(Agent):
    """Only for bulk preparation of synthetic approvals in a single transaction."""

    batch = None

    @contextmanager
    def transaction(self):
        if self.batch is not None:
            yield self.batch
        else:
            with super().transaction() as db:
                yield db


def prepare(path, n=N):
    agent = Enrollment(path, clock)
    expires = clock() + 3600
    initial = offer(1, total=140000, sku=SKU, until=expires)
    buckets = list(range(n))
    random.Random(SEED).shuffle(buckets)
    with agent.transaction() as db:
        db.execute(
            "CREATE TABLE line(pos INTEGER PRIMARY KEY, bucket INTEGER, sid TEXT)"
        )
        agent.batch = db
        for pos, bucket in enumerate(buckets):
            sid = agent.propose(
                initial,
                "private",
                approved=True,
                ceiling=CEILING,
                kind="price",
                expires=expires,
            )
            require(
                agent.decide(sid, initial, 1, "start", activate=True) == "duplicate"
            )
            db.execute("INSERT INTO line VALUES(?,?,?)", (pos, bucket, sid))
        agent.batch = None
    with Agent(path, clock).transaction() as db:
        require(
            db.execute("SELECT COUNT(*) FROM watches WHERE state='active'").fetchone()[
                0
            ]
            == n
        )


def front(agent, jp, limit=K):
    # No region or rank is part of the public fetch. Exclude expired and revoked.
    with agent.transaction() as db:
        return {
            zone: [
                tuple(r)
                for r in db.execute(
                    """SELECT l.pos, l.sid FROM line l JOIN watches w ON w.id=l.sid
                   WHERE (l.bucket < ?) = ? AND w.state='active' AND w.expires>?
                   AND w.sku='UTC' AND w.currency='KRW' AND w.kind='price'
                   ORDER BY l.pos LIMIT ?""",
                    (jp, int(zone == "JP"), agent.clock(), limit),
                )
            ]
            for zone in COUNTRIES
        }


def allocate(heads, allowed, count, balance):
    eligible = {z: heads[z] for z in COUNTRIES if z in allowed}
    if balance:
        queue = [
            (i, z, pos, sid)
            for z, row in eligible.items()
            for i, (pos, sid) in enumerate(row)
        ]
    else:
        queue = [(pos, z, pos, sid) for z, row in eligible.items() for pos, sid in row]
    return [(z, pos, sid) for _, z, pos, sid in sorted(queue)[:count]]


def document(name, raw, published):
    if name in ("text", "block", "audit"):
        return render(published, typed=name == "block")
    return raw["markup" if name == "markup" else "html"]


def screen(name, body):
    if name not in ("text", "block", "audit"):
        require(page(body, name == "markup") == 100000)
        return list(COUNTRIES)
    p, lines = visible(body)
    data = adapt(body, p, lines)
    require(p == 100000)
    if name == "block":
        require(block(body) == data)
        data = block(body)
    return [
        z for z in COUNTRIES if estimate(p, 10000, data["zones"][z])["use"] <= CEILING
    ]


def diagnostics(name, likely):
    if name == "pair" or (name == "audit" and len(likely) != 1):
        return list(COUNTRIES)
    return likely if name == "audit" else []


def prioritize(likely, samples):
    if not samples:
        return likely
    if len(samples) == 2:
        return [z for z in COUNTRIES if samples[z] <= CEILING]
    (tested,) = samples
    if samples[tested] <= CEILING:
        return [tested]
    return [z for z in COUNTRIES if z != tested]


def ms():
    return time.perf_counter_ns() // 1000000


def run_lane(path, jp, name, body, ask, product, pool):
    agent = Agent(path, clock)
    start = ms()

    def read(zone, pos, sid):
        began = ms() - start
        if sid:
            w = agent.watch(sid)
            require(w["state"] == "active" and w["expires"] > clock())
        result = guest(ask, product, zone)
        _, total = verify_quote(result, SKU, 100000, 10000, "required")
        received = ms() - start
        state = "sample"
        if sid:
            current = offer(2, sku=SKU, total=total, until=clock() + 30)
            state = agent.decide(sid, current, 2, "pool")
        return [zone, pos, began, received, ms() - start, state, result]

    likely = screen(name, body)
    heads = front(agent, jp)
    ready = ms() - start
    probes = diagnostics(name, likely)
    samples = [pool.submit(read, z, None, None) for z in probes]
    records = [f.result() for f in samples]
    zones = prioritize(likely, {x[0]: x[-1]["total"] for x in records})
    line = allocate(heads, zones, K - len(records), name == "balanced")
    tasks = [pool.submit(read, *job) for job in line]
    records.extend(f.result() for f in tasks)
    end = ms() - start
    check = Agent(path, clock)
    rows = check.receipts()
    committed = {sid: pos for _, pos, sid in line}
    saved = sorted([committed[r["sub"]], r["total"]] for r in rows)
    require(
        all(
            r["sku"] == SKU and r["currency"] == "KRW" and r["version"] == 2
            for r in rows
        )
    )
    require(
        saved == sorted([r[1], r[-1]["total"]] for r in records if r[5] == "recorded")
    )
    return dict_result(ready, end, records, saved)


def dict_result(ready, end, records, saved):
    return {"ready": ready, "end": end, "checks": records, "inbox": saved}


def canonical(data):
    return (
        json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    ).encode()


def rules(mask):
    return {z: z[0] in mask for z in COUNTRIES}


def measure():
    from .runtime import store

    with TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        src = Path(tmp) / "base.db"
        path = Path(tmp) / "instance.db"
        start = ms()
        prepare(src)
        enroll = ms() - start
        print("Enrolled", N, enroll, flush=True)
        with store(bytecode=True) as ask:
            product = ask(
                "seed", items=[{"sku": SKU, "price": 150000}], before_coupon=False
            )["ids"][SKU]
            ask("zones", op="setup")
            initial = snapshot(ask, product, 150000, rules(""), pool)
            ask("update", id=product, price=100000)
            out = {
                "versions": ask("versions"),
                "enroll": enroll,
                "registered": N,
                "initial": initial,
                "cases": [],
            }
            for i, (jp, truth, policy) in enumerate(CASES):
                for z, b in rules(truth).items():
                    ask("zones", op="set", country=z, before_coupon=b)
                ref = snapshot(ask, product, 100000, rules(truth), pool)
                published = json.loads(json.dumps(ref["public"]))
                for z, b in rules(policy).items():
                    published["zones"][z]["before_coupon"] = b
                raw = ask("discovery", op="snapshot")
                arms = {}
                order = LANES[i % len(LANES) :] + LANES[: i % len(LANES)]
                for name in order:
                    shutil.copyfile(src, path)
                    body = document(name, raw, published)
                    arms[name] = run_lane(path, jp, name, body, ask, product, pool)
                after = snapshot(ask, product, 100000, rules(truth), pool)
                require(after == ref)
                out["cases"].append(
                    {
                        "jp": jp,
                        "before": ref,
                        "after": after,
                        "published": published,
                        "native": raw,
                        "arms": arms,
                        "order": list(order),
                    }
                )
                PROGRESS.write_bytes(canonical(out))
                print(i, {k: len(v["inbox"]) for k, v in arms.items()}, flush=True)
            out["orders"] = ask("orders")["count"]
            require(out["orders"] == 0)
            return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true", required=True)
    p.parse_args()
    require(not RESULT.exists())
    result = measure()
    with RESULT.open("xb") as f:
        f.write(canonical(result))
