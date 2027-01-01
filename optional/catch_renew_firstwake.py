"""Rebuild the store-side truth, the public deadlines and the private activation log."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstwake_capture as cap

live = cap.live
a = live.a
pulse = a.pulse
need = a.need
OUT = cap.ROOT / "results/catch-renew-firstwake.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "e930c759f4ef72c3db6f632ad021cd9e6754274614768bdec1dffb2a6bf215d0"


def cart(raw, fresh, left, right):
    idx, start, finish, codes, size, items = raw
    need(idx == 0 and left // 1000 <= start <= finish <= right // 1000 and size > 0)
    need(codes == ([200, 200, 201] if fresh else [200]))
    fee = items[0][2]
    need(fee in (0, 1, 5000) and items == [[100000, 0, fee, 100000 + fee, []]])
    return 100000 + fee


def truth(shop, zone):
    v = shop["versions"]
    start = shop["start"]
    need(
        v["timezone"] == zone
        and v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
    )
    need(shop["orders"] == 0 and len(shop["seed"]["ids"]) == 1)
    need(shop["phase"] == (200 if zone == "UTC" else 700) and start % 1000 == 0)
    expected, plan = live.schedule(zone, start)
    signals = []
    windows = {}
    seq = 0
    public = shop["public"]
    need(
        public["prices"] == [100000]
        and public["end"] == shop["seed"]["end"] > start // 1000 + 108
    )
    need(public["terms"][:2] == list(live.BASE) and public["at"] * 1000 < start)
    edge = start
    for c, ref in zip(shop["cases"], expected, strict=True):
        need(ref.items() <= c.items())
        key = c["case"]
        need(
            edge
            < c["target"]
            <= c["began"]
            <= c["saved"]
            <= c["confirmed"]
            < c["restore"]
            <= c["cut"]
            <= c["restored"]
        )
        edge = c["restored"]
        price = cart(c["truth"], True, c["saved"], c["confirmed"])
        need(price == {"over": 100001, "cancel": 105000}.get(key, 100000))
        if price <= 100000:
            windows[key] = (c["saved"], c["cut"])
        need(c["after"]["at"] >= edge // 1000)
        for k in ("prices", "terms", "end"):
            need(c["after"][k] == public[k])
        if key == "cancel":
            continue
        for name in ("saved", "restored"):
            seq += 1
            if name == "saved" and key in ("quiet", "quietLate"):
                continue
            signals.append({"store": "trial", "seq": seq, "at": c[name]})
    need(edge < start + 108000 and len(windows) == 7 and len(signals) == 14)
    return plan, windows, signals


def verify_client(shop, mode, plan, windows, signals):
    start = shop["start"]
    stop = start + 108000
    enroll = shop["enroll"][mode]
    log = shop["clients"][mode]
    need(log["mode"] == mode and log["started"] <= log["ready"] < start)
    need(cart(enroll, True, shop["public"]["at"] * 1000, log["started"]) == 105000)
    watch = {
        "store": "trial",
        "sku": "INBOX-0",
        "enabled": True,
        "limit": 100000,
        "prior": 105000,
    }
    if mode in a.PAGES:
        kind = a.PAGES[mode]
        need(
            log["page"] == pulse.plan.render(plan, kind)
            and pulse.plan.read(log["page"], kind) == plan
        )
        timers = pulse.alarms(plan, "trial", backup=mode == "guard")
    else:
        need("page" not in log)
        timers = (
            list(range(start + shop["phase"], stop, a.PERIOD[mode]))
            if mode in a.PERIOD
            else []
        )
    need(log["timers"] == timers)
    wires = mode in a.WIRES
    if wires:
        need(
            log["started"] <= log["connected"] < start
            and stop <= log["eof"] <= log["finished"]
        )
    for (at, frame, n), msg in zip(
        log["frames"], signals if wires else [], strict=True
    ):
        need(msg == frame and msg["at"] <= at < stop and len(live.frame(frame)) == n)
    records = shop["logs"][mode]
    count = Counter(
        opportunities=len(windows),
        shown=0,
        late=0,
        duplicate=0,
        expired=0,
        cart=len(records),
        pages=int(mode in a.PAGES),
        streams=int(wires),
        frames=len(log["frames"]),
        cartBytes=sum(r["raw"][4] for r in records),
        pageBytes=len(log.get("page", "").encode()),
        eventBytes=sum(r[2] for r in log["frames"]),
        coalesced=0,
        gaps=0,
    )
    first = {}
    attempts = 0
    delays = []
    margins = []
    qi = ti = ri = seq = 0
    last = None
    cursor = start
    for e in log["events"]:
        at = e["at"]
        need(cursor <= at < stop and e["due"] <= at)
        cursor = at
        if e["cause"] == "clock":
            need(timers[ti] == e["due"])
            while ti < len(timers) and timers[ti] <= at:
                ti += 1
        else:
            arrival, msg, _ = log["frames"][qi]
            qi += 1
            need(arrival <= at and e["due"] == msg["at"] and e["seq"] == msg["seq"])
            need(pulse.accept(msg, "trial", seq, at) == e["cause"])
            seq = e["seq"]
            count["gaps"] += int(e["cause"] == "gap")
        if pulse.merge(e, last):
            need(e.get("skip") is True and "sent" not in e and "screen" not in e)
            count["coalesced"] += 1
            continue
        need("skip" not in e)
        r = records[ri]
        ri += 1
        last = e["sent"]
        cursor = e["received"]
        need(at <= last <= r["at"] <= r["end"] <= cursor)
        total = cart(r["raw"], False, r["at"], r["end"])
        need(
            e["reply"] == live.quote(r["raw"], r["end"], stop)
            and watch["prior"] == e["before"]
        )
        act = pulse.transition(watch, e["reply"], cursor)
        need(e["action"] == act and ("screen" in e) == (act == "candidate"))
        # Every read completely inside stable shop state must agree with its independent cart.
        state = 105000
        for c in shop["cases"]:
            if r["end"] < c["began"]:
                break
            if r["at"] >= c["restored"]:
                continue
            state = (
                c["truth"][-1][0][3]
                if c["saved"] <= r["at"] and r["end"] < c["cut"]
                else None
            )
            break
        if state is not None:
            need(total == state)
        if act == "hold":
            continue
        if act == "candidate":
            draw = e["screen"]
            if "expired" in draw:
                need(draw["expired"] >= e["reply"]["expires"])
                count["expired"] += 1
                continue
            need(
                draw["nodes"] == 1
                and draw["key"] == "0"
                and draw["reused"] == bool(attempts)
            )
            attempts += 1
            need(draw["text"] == f"{mode} · INBOX-0 · 100,000원" and total == 100000)
            shown = draw["shown"]
            need(cursor <= draw["append"] <= shown < e["reply"]["expires"])
            cursor = shown
            delays.append(shown - last)
            for key, (left, right) in windows.items():
                if left <= shown < right:
                    if key in first:
                        count["duplicate"] += 1
                    else:
                        count["shown"] += 1
                        margins.append(right - shown)
                        first[key] = shown - left
                    break
            else:
                count["late"] += 1
        watch["prior"] = total
    need(
        ri == len(records)
        and qi == len(log["frames"])
        and ti == len(timers)
        and cursor <= log["finished"]
    )
    return count, first, delays, margins


def summarize(raw):
    need(cap.sources() == raw["sources"] and len(raw["stores"]) == 2)
    total = {m: Counter() for m in a.MODES}
    hits = {k: {m: 0 for m in a.MODES} for k in live.CASES}
    by = {}
    delays = []
    margins = []
    for zone, s in zip(("UTC", "Asia/Seoul"), raw["stores"], strict=True):
        plan, windows, signals = truth(s, zone)
        by[zone] = {}
        for field in ("clients", "enroll", "logs"):
            need(list(s[field]) == list(a.MODES))
        for mode in a.MODES:
            count, first, d, leads = verify_client(s, mode, plan, windows, signals)
            total[mode].update(count)
            delays += d
            margins += leads
            by[zone][mode] = {"count": count, "fromSaveMs": first}
            for key in first:
                hits[key][mode] += 1
    return {
        "sha256": PIN,
        "browser": raw["browser"],
        "total": total,
        "shownByCase": hits,
        "store": by,
        "fromRequestMs": [min(delays), max(delays)],
        "minimumLeadMs": min(margins),
        "cartSetupPerMode": 6,
        "independentCartCalls": 54,
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=pulse.plan.terms.unique)


def check():
    summary = summarize(frozen())
    need(summary == json.loads(OUT.read_bytes()))
    return summary


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
