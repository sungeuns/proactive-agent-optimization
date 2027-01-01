"""Reconcile injected shipping changes with the native cart and browser paint times."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstbasket as base
from . import catch_renew_firstbasket_confirm_capture as cap

need = cap.need
OUT = cap.ROOT / "results/catch-renew-firstbasket-confirm.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "4a4a5fa1fdbf3437e3d1a2f304e12c7007d640a51d0d7522e43e52e2963489a8"
CASES = cap.runbook.CASES
STOCK = [True, True]


def total(trace, price=60000, raised=False, prime=False):
    return base.witness(
        trace,
        0,
        [0, 1],
        [price, 50000],
        STOCK,
        5000,
        110001 if raised else 110000,
        prime,
    )


def prepare(s):
    versions = s["versions"]
    need(s["orders"] == 0 and versions["timezone"] == s["zone"])
    need(versions["wordpress"] == "7.2" and versions["woocommerce"] == "11.4.1")
    need(len(set(s["ids"])) == len(s["ids"]) == 2)
    last = 0
    for j, (p, e) in enumerate(zip([60000, 59999, 60000], s["events"], strict=True)):
        need(
            last // 1000
            <= e["stamp"]["at"]
            <= e["listing"][0]
            <= e["when"] // 1000
            <= e["witness"][1]
            <= e["witness"][2]
            <= e["end"] // 1000
            < s["until"]
            <= e["stamp"]["until"]
        )
        base.catalog(e["listing"], s["ids"], [p, 50000], STOCK, e["when"])
        need(total(e["witness"], p, prime=j == 0) == [110000, 114999, 110000][j])
        for (op, fault), event in zip(
            CASES if j != 1 else [], e["clients"], strict=True
        ):
            base.state(
                event,
                "receive" if j else "start",
                op + fault,
                1,
                e,
                base.result(0, j + 1, "discount" if j else None),
            )
        last = e["end"]
    return last


def reconcile(s, event, op, fault, last):
    need(event["key"] == op + fault and event["op"] == op)
    need(last <= event["start"] <= event["end"] < s["until"] * 1000)
    change = {
        "steady": None,
        "between": "products",
        "queued": "cart",
        "last": "final_cart",
    }[fault]
    calls = iter(event["calls"])
    counts = Counter(
        shown=0, held=0, stale=0, correct=0, extraBytes=0, extraGET=0, extraMs=0
    )
    raised = False
    t = event["start"]
    for kind in (
        ["products", "cart", "final_cart"] if op == "confirm" else ["products", "cart"]
    ):
        step = next(calls)
        trace = step["trace"]
        need(
            step["op"] == kind
            and t <= step["start"] <= step["obtained"] <= step["end"] <= event["end"]
        )
        need(("changed" in step) == (kind == change))
        if kind == "products":
            need(step["start"] // 1000 <= trace[0])
            base.catalog(trace, s["ids"], [60000, 50000], STOCK, step["obtained"])
            start = step["start"]
        else:
            need(
                step["start"] // 1000
                <= trace[1]
                <= trace[2]
                <= step["obtained"] // 1000
            )
            value = total(trace, raised=raised)
            if kind == "final_cart":
                counts.update(
                    extraGET=1,
                    extraBytes=trace[4],
                    extraMs=step["obtained"] - step["start"],
                )
            if value > 110000:
                counts["held"] += 1
                break
        if change == kind:
            need(step["obtained"] <= step["changed"] <= step["end"])
            raised = True
        t = step["end"]
    need(raised == (change is not None))
    need(event["end"] // 1000 <= event["truth"][1])
    truth = total(event["truth"], raised=raised)
    if counts["held"]:
        need("result" not in event and event["exit"] == 2 and truth == 115000)
    else:
        need(
            event["exit"] == 0
            and event["result"]
            == {"action": "done", "total": 110000, "reason": "discount"}
        )
        show = next(calls)
        need(t <= show["start"] and event["start"] <= show["before"] - 2500 <= start)
        base.card(show, 0, "discount", 110000, event["end"], s["until"], start)
        counts.update(shown=1, correct=int(truth == 110000), stale=int(truth != 110000))
    need(next(calls, None) is None)
    return counts


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    rows = {op + "-" + fault: Counter() for op, fault in CASES}
    for s in data["stores"]:
        t = prepare(s)
        order = CASES if s["zone"] == "UTC" else CASES[::-1]
        for (op, fault), e in zip(order, s["cases"], strict=True):
            rows[op + "-" + fault].update(reconcile(s, e, op, fault, t))
            t = e["end"]
    return {
        "total": rows,
        "orders": 0,
        "scope": "Forced timing in separate local shops. Bytes exclude headers. Extra read time ends before injecting any change. No checkout reservation or push delivery.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return base.book.decode(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
