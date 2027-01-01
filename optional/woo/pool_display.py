"""Run each queue against a separate scheduled sale and eight local displays."""

import argparse
import copy
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import verify_quote

from . import pool_trial as lab
from .basket import TimedSession
from .receipt_trial import wait
from .screen import inspect
from .skill_trial import compact
from .zones import COUNTRIES, guest

CASES = (0, 1, 4, 6, 3)
SLOTS = tuple("abcdefgh")
RESULT = lab.ROOT / "results/pool-display.json"
PENDING = lab.ROOT / "artifacts/pool-display.json"


def sale(ask, pid, agent, name, index, pool, controls, views):
    jp, _, mask = lab.CASES[index]
    start = now() // 1000 + 2
    base = start * 1000
    event = ask("discovery", op="schedule", first=start, end=start + 2, price=100000)
    require(event == {"alarm": start, "end": start + 2})
    views.start(start, SLOTS, coverage_ms=2000)
    wait(base, 25)

    def offset():
        return now() - base

    def checkout(z, pos=None, sid=None, slot=None):
        t = offset()
        if sid:
            state = agent.watch(sid)
            require(state["state"] == "active" and state["expires"] > lab.clock())
        q = guest(ask, pid, z)
        _, amount = verify_quote(q, lab.SKU, 100000, 10000, "required")
        read = offset()
        outcome = "sample"
        if sid:
            current = offer(2, total=amount, sku=lab.SKU, until=start + 2)
            outcome = agent.decide(sid, current, 2, "pool")
        commit = offset()
        if outcome == "recorded" and commit <= 1500:
            require(amount == 90000)
            views.sent[SLOTS[slot]] = offset()
            views.screens[slot].send("woo_exact", timeout=300)
        return [z, pos, t, read, commit, outcome, q]

    begin = offset()
    raw = pool.submit(ask, "discovery", op="snapshot")
    public = ask("zones", op="read", id=pid)
    raw = raw.result()
    given = copy.deepcopy(public)
    for z, b in lab.rules(mask).items():
        given["zones"][z]["before_coupon"] = b
    doc = lab.document(name, raw, given)
    refs = {z: controls.submit(checkout, z) for z in COUNTRIES}
    likely = lab.screen(name, doc)
    heads = lab.front(agent, jp, len(SLOTS))
    ready = offset()
    trials = [pool.submit(checkout, z) for z in lab.diagnostics(name, likely)]
    rows = [f.result() for f in trials]
    allowed = lab.prioritize(likely, {r[0]: r[-1]["total"] for r in rows})
    line = lab.allocate(heads, allowed, len(SLOTS) - len(rows), name == "balanced")
    tasks = [pool.submit(checkout, *job, i) for i, job in enumerate(line)]
    clients = [t.result() for t in tasks]
    refs = {z: f.result() for z, f in refs.items()}
    done = offset()
    wait(base, 2050)
    after = guest(ask, pid, "KR")
    require(after["total"] == 140000)
    ask("discovery", op="cancel")
    screens = views.finish(start=0, end=2000, eligible=False)
    for i, k in enumerate(SLOTS):
        eligible = i < len(clients) and refs[clients[i][0]][-1]["total"] <= 100000
        s = screens[k]
        s["score"] = inspect(s["samples"], start=0, end=2000, eligible=eligible)
    committed = {sid: pos for _, pos, sid in line}
    saved = sorted(
        [committed[r["sub"]], r["total"]]
        for r in Agent(agent.path, lab.clock).receipts()
    )
    require(
        saved == sorted([r[1], r[-1]["total"]] for r in clients if r[5] == "recorded")
    )
    return {
        "case": index,
        "name": name,
        "start": start,
        "after": after,
        "observed": public,
        "document": doc,
        "begin": begin,
        "ready": ready,
        "done": done,
        "control": refs,
        "diagnostics": rows,
        "personal": clients,
        "inbox": saved,
        "screens": screens,
        "unknown": views.errors,
    }


def measure():
    from .runtime import store

    with (
        TemporaryDirectory() as tmp,
        ThreadPoolExecutor(4) as pool,
        ThreadPoolExecutor(2) as controls,
        ExitStack() as stack,
        store(bytecode=True) as ask,
    ):
        source = Path(tmp) / "base.db"
        path = Path(tmp) / "trial.db"
        lab.prepare(source)
        pid = ask(
            "seed", items=[{"sku": lab.SKU, "price": 150000}], before_coupon=False
        )["ids"][lab.SKU]
        ask("zones", op="setup")
        views = TimedSession(stack)
        out = {
            "versions": ask("versions"),
            "initial": guest(ask, pid, "KR"),
            "events": [],
        }
        require(out["initial"]["total"] == 140000)
        for turn, index in enumerate(CASES):
            for z, b in lab.rules(lab.CASES[index][1]).items():
                ask("zones", op="set", country=z, before_coupon=b)
            for name in lab.LANES[turn:] + lab.LANES[:turn]:
                shutil.copyfile(source, path)
                agent = Agent(path, lab.clock)
                event = sale(ask, pid, agent, name, index, pool, controls, views)
                out["events"].append(event)
                publish(PENDING, compact(out))
                views.screens.append(views.screens.pop(0))
                print(
                    index,
                    name,
                    event["done"],
                    len(event["inbox"]),
                    sum(d["score"]["confirmed"] for d in event["screens"].values()),
                    len(event["unknown"]),
                    flush=True,
                )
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
        f.write(compact(result) + b"\n")
