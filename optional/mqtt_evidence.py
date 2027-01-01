"""Audit actual broker deliveries, private carts, SQLite receipts and screen evidence."""

import json
from statistics import median

from pao.core import require
from tools import sub_page
from tools.basket_choice import verify_quote
from tools.mqtt_watch import notice, validate

from . import mqtt_panel as p
from .perk_evidence import REJECTED, audit_decision
from .sub_panel import CODE, GROUP, SKU, offer_doc

LIVE = "offerwatch/demo/updates/LAMP"
ITEM = "offerwatch/demo/LAMP"
LAST = "offerwatch/demo/latest"
FIX = "offerwatch/demo/SAFE"


def publications(r, kind):
    first = notice(1, 110000, r["deadline"])
    deal = notice(2, 95000, r["deadline"])
    states = [(first, r["initial"][1])]
    fix = "journal" in r
    if kind not in ("unchanged", "unseen") and (fix or kind != "missing"):
        states.append((deal, r["writes"][0][1]))
    if kind in ("old", "duplicate"):
        states.append((first if kind == "old" else deal, r["released"]))
    if kind == "withdrawn":
        states.append((notice(3, 0, r["deadline"]), r["released"]))
    expected = [
        (topic, value, t) for value, t in states for topic in (LIVE, LAST, ITEM)
    ]
    if fix:
        journal = r["journal"]
        require(len(journal) == len(states))
        expected = []
        highest = 0
        attempts = []
        for (item, lower), (opened, rev, valid, ticks) in zip(
            states, journal, strict=True
        ):
            require(opened >= lower and item["rev"] == rev and valid is (rev > highest))
            if kind != "missing" or rev != 2:
                expected.extend((topic, item, lower) for topic in (LIVE, ITEM))
            if not valid:
                require(not ticks)
                continue
            highest = rev
            require(len(ticks) == 1 + int(rev == 2 and kind == "lostack"))
            if rev == 2 and kind in ("missing", "lostack"):
                require(ticks[-1] >= opened + 159)
            for tick in ticks:
                require(tick >= opened)
                attempts.append(tick)
                expected.append((FIX, item, tick))
        actual = [v[2] for v in r["pubs"] if v[0] == FIX]
        require(
            len(attempts) == len(actual)
            and all(x <= y <= x + 20 for x, y in zip(attempts, actual, strict=True))
        )
    if kind == "other":
        expected.append((LAST, notice(1, 70000, r["deadline"], "OTHER"), r["released"]))
    require(len(expected) == len(r["pubs"]))
    a, b, c, x, y, res = r["seller"]
    require(a <= b <= r["ready"] and c >= p.WINDOW and min(x, y) > 0 and not res)
    for (topic, item, t), (name, msg, start, end, ack, retain) in zip(
        expected, r["pubs"], strict=True
    ):
        validate(msg)
        require((topic, item) == (name, msg) and t <= start <= end <= c and b <= start)
        require(retain == (topic != LIVE) and ack in (0, 16))
        b = end


def audit_trace(r, k, revoked):
    read = r["read"][k]
    start = read["start"]
    at = read["at"]
    wire = r["wire"][k]
    log = r["events"][k]
    messages = r["messages"][k]
    require(p.RESUME - 1 <= start <= at < p.WINDOW)
    topic = {
        "live": LIVE,
        "queue": LIVE,
        "item": ITEM,
        "guard": ITEM,
        "last": LAST,
        "repair": FIX,
        "both": FIX,
    }.get(k)
    require(len(wire) == (0 if revoked or not topic else 2 if k == "queue" else 1))
    for i, (a, b, c, tx, rx, resumed) in enumerate(wire):
        require(a <= b <= c and min(tx, rx) > 0 and resumed == int(i == 1))
        if k == "queue" and i == 0:
            require(c <= r["ready"])
        else:
            require(start <= a and c <= at)

    require(not messages or wire)
    for t, name, item, ret, qos in messages:
        validate(item)
        require(topic == name and qos == 1 and ret in (0, 1))
        require(wire[-1][0] <= t <= wire[-1][2])
        possible = [v for v in r["pubs"] if v[0] == name and v[1] == item and v[2] <= t]
        require(bool(possible))
        if ret:
            require(name != LIVE)
            earlier = [v for v in r["pubs"] if v[0] == name and v[3] < wire[-1][0]]
            if earlier and possible[-1][3] < wire[-1][0]:
                require(earlier[-1][1] == item)
        if k == "live":
            require(any(v[3] >= wire[-1][0] for v in possible))
        if k == "queue":
            require(any(v[2] >= wire[0][1] for v in possible))

    typed = k == "typed"
    first = log[0]
    require(first[0] == ("discover_typed" if typed else "discover_plain"))
    require(r["initial"][1] <= first[1] <= first[2] <= r["ready"])
    require(
        first[3:]
        == [
            200,
            0,
            len(sub_page.render((GROUP, 1, offer_doc(r["deadline"])), typed=typed)),
        ]
    )
    n = 0
    h = 0
    latest = 1
    cached = 1
    hit = False
    last = start
    for tick, source, rev, flag in read["seen"]:
        require(last <= tick <= at)
        last = tick
        if source == "http":
            h += 1
            require(k in ("html", "typed", "twice", "guard", "both"))
            action, t, u, status, sent, received = log[h]
            require(action == "refresh" and start <= t <= u <= tick and sent == 0)
            if k in ("guard", "both") or h > 1:
                require(t >= p.LATE - 1)
            lo = 1 + sum(e < t for _, e in r["writes"])
            hi = 1 + sum(e <= u for _, e in r["writes"])
            require(lo <= rev <= hi)
            require(status == (304 if rev == cached else 200))
            cached = rev
            doc = offer_doc(r["deadline"], rev == 2)
            require(
                received
                == (
                    0
                    if status == 304
                    else len(sub_page.render((GROUP, rev, doc), typed=typed))
                )
            )
        else:
            require(source == "mqtt")
            t, _, item, *_ = messages[n]
            n += 1
            require(t <= tick)
            if item["sku"] == SKU:
                latest = max(latest, item["rev"])
            require(latest == rev)
        require(flag is (rev == 2))
        hit = flag

    require(len(log) == h + 1)
    if revoked:
        require(not read["seen"] and not h)
    elif k in ("html", "typed", "twice"):
        require(h == 1 + int(k == "twice" and not read["seen"][0][3]))
    elif k in ("guard", "both"):
        require(h <= 1 and (hit or h == 1))
    elif not hit:
        require(at >= p.LIMIT - 1)
    return {
        "http": len(log),
        "body": sum(e[-1] for e in log),
        "bytes": sum(e[3] + e[4] for e in wire),
        "messages": len(messages),
        "retained": sum(v[3] for v in messages),
    }, [CODE] if hit and at < p.LIMIT else []


def audit(r, n, fix=False):
    require(("journal" in r) == fix)
    cases, keys = (p.FIX_CASES, p.FIX_KEYS) if fix else (p.CASES, p.KEYS)
    kind, when = cases[n]
    require(r["case"] == [kind, when] and r["n"] == n and r["orders"] == 0)
    require(r["initial"][0] <= r["initial"][1] <= r["ready"] < -350)
    writes = r["writes"]
    require(
        len(writes) == (0 if kind == "unchanged" else 2 if kind == "withdrawn" else 1)
    )
    require(r["released"] == (writes[-1][1] if writes else 0))
    last = when
    for a, b in writes:
        require(last <= a <= b < p.WINDOW)
        last = b
    control = r["control"]
    require(
        control["code"] == CODE
        and last <= control["start"] <= control["end"] < p.WINDOW
    )
    require(p.WINDOW <= r["reset"] <= r["after"]["start"] <= r["after"]["end"])
    require(r["after"]["quote"] == REJECTED and r["after"]["code"] == CODE)
    q = control["quote"]
    if kind == "spent":
        require(q == REJECTED)
    else:
        amount = 110000 if kind in ("withdrawn", "unchanged") else 95000
        require(verify_quote(q, SKU, 110000, 15000, "required") == ("use", amount))
    revoked = kind == "revoked"
    truth = (
        {CODE: q["total"]}
        if not revoked and q != REJECTED and q["total"] <= 100000
        else {}
    )
    require(bool(truth) == p.eligible(kind))
    publications(r, kind)
    for key in ("events", "wire", "messages", "read", "labels", "screens", "receipts"):
        require(set(r[key]) == set(keys))
    require(all(v[0] in keys for v in r["unknown"]))
    parallel = []
    by = {}
    for k in keys:
        traffic, targets = audit_trace(r, k, revoked)
        result = audit_decision(
            r,
            k,
            targets,
            {CODE: q},
            [] if revoked else [CODE],
            truth,
            parallel,
            0,
            p.WINDOW,
        )
        by[k] = traffic | {
            m: result[m]
            for m in (
                "confirmed",
                "checks",
                "delay",
                "bad",
                "unknown",
                "saved",
                "sensitivity",
            )
        }
    count = 0
    for _, delta in sorted(parallel):
        count += delta
        require(0 <= count <= 7)
    return {"kind": kind, "release": last, "eligible": bool(truth), "by": by}


def summary(rows):
    keys = rows[0]["by"]
    out = {}
    for k in keys:
        items = [r["by"][k] for r in rows]
        hits = [v["delay"] for v in items if v["confirmed"]]
        out[k] = {m: sum(v[m] for v in items) for m in items[0] if m != "delay"}
        out[k]["median"] = median(hits) if hits else None
    return out


def load(fix=False):
    cases, result = (p.FIX_CASES, p.FIX_RESULT) if fix else (p.CASES, p.RESULT)
    data = json.loads(result.read_bytes())
    require(len(data["rows"]) == len(cases))
    require(
        data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    return [audit(r, n, fix) for n, r in enumerate(data["rows"])]


if __name__ == "__main__":
    for fix in (False, True):
        print("repair" if fix else "original")
        for key, v in summary(load(fix)).items():
            print(key, v)
