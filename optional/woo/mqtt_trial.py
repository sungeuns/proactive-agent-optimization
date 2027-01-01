"""Temporary store, broker, authenticated Paho clients and private Linux displays."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from optional import mqtt_panel as p
from optional.mqtt_lab import ITEM, LAST, LIVE, Link, broker
from optional.native_trials import publish
from optional.perk_panel import CEILING, PRICE, badge
from optional.sub_panel import CODE, GROUP, SKU, offer_doc
from optional.variant_panel import utc
from pao.core import Agent, require
from pao.demo import offer
from tools import mqtt_outbox, perks
from tools.basket_choice import verify_quote
from tools.mqtt_watch import Board, decode, encode, notice
from tools.sub_loop import lab, now

from .perk_store import lab as commerce
from .perk_trial import Monitors
from .pool_trial import clock
from .receipt_trial import wait
from .skill_trial import compact

FIX = "offerwatch/demo/SAFE"


def trial(n, ask, pid, phones, home, site, hub, fix=False):
    cases, keys = (p.FIX_CASES, p.FIX_KEYS) if fix else (p.CASES, p.KEYS)
    ledger = home / "outbox.db"
    journal = []
    kind, when = cases[n]
    revoked = kind == "revoked"
    epoch = clock() + 3
    base = site.zero = epoch * 1000
    stop = epoch + 4
    cap = BoundedSemaphore(7)
    agent_ids = {}
    sources = {}
    wire = {k: [] for k in keys}
    messages = {k: [] for k in keys}
    pubs = []
    approval = {
        "synthetic_approved": True,
        "allowed": [CODE],
        "sku": SKU,
        "expires": utc(stop + 100),
        "ceiling": CEILING,
    }

    def ms():
        return now() - base

    def issue(v, free):
        doc = offer_doc(stop, free)
        start = ms()
        mode = "spent" if free and kind == "spent" else "none"
        raw = ask("perk", op="issue", coupons=doc["coupons"], until=stop, later=mode)
        require(
            all(doc[k] == raw[k] for k in ("coupons", "price", "threshold", "shipping"))
        )
        site.current = (GROUP, v, doc)
        return [start, ms()], raw["ids"]

    def quote():
        start = ms()
        raw = ask("rest", id=pid, coupon=CODE)
        end = ms()
        if raw["status"] == "ready":
            verify_quote(raw, SKU, PRICE, 15000, "required")
        else:
            require(raw["status"] == "coupon_rejected")
        return {"start": start, "end": end, "code": CODE, "quote": raw}

    def agent(k):
        return Agent(home / f"{k}.db", clock)

    def send(topic, item, retain=True):
        start = ms()
        rc = seller.send(topic, encode(item), retain)
        pubs.append([topic, item, start, ms(), rc, retain])
        return rc

    def repair(item):
        opened = ms()
        accepted = mqtt_outbox.stage(ledger, item)
        record = [opened, item["rev"], accepted, []]
        journal.append(record)
        if not accepted:
            return
        late = item["rev"] == 2 and kind in ("missing", "lostack")

        def push(value):
            record[3].append(ms())
            return send(FIX, value)

        if not late or kind == "lostack":
            require(mqtt_outbox.flush(ledger, SKU, push, skip_mark=late) == item["rev"])
        if late:
            # Simulate stopping before publishing or before marking the sent revision.
            wait(base, ms() + 160)
            require(mqtt_outbox.flush(ledger, SKU, push) == item["rev"])
        require(mqtt_outbox.flush(ledger, SKU, push) is None)

    def announce(item):
        for topic in (LIVE, ITEM) if fix else (LIVE, LAST, ITEM):
            send(topic, item, topic != LIVE)
        if fix:
            repair(item)

    first = notice(1, 110000, stop)
    current = notice(2, 95000, stop)
    initial, ids = issue(1, False)
    for k in keys:
        a = agent(k)
        snap = offer(1, PRICE, sku=SKU)
        sid = a.propose(
            snap,
            "private",
            approved=True,
            ceiling=CEILING,
            kind="price",
            expires=stop + 100,
        )
        require(a.decide(sid, snap, 1, "init", activate=True) == "duplicate")
        agent_ids[k] = sid
        sources[k] = sub = site.client(home / f"http-{k}.db")
        require(
            site.discover(sub, "typed" if k == "typed" else "plain") == site.current
        )
        if revoked:
            a.revoke(sid)

    def change():
        spans = []
        if kind != "unchanged":
            wait(base, when)
            span, same = issue(2, True)
            require(ids == same)
            spans.append(span)
            if fix and kind == "missing":
                repair(current)
            elif kind not in ("missing", "unseen"):
                announce(current)
                if kind == "other":
                    send(LAST, notice(1, 70000, stop, "OTHER"))
                elif kind == "duplicate":
                    announce(current)
                elif kind == "old":
                    announce(first)
                elif kind == "withdrawn":
                    wait(base, 900)
                    span, same = issue(3, False)
                    require(ids == same)
                    spans.append(span)
                    announce(notice(3, 0, stop))
        else:
            wait(base)
        return {
            "writes": spans,
            "released": spans[-1][1] if spans else 0,
            "control": quote(),
        }

    def select(k):
        sub = sources[k]
        seen = []

        def fetch():
            _, rev, doc = site.refresh(sub)
            candidates = perks.rank(doc, approval, utc(clock()))["candidates"]
            seen.append([ms(), "http", rev, bool(candidates)])
            return bool(candidates)

        if k in ("html", "typed", "twice"):
            if fetch():
                return seen, True
            if k == "twice":
                wait(base, p.LATE)
                return seen, fetch()
            return seen, False

        session = "return" if k == "queue" else "clean"
        topic = {
            "live": LIVE,
            "queue": LIVE,
            "last": LAST,
            "repair": FIX,
            "both": FIX,
        }.get(k, ITEM)
        local = Board([SKU])
        local.accept(SKU, encode(first))
        cursor = 0
        backup = k in ("guard", "both")
        found = False
        with Link(hub, k.ljust(8, "0"), topic, session=session, ms=ms) as client:
            while ms() < p.LIMIT:
                client.signal.clear()
                while cursor < len(client.messages):
                    _t, name, body, _, _ = client.messages[cursor]
                    cursor += 1
                    item = decode(body)
                    require(name == topic)
                    if item["sku"] == SKU:
                        local.accept(SKU, body)
                    found = local.candidate(SKU, CEILING, clock())
                    seen.append([ms(), "mqtt", local.items[SKU]["rev"], found])
                if found:
                    break
                if backup and ms() >= p.LATE:
                    backup = False
                    found = fetch()
                    if found:
                        break
                    continue
                tick = p.LATE if backup else p.LIMIT
                client.signal.wait(max(0, (tick - ms()) / 1000))
        wire[k].append(client.stats())
        messages[k] = [
            [t, name, decode(body), ret, qos]
            for t, name, body, ret, qos in client.messages
        ]
        return seen, found

    def handle(i):
        k = keys[i]
        wait(base, p.RESUME)
        entered = ms()
        sid = agent_ids[k]
        a = agent(k)
        require((a.watch(sid)["state"] == "active") != revoked)
        seen, found = ([], False) if revoked else select(k)
        at = ms()
        decision = "revoked" if revoked else "no_match"
        chosen = commit = repeat = None
        calls = []
        if found and at < p.LIMIT:
            queued = ms()
            with cap:
                check = quote()
            calls.append({"queued": queued, **check})
            raw = check["quote"]
            if raw["status"] == "ready" and raw["total"] <= CEILING:
                if ms() >= p.LIMIT:
                    decision = "slow"
                else:
                    snap = offer(2, raw["total"], sku=SKU, until=stop)
                    decision = a.decide(sid, snap, 2, CODE)
                    commit = ms()
                    if decision == "recorded":
                        chosen = CODE
                        if commit < p.LIMIT:
                            phones.sent[k] = ms()
                            phones.screens[i].send(
                                badge(CODE, raw["total"]), timeout=130
                            )
                    repeat = agent(k).decide(sid, snap, 2, CODE)
        return {
            "start": entered,
            "at": at,
            "seen": seen,
            "targets": [c["code"] for c in calls],
            "calls": calls,
            "decision": decision,
            "commit": commit,
            "chosen": chosen,
            "replay": repeat,
        }

    def reset():
        wait(base, p.WINDOW)
        require(ask("perk", op="stop", ids=ids) == {"draft": 1})
        return ms()

    with Link(hub, "seller00", seller=True, ms=ms) as seller:
        announce(first)
        if not revoked:
            with Link(hub, "queue000", LIVE, session="save", ms=ms) as idle:
                pass
            wire["queue"].append(idle.stats())
        ready = ms()
        require(ready < -350)
        phones.start(epoch, keys, coverage_ms=p.WINDOW)
        with ThreadPoolExecutor(10) as pool:
            action = pool.submit(change)
            ending = pool.submit(reset)
            jobs = [pool.submit(handle, i) for i in range(len(keys))]
            observed = action.result()
            read = {k: v.result() for k, v in zip(keys, jobs, strict=True)}
            finished = ending.result()
    receipts = {}
    for k in keys:
        rows = agent(k).receipts()
        require(len(rows) <= 1)
        receipts[k] = None
        if rows:
            (r,) = rows
            receipts[k] = {
                "sku": r["sku"],
                "code": r["event_id"],
                "total": r["total"],
                "until": r["valid_until"],
            }
    truth = {CODE: 95000} if p.eligible(kind) else {}
    labels, screens = phones.score(observed["released"], p.WINDOW, truth, receipts)
    after = quote()
    require(
        after["quote"]["status"] == "coupon_rejected" and ask("orders") == {"count": 0}
    )
    return {
        "n": n,
        "case": [kind, when],
        "deadline": stop,
        "initial": initial,
        "ready": ready,
        "reset": finished,
        "read": read,
        "messages": messages,
        "wire": wire,
        "pubs": pubs,
        "seller": seller.stats(),
        "events": {k: v.events for k, v in sources.items()},
        "receipts": receipts,
        "labels": labels,
        "screens": screens,
        "unknown": phones.errors,
        "after": after,
        "orders": 0,
        **({"journal": journal} if fix else {}),
        **observed,
    }


def run(smoke, fix=False):
    cases, keys, step, result = (
        (p.FIX_CASES, p.FIX_KEYS, p.FIX_STEP, p.FIX_RESULT)
        if fix
        else (p.CASES, p.KEYS, p.STEP, p.RESULT)
    )
    require(smoke or not result.exists())
    data = (
        json.loads(step.read_bytes()) if not smoke and step.exists() else {"rows": []}
    )
    rows = data["rows"]
    require([tuple(r["case"]) for r in rows] == list(cases[: len(rows)]))
    with ExitStack() as stack, commerce() as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        pid = ask(
            "seed",
            items=[{"sku": SKU, "price": PRICE}, {"sku": "OTHER", "price": 120000}],
            before_coupon=False,
        )["ids"][SKU]
        require(ask("perk", op="prepare") == {"ready": True})
        phones = Monitors(stack)
        phones.prepare([(CODE, 95000)])
        for n in [1] if smoke else range(len(rows), len(cases)):
            with TemporaryDirectory() as tmp, lab(None) as site, broker() as hub:
                r = trial(n, ask, pid, phones, Path(tmp), site, hub, fix)
            print(
                n,
                r["case"],
                r["released"],
                [k for k in keys if r["screens"][k]["score"]["confirmed"]],
                flush=True,
            )
            rows.append(r)
            phones.screens.append(phones.screens.pop(0))
            if not smoke:
                publish(step, compact(data))
    if not smoke:
        with result.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    run(args.smoke, args.repair)
