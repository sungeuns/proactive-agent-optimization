"""Verify every publication, independent witness cart, restart, displayed amount and close."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstagain_capture as cap

live = cap.live
app, reader, need = live.app, live.reader, live.need
OUT = cap.ROOT / "results/catch-renew-firstagain.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "f7d0fad2704271c552c9614f1dc8cdc3427572b8fabed007c33b58423361c9be"


def cart(raw, pair, doc, left, right, fresh=False):
    slot, begin, end, status, size, lines, extension = raw
    need(
        left // 1000 <= begin <= end <= right // 1000 and slot == 0 and 0 < size < 65536
    )
    need(status == ([200, 200, 201] if fresh else [200]))
    need(lines == [[pair[0], 0, pair[1], sum(pair), []]] and extension == doc)
    return lines[0][3]


def publication(state, pair, trail, cursor, ttl=None, keep=None):
    doc = state["doc"]
    at, saved, tested = state["begin"], state["saved"], state["tested"]
    need(cursor <= at <= saved <= tested)
    if "changed" in state:
        need(at <= state["changed"] <= saved)
    row = doc["rows"][-1]
    need(row[0] == len(trail) + 1 and at // 1000 <= row[1] <= saved // 1000)
    need(row[2:4] == list(pair) and (ttl is None or row[4] - row[1] in (ttl - 1, ttl)))
    need(tested < row[4] * 1000)
    trail.append(row)
    retained = trail[-8:] if keep is None else keep(trail)
    need(doc == {"sku": "INBOX-0", "currency": "KRW", "rows": retained})
    cart(state["truth"], pair, doc, saved, tested, True)
    return tested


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
    return Counter(eligible=0, shown=0, misfires=0, late=0, views=0, body=0)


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
    cursor = 0
    for i, (r, (name, initial, hidden, final)) in enumerate(
        zip(shop["runs"], live.scenarios(zone), strict=True)
    ):
        need(r["case"] == name)
        cursor = publication(r["initial"], initial, past, cursor, 120)
        en = r["enroll"]
        need(cursor <= en["start"])
        cart(en["raw"], initial, r["initial"]["doc"], en["start"], en["end"], i == 0)
        prior = past[-1]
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
        )
        need(watch["until"] * 1000 > r["done"])
        cursor = call(
            r["register"],
            en["end"],
            app.evaluate(
                watch, None, reader.terms(en["raw"], en["end"]), r["register"]["start"]
            ),
        )
        if name == "withdrawn":
            cursor = call(r["cancel"], cursor, {"action": "cancelled"})
        for change, pair in zip(r["missed"], hidden, strict=True):
            cursor = publication(change, pair, past, cursor, 120)
        cursor = publication(r["final"], final, past, cursor, 3)
        stop = past[-1][4] * 1000
        need(cursor < stop <= r["restoring"] <= r["done"])
        cart(r["closed"], live.HIGH, [], r["restoring"], r["done"], True)
        expected = (
            name != "withdrawn"
            and sum(final) <= watch["limit"]
            and max(map(sum, [initial, *hidden])) > watch["limit"]
        )
        events = scenes[name] = {"opportunity": expected, "display": []}
        for counts in by.values():
            counts["eligible"] += int(expected)
        if name in ("late", "withdrawn"):
            need(not set(r).intersection({"fetch", "decisions", "ack", "resume"}))
            if name == "late":
                cart(r["after"], live.HIGH, [], r["restoring"], r["done"])
                attempts += 1
                body += r["after"][4]
            else:
                need(
                    call(r["again"], r["restoring"], {"action": "inactive"})
                    <= r["done"]
                    and "after" not in r
                )
            cursor = r["done"]
            continue
        rr = r["fetch"]
        need(cursor <= rr["start"] <= rr["end"] < stop)
        cart(rr["raw"], final, r["final"]["doc"], rr["start"], rr["end"])
        attempts += 1
        body += rr["raw"][4]
        q = reader.terms(rr["raw"], rr["end"])
        answer = app.evaluate(watch, prior, q, r["resume"]["start"])
        cursor = call(r["resume"], rr["end"], answer)
        events["decision"] = answer["action"]
        methods = list(reader.MODES)
        if zone != "UTC":
            methods.reverse()
        need(list(r["decisions"]) == methods)
        need(("ack" in r) == (answer["action"] == "candidate"))
        for m, d in r["decisions"].items():
            need(cursor <= d["at"])
            cursor = d["at"]
            enabled, size = reader.masked(m, prior, watch, q, cursor)
            need(d["candidate"] == enabled == ("screen" in d) and d["bytes"] == size)
            c = by[m]
            c["views"] += 1
            c["body"] += size
            if not enabled:
                continue
            shown = cursor = draw(
                d["screen"], m, sum(final), cursor, min(stop, rr["end"] + app.MAX_AGE)
            )
            events["display"].append(m)
            c["shown" if expected else "misfires"] += 1
            if m == "json":
                need(enabled == (answer["action"] == "candidate"))
                margins.append(stop - shown)
                delays.append(shown - rr["start"])
                cursor = call(
                    r["ack"], cursor, {"action": "recorded", "seq": past[-1][0]}
                )
        need(
            ("json" in events["display"])
            == ("html" in events["display"])
            == ("sum" in events["display"])
        )
        replay = app.evaluate(watch, past[-1], q, r["again"]["start"])
        need(replay["action"] == "seen" and call(r["again"], cursor, replay) < stop)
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
    return json.loads(raw, object_pairs_hook=app.unique)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
