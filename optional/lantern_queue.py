"""Equal second looks, then a coupon change in the delivery queue. Offline only."""

import argparse
import tempfile
import time
from pathlib import Path

from tools.sale_times import require

from . import lantern_refresh as r

d, t, lt = r.d, r.t, r.lt
OUT = d.OUT.with_name("lantern-queue.json")
PIN = "4169f88cf7912926ddb375394af40aa7f599921a14a7eb21812c313453315392"
PLAN = "research/lantern-queue-plan.ko.md"
MODES = (*r.TEXT, *r.FRESH)
EVENTS = ("steady", "cart", "queue", "cancel", "after")


def sources():
    return r.sources() | {
        p: d.sha(p)
        for p in (PLAN, "optional/lantern_refresh.py", "optional/recheck_rank.py")
    }


def trial(ctx, db, show, style, event):
    ask, cfg, items, _, _, pool, _ = ctx
    begin = int(time.time())
    t.start(ask, 2, begin + 22)
    grants = {k: lt.grant(items, begin + 25) for k in MODES}
    state = {
        "grants": grants,
        "permissions": {
            k: {
                "watch": g["watch"],
                "start": begin,
                "at": begin + 18,
                "earlyGlobal": True,
                "delivered": False,
            }
            for k, g in grants.items()
        },
        "spent": [[]],
    }
    lt.rk.save(db, state)

    def release():
        require(t.request(ask, "release", index=0)["held"] == 0)

    # Equal observation opportunities for each observer. Traces are never input
    # to cart verification except for the specific predicate being evaluated.
    _, before = r.snapshot(ctx)
    require(t.request(ask, "hold", index=0)["ok"])
    first, observed = r.snapshot(ctx)
    stop = lt.rk.read(db)
    # Reuse the identical selectors without exposing the baseline arms here.
    html = [k for k in r.TEXT if observed[k] == "one"]
    todo = {}
    if html:
        choices = lt.worker(
            "batch", grants=[stop["grants"][k] for k in html], first=first["response"]
        )
        todo.update(
            {k: c for k, c in zip(html, choices, strict=True) if c["state"] == "verify"}
        )
    new = r.fresh(
        [
            {
                "grant": stop["grants"][k],
                "permission": stop["permissions"][k],
                "first": first,
            }
            for k in r.FRESH
        ]
    )
    todo.update(
        {k: c for k, c in zip(r.FRESH, new, strict=True) if c["state"] == "verify"}
    )
    receipts = r.carts(ctx, db, 0, first, todo)
    if event == "cart":
        release()
    last, final = r.snapshot(ctx)
    state = lt.rk.read(db)
    candidates = r.confirm(state, first, receipts, last, final, 0)
    queue = {k: a for k, a in candidates.items() if a["state"] == "matched"}
    # Only the disposable host keeps the full private receipts. Export counts below.
    record = {"first": first, "receipts": receipts, "queue": queue}
    lt.rk.save(db.with_name("pending.sqlite"), record)
    enqueued = r.ms()
    if event == "queue":
        release()
    if event == "cancel":
        for grant in state["grants"].values():
            grant["authorized"] = False
        lt.rk.save(db, state)
    time.sleep(0.35)
    del state, record, queue, candidates, receipts
    stored = lt.rk.read(db.with_name("pending.sqlite"))
    state = lt.rk.read(db)
    eligible = {
        k: v
        for k, v in stored["queue"].items()
        if state["grants"][k]["authorized"] and not state["permissions"][k]["delivered"]
    }
    extra = None
    if "revisit" in eligible:
        response, formats = t.read(ask, cfg, t.consent(cfg))
        update = r.confirm(
            state,
            stored["first"],
            {"revisit": stored["receipts"]["revisit"]},
            {"response": response, "header": formats["json"]},
            None,
            0,
        )["revisit"]
        extra = update["state"]
        if extra == "matched":
            eligible["revisit"] = update
        else:
            del eligible["revisit"]
    if event == "after":
        release()
    shown = {}
    for k, v in eligible.items():
        require(v["until"] * 1000 - r.ms() > 1100, (style, event, k, "low margin"))
        shown[k] = [v["sku"], v["total"]]
        state["permissions"][k]["delivered"] = True
    lt.rk.save(db, state)
    # Independent oracle reads are separate from the user's watch.
    reference = pool.submit(lt.a.b.guest, ask, items[0]["id"])
    count = pool.submit(t.request, ask, "count")
    delay = r.ms() - enqueued
    visible = show(shown)
    done = r.ms()
    require(
        done < (begin + 18) * 1000
        and all(done < v["until"] * 1000 for v in eligible.values())
    )
    ref = lt.rc.project(reference.result(), r.SKU)
    left = count.result()
    if event in ("steady", "cancel"):
        release()
    return {
        "event": event,
        "style": style,
        "initial": before,
        "second": observed,
        "finish": final,
        "queued": sorted(stored["queue"]),
        "carts": state["spent"][0],
        "extra": extra,
        "active": all(g["authorized"] for g in state["grants"].values()),
        "delayMs": delay,
        "clearedMs": done - enqueued,
        "shown": shown,
        "visible": visible,
        "reference": ref,
        "count": left,
    }


def measure():
    from .lantern_panel import panels

    cards, lookup = r.inputs()
    with (
        r.model.reader() as infer,
        panels(MODES) as show,
        r.shop() as (ask, cfg, items),
        r.ThreadPoolExecutor(max_workers=8) as pool,
        tempfile.TemporaryDirectory() as work,
    ):
        infer("준비 중입니다.")
        log = {
            "sources": sources(),
            "versions": ask("versions"),
            "model": r.model.MODEL,
            "weight": r.model.WEIGHT,
            "build": d.BUILD,
            "trials": [],
        }
        for i, style in enumerate(cards):
            ctx = ask, cfg, items, style, lookup, pool, infer
            for event in EVENTS:
                print(i, event, flush=True)
                row = trial(ctx, Path(work) / "watch.sqlite", show, i, event)
                log["trials"].append(row)
                print(row["delayMs"], list(row["shown"]), flush=True)
        log.update(ask("lantern", op="orders"))
    return log


def check(log):
    require(
        set(log)
        == {"sources", "versions", "model", "weight", "build", "trials", "orders"}
        and log["sources"] == sources()
    )
    require(
        log["model"] == r.model.MODEL
        and log["weight"] == r.model.WEIGHT
        and log["build"] == d.BUILD
    )
    require(
        log["versions"]["woocommerce"] == "11.4.1"
        and log["versions"]["wordpress"] == "7.2"
        and type(log["orders"]) is int
        and log["orders"] == 0
    )
    cards, _ = r.inputs()
    require(
        [(x["style"], x["event"]) for x in log["trials"]]
        == [(i, e) for i in range(4) for e in EVENTS]
    )
    scores = {k: {"hit": 0, "wrong": 0, "extra": 0, "carts": 0} for k in MODES}
    for x in log["trials"]:
        require(
            set(x)
            == {
                "event",
                "style",
                "initial",
                "second",
                "finish",
                "queued",
                "carts",
                "extra",
                "active",
                "delayMs",
                "clearedMs",
                "shown",
                "visible",
                "reference",
                "count",
            }
        )
        event = x["event"]
        require(type(x["style"]) is int and x["active"] is (event != "cancel"))
        for key, truth in [
            ("initial", "many"),
            ("second", "one"),
            ("finish", "many" if event == "cart" else "one"),
        ]:
            r.verify_read(x[key], cards[x["style"]], truth)
        require(x["reference"] == [10000, 0, 94200])
        require(
            x["count"]
            == {"limit": 2, "held": int(event in ("steady", "cancel")), "used": 0}
            and all(type(v) is int for v in x["count"].values())
        )
        require(
            type(x["delayMs"]) is int
            and type(x["clearedMs"]) is int
            and 350 <= x["delayMs"] < x["clearedMs"] < 18000
        )
        carts = [
            k for k in MODES if x["second"][k if k in r.TEXT else "structured"] == "one"
        ]
        queued = sorted(
            k for k in carts if x["finish"][k if k in r.TEXT else "structured"] == "one"
        )
        require(x["carts"] == carts and x["queued"] == queued)
        extra = "revisit" in queued and x["active"]
        require(
            x["extra"]
            == (("later" if event == "queue" else "matched") if extra else None)
        )
        sent = {
            k
            for k in queued
            if x["active"] and (k != "revisit" or x["extra"] == "matched")
        }
        require(
            x["shown"] == {k: [r.SKU, 94200] for k in sent}
            and set(x["visible"]) == set(MODES)
        )
        allowed = (
            x["active"]
            and x["count"]["limit"] - x["count"]["held"] - x["count"]["used"] == 1
        )
        for k, m in scores.items():
            v = x["visible"][k]
            require(
                type(v) is int
                and (500 <= v <= x["clearedMs"] - x["delayMs"] if k in sent else v == 0)
            )
            m["hit"] += int(k in sent and allowed)
            m["wrong"] += int(k in sent and not allowed)
            m["extra"] += int(k == "revisit" and extra)
            m["carts"] += int(k in carts)
    return scores


def load():
    require(d.sha(OUT) == PIN)
    log = d.read(OUT)
    check(log)
    return log


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    print(check(measure() if args.measure else load()))
