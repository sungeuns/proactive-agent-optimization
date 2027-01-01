"""Audit the same SKU, prices, event repetitions, page parity and actual cart crossings."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstwake_price_capture as cap

lab = cap.price
base = lab.base
client = lab.client
pulse = client.pulse
need = client.need
PIN = "2cc8bdec0b7bf9c5a21dfb3c7cecd569cb9a8277aba5f351dbc395e079751b5c"
OUT = cap.ROOT / "results/catch-renew-firstwake-price.json"
RAW = OUT.parent / "measured" / OUT.name


def cart(raw, left, right, fresh=False):
    slot, begin, end, status, size, lines = raw
    price = lines[0][0]
    need(slot == 0 and left // 1000 <= begin <= end <= right // 1000)
    need(status == ([200, 200, 201] if fresh else [200]) and size > 0)
    need(
        price in (100000, 95000, 95001)
        and lines == [[price, 0, 5000, price + 5000, []]]
    )
    return price


def inspect(shop, zone):
    v = shop["versions"]
    start = shop["start"]
    need(
        v["timezone"] == zone
        and v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
    )
    need(shop["orders"] == 0 and len(shop["seed"]["ids"]) == 1 and start % 1000 == 0)
    need(shop["phase"] == (200 if zone == "UTC" else 700))
    need(
        shop["public"]["prices"] == [100000]
        and shop["public"]["terms"][:2] == [110000, 5000]
    )
    schedule, _ = lab.schedule(zone, start)
    opportunities = {}
    wire = {"once": [], "twice": [], "1s": [], "5s": []}
    seq = 0
    cursor = start
    pages = [(start, 100000)]
    for c, ref in zip(shop["cases"], schedule, strict=True):
        need(ref.items() <= c.items())
        key = c["case"]
        opened, closed = c["open"], c["close"]
        need(
            cursor < c["target"] <= opened["begin"]
            and opened["published"] <= c["confirmed"] < c["restore"] <= closed["begin"]
        )
        need(cart(c["truth"], opened["published"], c["confirmed"], True) == c["goal"])
        if c["goal"] == 95000:
            opportunities[key] = (opened["saved"], closed["begin"])
        for edge, price, rising in [(opened, c["goal"], True), (closed, 100000, False)]:
            need(cursor <= edge["begin"] <= edge["saved"] <= edge["published"])
            need(
                edge["saved"] // 1000 <= edge["item"]["at"] <= edge["published"] // 1000
            )
            need(
                edge["item"]["prices"] == [price]
                and edge["item"]["terms"][:2] == [110000, 5000]
            )
            pages.append((edge["published"], price))
            cursor = edge["published"]
            if key == "cancel":
                continue
            seq += 1
            miss = lab.drops(key, rising)
            msg = {"store": "trial", "seq": seq, "at": cursor}
            if miss == 0:
                for policy in ("once", "twice"):
                    wire[policy].append((cursor, msg))
            need(("again" in edge) == (miss < 2))
            if miss < 2:
                need(edge["again"] >= cursor + 449)
                cursor = edge["again"]
                wire["twice"].append((cursor, msg))
    need(cursor < start + 108000 and len(opportunities) == 10 and seq == 22)
    return opportunities, wire, pages


def verify(shop, m, windows, wire, pages):
    start = shop["start"]
    stop = start + 108000
    log = shop["clients"][m]
    policy, kind = client.LANES[m]
    need((log["policy"], log["format"], log["mode"]) == (policy, kind, m))
    need(log["started"] <= log["ready"] < start)
    need(
        cart(shop["enroll"][m], shop["public"]["at"] * 1000, log["started"], True)
        == 100000
    )
    if m in client.WIRES:
        need(
            log["started"] <= log["connected"] < start
            and stop <= log["eof"] <= log["finished"]
        )
    lastseq = 0
    triggers = []
    for (at, d, n), (sent, msg) in zip(log["frames"], wire[policy], strict=True):
        need(sent <= at < stop and d == msg and n == len(base.frame(msg)))
        cause = pulse.accept(d, "trial", lastseq, at)
        if cause != "duplicate":
            triggers.append((at, cause, d["at"], d["seq"]))
            lastseq = d["seq"]
    timers = (
        list(range(start + shop["phase"], stop, client.PERIOD[m]))
        if m in client.PERIOD
        else []
    )
    need(log["timers"] == timers)
    triggers.extend((t, "clock", t, None) for t in timers)
    watch = {
        "store": "trial",
        "sku": "INBOX-0",
        "limit": 100000,
        "prior": 105000,
        "enabled": True,
    }
    counts = Counter(
        eligible=len(windows),
        shown=0,
        late=0,
        duplicate=0,
        expired=0,
        cart=0,
        cartBytes=0,
        streams=int(m in client.WIRES),
        frames=len(log["frames"]),
        eventBytes=sum(f[2] for f in log["frames"]),
        pages=len(log["reads"]),
        pageBytes=0,
        skipped=0,
    )
    ei = draws = 0
    previous = 100000
    first = {}
    last = None
    cursor = start
    for r, (arrival, cause, due, seq), (at, n) in zip(
        log["reads"], triggers, shop["pages"][m], strict=True
    ):
        e = r["event"]
        need((e["cause"], e["due"], e.get("seq")) == (cause, due, seq))
        need(max(cursor, arrival) <= e["at"] <= at <= r["end"])
        cursor = r["end"]
        # The price and timestamp are separate statements in the HTTP worker.
        need(
            n
            in {
                max((t, v) for t, v in pages if t <= at)[1],
                max((t, v) for t, v in pages if t < at)[1] if at > start else 100000,
            }
        )
        need(client.read(r["page"], kind) == n and previous == r["previous"])
        counts["pageBytes"] += len(r["page"].encode())
        if previous == n:
            continue
        event = log["events"][ei]
        ei += 1
        need(e.items() <= event.items())
        if pulse.merge(e, last):
            need(event.get("skip") is True and "screen" not in event)
            counts["skipped"] += 1
            continue
        call = shop["logs"][m][counts["cart"]]
        counts["cart"] += 1
        counts["cartBytes"] += call["raw"][4]
        last = event["sent"]
        need(cursor <= last <= call["at"] <= call["end"] <= event["received"])
        cursor = event["received"]
        previous = cart(call["raw"], call["at"], call["end"])
        q = lab.quote(call["raw"], call["end"], stop)
        need(watch["prior"] == event["before"] and q == event["reply"])
        action = pulse.transition(watch, q, cursor)
        need(
            action == event["action"] and ("screen" in event) == (action == "candidate")
        )
        if action == "hold":
            continue
        if action == "candidate":
            draw = event["screen"]
            if "expired" in draw:
                need(draw["expired"] >= q["expires"])
                counts["expired"] += 1
                continue
            need(draw["text"] == f"{m} · INBOX-0 · 100,000원" and q["total"] == 100000)
            need(
                draw["key"] == "0"
                and draw["nodes"] == 1
                and draw["reused"] == bool(draws)
            )
            draws += 1
            t = draw["shown"]
            need(cursor <= draw["append"] <= t < q["expires"])
            cursor = t
            for key, (lo, hi) in windows.items():
                if lo <= t < hi:
                    if key in first:
                        counts["duplicate"] += 1
                    else:
                        counts["shown"] += 1
                        first[key] = {"latency": t - lo, "margin": hi - t}
                    break
            else:
                counts["late"] += 1
        watch["prior"] = q["total"]
    need(
        log["finished"] >= cursor
        and ei == len(log["events"])
        and counts["cart"] == len(shop["logs"][m])
    )
    return counts, first


def summarize(raw):
    need(raw["sources"] == cap.sources() and len(raw["stores"]) == 2)
    totals = {
        p: {"html": Counter(), "ld": Counter()} for p in ("1s", "5s", "once", "twice")
    }
    scenes = {}
    cases = {}
    for shop, zone in zip(raw["stores"], ("UTC", "Asia/Seoul"), strict=True):
        windows, wire, pages = inspect(shop, zone)
        scenes[zone] = {}
        for key in ("logs", "clients", "pages", "enroll"):
            need(list(shop[key]) == list(lab.MODES))
        for m, (policy, kind) in client.LANES.items():
            counts, first = verify(shop, m, windows, wire, pages)
            totals[policy][kind].update(counts)
            scenes[zone][m] = {
                "policy": policy,
                "kind": kind,
                "counts": counts,
                "display": first,
            }
            for k in windows:
                cases.setdefault(k, Counter())[policy + "-" + kind] += int(k in first)
    return {
        "sha256": PIN,
        "browser": raw["browser"],
        "total": totals,
        "byCase": cases,
        "stores": scenes,
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=pulse.plan.terms.unique)


def check():
    report = summarize(frozen())
    need(report == json.loads(OUT.read_bytes()))
    return report


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
