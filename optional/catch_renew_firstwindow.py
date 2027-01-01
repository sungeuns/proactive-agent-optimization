"""Verify every publication, independent witness cart, restart, displayed amount and close."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstwindow_capture as cap

live = cap.live
app, reader, need = live.app, live.reader, live.need
OUT = cap.ROOT / "results/catch-renew-firstwindow.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "646df2137fc815d0a2938eadf1485dea2b5218575beedb93e376717171ad21a8"


def cart(raw, pair, doc, left, right, fresh=False):
    slot, begin, end, status, size, lines, extension = raw
    need(
        left // 1000 <= begin <= end <= right // 1000 and slot == 0 and 0 < size < 65536
    )
    need(status == ([200, 200, 201] if fresh else [200]))
    need(lines == [[pair[0], 0, pair[1], sum(pair), []]] and extension == doc)
    return lines[0][3]


def publication(state, pair, trail, cursor, ttl):
    row = state["row"]
    at, saved, tested = state["begin"], state["saved"], state["tested"]
    need(cursor <= at <= saved <= tested < row[4] * 1000)
    need(row[0] == len(trail) + 1 and at // 1000 <= row[1] <= saved // 1000)
    need(row[2:4] == list(pair) and row[4] - row[1] in (ttl, ttl - 1))
    trail.append(row)
    cart(state["truth"], pair, reply(trail, 0), saved, tested, True)
    return tested


def reply(past, s):
    return app.summarize({"sku": "INBOX-0", "currency": "KRW", "rows": past}, s)


def read(rec, past, s, cursor, prime=False):
    start, end = rec["start"], rec["end"]
    need(cursor <= start <= end < past[-1][4] * 1000)
    pair = past[-1][2:4]
    doc = reply(past, s)
    cart(rec["raw"], pair, doc, start, end, prime)
    expected = {
        "shop": "trial",
        "sku": "INBOX-0",
        "stock": True,
        "price": pair[0],
        "fee": pair[1],
        "quantity": 1,
        "total": sum(pair),
        "currency": "KRW",
        "errors": [],
        "checked_ms": end,
        "extensions": {app.EXT: doc},
    }
    need(rec["quote"] == expected)
    return expected


def draw(data, mode, total, after, before):
    need(data["nodes"] == 1 and data["reused"] is False and data["key"] == "0")
    need(data["text"] == f"{mode} · INBOX-0 · {total:,}원")
    t = data["shown"]
    need(after <= data["append"] <= t < before)
    return t


def call(proc, cursor, expected):
    need(cursor <= proc["start"] <= proc["finish"] and proc["value"] == expected)
    return proc["finish"]


def stats():
    return Counter(eligible=0, shown=0, misfires=0, views=0, body=0, gzip=0)


def audit(shop, zone):
    v = shop["versions"]
    need(
        v["timezone"] == zone
        and v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
    )
    need(shop["orders"] == 0 and len(shop["seed"]["ids"]) == 1)
    past = []
    by = {m: stats() for m in reader.MODES}
    scenes = {}
    delays = []
    margins = []
    attempts = body = 0
    cursor = publication(shop["anchor"], live.HIGH, past, 0, 120)
    for i, (r, (name, initial, hidden, final)) in enumerate(
        zip(shop["runs"], live.scenarios(zone), strict=True)
    ):
        need(r["case"] == name)
        cursor = publication(r["initial"], initial, past, cursor, 120)
        en = r["enroll"]
        first = read(en, past, 0, cursor, i == 0)
        prior = past[-1]
        n = prior[0]
        watch = r["watch"]
        need(
            watch
            == {
                "shop": "trial",
                "sku": "INBOX-0",
                "enabled": True,
                "limit": 100000,
                "until": watch["until"],
            }
            and r["done"] < watch["until"] * 1000
        )
        cursor = call(
            r["register"],
            en["end"],
            app.review(watch, None, first, r["register"]["start"]),
        )
        if name == "withdrawn":
            cursor = call(r["cancel"], cursor, {"action": "cancelled"})
        for change, pair in zip(r["missed"], hidden, strict=True):
            cursor = publication(change, pair, past, cursor, 120)
        cursor = publication(r["final"], final, past, cursor, 3)
        stop = past[-1][4] * 1000
        need(cursor < stop <= r["restoring"] <= r["done"])
        amounts = [
            x["truth"][5][0][3] for x in (r["initial"], *r["missed"], r["final"])
        ]
        expected = name != "withdrawn" and amounts[-1] <= 100000 < max(amounts[:-1])
        events = scenes[name] = {"opportunity": expected, "display": []}
        for counts in by.values():
            counts["eligible"] += int(expected)
        if name == "late":
            cursor = publication(r["closed"], live.HIGH, past, r["restoring"], 120)
        if name == "withdrawn":
            need(
                not set(r).intersection(
                    {"fetch", "decisions", "resume", "ack", "again", "replay"}
                )
            )
            cursor = call(r["next"], cursor, {"action": "inactive"})
        else:

            def req(i):
                return {"action": "check", "headers": {app.HEADER: str(i)}}

            cursor = call(r["next"], cursor, req(n))
            rr = r["fetch"]
            q = read(rr, past, n, cursor)
            attempts += 1
            body += rr["raw"][4]
            answer = app.review(watch, prior, q, r["resume"]["start"])
            cursor = call(r["resume"], rr["end"], answer)
            events["decision"] = answer["action"]
            methods = list(reader.MODES)
            if zone != "UTC":
                methods.reverse()
            need(list(r["decisions"]) == methods)
            need(
                ("ack" in r)
                == (answer["action"] == "candidate")
                == (expected and name != "late")
            )
            for m, d in r["decisions"].items():
                need(cursor <= d["at"])
                cursor = d["at"]
                need(
                    reader.masked(m, past, prior, watch, q, cursor)
                    == {k: v for k, v in d.items() if k != "screen"}
                )
                need(d["candidate"] == ("screen" in d))
                c = by[m]
                c["views"] += 1
                c["body"] += d["bytes"]
                c["gzip"] += d["gzip"]
                if not d["candidate"]:
                    continue
                shown = cursor = draw(
                    d["screen"],
                    m,
                    amounts[-1],
                    cursor,
                    min(stop, rr["end"] + app.base.MAX_AGE),
                )
                events["display"].append(m)
                c["shown" if expected else "misfires"] += 1
                if m == "json":
                    margins.append(stop - shown)
                    delays.append(shown - rr["start"])
                    cursor = call(
                        r["ack"], cursor, {"action": "recorded", "seq": past[-1][0]}
                    )
            need(
                ("json" in events["display"])
                == ("html" in events["display"])
                == ("all" in events["display"])
                == ("ack" in r)
            )
            cursor = call(r["again"], cursor, req(past[-1][0]))
            cursor = call(r["replay"], cursor, {"action": "hold"})
            need(cursor < min(past[-1][4] * 1000, rr["end"] + app.base.MAX_AGE))
        if name != "late":
            need(cursor <= r["restoring"])
            cursor = publication(r["closed"], live.HIGH, past, r["restoring"], 120)
        need(cursor <= r["done"])
        cursor = r["done"]
    return {
        "counts": by,
        "scenes": scenes,
        "publications": len(past),
        "requests": attempts,
        "responseBytes": body,
        "displayMs": delays,
        "remainingMs": margins,
    }


def summarize(data):
    need(cap.sources() == data["sources"] and len(data["stores"]) == 2)
    report = {
        z: audit(s, z)
        for z, s in zip(("UTC", "Asia/Seoul"), data["stores"], strict=True)
    }
    total = {m: stats() for m in reader.MODES}
    for shop in report.values():
        for m, c in shop["counts"].items():
            total[m].update(c)
    return {"pin": PIN, "browser": data["browser"], "total": total, "stores": report}


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=app.base.unique)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
