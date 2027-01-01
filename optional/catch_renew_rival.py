"""Reconstruct price intervals, independent truth from cart pairs and actual visible alerts."""

import base64
import json
import sys
import zlib
from collections import Counter
from datetime import datetime
from itertools import product

from . import catch_renew_crossing_woo as woo
from . import catch_renew_rival_live as live
from . import catch_renew_rival_run as runner
from .catch_renew_dispatch import compact, need, sha, stamps
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "8ce50677f457fb08e6af3d5132de18ca3ad5c13457a7c9e808a03fd4d0d41295",
    "repeat": "3f939e081e3ffd9960f66796901a56673c83309c2c13ec51e06de8c324cb036b",
}
OUT = runner.path("first").with_name("catch-renew-rival.json")
ORDER = [
    "AABB",
    "ABAB",
    "ABBA",
    "BAAB",
    "BABA",
    "BBAA",
    "ABABAABB",
    "BABABBAA",
    "AABBAABB",
    "BBAABBAA",
    "AABBABBA",
    "BBAABAAB",
]
EXTRA = ["off", "mismatch", "fee", "partial", "late"]
ROUTES = list(
    product(("html", "json"), ("current", "peak", "last", "all"), (100000,))
) + [("json", "all", 99000), ("json", "all", 101000)]
N = len(ROUTES)
DEFAULTS = ["OW-A", "OW-B"]


def read(mode):
    raw = runner.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    doc = json.loads(raw)
    same(doc["sources"], runner.sources(), "code changed")
    need(doc["mode"] == mode)
    return doc["data"]


def validate(d):
    env = d["environment"]
    need(env["node"] == "v24.19.0" and env["openclaw"] == "2026.12.12")
    need(
        env["entry"]
        == "0d2bff2ec0e414d52df18854afed746f90259bf6b53c48292b773d2711cba41a"
    )
    need(
        env["owner"]
        == "bd06d0349ae8fc9dc67a9c31fefa6ee1fe6448db8ea7bca58ee36f7074198af7"
    )
    need(len(d["shops"]) == 2 and len(d["sessions"]) == N)
    for shop in d["shops"]:
        woo.validate_install(shop)
    pics = {}
    for label, raw in d["images"].items():
        data = zlib.decompress(base64.b64decode(raw, validate=True))
        need(len(data) == 620 * 170 * 4)
        pics[sha(data)] = label
    same(pics, d["templates"], "wrong pixel signature")
    need(set(pics.values()) == {"blank", "A99000", "B99000", "A100000", "B100000"})
    pids = set()
    for session in d["sessions"]:
        act = session["activity"]
        need(len(act) == 2 + 4 * len(d["events"]))
        stamps(*(x[0] for x in act))
        need(session["start"]["status"] == "ready" and session["start"]["rev"] == 0)
        need(
            act[0][1] == "start"
            and act[1][1:] == ["read", 0, sha(b""), sha(b'{"rev":0}')]
        )
        pids.add(act[0][2])
    need(len(pids) == N)


def quote(j, unit, rev, due):
    return {
        "shop": "AB"[j],
        "sku": DEFAULTS[j],
        "zone": "04524",
        "currency": "KRW",
        "quantity": 1,
        "until": due,
        "rev": rev,
        "status": 201,
        "unit": unit,
        "shipping": 4000,
        "fee": 0,
        "total": unit + 4000,
    }


def cart(row, unit, metrics, earliest):
    stamps(earliest, row["start"], row["end"])
    val = row["data"]
    same(
        val["bill"],
        {"status": 201, "unit": unit, "shipping": 4000, "total": unit + 4000, "fee": 0},
        "wrong store total",
    )
    need(val["arm"] == "one")
    woo.audit_trace(val, [["POST", "lab-quote", 200]], 0, metrics)
    need((row["end"] - row["start"] + 1) * 1000000 >= val["ns"])
    return row["end"]


def reconstruct(e, metrics, base):
    # At each step independently inspect both carts. Start/end samples alone
    # cannot tell whether these sellers had overlapping expensive periods.
    current = base.copy()
    runs = [[], []]
    starts = [e["after"]] * 2
    observations = []
    for j, x in enumerate(e["enrollment"]):
        need(x["sku"] == DEFAULTS[j] and x["price"] == base[j])
        stamps(x["before"], x["after"])
        need(cart(e["opening"][j], base[j], metrics[j], x["after"]) <= e["after"])
    ready = e["after"]
    word = e["case"] if e["case"] in ORDER else "ABAB"
    for key, m in zip(word, e["moves"], strict=True):
        j = "AB".index(key)
        x = m["write"]
        stamps(ready, x["before"], x["after"])
        runs[j].append([starts[j], x["before"], current[j] + 4000])
        starts[j] = x["after"]
        current[j] = 97000 if current[j] != 97000 else base[j]
        need(x["sku"] == DEFAULTS[j] and x["price"] == current[j])
        checked = m["check"]
        need(len(checked) == 2)
        ready = max(
            cart(c, current[k], metrics[k], x["after"]) for k, c in enumerate(checked)
        )
        observations.append(min(c["data"]["bill"]["total"] for c in checked))
        ready = max(ready, x["after"] + 130)
    need(current == base)
    stamps(ready, e["finish"], e["clock"], e["until"] - 2400)
    for j, x in enumerate(e["views"]):
        stamps(ready, x["before"], x["after"], e["finish"])
        need(
            x["sku"] == DEFAULTS[j]
            and x["price"] == base[j]
            and x["until"] == e["until"]
        )
        need(
            x["offer"]["sku"] == DEFAULTS[j]
            and "Current price is: &#8361;" + format(base[j], ",") + "." in x["html"]
        )
        (offer,) = x["offer"]["offers"]
        need(offer["priceCurrency"] == "KRW" and int(offer["price"]) == base[j])
        need(
            int(datetime.fromisoformat(offer["validThrough"]).timestamp() * 1000)
            == e["until"]
        )
        runs[j].append([starts[j], e["finish"], current[j] + 4000])
    return runs, max(observations)


def witness(runs, cap, uncertainty=0, minimum=100):
    # Independent Cartesian reference, here only two shops and strictly separated writes.
    valid = []
    for a, b in product(*runs):
        l = max(a[0], b[0]) + uncertainty
        r = min(a[1], b[1]) - uncertainty
        if a[2] > cap and b[2] > cap and r - l >= minimum:
            valid.append([l, r])
    return min(valid) if valid else None


def pixels(frames, start, deadline, submit, expected):
    need(len(frames) == len(range(start, deadline + 220, 20)))
    seen = unknown = 0
    length = last = 0
    prev = begin = None
    for i, (t, label) in enumerate(frames):
        stamps(start + i * 20, t)
        if prev is not None:
            stamps(prev, t)
            unknown += t - prev > 100
        need(label in ("blank", "unknown", expected))
        if label == expected:
            need(submit is not None and submit <= t < deadline)
            if begin is None:
                begin = t
                seen += 1
            length = max(length, t - begin)
            last = t
        else:
            begin = None
        unknown += label == "unknown"
        prev = t
    cleared = any(last < t < deadline and v == "blank" for t, v in frames)
    if unknown:
        return "unknown"
    if not seen:
        return "empty"
    return "shown" if seen == 1 and length >= 1000 and cleared else "incomplete"


def lane(e, rev, i, runs, maximum, base, trace, quotes, variant=None):
    fmt, policy, cap = (ROUTES if variant is None else variant.LANES)[i]
    case = e["case"]
    trial = case in ORDER
    expected = witness(runs, cap)
    need(bool(expected) == (maximum > cap))
    rhs = (
        witness([xs[-2:-1] for xs in runs], cap)
        if policy == "last"
        else expected
        if policy == "all"
        else None
    )
    if variant is not None:
        clocks = e["anchors"][i]
        quotes = [q | t for q, t in zip(quotes, clocks, strict=True)]
        rhs = variant.check(runs, cap, e["after"], policy, clocks)
    if case == "partial":
        rhs = None
    trigger = bool(rhs) or (policy == "peak" and cap == 100000 and case != "partial")
    target = "AB"[base.index(min(base))]
    correct = bool(expected) and trial
    r = e["reports"][i]
    q = e["responses"][i]
    a = e["requests"][i]
    s, doc, ask, reply = trace
    stamps(
        e["clock"], e["sent"][i], s[0], r["at"], doc[0], r["loaded"], a["asked"], ask[0]
    )
    stamps(
        ask[0],
        min(group[0]["start"] for group in e["work"]),
        q["ts"],
        reply[0],
        r["received"],
        r["done"],
    )
    # The timed client request contains a fixed list, never a cap or verdict.
    same(a, {"rev": rev, "asked": a["asked"], "sku": DEFAULTS}, "ticket changed")
    need(r["rev"] == rev and s[1:] == ["send", rev] and ask[1:] == ["ask", rev])
    page = live.page if variant is None else variant.publication
    body = page(fmt, policy, rev, e["views"], runs, case)["raw"].encode()
    need(r["hash"] == sha(body) and len(body) == r["bytes"])
    need(doc[1:] == ["read", rev, r["hash"], sha(compact({"rev": rev}).encode())])
    same(q["quotes"], quotes, "stale or wrong bill")
    need(
        r["answer"] == sha(compact(q["quotes"]).encode())
        and reply[1:] == ["quote", rev, r["answer"]]
    )
    late = r["received"] + 1400 >= e["until"]
    verdict = (
        "withdrawn"
        if case == "off"
        else "reject"
        if case in ("fee", "mismatch")
        else "silent"
        if not trigger
        else "late"
        if late or r.get("submit", 0) + 1400 >= e["until"]
        else "sent"
    )
    need(r["status"] == verdict)
    if "submit" in r:
        stamps(r["received"], r["submit"], r["done"])
        choice = {
            "status": "candidate",
            "shop": target,
            "total": 99000,
            "until": e["until"],
        }
        if rhs:
            choice["window"] = rhs
        need(trigger and verdict in ("sent", "late"))
        same(r["choice"], choice, "choice changed")
    if verdict == "sent":
        need(r["submit"] + 1400 < e["until"] and r["notice"] > 0)
    else:
        need("notice" not in r)
    state = pixels(
        e["frames"][i],
        e["clock"],
        e["until"],
        r.get("submit") if verdict == "sent" else None,
        target + "99000",
    )
    return {
        "format": fmt,
        "policy": policy,
        "cap": cap,
        "expected": correct,
        "state": state,
        "outcome": verdict,
        "bytes": len(body),
        "replyMs": r["received"] - e["clock"],
        "left": e["until"] - r["received"],
    }


def event(e, idx, repeat, metrics, sessions, variant=None):
    rev = idx + 1
    base = [96000, 95000] if repeat else [95000, 96000]
    for k in ("sent", "responses", "requests", "reports", "frames"):
        need(len(e[k]) == N)
    for k in ("views", "opening", "work", "enrollment"):
        need(len(e[k]) == 2)
    runs, maximum = reconstruct(e, metrics, base)
    order = [(i + rev) % N for i in range(N)]
    if repeat:
        order.reverse()
    same(e["order"], order, "demand order")
    sent = max(a["asked"] for a in e["requests"])
    end = 0
    for j, work in enumerate(e["work"]):
        last = max(sent, e["clock"] + 220)
        need(len(work) == N)
        for job in work:
            last = cart(job, base[j], metrics[j], last)
        end = max(end, last)
    need(all(q["ts"] >= end for q in e["responses"]))
    if e["case"] == "off":
        stamps(sent, e["revoked"], min(q["ts"] for q in e["responses"]))
    else:
        need(e["revoked"] is None)
    if e["case"] == "late":
        need(all(q["ts"] >= e["until"] - 1200 for q in e["responses"]))
    bills = [quote(j, price, rev, e["until"]) for j, price in enumerate(base)]
    if e["case"] == "fee":
        bills[0].update(fee=1, total=99001)
    if e["case"] == "mismatch":
        bills[0]["sku"] = "OW-B"
    rows = [
        lane(
            e,
            rev,
            i,
            runs,
            maximum,
            base,
            session["activity"][2 + idx * 4 : 6 + idx * 4],
            bills,
            variant,
        )
        for i, session in enumerate(sessions)
    ]
    return {
        "case": e["case"],
        "reverse": repeat,
        "lanes": rows,
        "periods": runs,
        "registered": e["after"],
        "through": e["finish"],
        "eligible": maximum > 100000,
    }


def audit(d, repeat, variant=None):
    validate(d)
    metrics = [iter(shop["metrics"]) for shop in d["shops"]]
    cases = ORDER[::-1] if repeat else ORDER + EXTRA
    results = []
    for i, (e, case) in enumerate(zip(d["events"], cases, strict=True)):
        need(e["case"] == case)
        if i:
            stamps(d["events"][i - 1]["until"], e["after"])
        results.append(event(e, i, repeat, metrics, d["sessions"], variant))
    need(all(next(x, None) is None for x in metrics))
    return results


def summarize(events, routes=ROUTES, size=24):
    data = []
    for f, p, c in routes:
        t = [
            r
            for e in events
            if e["case"] in ORDER
            for r in e["lanes"]
            if (r["format"], r["policy"], r["cap"]) == (f, p, c)
        ]
        need(len(t) == size)
        totals = Counter(
            ("target" if r["expected"] else "quiet") + "_" + r["state"] for r in t
        )
        data.append(
            {
                "format": f,
                "policy": p,
                "cap": c,
                "bytes": sum(r["bytes"] for r in t),
                "scores": dict(totals),
            }
        )
    return data


def payload():
    ev = audit(read("first"), False) + audit(read("repeat"), True)
    return {"sources": PINS, "events": ev, "totals": summarize(ev)}


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), data, "results changed")
    print(len(data["events"]), "paired episodes verified", sha(OUT.read_bytes()))


if __name__ == "__main__":
    main()
