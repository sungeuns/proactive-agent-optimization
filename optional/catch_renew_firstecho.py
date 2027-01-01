"""Recompute publication truth, both public representations and every private call offline."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstecho_capture as cap
from . import catch_renew_firstwindow as base

live = cap.live
need, app, public = live.need, live.app, live.public
MODES = live.echo.MODES
OUT = cap.ROOT / "results/catch-renew-firstecho.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "c6264297e303d4ed533bdeecd2e9abd839a22b1db332850305192989769c2d94"


def sizes(result, style, match):
    body = len(result["body"].encode())
    incoming = len(f"GET /{style} HTTP/1.0\r\nHost: offerwatch.invalid\r\n")
    incoming += len(f"If-None-Match: {match}\r\n") if match else 0
    status = "200 OK" if body else "304 Not Modified"
    lines = f"HTTP/1.0 {status}\r\nETag: {result['etag']}\r\nCache-Control: no-cache\r\nContent-Type: {result['media']}; charset=utf-8\r\n"
    if body:
        lines += f"Content-Length: {body}\r\n"
    return {"sent": incoming + 2, "received": len(lines) + 2 + body, "body": body}


def publication(x, pair, past, t, ttl):
    t = base.publication(x, pair, past, t, ttl)
    hint = public.signal.publish({"sku": "INBOX-0", "currency": "KRW", "rows": past})
    need(t <= x["published"] < past[-1][4] * 1000 and hint == x["hint"])
    return x["published"]


def metrics():
    return Counter(
        watches=0,
        eligible=0,
        first=0,
        later=0,
        miss=0,
        false=0,
        publicReads=0,
        notModified=0,
        publicBytes=0,
        bodyBytes=0,
        attempts=0,
        privateGET=0,
        privateBytes=0,
        after=0,
        failed=0,
        retry304=0,
        restored=0,
        processes=0,
    )


def audit(shop, zone):
    need(
        shop["versions"]["timezone"] == zone
        and shop["versions"]["woocommerce"] == "11.4.1"
        and shop["orders"] == 0
    )
    by = {m: metrics() for m in MODES}
    data = {}
    past = []
    t = publication(shop["anchor"], live.lab.HIGH, past, 0, 300)
    for i, (r, (name, hidden, final)) in enumerate(
        zip(shop["runs"], live.cases(zone), strict=True)
    ):
        need(name == r["case"])
        t = publication(r["initial"], live.lab.LOW, past, t, 300)
        enrollment = r["enroll"]
        q = base.read(enrollment, past, 0, t, i == 0)
        t = enrollment["end"]
        w = r["watch"]
        need(
            w
            == {
                "sku": "INBOX-0",
                "shop": "trial",
                "enabled": True,
                "limit": 100000,
                "until": w["until"],
            }
            and w["until"] * 1000 > r["done"]
        )
        prior = past[-1]
        amounts = [
            x["truth"][5][0][3] for x in [r["initial"], *r["missed"], r["final"]]
        ]
        eligible = name != "withdrawn" and amounts[-1] <= w["limit"] < max(amounts[:-1])
        scene = data[name] = {"opportunity": eligible, "cards": {}}
        for v in by.values():
            v["watches"] += 1
            v["eligible"] += int(eligible)
        seen = {m: None for m in MODES}
        done = set()
        last = prior[0]

        def stage(
            key,
            now,
            name=name,
            r=r,
            scene=scene,
            seen=seen,
            done=done,
            w=w,
            q=q,
            eligible=eligible,
            prior=prior,
        ):
            nonlocal last
            rows = r[key]
            modes = list(live.order(zone))
            if key in ("above", "start", "return", "retry") and (
                name != "notified" or key != "return"
            ):
                modes.remove("event")
            need(list(rows) == modes)
            head = past[-1]
            for m, item in rows.items():
                need(now <= item["begin"] <= item["end"])
                now = item["begin"]
                counts = by[m]
                counts["processes"] += 1
                code = 0
                calls = iter(item["calls"])

                def take(kind, left, calls=calls):
                    c = next(calls)
                    need(c["op"] == kind and left <= c["begin"] <= c["end"])
                    return c, c["end"]

                if key == "open":
                    result = app.review(w, None, q, now)
                elif key == "cancel":
                    result = {"action": "cancelled"}
                elif name == "withdrawn" and key != "start" or m in done:
                    result = {"action": "inactive"}
                elif key == "status":
                    result = {"action": "watching", "pending": False}
                elif key == "retry" and name == "lostAck" and m in scene["cards"]:
                    rec, now = take("lookup", now)
                    card = scene["cards"][m]
                    need(
                        rec["found"]
                        == {
                            "seq": card["seq"],
                            "total": card["total"],
                            "shown_ms": card["time"],
                        }
                    )
                    result = rec["found"] | {"action": "done"}
                    counts["restored"] += 1
                    done.add(m)
                else:
                    active = now < head[4] * 1000
                    changed = (
                        eligible and key in ("return", "retry") and name != "expired"
                    )
                    expected = changed and (m != "price" or name == "seenHigh")
                    if m != "direct":
                        c, now = take("public", now)
                        style = "json" if m == "event" else m
                        hint = public.signal.publish(
                            {"sku": "INBOX-0", "currency": "KRW", "rows": past}
                        )
                        match = seen[m]
                        msg = public.response(hint, style, match)
                        need(
                            c["style"] == style
                            and c["match"] == match
                            and c["status"] == msg["status"]
                            and c["etag"] == msg["etag"]
                            and c["sizes"] == sizes(msg, style, match)
                        )
                        seen[m] = msg["etag"]
                        counts.update(
                            publicReads=1,
                            publicBytes=c["sizes"]["sent"] + c["sizes"]["received"],
                            bodyBytes=c["sizes"]["body"],
                            notModified=int(c["status"] == 304),
                        )
                        if msg["status"] == 304 and expected:
                            counts["retry304"] += 1
                    result = {"action": "quiet" if active else "expired"}
                    if m == "direct" or expected:
                        c, now = take("cart", now)
                        header = {app.HEADER: str(last)} if m == "direct" else {}
                        need(c["headers"] == header)
                        counts.update(attempts=1, after=int(bool(header)))
                        if name == "failedRead" and key == "return":
                            need(c["unavailable"] is True and "cart" not in c)
                            counts["failed"] += 1
                            result = {"action": "hold"}
                            code = 1
                        else:
                            f = c["cart"]
                            need(c["begin"] <= f["start"] <= f["end"] <= now)
                            counts.update(privateGET=1, privateBytes=f["raw"][4])
                            if active:
                                quote = base.read(
                                    f, past, last if header else 0, c["begin"]
                                )
                                if m == "direct" and not expected:
                                    last = head[0]
                            else:
                                need(
                                    name == "expired"
                                    and f["quote"] is None
                                    and f["start"] >= head[-1] * 1000
                                )
                                base.cart(
                                    f["raw"],
                                    head[2:4],
                                    base.reply(past, last),
                                    f["start"],
                                    f["end"],
                                )
                                result = {"action": "hold"}
                                code = 1
                            if expected:
                                view, now = take("show", now)
                                d = view["candidate"]
                                total = sum(head[2:4])
                                stop = min(
                                    head[4] * 1000,
                                    quote["checked_ms"] + app.base.MAX_AGE,
                                    w["until"] * 1000,
                                )
                                need(
                                    d
                                    == {
                                        "start": d["start"],
                                        "seq": head[0],
                                        "sku": "INBOX-0",
                                        "total": total,
                                        "before_ms": stop,
                                    }
                                    and c["end"] <= d["start"] <= view["begin"]
                                )
                                at = base.draw(
                                    view["screen"], m, total, view["begin"], stop
                                )
                                need(m not in scene["cards"] and at <= now)
                                slot = (
                                    "first"
                                    if at < r["final"]["row"][-1] * 1000
                                    else "later"
                                )
                                need(slot == "first" or name == "later")
                                scene["cards"][m] = {
                                    "seq": head[0],
                                    "slot": slot,
                                    "time": at,
                                    "total": total,
                                    "margin": head[-1] * 1000 - at,
                                }
                                counts[slot if eligible else "false"] += 1
                                if name == "lostAck":
                                    result = {"action": "interrupted"}
                                    code = -9
                                else:
                                    done.add(m)
                                    result = {
                                        "action": "done",
                                        "seq": head[0],
                                        "total": total,
                                        "shown_ms": at,
                                    }
                need(next(calls, None) is None and now <= item["end"])
                need(result == item["result"] and code == item["exit"])
                now = item["end"]
            return now

        t = stage("open", t)
        t = stage("start", t)
        if name == "withdrawn":
            t = stage("cancel", t)
        for x, pair in zip(r["missed"], hidden, strict=True):
            t = publication(x, pair, past, t, 120)
        if name == "seenHigh":
            t = stage("above", t)
        t = publication(
            r["final"], final, past, t, 2 if name in ("expired", "later") else 5
        )
        stop = past[-1][-1] * 1000
        if name in ("expired", "later"):
            t = stop
        if name == "later":
            t = publication(r["reset"], live.lab.HIGH, past, t, 120)
            t = publication(r["second"], live.lab.LOW, past, t, 5)
            stop = past[-1][-1] * 1000
        t = stage("return", t)
        if name in ("lostAck", "lastLost", "quiet", "failedRead"):
            t = stage("retry", t)
        t = stage("status", t)
        need(t <= r["done"] and (name == "expired" or r["done"] < stop))
        t = publication(r["closed"], live.lab.HIGH, past, max(stop, r["done"]), 120)
        need(done == set(scene["cards"]))
        for m in MODES:
            by[m]["miss"] += int(eligible and m not in done)
    return {"counts": by, "scenes": data, "publications": len(past)}


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"])
    report = {
        zone: audit(store, zone)
        for zone, store in zip(("UTC", "Asia/Seoul"), data["stores"], strict=True)
    }
    total = {m: metrics() for m in MODES}
    for store in report.values():
        for m, c in store["counts"].items():
            total[m].update(c)
    return {"pin": PIN, "browser": data["browser"], "total": total, "stores": report}


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=app.base.unique)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
