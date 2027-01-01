"""Verify two separate guest carts, unfiltered observations and the exact wake path."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstwindow as full
from . import catch_renew_firstwindow_drop_capture as cap

live = cap.live
need, app = live.need, live.app
OUT = cap.ROOT / "results/catch-renew-firstwindow-drop.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "b758de9b3ef5e5f982f62269d96e480226012ec67421a348408ab4f386ac5e1d"


def size(data):
    return len(json.dumps(data, separators=(",", ":")).encode())


def audit(shop, zone, n):
    need(
        shop["versions"]["timezone"] == zone
        and shop["versions"]["woocommerce"] == "11.4.1"
        and shop["orders"] == 0
    )
    need(n == shop["steps"] == live.LENGTHS[zone])
    past = []
    cursor = full.publication(shop["initial"], live.lab.LOW, past, 0, 300)
    w = shop["watch"]
    need(
        w
        == {
            "shop": "trial",
            "sku": "INBOX-0",
            "limit": 100000,
            "until": w["until"],
            "enabled": True,
        }
    )
    for m in ["current", "json"]:
        first = shop[m]["first"]
        q = full.read(first, past, 0, cursor, True)
        cursor = full.call(
            shop[m]["register"],
            first["end"],
            app.review(w, None, q, shop[m]["register"]["start"]),
        )
    c = Counter()
    safe = {}
    for i, (r, pair) in enumerate(zip(shop["runs"], live.path(n)[1:], strict=True), 1):
        before = sum(past[-1][2:4])
        cursor = full.publication(
            r["publication"], pair, past, cursor, 5 if i == n else 300
        )
        total = r["publication"]["truth"][5][0][3]
        lowered = before > total
        expected = total <= w["limit"] < before
        need(("note" in r) == ("plan" in r) == lowered and expected == (i == n))
        if lowered:
            msg = r["note"]
            need(
                msg
                == live.drop.publish(
                    {"sku": "INBOX-0", "currency": "KRW", "rows": past[-2:]}
                )
            )
            live.drop.validate(msg)
            need(msg["totals"] == [before, total])
            cursor = full.call(
                r["plan"],
                cursor,
                {"action": "check", "headers": {}} if expected else {"action": "quiet"},
            )
            c.update(signals=1, signalBytes=size(msg), amountBytes=size(msg["totals"]))
        modes = ["current", "json"] if expected else ["current"]
        if zone != "UTC":
            modes.reverse()
        need([k for k in r if k in {"json", "current"}] == modes)
        for m in modes:
            v = r[m]
            f = v["fetch"]
            q = full.read(f, past, 0, cursor)
            t = f["end"]
            stop = min(
                q["checked_ms"] + app.base.MAX_AGE,
                past[-1][-1] * 1000,
                w["until"] * 1000,
            )
            c[m + "Checks"] += 1
            c[m + "Bytes"] += f["raw"][4]
            decision = {"action": "observe"}
            if expected:
                decision = {
                    "action": "candidate",
                    "seq": past[-1][0],
                    "sku": "INBOX-0",
                    "total": total,
                    "before_ms": stop,
                }
            cursor = full.call(v["decision"], t, decision)
            need(cursor < stop and ("card" in v) == expected)
            if expected:
                cursor = full.draw(v["card"], m, total, cursor, stop)
                safe[m] = {
                    "shownAfterSaveMs": cursor - r["publication"]["saved"],
                    "marginMs": past[-1][-1] * 1000 - cursor,
                }
                cursor = full.call(
                    v["ack"], cursor, {"action": "recorded", "seq": past[-1][0]}
                )
                cursor = full.call(v["stop"], cursor, {"action": "cancelled"})
                cursor = full.call(v["again"], cursor, {"action": "inactive"})
                c[m + "Shown"] += 1
        need(cursor < w["until"] * 1000)
    return {"counts": c, "times": safe}


def summarize(data):
    need(cap.sources() == data["sources"] and data["browser"])
    ref = json.loads(
        (OUT.parent / "catch-renew-firstwindow-history-delay.json").read_bytes()
    )
    stores = {
        z: audit(s, z, max(4, ref["panels"][year]["hoursQ1MedianQ3"][1]))
        for s, z, year in zip(
            data["stores"], ("UTC", "Asia/Seoul"), ("2014", "2015"), strict=True
        )
    }
    total = sum((s["counts"] for s in stores.values()), Counter())
    return {"pin": PIN, "total": total, "stores": stores, "browser": data["browser"]}


def frozen():
    data = RAW.read_bytes()
    need(sha256(data).hexdigest() == PIN)
    return json.loads(data, object_pairs_hook=app.base.unique)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
