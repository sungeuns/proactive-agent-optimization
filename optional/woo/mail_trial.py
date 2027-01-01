"""Paired WPC messages, two current public page captures, and eight isolated desktops."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import estimate, verify_quote

from . import basket
from .mail_store import PIN, store
from .pool_trial import clock
from .receipt_trial import wait
from .runtime import ROOT
from .skill_trial import compact

REPORT = ROOT / "results/mail-woo.json"
PARTIAL = ROOT / "artifacts/mail-progress.json"
LANES = ("mail100", "mail110", "again", "html", "markup", "copy", "typed", "each")
# Key, initial price, before-discount threshold, subsequent price (None means no product edit),
# subsequent threshold, handling of scheduled work.
CASES = (
    ("equal", 100000, True, None, True, "normal"),
    ("above", 100001, True, None, True, "normal"),
    ("max", 110000, False, None, False, "normal"),
    ("over", 110001, True, None, True, "normal"),
    ("low", 94999, False, None, False, "normal"),
    ("below", 99999, True, None, True, "normal"),
    ("terms", 100000, False, None, True, "normal"),
    ("higher", 99999, True, 100000, True, "normal"),
    ("lower", 100000, False, 95000, False, "normal"),
    ("later", 110001, True, 100000, True, "normal"),
    ("restock", 100000, True, None, True, "restock"),
    ("schedule", 100000, True, None, True, "start"),
    ("no_worker", 100000, True, None, True, "wait"),
    ("lag", 100000, False, None, True, "delay"),
    ("gone", 100000, True, 150000, True, "delay"),
    ("reject", 100000, True, None, True, "reject"),
    ("stale", 100000, False, None, True, "stale"),
    ("withdraw", 100000, False, None, True, "withdraw"),
)


def terms(before):
    return {"fee": 15000, "minimum": 100000, "before_coupon": before}


def message(source, idx):
    return any(t == idx and ok for t, price, ok in source["calls"])


def sample_cases():
    for key, p, b, q, c, _ in CASES:
        for price, prior in ((p, b), (q or p, c)):
            yield (key, price, prior, 15000, "required")


def select(lane, source, prior, count):
    # Only accepted callbacks can wake the email arms. No link in a message is opened.
    if lane in ("mail100", "mail110", "again"):
        return message(source, int(lane != "mail100")) or (
            lane == "again" and count == 1
        )
    if not source["stock"] or (count and lane != "each"):
        return False
    rule = prior or source["terms"]
    doc = basket.document(lane, source["page"], rule)
    price = basket.page(doc, lane == "markup")
    if lane in ("copy", "typed"):
        return estimate(price, 10000, read_terms(doc, lane == "typed"))["use"] <= 100000
    return price <= 110000


def read_terms(doc, typed):
    import re

    m = re.search(
        r"<p>KR 배송비 ([0-9,]+)원\. 쿠폰 적용 (전|후) 주문액이 ([0-9,]+)원 이상이면 무료입니다\.</p>",
        doc,
    )
    require(bool(m))
    data = {
        "minimum": int(m[3].replace(",", "")),
        "before_coupon": m[2] == "전",
        "fee": int(m[1].replace(",", "")),
    }
    if typed:
        typed_data = json.loads(doc.split('id="shipping">')[1].split("</script>")[0])
        require(typed_data == data)
        return typed_data
    return data


def setup(home, initial):
    paths = {}
    for lane in LANES:
        path = home / (lane + ".db")
        a = Agent(path, clock)
        snapshot = offer(1, total=initial["total"], sku="UTC")
        sid = a.propose(
            snapshot,
            "private",
            approved=True,
            ceiling=100000,
            kind="price",
            expires=clock() + 1800,
        )
        a.decide(sid, snapshot, 1, "setup", activate=True)
        paths[lane] = (path, sid)
    return paths


def step(ask, pid, pool, views, paths, counts, case, stage, zero):
    _, p, b, q, c, op = case
    base = zero * 1000

    def stamp():
        return now() - base

    def checkout():
        start = stamp()
        quote = ask("rest", id=pid, coupon="save10")
        return [start, stamp(), quote]

    seq = stage + 2
    stop = op == "withdraw" and stage == 1
    if stop:
        for path, sid in paths.values():
            Agent(path, clock).revoke(sid)
    wait(base, 20)
    stock = bool(stage) if op == "restock" else None
    price = q if stage else (None if op in ("start", "wait") else p)
    src = ask(
        "mail",
        op="step",
        price=price,
        stock=stock,
        terms=terms(c) if stage and c != b else None,
        fire=op == "start",
        send=stage == 1 or op != "delay",
        reject=op == "reject",
    )
    received = stamp()
    require(
        src["price"] == ((q or p) if stage else p)
        and src["stock"] == (stock is not False)
    )
    require(src["terms"] == terms(c if stage else b))
    prior = terms(not src["terms"]["before_coupon"]) if op == "stale" else None
    ref = pool.submit(checkout)
    jobs = {}
    rows = {}
    for lane in LANES:
        path, sid = paths[lane]
        state = Agent(path, clock).watch(sid)["state"]
        rows[lane] = {"entry": state}
        if state == "active" and select(lane, src, prior, counts[lane]):
            counts[lane] += 1
            jobs[lane] = pool.submit(checkout)
    reference = ref.result()
    for lane, job in jobs.items():
        path, sid = paths[lane]
        result = job.result()
        rows[lane]["check"] = result
        require(result[-1] == reference[-1])
        if not src["stock"]:
            require(result[-1]["status"] == "unavailable")
            continue
        _, total = verify_quote(result[-1], "UTC", src["price"], 10000, "required")
        a = Agent(path, clock)
        current = offer(seq, total=total, sku="UTC", until=zero + 3)
        state = a.decide(sid, current, seq, "public" + str(seq))
        rows[lane].update(decision=state, commit=stamp())
        if state == "recorded" and stamp() <= 2500:
            require(not stop and total <= 100000 and views.sent[lane] is None)
            screen = views.screens[LANES.index(lane)]
            label = basket.display("use", total)
            mark = screen.glyphs[label]
            screen.templates[mark] = "exact"
            views.sent[lane] = now() - views.origin
            screen.send(label, timeout=300)
    end = stamp()
    require(end < 3000)
    return {
        "source": src,
        "received": received,
        "ref": reference,
        "rows": rows,
        "end": end,
        "prior": prior,
    }


def hit_range(case, stages):
    live = [
        i
        for i, s in enumerate(stages)
        if s["ref"][-1]["status"] == "ready"
        and s["ref"][-1]["total"] <= 100000
        and not (case[-1] == "withdraw" and i == 1)
    ]
    return (
        (3000 * min(live), 3000 * (max(live) + 1), True) if live else (0, 6000, False)
    )


def one(case, views, pool):
    name, _, b, _, _, op = case
    with store() as (ask, pid), TemporaryDirectory() as folder:
        ask("terms", before_coupon=b)
        initial = ask("rest", id=pid, coupon="save10")
        verify_quote(initial, "UTC", 150000, 10000, "required")
        paths = setup(Path(folder), initial)
        counts = dict.fromkeys(LANES, 0)
        for screen in views.screens:
            for mark in screen.glyphs.values():
                screen.templates[mark] = "wrong"
        zero = clock() + 2
        if op in ("start", "wait"):
            ask("discovery", op="schedule", price=100000, first=zero, end=zero + 6)
        views.start(zero, LANES, coverage_ms=6000)
        stages = [
            step(ask, pid, pool, views, paths, counts, case, i, zero + 3 * i)
            for i in (0, 1)
        ]
        left, right, eligible = hit_range(case, stages)
        wait(zero * 1000, 6030)
        if op in ("start", "wait"):
            ask("discovery", op="cancel")
        else:
            ask("update", id=pid, price=150000)
        final = ask("mail", op="step", price=None, terms=None, send=True, fire=True)
        require(final["price"] == 150000 and not final["calls"])
        screens = views.finish(start=left, end=right, eligible=eligible)
        inbox = {}
        for lane, (path, _) in paths.items():
            inbox[lane] = [
                [r["version"], r["total"]] for r in Agent(path, clock).receipts()
            ]
            require(len(inbox[lane]) <= 1)
        require(ask("orders") == {"count": 0})
        return {
            "case": name,
            "versions": ask("versions"),
            "initial": initial,
            "zero": zero,
            "stages": stages,
            "after": final,
            "screens": screens,
            "unknown": views.errors,
            "inbox": inbox,
            "orders": 0,
        }


def run():
    require(not REPORT.exists())
    result = (
        json.loads(PARTIAL.read_bytes())
        if PARTIAL.exists()
        else {"pin": PIN, "trials": []}
    )
    require(
        result["pin"] == PIN
        and [r["case"] for r in result["trials"]]
        == [c[0] for c in CASES[: len(result["trials"])]]
    )
    with ExitStack() as stack, ThreadPoolExecutor(6) as workers:
        views = basket.TimedSession(stack)
        basket.calibration(views, tuple(sample_cases()))
        print("calibrated", flush=True)
        for i, case in enumerate(CASES):
            if i < len(result["trials"]):
                continue
            row = one(case, views, workers)
            result["trials"].append(row)
            publish(PARTIAL, compact(result))
            print(
                case[0],
                [s["source"]["calls"] for s in row["stages"]],
                [k for k in LANES if row["screens"][k]["score"]["confirmed"]],
                flush=True,
            )
            views.screens.append(views.screens.pop(0))
    with REPORT.open("xb") as out:
        out.write(compact(result) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", required=True, action="store_true")
    parser.parse_args()
    run()
