"""One combination offer in a disconnected shop. Never perform a checkout."""

import gzip
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_shelfbell_compare as native
from tools import offerwatch_renew_twinbell as twin
from tools import offerwatch_renew_unitbell as wire

from . import catch_renew_cartbell_capture as trial
from . import catch_renew_shelfbell_capture as prior
from . import catch_renew_twinbell_store as store
from .catch_renew_cartbell_capture import ROOT, launch, need, now, old, wait

FILES = (
    "tools/offerwatch_renew_twinbell.py",
    "optional/catch_renew_twinbell_capture.py",
    "research/catch-renew-twinbell-plan.ko.md",
)
MODES = ("probe", "grid", "mirror", "first", "repeat")
POOLS = ("separate", "shared", "mixed")
STOCKS = (1, 2, 3, 4, 8)
SKUS = ("OW-Q", "OW-S")
SINGLE = ((1, 0), (0, 1), (2, 0), (0, 2))
BOTH = tuple(product((1, 2), repeat=2))
CHANNELS = ("html", "api", "singles", "seller")

# Name, inventory relationship, gross stock per owner, two holds at discount
# entry and after the next change, one-way delay and low dwell floor (ms).
SCENES = (
    ("parentOne", "shared", 1, (0, 0), (0, 0), 0, 730),
    ("directOne", "separate", 1, (0, 0), (0, 0), 0, 730),
    ("mixedOne", "mixed", 1, (0, 0), (0, 0), 0, 730),
    ("releasedQ", "shared", 2, (1, 0), (0, 0), 65, 730),
    ("releasedS", "shared", 2, (0, 1), (0, 0), 65, 730),
    ("releasedBoth", "shared", 3, (1, 1), (0, 1), 85, 730),
    ("split", "separate", 3, (2, 2), (0, 1), 85, 730),
    ("twoDrafts", "shared", 4, (2, 1), (1, 1), 120, 760),
    ("commonLarge", "shared", 8, (3, 4), (3, 3), 0, 730),
    ("directLarge", "separate", 8, (7, 7), (6, 6), 0, 730),
    ("mixedHeld", "mixed", 4, (4, 1), (3, 1), 40, 720),
    ("empty", "shared", 4, (2, 2), (0, 1), 40, 720),
    ("allDirect", "separate", 3, (0, 3), (0, 0), 85, 730),
    ("lostOne", "shared", 2, (0, 0), (1, 0), 60, 800),
    ("lostBoth", "mixed", 2, (0, 0), (2, 2), 60, 800),
    ("heldThrough", "shared", 3, (2, 0), (1, 1), 120, 760),
    ("noDirect", "separate", 2, (2, 1), (2, 0), 120, 760),
    ("short", "shared", 4, (0, 0), (1, 2), 130, 320),
)


def reverse(mode):
    return mode in ("mirror", "repeat")


def active(mode):
    return mode in ("first", "repeat", "probe")


def scenario(pool, n, hold, unit, orders):
    return {
        "pool": pool,
        "stock": n,
        "hold": list(hold),
        "unit": unit,
        "orders": [list(x) for x in orders],
    }


def plan(mode):
    need(mode in MODES)
    rev = reverse(mode)
    if not active(mode):
        items = [
            (["grid", 0, 0], scenario(pool, n, (i, j), 96000, SINGLE + BOTH))
            for pool in POOLS
            for n in STOCKS
            for i, j in product(range(n + 1), repeat=2)
            if pool != "shared" or i + j <= n
        ]
        return items[::-1] if rev else items
    scenes = SCENES if mode != "probe" else (SCENES[0], SCENES[3], SCENES[9])
    out = []
    for name, pool, n, initial, next_hold, lag, dwell in (
        scenes[::-1] if rev else scenes
    ):
        for hold, unit, delay in (
            ((0, 0), 97000, 0),
            (initial, 96000, 0),
            (next_hold, 96000, dwell),
            ((0, 0), 97000, 840),
        ):
            out.append(
                (
                    [name, lag, delay],
                    scenario(pool, n, hold, unit, ((1, 0), (0, 1), (1, 1))),
                )
            )
        # Maintain a high-price observation after the withdrawal.
        out.append(
            ([name, 0, 315], scenario(pool, n, (0, 0), 97000, ((1, 0), (0, 1), (1, 1))))
        )
    return out


def programs():
    files = prior.programs()
    files["host.cjs"] = (
        files["host.cjs"]
        .replace(b"OW-Q", b"OW-Q-S")
        .replace(b"queen-flat", b"twin-flat")
    )
    files["screen.py"] = (
        files["screen.py"]
        .decode()
        .replace("OW-Q", "Q + S")
        .replace("2개 · 배송 포함", "각 1개 · 배송 포함")
        .encode()
    )
    return files


def sandbox(folder):
    cmd = prior.sandbox(folder)
    for name, raw in programs().items():
        (folder / name).write_bytes(raw)
    return cmd


def sources():
    return (
        prior.sources()
        | store.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}
        | {"twin-" + k: old.lab.digest(v) for k, v in programs().items()}
    )


def options(record, key, qty):
    if key == "seller":
        result = twin.evaluate(record[key], *qty, 4000, 196000)
        need(result["skus"] == list(SKUS))
        if result["enough"] is None:
            return None, None
        return result["enough"], result["total"]
    if key == "singles":
        lookup = {tuple(r["qty"]): r["cart"] for r in record["carts"] if 0 in r["qty"]}
        one, two = lookup[qty[0], 0], lookup[0, qty[1]]
        if one is None or two is None:
            return False, None
        return True, one + two - 4000
    need(key in ("api", "html"))
    parts = [
        native.read(key, record[key] if key == "html" else record[key][i], sku, n)
        for i, (sku, n) in enumerate(zip(SKUS, qty, strict=True))
    ]
    if any(r["state"] == "unknown" for r in parts):
        return None, None
    return (
        all(r["state"] == "possible" for r in parts),
        4000 + sum(n * r["unit"] for n, r in zip(qty, parts, strict=True)),
    )


def local(record, key):
    # Project a private, equal-price 1+1 watch to the existing two-unit listener.
    ok, total = options(record, key, (1, 1))
    if ok is None:
        return ["unknown", None, None, None]
    if not ok:
        return ["limit", None, None, 0]
    need(total in (196000, 198000))
    return ["pair", (total - 4000) // 2, 4000, 2]


def run(shop, agent, mode, market):
    rows = []
    if agent:
        writers = [wire.Publisher(market, "json") for _ in CHANNELS]
        order = list(range(4))
        if reverse(mode):
            order.reverse()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for j, (step, req) in enumerate(plan(mode)):
            _, lag, dwell = step
            if rows and dwell:
                wait(rows[-1]["store"]["after"] + dwell * 1000)
            row = {"step": step, "request": req, "ask": now()}
            shop.stdin.write((json.dumps(req) + "\n").encode())
            shop.stdin.flush()
            r = row["store"] = trial.read(shop)
            row["received"] = now()
            if agent:
                decisions = [local(r, k) for k in CHANNELS]
                moment = wire.fg.clock()
                jobs = []
                row["packets"] = []
                for i in order:
                    body = decisions[i]
                    packet = writers[i].issue(j + 1, moment, *body)
                    meta = {
                        "i": i,
                        "seq": j + 1,
                        "body": body,
                        "bytes": len(packet),
                        "ready": now(),
                        "delay": lag,
                        "stamp": moment,
                        "source": CHANNELS[i],
                    }
                    row["packets"].append(meta)
                    jobs.append(
                        pool.submit(
                            trial.send,
                            agent,
                            i,
                            packet,
                            meta["ready"] + 1000 * lag,
                            meta,
                        )
                    )
                for job in jobs:
                    job.result()
            if j == 0 or (j + 1) % 50 == 0:
                print(
                    mode,
                    j + 1,
                    "ticks",
                    round((now() - rows[0]["ask"]) / 1e6, 2) if rows else 0,
                    r["seller"]["relation"],
                    flush=True,
                )
            rows.append(row)
    return rows


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-twinbell-{mode}.json.gz"


def measure(mode):
    before = sources()
    with ExitStack() as ctx:
        shop = ctx.enter_context(
            launch(store.command(reverse(mode)), {"PATH": "/usr/bin:/bin"})
        )
        agent = market = None
        if active(mode):
            folder = Path(
                ctx.enter_context(tempfile.TemporaryDirectory(dir=ROOT / "artifacts"))
            )
            agent = ctx.enter_context(launch([*sandbox(folder), mode], {}))
        setup = trial.read(shop)
        need(setup["ready"])
        if agent:
            market = trial.read(agent)["ready"]
        rows = run(shop, agent, mode, market)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = trial.read(shop)
        result = None
        if agent:
            time.sleep(0.36)
            agent.stdin.close()
            result = trial.read(agent)
    old.exact(before, sources())
    return {
        "sources": before,
        "mode": mode,
        "market": market,
        "rows": rows,
        "trial": result,
        "setup": setup,
        "close": close,
    }


if __name__ == "__main__":
    for label in sys.argv[1:]:
        target = path(label)
        need(not target.exists())
        doc = measure(label)
        if active(label):
            print(label, doc["trial"]["stream"]["stats"], flush=True)
        if label != "probe":
            buf = gzip.compress(old.lab.canonical(doc), mtime=0)
            with target.open("xb") as f:
                f.write(buf)
            print(label, old.lab.digest(buf), flush=True)
