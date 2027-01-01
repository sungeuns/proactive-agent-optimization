"""Timed mail comparison across approved products sharing one shipping rule."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.inbox_lab import PIN, lab
from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import estimate, verify_quote

from .basket import TimedSession
from .inbox_transport import checkpoint
from .pool_trial import clock
from .reader import page
from .receipt_trial import wait
from .rule_mail import KEYS, documents, listen, send
from .rule_pixels import Separate
from .runtime import ROOT, store
from .skill_trial import compact

OUT = ROOT / "results/rule-woo.json"
PROGRESS = ROOT / "artifacts/rule-progress.json"
COUNT = 48
HIGH = 120000
SKU = "UTC"
CLOSED = {"minimum": 100000, "fee": 15000, "before_coupon": False}
OPEN = CLOSED | {"before_coupon": True}
GRID = tuple(
    ("shipping", pos, seconds)
    for seconds in (2, 3)
    for pos in (0, 7, 15, 23, 31, 39, 43, 47)
)
EXTRA = (
    ("both", 47, 2),
    ("missed", 47, 2),
    ("both", 0, 3),
    ("missed", 0, 3),
    ("rise", 23, 2),
    ("missed_rise", 23, 3),
    ("revoked", 15, 2),
    ("outside", 39, 3),
)
PLAN = GRID + EXTRA
WIDE = tuple(("shipping", pos, 3) for pos in (0, 63, 127, 191))
WIDE_OUT = OUT.with_name("rule-wide.json")


def catalog(ask, products, rev, terms):
    rows = ask("pages", ids=list(products.values()))
    values = {}
    for name, row in zip(products, rows, strict=True):
        require(row["sku"] == name and row["stock"] and row["type"] == "simple")
        values[name] = page(row["html"], False)
    return {"group": "LAB-KR", "rev": rev, "rule": terms, "prices": values}


def watches(home, old):
    state = {}
    for k in KEYS:
        path = home / (k + ".db")
        a = Agent(path, clock)
        ids = {}
        for sku, p in old["prices"].items():
            value = estimate(p, 10000, CLOSED)["use"]
            require(value > 100000)
            initial = offer(1, total=value, sku=sku)
            sid = a.propose(
                initial,
                "private",
                approved=True,
                ceiling=100000,
                kind="price",
                expires=clock() + 600,
            )
            a.decide(sid, initial, 1, "setup", activate=True)
            ids[sku] = sid
        state[k] = (path, ids)
    return state


def price_pair(mode):
    start = HIGH if mode in ("both", "missed", "outside") else 100000
    final = HIGH if mode in ("rise", "missed_rise", "outside") else 100000
    return start, final


def checkout(ask, pid, base):
    start = now() - base
    raw = ask("rest", id=pid, coupon="save10")
    end = now() - base
    p = raw["total"] - raw["shipping"] + raw["discount"]
    verify_quote(raw, SKU, p, 10000, "required")
    return {"start": start, "end": end, "quote": raw}


def trial(n, case, box, ask, pids, phones, home):
    mode, pos, seconds = case
    initial, final = price_pair(mode)
    pid = pids[SKU]
    names = [k for k in pids if k != SKU]
    names.insert(pos, SKU)
    items = {k: pids[k] for k in names}
    require(ask("terms", before_coupon=False) == CLOSED)
    ask("update", id=pid, price=initial)
    old = catalog(ask, items, 1, CLOSED)
    require(old["prices"][SKU] == initial)
    state = watches(home, old)
    gap = mode in ("missed", "missed_rise")
    if initial != final:
        ask("update", id=pid, price=final)
    prior = catalog(ask, items, 2, CLOSED) if gap else old
    anchors = [checkpoint(box, i) for i in range(len(KEYS))]
    epoch = clock() + 3
    base = epoch * 1000
    until = 1000 * seconds
    phones.start(epoch, KEYS, coverage_ms=until)
    revoked = None
    if mode == "revoked":
        for path, ids in state.values():
            Agent(path, clock).revoke(ids[SKU])
        revoked = now() - base
        require(revoked < 0)
    calls = {k: [] for k in KEYS}
    quota = until - 240

    def buy(key, i, item):
        path, ids = state[key]
        agent = Agent(path, clock)
        require(item == SKU and not calls[key])
        sid = ids[item]
        if now() - base >= quota or agent.watch(sid)["state"] != "active":
            return
        proof = checkout(ask, pid, base)
        calls[key].append(proof)
        if proof["end"] >= quota:
            proof.update(status="slow", commit=None)
            return
        q = proof["quote"]
        outcome = agent.decide(
            sid, offer(2, total=q["total"], sku=item, until=epoch + seconds), 2, "2"
        )
        proof.update(status=outcome, commit=now() - base)
        if outcome == "recorded" and proof["commit"] < quota:
            require(q["total"] == 90000 and phones.sent[key] is None)
            phones.sent[key] = now() - base
            phones.screens[i].send("woo_exact", timeout=130)

    def reset():
        wait(base, until)
        require(ask("terms", before_coupon=False) == CLOSED)
        return now() - base

    def control():
        wait(base, 600)
        return checkout(ask, pid, base)

    def refresh():
        return catalog(ask, items, prior["rev"] + 1, ask("terms_signal"))

    def deliver(k, j):
        started = now() - base
        bodies = list(enumerate(documents(k, current, prior)))
        made = now() - base
        if k == "parallel":
            with ThreadPoolExecutor(4) as writers:
                batches = [
                    writers.submit(send, box, j, base, bodies[part::4])
                    for part in range(4)
                ]
                rows = sorted(r for b in batches for r in b.result())
        else:
            rows = send(box, j, base, bodies)
        return {"began": started, "built": made, "sent": rows}

    with ThreadPoolExecutor(22) as pool:
        readers = {}
        for i, k in enumerate(KEYS):
            j = (i + n) % len(KEYS)
            readers[k] = pool.submit(
                listen,
                box,
                j,
                k,
                anchors[j],
                base,
                old,
                refresh,
                lambda sku, k=k, i=i: buy(k, i, sku),
            )
        stop = pool.submit(reset)
        ref = pool.submit(control)
        wait(base)
        start = now() - base
        rule = ask("terms", before_coupon=True)
        released = now() - base
        require(rule == OPEN)
        current = catalog(ask, items, prior["rev"] + 1, rule)
        ready = now() - base
        require(current["prices"][SKU] == final and ready < until)
        writers = {}
        for i in range(len(KEYS)):
            j = (i + 2 * n) % len(KEYS)
            k = KEYS[j]
            writers[k] = pool.submit(deliver, k, (j + n) % len(KEYS))
        sent = {k: w.result() for k, w in writers.items()}
        read = {k: r.result() for k, r in readers.items()}
        reset_at = stop.result()
        actual = ref.result()
    require(actual["quote"]["total"] == final - 10000 and actual["end"] < until)
    eligible = final == 100000 and revoked is None
    screens = phones.finish(start=released, end=until, eligible=eligible)
    receipts = {
        k: [[r["sku"], r["total"]] for r in Agent(path, clock).receipts()]
        for k, (path, _) in state.items()
    }
    after = checkout(ask, pid, base)
    require(ask("orders") == {"count": 0})
    return {
        "case": list(case),
        "n": n,
        "start": start,
        "released": released,
        "ready": ready,
        "revoked": revoked,
        "sent": sent,
        "read": read,
        "calls": calls,
        "receipts": receipts,
        "control": actual,
        "reset": reset_at,
        "after": after,
        "screens": screens,
        "unknown": phones.errors,
        "orders": 0,
        "old": old,
        "prior": prior,
        "current": current,
        "order": names,
    }


def measure(smoke, wide=False, separate=False):
    size = 192 if wide else COUNT
    cases = WIDE if wide else PLAN
    output = WIDE_OUT if wide else OUT
    progress = PROGRESS.with_name("rule-wide-progress.json") if wide else PROGRESS
    if separate:
        output = output.with_stem(output.stem + "-repeat")
        progress = progress.with_stem(progress.stem + "-repeat")
    require(smoke or not output.exists())
    report = (
        json.loads(progress.read_bytes())
        if not smoke and progress.exists()
        else {"smtp": PIN, "rows": []}
    )
    if separate:
        require(report.setdefault("observer", "spawn") == "spawn")
    rows = report["rows"]
    plan = (7, 17) if smoke else tuple(range(len(cases)))
    require([r["case"] for r in rows] == [list(cases[i]) for i in plan[: len(rows)]])
    with ExitStack() as stack, lab(8) as box, store(zone="UTC", bytecode=True) as ask:
        versions = ask("versions")
        require(report.setdefault("versions", versions) == versions)
        pids = ask(
            "seed",
            items=[{"sku": SKU, "price": 100000}]
            + [{"sku": f"LAB-{i:03}", "price": HIGH + i} for i in range(1, size)],
        )["ids"]
        pids = {k: pids[k] for k in [SKU, *(f"LAB-{i:03}" for i in range(1, size))]}
        phones = Separate(stack) if separate else TimedSession(stack)
        step = len(rows) % len(KEYS)
        phones.screens = phones.screens[step:] + phones.screens[:step]
        for n in plan[len(rows) :]:
            with TemporaryDirectory() as folder:
                row = trial(n, cases[n], box, ask, pids, phones, Path(folder))
            phones.screens.append(phones.screens.pop(0))
            rows.append(row)
            if not smoke:
                publish(progress, compact(report))
            print(
                n,
                row["case"],
                row["released"],
                row["ready"],
                {
                    k: [v["reads"][-1][1], row["screens"][k]["score"]["outcome"]]
                    for k, v in row["read"].items()
                },
                row["unknown"],
                flush=True,
            )
    if not smoke:
        with output.open("xb") as out:
            out.write(compact(report) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    command = cli.add_mutually_exclusive_group(required=True)
    command.add_argument("--smoke", action="store_true")
    command.add_argument("--measure", action="store_true")
    command.add_argument("--wide", action="store_true")
    command.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    if args.repeat:
        if not OUT.with_stem(OUT.stem + "-repeat").exists():
            measure(False, separate=True)
        measure(False, wide=True, separate=True)
    else:
        measure(args.smoke, args.wide)
