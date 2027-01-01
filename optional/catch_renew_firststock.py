"""Independently reconstruct eligibility, reasons, private reads and DOM receipts."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firststock_capture as cap
from .catch_renew_firstecho import sizes

live = cap.live
need, public = live.need, live.public
RAW = cap.ROOT / "results/measured/catch-renew-firststock.json"
OUT = RAW.parent.parent / RAW.name
PIN = "1556593f41cdee73eb7a59e35427243641f0425e7c6dbb291addceffff7d5a65"
LANG = {"both": "재입고·재할인", "discount": "재할인", "restock": "재입고"}
STEPS = {"start": 0, "back": 3, "retry": 3, "verify": 3}


def trace(obs, i, row, price, fee, state, private):
    slot, start, end, codes, n, totals, ext = obs
    need(slot == i and row[1] <= start <= end < row[4] and n > 0)
    need(codes == ([200] if private else [200, 200, 201, 200]))
    err = ["woocommerce_rest_product_out_of_stock"] if state is False else []
    need(totals == [[price, 0, fee, price + fee, err]])
    if state is True:
        need(
            row[2:4] == [price, fee]
            and ext
            == {
                "sku": live.ROSTER[i],
                "currency": "KRW",
                "now": row,
                "after": 0,
                "peak": [],
            }
        )
        return totals[0][3]
    need(row[2:4] == [None, None] and ext == [])
    return "out" if err else None


def evidence(s):
    need(s["orders"] == 0 and s["versions"]["timezone"] == s["zone"])
    need(
        s["versions"]["wordpress"] == "7.2" and s["versions"]["woocommerce"] == "11.4.1"
    )
    past = [[] for _ in range(8)]
    observed = [[] for _ in past]
    last = 0
    for seq, (rec, args) in enumerate(
        zip(s["editions"], live.design(), strict=True), 1
    ):
        name, prices, stock, fee = args
        rows = rec["rows"]
        at = rows[0][1]
        need(
            rec["name"] == name
            and len(rec["truth"]) == len(rows) == len(rec["public"]) == 8
        )
        need(last // 1000 <= at <= rec["done"] // 1000 < at + 40)
        last = rec["done"]
        for i, row in enumerate(rows):
            # Seller sets its absolute deadline before collecting all eight observations.
            need(row[:2] == [seq, at] and row[4] == rows[0][4])
            need(39 <= row[4] - at <= 40 and rec["done"] < row[4] * 1000)
            state = stock[i]
            v = trace(rec["truth"][i], i, row, prices[i], fee, state, state is False)
            observed[i].append(v)
            status = {True: "in", False: "out", None: "unknown"}[state]
            past[i].append(row + [status])
            need(public.publish(live.ROSTER[i], past[i]) == rec["public"][i])
            if seq == 1:
                trace(rec["prime"][i], i, row, prices[i], fee, state, False)
    return observed


def truth(observed, mode):
    result = {}
    for i, values in enumerate(observed):
        if type(values[-1]) is not int or values[-1] > 100000 or mode == "blocked":
            continue
        history = values[:1] if mode == "price" else values[:-1]
        high = any(type(v) is int and v > 100000 for v in history)
        out = mode != "join" and "out" in history
        if high or out:
            result["a" + str(i)] = (
                ("both" if out else "discount") if high else "restock"
            )
    return result


def audit(s, mode, observed):
    target = truth(observed, "json")
    need(target == {"a0": "discount", "a1": "restock", "a3": "both", "a4": "discount"})
    detectable = truth(observed, mode)
    counts = Counter(
        watches=11,
        eligible=len(target),
        false=0,
        duplicates=0,
        wrongReason=0,
        late=0,
        blockedCart=0,
        recovered=0,
        receiptLookup=0,
        privateGET=0,
        privateBody=0,
    )
    shown = {}
    done = set()
    tag = None
    records = [r for r in s["checks"] if r["mode"] == mode]
    active = ["a" + str(i) for i in range(8)] + ["b0", "b1", "d0"]
    for (step, index), r in zip(STEPS.items(), records, strict=True):
        rec = s["editions"][index]
        need(
            r["step"] == step
            and rec["rows"][0][1] * 1000 <= r["begin"] <= r["end"] <= rec["done"]
        )
        status, etag, meter = r["page"]
        page = public.catalog_page(live.SHOP, rec["public"])
        reply = public.response(page, mode, tag)
        need(reply["etag"] == etag and status == reply["status"])
        need(meter == sizes(reply, mode + "/0", tag))
        need((status == 304) == (step in ("retry", "verify")))
        tag = etag
        counts.update(
            gets=1,
            notModified=int(status == 304),
            publicBytes=meter["sent"] + meter["received"],
            bodyBytes=meter["body"],
        )

        def quiet(key, mode=mode, index=index):
            missing = mode == "blocked" or (mode == "join" and key in ("a6", "a7"))
            return "unavailable" if index and missing else "quiet"

        expected = {key: quiet(key) for key in active if key not in done}
        pending = {}
        t = r["begin"]
        for call in r["calls"]:
            op, key = call["op"], call["key"]
            i = int(key[1:])
            need(
                t <= call["begin"] <= r["end"]
                and key in expected
                and index == 3
                and key in detectable
            )
            t = call["begin"]
            if op == "cart":
                need(key not in shown and key not in pending)
                bad = step == "back" and key == "a0"
                j = 2 if bad else i
                q = call["trace"]
                trace(q, j, rec["rows"][j], 95000, 5000, True, True)
                need(
                    t // 1000 <= q[1] <= q[2] <= call["end"] // 1000
                    and call["end"] <= r["end"]
                )
                t = call["end"]
                counts.update(privateGET=1, privateBody=q[4])
                if bad:
                    counts["blockedCart"] += 1
                    expected[key] = "retry"
                else:
                    pending[key] = t
                    if key == "a0":
                        need(step == "retry")
                        counts["recovered"] += 1
            elif op == "show":
                card = call["card"]
                reason = call["reason"]
                need(key not in shown and key in pending and reason == detectable[key])
                need(
                    reason == target[key]
                    or (reason == "discount" and target[key] == "both")
                )
                at = card["shown"]
                need(
                    pending[key] <= t <= card["append"] <= at <= r["end"]
                    and at < pending.pop(key) + 2500
                )
                need(
                    at < rec["rows"][i][4] * 1000
                    and card["nodes"] == 1
                    and card["reused"] is False
                )
                need(
                    card["key"] == str(i)
                    and card["text"] == f"{LANG[reason]} · INBOX-{i} · 100,000원"
                )
                shown[key] = {
                    "seq": 4,
                    "sku": live.ROSTER[i],
                    "reason": reason,
                    "total": 100000,
                    "shown_ms": at,
                }
                t = at
                if key == "a3":
                    need(call["lost"] is True)
                    expected[key] = "pending"
                    continue
            else:
                need(
                    op == "lookup" and key == "a3" and step == "retry" and key in shown
                )
                counts["receiptLookup"] += 1
            if op != "cart":
                need(call["answer"] == shown[key] and key not in done)
                expected[key] = "done"
                done.add(key)
        need(not pending and r["results"] == expected)
    need(done == set(shown) == set(detectable))
    counts.update(
        shown=len(shown),
        completeReason=sum(x["reason"] == target[k] for k, x in shown.items()),
        miss=len(target) - len(shown),
    )
    return counts


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = {k: Counter() for k in live.MODES}
    for i, s in enumerate(data["stores"]):
        observed = evidence(s)
        modes = list(total)[:: 1 if i == 0 else -1]
        need(
            [(r["step"], r["mode"]) for r in s["checks"]]
            == [(k, m) for k in STEPS for m in modes]
        )
        need(all(a["end"] <= b["begin"] for a, b in zip(s["checks"], s["checks"][1:])))
        for mode in modes:
            total[mode].update(audit(s, mode, observed))
    return {
        "scope": "Two time zones, one synthetic scenario. No external messages.",
        "witnessReads": 64,
        "primeCarts": 16,
        "orders": 0,
        "total": total,
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=public.app.base.unique)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
