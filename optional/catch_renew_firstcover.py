"""Reconstruct price eligibility, browser results, support and private cart outcomes."""

import json
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256

from . import catch_renew_firstbasket as base
from . import catch_renew_firstcover_capture as capture

live = capture.runbook
need, book = live.need, live.basket
OUT = capture.ROOT / "results/catch-renew-firstcover.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "fceafdcb95c94a2e43a3d360dff7cbc9a9f1ba4d97d642307a4115ed13c49a93"


def check_cart(trace, key, first=False, fault="steady", protected=False):
    price = 59999 if fault == "drop" else 60000
    missing = fault in ("early", "sold")
    high = fault in ("threshold", "over")
    threshold = 110001 if high else 110000
    if protected and fault in ("drop", "threshold"):
        threshold = 109999
    return base.witness(
        trace,
        key,
        [0, 1],
        [price, 50000],
        [not missing, True],
        5000 + int(fault == "over"),
        threshold,
        first,
    )


def public(s):
    need(s["orders"] == 0 and len(set(s["ids"])) == len(s["ids"]) == 2)
    v = s["versions"]
    need(
        v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
        and v["timezone"] == s["zone"]
    )
    frames = []
    last = 0
    for n, (p, e) in enumerate(zip([60000, 59999, 60000], s["public"], strict=True), 1):
        need(
            last // 1000
            <= e["stamp"]["at"]
            <= e["listing"][0]
            <= e["read"] // 1000
            <= e["witness"][1]
            <= e["witness"][2]
            <= e["end"] // 1000
            < s["until"]
            <= e["stamp"]["until"]
        )
        base.catalog(e["listing"], s["ids"], [p, 50000], [True] * 2, e["read"])
        need(
            check_cart(e["witness"], 900, n == 1, "drop" if n == 2 else "steady")
            == [110000, 114999, 110000][n - 1]
        )
        edits = [[s["ids"][0], "INBOX-0", p]]
        if n == 1:
            edits.append([s["ids"][1], "INBOX-1", 50000])
        frames.append([n, e["read"] // 1000, 5000, 110000, edits])
        last = e["end"]
    doc = {
        "format": book.FORMAT,
        "shop": "trial",
        "series": "winter",
        "until": s["until"],
        "from": 0,
        "to": 3,
        "frames": frames,
    }
    return doc, last


def packets(doc, mode):
    first = book.cut(doc, 1)
    html = not mode.startswith("json")
    if mode == "ends":
        doc = doc | {
            "frames": first["frames"] + [[2, doc["frames"][-1][1], 5000, 110000, []]],
            "to": 2,
        }
    if html:
        pieces = [live.base.tables.render(d).encode() for d in (first, doc)]
        complete = live.base.tables.parse(pieces[1].decode())
    else:
        pieces = [book.encode(first), book.encode(book.packet(doc, 1))]
        complete = book.merge(first, book.decode(pieces[1]))
    need(complete == doc)
    found = book.evaluate(
        doc, ["INBOX-0", "INBOX-1"], 1, 110000, "either", doc["frames"][-1][1]
    )
    need(found["reason"] == (None if mode == "ends" else "discount"))
    if mode.endswith("-cover"):
        pieces.append(live.cli.declaration(doc, html))
    return [live.base.sizes(b) for b in pieces]


def card(step, event, t, until, grant):
    c = step["card"]
    need(
        step["op"] == "show"
        and step["reason"] == "discount"
        and step["ceiling"] == 110000
    )
    need(t <= step["start"] <= c["shown"] < step["before"] <= until)
    need(event["start"] <= step["before"] - 2500 <= event["calls"][0]["start"])
    need(
        c["shown"] + 750 <= c["last"] <= event["end"]
        and c["nodes"] == 1
        and c["samples"] >= 5
        and 0 < c["gap"] <= 200
    )
    msg = "재할인 · INBOX-0 + INBOX-1\n배송 포함 110,000원 이하 · 확인 시점 기준\n"
    if grant:
        expiry = grant["until_ms"] - 250
        need(
            step["expires"] == expiry >= step["before"] + 2000
            and step["maxKRW"] == 5000
        )
        stamp = (
            datetime.fromtimestamp(expiry / 1000, timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        msg += "배송 지원 최대 5,000원 · 상품·수량·지역 유지 시\n지원 기한 " + stamp
    else:
        need(step["expires"] is None and step["maxKRW"] is None)
        msg += "카트에서 다시 확인하세요"
    need(c["text"] == msg)
    need(event["result"] == {"action": "done", "reason": "discount", "total": 110000})
    return c["shown"] - event["start"]


def run(s, row, key, fault, mode, doc, previous):
    name = mode + "-" + fault
    need((key, fault, mode) == (row["key"], row["fault"], row["mode"]))
    need(
        previous // 1000 <= row["reset"]["at"] <= row["initial"][1]
        and row["reset"]["until"] >= s["until"]
    )
    need(check_cart(row["initial"], key, True) == 110000)
    sizes = packets(doc, mode)
    need(row["sizes"] == sizes)
    last = row["initial"][2] * 1000
    ends = mode == "ends"
    protected = mode.endswith("-cover")
    for op in ("start", "receive"):
        event = row[op]
        n = 1 if op == "start" else 2 if ends else 3
        target = base.result(0, n, "discount" if n == 3 else None)
        base.state(event, op, name, 0, {"seen": last, "end": row["checked"]}, target)
        last = event["end"]
    event = row["review"]
    need(
        event["key"] == name and event["op"] == ("protect" if protected else "confirm")
    )
    need(
        last
        <= event["start"]
        <= event["end"]
        <= row["checked"]
        <= row["end"]
        < s["until"] * 1000
    )
    post, control = row["post"], row["control"]
    need(
        row["checked"] // 1000
        <= post[1]
        <= post[2]
        <= control[1]
        <= control[2]
        <= row["end"] // 1000
    )
    actual = "steady" if ends else fault
    total = check_cart(post, key, False, actual, protected)
    other = check_cart(control, 900, False, actual)
    counts = Counter(
        trials=1,
        publicGzip=sum(pair[1] for pair in sizes),
        shown=0,
        held=0,
        noSignal=0,
        valid=0,
        invalid=0,
        assistance=0,
        savedKRW=0,
        apiCalls=0,
        cartAndProductBytes=0,
    )
    if ends:
        need(event["exit"] == 0 and event["calls"] == [] and event["result"] == target)
        counts["noSignal"] = 1
        return counts, None
    early = fault == "early"
    need(event["exit"] == (2 if early else 0))
    steps = ["products", "cart"] + (
        ["cover", "covered"] if protected else ["final_cart"]
    )
    mutator = None if fault == "steady" else steps[-2] if early else steps[-1]
    grant = None
    t = event["start"]
    reads = event["calls"] if early else event["calls"][:-1]
    for op, c in zip(steps, reads, strict=True):
        need(
            op == c["op"]
            and t <= c["start"] <= c["obtained"] <= c["end"] <= event["end"]
        )
        need(("changed" in c) == ("edit" in c) == (op == mutator))
        if op == mutator:
            need(c["obtained"] <= c["changed"] <= c["end"])
            if fault in ("threshold", "over"):
                need(c["edit"] == [5000 + int(fault == "over"), 110001])
            else:
                need(
                    c["obtained"] // 1000 <= c["edit"]["at"] <= c["changed"] // 1000
                    and c["edit"]["until"] >= s["until"]
                )
        trace = c["trace"]
        counts["apiCalls"] += 1
        if op == "products":
            need(c["start"] // 1000 <= trace[0])
            base.catalog(trace, s["ids"], [60000, 50000], [True, True], c["obtained"])
            counts["cartAndProductBytes"] += trace[3]
        else:
            need(c["start"] // 1000 <= trace[1] <= trace[2] <= c["obtained"] // 1000)
            missing = early and op == steps[-1]
            need(
                check_cart(trace, key, False, "sold" if missing else "steady")
                == (None if missing else 110000)
            )
            counts["cartAndProductBytes"] += trace[4]
            if op == "cover":
                grant = c["quote"]
                need(
                    grant["ok"] is True
                    and c["start"] <= grant["issued_ms"] <= c["obtained"]
                )
                need(grant["until_ms"] == grant["issued_ms"] + 10000)
            if op == "covered":
                q = c["quote"]
                need(q == (grant | {"ok": not early, "at_ms": q["at_ms"], "saved": 0}))
                need(c["start"] <= q["at_ms"] <= c["obtained"] < grant["until_ms"])
        t = c["end"]
    if early:
        need("result" not in event and total is other is None)
        counts["held"] = 1
        return counts, None
    delay = card(event["calls"][-1], event, t, s["until"] * 1000, grant)
    if protected:
        need(row["end"] < event["calls"][-1]["expires"])
    good = total is not None and total <= 110000
    saving = other - total if total is not None else 0
    need(saving in (0, 5000))
    counts.update(
        shown=1,
        valid=int(good),
        invalid=int(not good),
        assistance=int(saving > 0),
        savedKRW=saving,
    )
    return counts, delay


def summarize(data):
    need(data["sources"] == capture.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    totals = {m: Counter() for m in live.MODES}
    delays = {m: [] for m in live.MODES}
    by = {k: {m: Counter() for m in live.MODES} for k in live.CASES}
    schedule = [(k, m) for k in live.CASES for m in live.MODES]
    for store in data["stores"]:
        doc, t = public(store)
        pairs = list(enumerate(schedule))
        for (idx, (k, m)), entry in zip(
            pairs if store["zone"] == "UTC" else pairs[::-1], store["runs"], strict=True
        ):
            c, d = run(store, entry, idx, k, m, doc, t)
            totals[m].update(c)
            by[k][m].update(c)
            if d is not None:
                delays[m].append(d)
            t = entry["end"]
    return {
        "total": totals,
        "byCondition": by,
        "firstFrameFromInvocationMs": delays,
        "orders": 0,
        "scope": "Local synthetic guest carts. Endpoints do not trigger the intervention. Only prior quotes on the same cart. No payment or field delivery.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return book.decode(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
