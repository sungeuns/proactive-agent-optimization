"""Audit real check and fallback paths. Recompute the public view from every full sale."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstwindow as full
from . import catch_renew_firstwindow_signal_capture as cap

live, need = cap.live, cap.need
app, signal = live.app, live.signal
OUT = cap.ROOT / "results/catch-renew-firstwindow-signal.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "ca9cbda8398415f9ea255cfbd7e9238b2645dabf9dd9de44f6ed4cc87325fe70"


def audit(shop, zone):
    need(
        shop["versions"]["timezone"] == zone
        and shop["versions"]["woocommerce"] == "11.4.1"
        and shop["orders"] == 0
    )
    c = Counter()
    events = {}
    rows = []
    t = 0
    for i, (r, (name, middle, final)) in enumerate(
        zip(shop["runs"], live.scenarios(zone), strict=True)
    ):
        need(r["case"] == name)
        t = full.publication(r["anchor"], live.lab.HIGH, rows, t, 120)
        t = full.publication(r["initial"], live.lab.LOW, rows, t, 120)
        first = full.read(r["enroll"], rows, 0, t, i == 0)
        prev = rows[-1]
        w = r["watch"]
        need(
            w
            == {
                "shop": "trial",
                "sku": "INBOX-0",
                "limit": 100000,
                "enabled": True,
                "until": w["until"],
            }
            and w["until"] * 1000 > r["done"]
        )
        t = full.call(
            r["register"],
            r["enroll"]["end"],
            app.review(w, None, first, r["register"]["start"]),
        )
        for change, pair in zip(r["missed"], middle, strict=True):
            t = full.publication(change, pair, rows, t, 120)
        t = full.publication(r["final"], final, rows, t, 120)
        hint = r["hint"]
        need(
            hint == signal.publish({"sku": "INBOX-0", "currency": "KRW", "rows": rows})
        )
        c["trials"] += 1
        c["hintBytes"] += len(json.dumps(hint, separators=(",", ":")).encode())
        if name == "cancel":
            t = full.call(r["cancel"], t, {"action": "cancelled"})
            plan = {"action": "inactive"}
        else:
            plan = signal.decide(w, prev, hint, r["default"]["start"])
        t = full.call(r["default"], t, plan)
        events[name] = [plan["action"]]
        need("headers" not in plan or plan["headers"] == {})
        need(
            ("consent" in r)
            == (plan["action"] == "ask_permission")
            == (name in ("hidden", "twin"))
        )
        after = 0
        if "consent" in r:
            c["consents"] += 1
            after = prev[0]
            plan = signal.decide(w, prev, hint, r["consent"]["start"], True)
            need(plan == {"action": "check", "headers": {app.HEADER: str(after)}})
            t = full.call(r["consent"], t, plan)
        need(("fetch" in r) == ("decision" in r) == (plan["action"] == "check"))
        if name == "moved":
            t = full.publication(r["moved"], live.lab.HIGH, rows, t, 120)
        opportunity = (
            max(rec["truth"][5][0][3] for rec in r["missed"])
            > w["limit"]
            >= sum(rows[-1][2:4])
            and name != "cancel"
        )
        c["opportunities"] += opportunity
        if "fetch" in r:
            c["requests"] += 1
            f = r["fetch"]
            q = full.read(f, rows, after, t)
            c["cartBytes"] += f["raw"][4]
            t = f["end"]
            if name == "moved":
                need(q["extensions"][app.EXT]["now"] != hint["now"])
                expected = {"action": "hold"}
            elif opportunity:
                expected = {
                    "action": "candidate",
                    "seq": rows[-1][0],
                    "sku": "INBOX-0",
                    "total": sum(final),
                    "before_ms": min(
                        rows[-1][-1] * 1000, w["until"] * 1000, t + app.base.MAX_AGE
                    ),
                }
            else:
                expected = {"action": "quiet"}
            t = full.call(r["decision"], t, expected)
            events[name].append(expected["action"])
        need(("card" in r) == ("ack" in r) == ("repeat" in r) == opportunity)
        if opportunity:
            t = full.draw(r["card"], "json", sum(final), t, expected["before_ms"])
            t = full.call(r["ack"], t, {"action": "recorded", "seq": rows[-1][0]})
            t = full.call(r["repeat"], t, {"action": "quiet"})
            c["shown"] += 1
            c["shownWithoutCursor"] += not after
        need(t <= r["done"])
        t = r["done"]
    c["publications"] = len(rows)
    return {"counts": c, "events": events}


def summarize(data):
    need(cap.sources() == data["sources"] and data["browser"])
    stores = {
        z: audit(s, z)
        for s, z in zip(data["stores"], ("UTC", "Asia/Seoul"), strict=True)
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
