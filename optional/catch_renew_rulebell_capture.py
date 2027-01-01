"""Observe a local policy at publication and at add time. Never perform a checkout."""

import gzip
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_twinbell_choices as choices
from tools import offerwatch_renew_unitbell as wire

from . import catch_renew_cartbell_capture as trial
from . import catch_renew_rulebell_store as store
from . import catch_renew_twinbell_capture as prior
from .catch_renew_cartbell_capture import ROOT, launch, need, now, old, wait

FILES = (
    "tools/offerwatch_renew_twinbell_choices.py",
    "optional/catch_renew_rulebell_capture.py",
    "optional/catch_renew_twinbell_audit.py",
    "research/catch-renew-rulebell-plan.ko.md",
)
MODES = prior.MODES
POOLS, SKUS, BOTH = prior.POOLS, prior.SKUS, prior.BOTH
CHANNELS = ("html", "api", "joint", "seller")
active, reverse = prior.active, prior.reverse
RULES = ("two", "q1", "s1", "sum3", "unknown")
# Each low phase has a policy and reservations. The high observations
# are always unconstrained within this order size.
SCENES = (
    ("plain", "separate", 5, ("two", 0, 0), ("two", 0, 0), 0, 760),
    ("capQ", "separate", 5, ("q1", 0, 0), ("two", 0, 0), 60, 760),
    ("capS", "mixed", 5, ("s1", 0, 0), ("two", 0, 0), 80, 760),
    ("sumOnly", "separate", 5, ("sum3", 0, 0), ("two", 0, 0), 0, 760),
    ("sumPool", "shared", 6, ("sum3", 1, 1), ("two", 1, 1), 120, 760),
    ("sumMixed", "mixed", 7, ("sum3", 1, 3), ("two", 1, 3), 85, 760),
    ("allQ", "separate", 5, ("two", 5, 0), ("two", 3, 0), 65, 760),
    ("allS", "mixed", 6, ("two", 0, 6), ("two", 0, 4), 85, 760),
    ("allPool", "shared", 7, ("two", 3, 4), ("two", 2, 1), 120, 760),
    ("oneLeft", "shared", 5, ("two", 2, 2), ("two", 1, 0), 0, 760),
    ("twoLeft", "shared", 6, ("two", 1, 3), ("two", 1, 1), 60, 760),
    ("threeLeft", "shared", 7, ("two", 2, 2), ("two", 2, 1), 120, 760),
    ("lastSale", "shared", 5, ("two", 1, 0), ("two", 1, 1), 65, 820),
    ("revokeRule", "mixed", 5, ("two", 0, 0), ("sum3", 0, 0), 85, 820),
    ("capThrough", "shared", 5, ("q1", 0, 0), ("s1", 0, 0), 120, 760),
    ("sumThrough", "separate", 6, ("sum3", 1, 1), ("sum3", 0, 0), 0, 760),
    ("heldThrough", "shared", 7, ("two", 3, 2), ("two", 2, 2), 60, 760),
    ("foreign", "separate", 6, ("unknown", 0, 0), ("unknown", 0, 0), 60, 760),
    ("recoverUnknown", "separate", 5, ("unknown", 0, 0), ("two", 0, 0), 60, 760),
    ("brief", "shared", 5, ("two", 0, 0), ("sum3", 0, 0), 120, 320),
)


def scenario(pool, n, state, unit=96000, orders=BOTH):
    rule, a, b = state
    return prior.scenario(pool, n, (a, b), unit, orders) | {"rule": rule}


def plan(mode):
    need(mode in MODES)
    if not active(mode):
        cases = [
            (["grid", 0, 0], scenario(pool, n, (rule, a, b)))
            for rule in RULES
            for n in ((5, 6, 7) if rule == "two" else (1, 2, 3, 4))
            for pool in POOLS
            for a, b in product(range(n + 1), repeat=2)
            if pool != "shared" or a + b <= n
        ]
        return cases[::-1] if reverse(mode) else cases
    scenes = SCENES if mode != "probe" else (SCENES[3], SCENES[-2], SCENES[-1])
    out = []
    high = ("two", 0, 0)
    for name, pool, n, initial, changed, lag, dwell in (
        scenes[::-1] if reverse(mode) else scenes
    ):
        for state, price, delay, wait_ms in (
            (high, 97000, lag, 0),
            (initial, 96000, lag, 0),
            (changed, 96000, lag, dwell),
            (high, 97000, lag, 840),
            (high, 97000, 0, 315),
        ):
            out.append(
                ([name, delay, wait_ms], scenario(pool, n, state, price, ((2, 2),)))
            )
    return out


def programs():
    files = prior.programs()
    for name in ("host.cjs", "screen.py"):
        s = files[name].decode().replace("196000", "388000").replace("196001", "388001")
        files[name] = (
            s.replace("qty:2", "qty:4")
            .replace("offer.qty,2", "offer.qty,4")
            .replace("각 1개", "각 2개")
            .replace("twin-flat", "rule-flat")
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
        | {"rule-" + k: old.lab.digest(v) for k, v in programs().items()}
    )


def local(r, key):
    if key == "seller":
        menu = choices.rules.parse(r["seller"].encode())
        result = choices.choose(menu, list(SKUS), 2, 2, 4000, 388000)
        ok, total = result["enough"], result["total"]
    elif key == "joint":
        total = r["carts"][0]["cart"]
        ok = total is not None
    else:
        need(key in ("html", "api"))
        ok, total = prior.options(r, key, (2, 2))
    if ok is None:
        return ["unknown", None, None, None]
    if not ok:
        return ["limit", None, None, 0]
    need(total in (388000, 392000))
    return ["count", (total - 4000) // 4, 4000, 4]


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
                    req["rule"],
                    flush=True,
                )
            rows.append(row)
    return rows


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-rulebell-{mode}.json.gz"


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
