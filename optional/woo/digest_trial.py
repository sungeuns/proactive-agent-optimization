"""Local SMTP to IMAP, limited body, one live private price check and a virtual display."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.digest_panel import (
    HIGH,
    KEYS,
    PLAN,
    PROGRESS,
    RESULT,
    SECONDS,
    SKU,
    decide,
    group,
    layout,
    prices,
    publication,
)
from optional.inbox_lab import PIN, lab
from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools import digest
from tools.basket_choice import verify_quote

from .inbox_transport import checkpoint, fetch, ids, select
from .pool_trial import clock
from .receipt_trial import wait
from .rule_mail import body_of, send
from .rule_pixels import Separate
from .rule_trial import OPEN, catalog
from .runtime import store
from .skill_trial import compact


def register(folder, active, initial):
    state = {}
    for key in KEYS:
        db = folder / (key + ".db")
        a = Agent(db, clock)
        watches = {}
        for name in active:
            initial_offer = offer(1, sku=name, total=initial[name] - 10000)
            sid = a.propose(
                initial_offer,
                "private",
                approved=True,
                ceiling=100000,
                kind="price",
                expires=clock() + 600,
            )
            a.decide(sid, initial_offer, 1, "setup", activate=True)
            watches[name] = sid
        state[key] = (db, watches)
    return state


def inbox(box, index, k, base, anchor, limit, active, buy):
    valid, last = anchor
    wait(base, -1000)
    with box.connect(index) as conn:
        _, v = select(conn)
        require(v == valid and not ids(conn, last))
        ready = now() - base
        require(ready < 0)
        while now() - base < 10000:
            with conn.idle(duration=0.4) as stream:
                for event, _ in stream:
                    if event == "EXISTS":
                        break
            new = ids(conn, last)
            if not new:
                continue
            (uid,) = new
            raw = fetch(conn, uid)
            arrival = now() - base
            body = body_of(index, raw).replace("\n", "\r\n") + "\r\n"
            decision = decide(k, body, limit, active)
            at = now() - base
            if decision["candidate"]:
                buy(decision["candidate"])
            return dict(
                ready=ready,
                arrival=arrival,
                at=at,
                inbox=len(raw),
                body=len(body),
                **decision,
            )
    raise RuntimeError("No local message")


def trial(n, box, ask, pids, initial, phones, home):
    case = PLAN[n]
    mode, _size, limit, _pos, _rank = case
    names, watch, cost, stated = group(case)
    t = SECONDS * 1000
    quota = t - 240
    active = list(watch)
    state = register(home, watch, initial)
    anchors = [checkpoint(box, i) for i in range(len(KEYS))]
    epoch = clock() + 3
    base = 1000 * epoch
    deadline = epoch + SECONDS
    phones.start(epoch, KEYS, coverage_ms=t)
    revoked = None
    if mode.startswith("revoked"):
        active.remove(SKU)
        for db, watches in state.values():
            Agent(db, clock).revoke(watches[SKU])
        revoked = now() - base
        require(revoked < 0)
    calls = {k: [] for k in KEYS}

    def cart(name):
        start = now() - base
        raw = ask("rest", id=pids[name], coupon="save10")
        end = now() - base
        amount = raw["total"] - raw["shipping"] + raw["discount"]
        verify_quote(raw, name, amount, 10000, "required")
        return {"sku": name, "start": start, "end": end, "quote": raw}

    def buy(key, i, name):
        require(name in active and not calls[key])
        db, watches = state[key]
        a = Agent(db, clock)
        sid = watches[name]
        if now() - base >= quota or a.watch(sid)["state"] != "active":
            return
        call = cart(name)
        calls[key].append(call)
        if call["end"] >= quota:
            call.update(status="slow", commit=None)
            return
        price = call["quote"]["total"]
        status = a.decide(sid, offer(2, sku=name, total=price, until=deadline), 2, "2")
        call.update(status=status, commit=now() - base)
        if status == "recorded" and call["commit"] < quota:
            require(price == 90000 and name == SKU)
            phones.sent[key] = now() - base
            phones.screens[i].send("woo_exact", timeout=130)

    def announce(k, j):
        start = now() - base
        body = digest.render(doc, layout(k))
        made = now() - base
        (sent,) = send(box, j, base, [(0, body)])
        return [start, made, *sent[1:]]

    def reset():
        wait(base, t)
        ask("update", id=pids[SKU], price=HIGH)
        return now() - base

    def control():
        wait(base, 700)
        return cart(SKU)

    with ThreadPoolExecutor(20) as pool:
        readers = {}
        for i, k in enumerate(KEYS):
            j = (n + i) % 8
            readers[k] = pool.submit(
                inbox,
                box,
                j,
                k,
                base,
                anchors[j],
                limit,
                active,
                lambda name, k=k, i=i: buy(k, i, name),
            )
        end = pool.submit(reset)
        compare = pool.submit(control)
        wait(base)
        began = now() - base
        ask("update", id=pids[SKU], price=cost)
        released = now() - base
        latest = catalog(ask, {SKU: pids[SKU]}, 2, OPEN)["prices"]
        require(latest[SKU] == cost)
        current = initial | latest
        doc = publication(case, deadline)
        require(
            doc["offers"]
            == [[name, stated if name == SKU else current[name]] for name in names]
        )
        ready = now() - base
        require(ready < quota)
        writers = {}
        for i in range(8):
            idx = (i + 2 * n) % 8
            key = KEYS[idx]
            writers[key] = pool.submit(announce, key, (idx + n) % 8)
        sent = {k: f.result() for k, f in writers.items()}
        read = {k: f.result() for k, f in readers.items()}
        control_quote = compare.result()
        reset_at = end.result()
    require(
        control_quote["end"] < t and control_quote["quote"]["total"] == cost - 10000
    )
    eligible = cost == 100000 and SKU in active
    screens = phones.finish(start=released, end=t, eligible=eligible)
    receipts = {
        k: [[r["sku"], r["total"]] for r in Agent(db, clock).receipts()]
        for k, (db, _) in state.items()
    }
    after = cart(SKU)
    require(after["quote"]["total"] == 110000 and ask("orders") == {"count": 0})
    return {
        "n": n,
        "case": list(case),
        "watch": watch,
        "active": active,
        "revoked": revoked,
        "deadline": deadline,
        "began": began,
        "released": released,
        "ready": ready,
        "sent": sent,
        "read": read,
        "control": control_quote,
        "calls": calls,
        "reset": reset_at,
        "after": after,
        "screens": screens,
        "unknown": phones.errors,
        "receipts": receipts,
        "orders": 0,
    }


def run(smoke):
    require(smoke or not RESULT.exists())
    data = (
        json.loads(PROGRESS.read_bytes())
        if PROGRESS.exists() and not smoke
        else {"smtp": PIN, "rows": []}
    )
    rows = data["rows"]
    plan = (15, 20, 34) if smoke else range(len(PLAN))
    require([r["case"] for r in rows] == [list(PLAN[i]) for i in plan[: len(rows)]])
    with ExitStack() as stack, lab(8) as box, store(zone="UTC", bytecode=True) as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        init = prices(384, HIGH)
        ids = ask(
            "seed",
            items=[{"sku": k, "price": v} for k, v in init.items()],
            before_coupon=True,
        )["ids"]
        pids = {k: ids[k] for k in init}
        require(ask("terms_signal") == OPEN)
        initial = catalog(ask, pids, 1, OPEN)["prices"]
        require(initial == init and data.setdefault("initial", initial) == initial)
        phones = Separate(stack)
        step = len(rows) % 8
        phones.screens = phones.screens[step:] + phones.screens[:step]
        for n in plan[len(rows) :]:
            with TemporaryDirectory() as folder:
                row = trial(n, box, ask, pids, initial, phones, Path(folder))
            phones.screens.append(phones.screens.pop(0))
            rows.append(row)
            if not smoke:
                publish(PROGRESS, compact(data))
            print(
                n,
                row["case"][0],
                row["ready"],
                [
                    (
                        k,
                        v["visible"],
                        v["candidate"],
                        row["screens"][k]["score"]["outcome"],
                    )
                    for k, v in row["read"].items()
                ],
                len(row["unknown"]),
                flush=True,
            )
    if not smoke:
        with RESULT.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    m = cli.add_mutually_exclusive_group(required=True)
    m.add_argument("--smoke", action="store_true")
    m.add_argument("--measure", action="store_true")
    run(cli.parse_args().smoke)
