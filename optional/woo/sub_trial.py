"""Two consecutive synthetic watches per shop. Only private desktops and loopback."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from optional import sub_panel as p
from optional.native_trials import publish
from optional.perk_panel import CEILING, PRICE, badge
from optional.variant_panel import utc
from pao.core import Agent, require
from pao.demo import offer
from tools import perks
from tools.basket_choice import verify_quote
from tools.sub_loop import lab, now

from .perk_store import lab as commerce
from .perk_trial import Monitors
from .pool_trial import clock
from .receipt_trial import wait
from .skill_trial import compact


def trial(n, ask, pid, phones, home, site, clients, tail=False):
    cases = p.TAIL if tail else p.CASES
    kind, when = cases[n]
    first = n % 2 == 0
    ver = 1 if first else 3
    epoch = clock() + 3
    base = site.zero = epoch * 1000
    stop = epoch + 4
    approval = {
        "synthetic_approved": True,
        "allowed": [p.CODE],
        "sku": p.SKU,
        "expires": utc(stop + 200),
        "ceiling": CEILING,
    }
    quota = p.WINDOW - 240
    cap = BoundedSemaphore(7)
    initial = (p.GROUP, ver, p.offer_doc(stop))
    changed = (p.GROUP, ver + 1, p.offer_doc(stop, True))

    def ms():
        return now() - base

    def issue(record, later="none"):
        start = ms()
        doc = record[2]
        result = ask(
            "perk", op="issue", coupons=doc["coupons"], until=stop, later=later
        )
        require(
            all(
                result[k] == doc[k]
                for k in ("coupons", "threshold", "shipping", "price")
            )
        )
        return [start, ms()], result["ids"]

    def agent(k):
        return Agent(home / f"watch-{n}-{k}.db", clock)

    def verify(k):
        sub = clients[k]
        site.verify(sub, 6 if kind == "short" else 300, kind == "denied")
        if k in p.RESCUE and kind != "denied":
            site.refresh(sub)

    baseline, ids = issue(initial)
    site.current = initial
    sids = {}
    tags = {}
    for k, sub in clients.items():
        sub.events = []
        item = offer(1, PRICE, sku=p.SKU)
        a = agent(k)
        sid = a.propose(
            item,
            "private",
            approved=True,
            ceiling=CEILING,
            kind="price",
            expires=stop + 200,
        )
        require(a.decide(sid, item, 1, "init", activate=True) == "duplicate")
        sids[k] = sid
        if first:
            mode = (
                "typed"
                if k == "typed"
                else "embedded"
                if k == "embedded"
                else "header"
                if k in p.PUSH
                else "plain"
            )
            record = site.discover(sub, mode)
        else:
            record = site.refresh(sub)
        require(record == initial)
        sub.wake.clear()
        if k in p.PUSH and (first or cases[n - 1][0] == "denied"):
            site.request(sub)
            if kind != "gap":
                verify(k)
        if kind == "revoked":
            a.revoke(sid)
            if k in p.PUSH:
                site.request(sub, "unsubscribe")
                site.verify(sub)
        tags[k] = sub.until - base if sub.until else None
    ready = ms()
    require(ready < -350)

    def quote():
        start = ms()
        raw = ask("rest", id=pid, coupon=p.CODE)
        end = ms()
        if raw["status"] == "ready":
            verify_quote(raw, p.SKU, PRICE, 15000, "required")
        else:
            require(raw["status"] == "coupon_rejected")
        return {"start": start, "end": end, "code": p.CODE, "quote": raw}

    def send(k):
        sub = clients[k]
        if kind == "lost":
            return
        sub.fail = kind == "retry"
        status = site.deliver(sub)
        if kind == "retry":
            require(status == 503)
            wait(base, ms() + 600)
            require(site.deliver(sub) == 204)
        if kind == "duplicate":
            require(status == site.deliver(sub) == site.deliver(sub, initial) == 204)
            require(sub.read() == changed)

    def sale():
        if kind != "unchanged":
            wait(base, when)
            span, again = issue(changed, "spent" if kind == "spent" else "none")
            require(again == ids)
            release = ms()
            site.current = changed
            with ThreadPoolExecutor(5) as pool:
                control = pool.submit(quote)
                list(pool.map(send, p.PUSH))
                baseline = control.result()
        else:
            span = None
            release = 0
            wait(base)
            baseline = quote()
        return {"write": span, "released": release, "control": baseline}

    def manage():
        if kind == "gap":
            wait(base, 1450)
            for k in p.PUSH:
                verify(k)
        if kind == "short":
            wait(base, 1950)
            for k in p.RESCUE:
                sub = clients[k]
                require(now() < sub.until)
                site.request(sub)
                site.verify(sub)

    def process(i):
        k = p.KEYS[i]
        sub = clients[k]
        wait(base)
        entered = ms()
        sid = sids[k]
        a = agent(k)
        active = a.watch(sid)["state"] == "active"
        require(active == (kind != "revoked"))
        seen = []
        calls = []
        decision = "no_match" if active else "revoked"
        chosen = commit = repeat = None
        at = ms()
        if active:

            def look():
                nonlocal at
                record = sub.read()
                at = ms()
                seen.append([at, record[1]])
                return perks.rank(record[2], approval, utc(clock()))["candidates"]

            if k in p.PUSH:
                keep_listening = tail and k == "sync"
                fallback = k == "guard" or keep_listening
                tick = p.POLL["guard"][0] if fallback else quota
                sub.wake.wait(max(0, (tick - ms()) / 1000))
                targets = look()
                if fallback and not targets and ms() < quota:
                    site.refresh(sub)
                    targets = look()
                    if keep_listening and not targets:
                        sub.wake.wait(max(0, (quota - ms()) / 1000))
                        targets = look()
            else:
                for tick in p.POLL[k]:
                    wait(base, tick)
                    site.refresh(sub)
                    targets = look()
                    if targets:
                        break
            if targets and ms() < quota:
                require(len(targets) == 1 and targets[0]["code"] == p.CODE)
                queued = ms()
                with cap:
                    check = quote()
                calls.append({"queued": queued, **check})
                raw = check["quote"]
                if raw["status"] == "ready" and raw["total"] <= CEILING:
                    if ms() >= quota:
                        decision = "slow"
                    else:
                        snap = offer(2, raw["total"], sku=p.SKU, until=stop)
                        decision = a.decide(sid, snap, 2, p.CODE)
                        commit = ms()
                        if decision == "recorded":
                            chosen = p.CODE
                            if commit < quota:
                                phones.sent[k] = ms()
                                phones.screens[i].send(
                                    badge(p.CODE, raw["total"]), timeout=130
                                )
                        repeat = agent(k).decide(sid, snap, 2, p.CODE)
        return {
            "start": entered,
            "seen": seen,
            "at": at,
            "calls": calls,
            "targets": [c["code"] for c in calls],
            "decision": decision,
            "chosen": chosen,
            "replay": repeat,
            "commit": commit,
        }

    def reset():
        wait(base, p.WINDOW)
        require(ask("perk", op="stop", ids=ids) == {"draft": 1})
        return ms()

    phones.start(epoch, p.KEYS, coverage_ms=p.WINDOW)
    with ThreadPoolExecutor(12) as pool:
        control = pool.submit(sale)
        manager = pool.submit(manage)
        reset_task = pool.submit(reset)
        jobs = {k: pool.submit(process, i) for i, k in enumerate(p.KEYS)}
        observation = control.result()
        manager.result()
        read = {k: f.result() for k, f in jobs.items()}
        finished = reset_task.result()
    truth = {p.CODE: 95000} if p.eligible(kind) else {}
    receipts = {}
    for k in p.KEYS:
        items = agent(k).receipts()
        require(len(items) <= 1)
        receipts[k] = None
        if items:
            (e,) = items
            receipts[k] = {
                "sku": e["sku"],
                "code": e["event_id"],
                "total": e["total"],
                "until": e["valid_until"],
            }
    labels, screens = phones.score(observation["released"], p.WINDOW, truth, receipts)
    after = quote()
    require(
        after["quote"]["status"] == "coupon_rejected" and ask("orders") == {"count": 0}
    )
    if not first and kind != "revoked":
        for k in p.PUSH:
            sub = clients[k]
            if now() < sub.until:
                site.request(sub, "unsubscribe")
                site.verify(sub)
    return {
        "n": n,
        "case": list(cases[n]),
        "deadline": stop,
        "baseline": baseline,
        "ready": ready,
        "initial_lease": tags,
        "approval": approval,
        "read": read,
        "reset": finished,
        "receipts": receipts,
        "labels": labels,
        "screens": screens,
        "unknown": phones.errors,
        "after": after,
        "events": {k: sub.events for k, sub in clients.items()},
        "orders": 0,
        **observation,
    }


def run(smoke, tail=False):
    cases, step, result = (
        (p.TAIL, p.TSTEP, p.TRESULT) if tail else (p.CASES, p.STEP, p.RESULT)
    )
    require(smoke or not result.exists())
    data = (
        json.loads(step.read_bytes()) if not smoke and step.exists() else {"rows": []}
    )
    rows = data["rows"]
    require(
        len(rows) % 2 == 0
        and [r["case"] for r in rows] == [list(c) for c in cases[: len(rows)]]
    )
    with ExitStack() as stack, commerce() as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        pid = ask(
            "seed",
            items=[{"sku": p.SKU, "price": PRICE}, {"sku": "OTHER", "price": 120000}],
            before_coupon=False,
        )["ids"][p.SKU]
        require(ask("perk", op="prepare") == {"ready": True})
        phones = Monitors(stack)
        phones.prepare([(p.CODE, 95000)])
        offset = len(rows) % 8
        phones.screens = phones.screens[offset:] + phones.screens[:offset]
        for i in [4] if smoke else range(len(rows), len(cases), 2):
            with TemporaryDirectory() as tmp, lab(None) as site:
                home = Path(tmp)
                clients = {k: site.client(home / (k + ".db")) for k in p.KEYS}
                for n in (i, i + 1):
                    r = trial(n, ask, pid, phones, home, site, clients, tail)
                    rows.append(r)
                    print(
                        n,
                        r["case"],
                        r["released"],
                        [k for k in p.KEYS if r["screens"][k]["score"]["confirmed"]],
                        flush=True,
                    )
                    phones.screens.append(phones.screens.pop(0))
            if not smoke:
                publish(step, compact(data))
    if not smoke:
        with result.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--tail", action="store_true")
    opts = parser.parse_args()
    run(opts.smoke, opts.tail)
