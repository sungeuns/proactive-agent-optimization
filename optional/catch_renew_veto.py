"""Check actual one-unit invalidations, message scope, guest replies and pixel bounds."""

import json
from collections import Counter
from itertools import pairwise
from statistics import median

from . import catch_renew_rebound as lab

w, ROOT, sha, need = lab.w, lab.ROOT, lab.sha, lab.need
OUT = lab.OUT.with_name("catch-renew-veto.json")
PIN = "f8b6d9edfb4538c561714560ac366f440f1eee91af120fba301852367db6c604"
MODES = ("direct", "slow", "lost", "old", "other", "late")
ARMS = ("any", "only", "rescue", "verify", "tick")


def sources():
    names = [
        "optional/catch_renew_veto_live.py",
        "optional/catch_renew_veto_run.sh",
        "research/catch-renew-veto-plan.ko.md",
    ]
    return {**lab.sources(), **{k: sha((ROOT / k).read_bytes()) for k in names}}


def capture(folder):
    return {"sources": sources(), **lab.collect(folder)}


def receipt(message, sku, index, change):
    payload, seen, size = message
    need(payload == [sku, index, payload[2]] and size == len(w.pack(payload)))
    stamp = payload[2]
    need(change[0] <= stamp <= change[1] and stamp <= seen)
    return seen


def outcome(c, d, a, target):
    samples = lab.trace(d, c, a, c["quote"][0])
    need(samples[0][1] == samples[-1][1] == "blank")
    gap = max(y[0] - x[0] for x, y in pairwise(samples))
    need(gap <= 150 and all(0 < x[0] < y[0] for x, y in pairwise(samples)))
    need(all(k != "wrong" for _, k in samples))
    base = c["start"]
    start = next(t for t, k in samples if k == "match") + base
    last = max(t for t, k in samples if k == "match") + base
    blank = min(t for t, k in samples if t + base > last and k == "blank") + base
    shows = [x for x in c["actions"] if x[0] == a and x[1]]
    closes = [x for x in c["actions"] if x[0] == a and not x[1]]
    need(
        len(shows) == 1
        and shows[0][2] <= start < c["show"] + 220
        and start <= last < blank
    )
    close = closes[0][2] if closes else c["stop"]
    need(
        close <= blank
        and all(k == "match" for t, k in samples if start <= t + base <= last)
    )
    missed = not closes and target
    wrong = bool(closes) and not target
    need(blank < c["stop"] if closes else last >= c["stop"] - gap)
    event = c["signal"][0][2]
    if target:
        need(start < event <= blank)
    delay = blank - event if target and not missed else None
    floor = max(0, last - event) if delay is not None else None
    return {
        "miss": missed,
        "wrong": wrong,
        "low": floor,
        "delay": delay,
        "gap": gap,
        "unknown": sum(k == "unknown" for _, k in samples),
        "points": len(samples),
        "visible": last - start,
    }


def check(c, d, index):
    j = c["j"]
    m = MODES[j % 6]
    i = (j * 5 + 3) % 16
    k = w.KEYS[i]
    t = lab.act(c["seed"], c["start"], True)
    t = max(t, receipt(c["old"], k, index, c["seed"]))
    t = lab.act(c["released"], t, False)
    need(lab.cart(c["quote"], k, True, t) <= c["show"])
    target = m not in ("old", "other")
    expected = Counter()
    signal = c["signal"]
    if m == "old":
        need(c["hold"] is None and signal == c["old"] and c["seen"] >= c["show"] + 220)
    else:
        t = lab.act(c["hold"], c["show"] + 220, True)
        other = w.KEYS[(i + 1) % 16]
        index += 1
        seen = receipt(signal, k if target else other, index, c["hold"])
        need(c["seen"] >= seen + {"slow": 180, "late": 500}.get(m, 0))
        need(t <= c["tick"][1])
    need(c["show"] + 1400 <= c["tick"][1] and c["seen"] < c["tick"][1])
    need(lab.cart(c["tick"], k, not target, c["seen"]) + 220 <= c["stop"])
    if m != "lost":
        need(lab.cart(c["check"], k, not target, c["seen"]) <= c["tick"][1])
        expected["any"] = 1
        if target:
            expected.update(("only", "rescue", "verify"))
    else:
        need("check" not in c)
        expected.update(("rescue", "verify"))
    if target:
        expected["tick"] = 1
    ids = {}
    t = c["show"]
    for arm in ARMS:
        need(arm in c["samples"])
    for action in c["actions"]:
        arm, on, begin, finish, _ = action
        if not on:
            need(begin >= c["seen"])
            if m == "lost" or arm == "tick":
                need(begin >= c["tick"][2])
            elif arm == "verify":
                need(begin >= c["check"][2])
            else:
                need(finish <= c["check"][1])
        else:
            need(finish <= c["show"] + 220)
        t = lab.action(action, ids, t, c["stop"])
    need(Counter(a for a, on, *_ in c["actions"] if not on) == expected)
    need(set(ids) == set(ARMS) - set(expected))
    t = c["stop"]
    for event in c["clear"]:
        need(not event[1])
        t = lab.action(event, ids, t, c["reset"][0])
    need(not ids and lab.act(c["reset"], t, False) < d["end"])
    details = {a: outcome(c, d, a, target) for a in ARMS}
    for a, r in details.items():
        r["calls"] = int(
            a in ("tick", "verify") or (a == "rescue" and (not target or m == "lost"))
        )
    return index + 1, {
        "mode": m,
        "j": j,
        "sku": k,
        "target": target,
        "lag": c["seen"] - signal[0][2] if target and m != "lost" else None,
        "details": details,
    }


def audit(record):
    need(record["sources"] == sources())
    lab.verify_images(record)
    d = record["main"]
    need(d["count"] == 103 and len(d["cases"]) == 36 and d["seed"][1] <= d["normal"][0])
    t = lab.sale(d)
    index = 1
    reports = []
    for j, c in enumerate(d["cases"]):
        need(c["j"] == j and t <= c["start"])
        index, r = check(c, d, index)
        reports.append(r)
        t = c["reset"][1]
    return reports


def totals(rows):
    table = {}
    for a in ARMS:
        out = {
            k: sum(r["details"][a][k] for r in rows)
            for k in ("calls", "wrong", "miss", "unknown", "points")
        }
        for mode in MODES:
            vals = [
                r["details"][a]
                for r in rows
                if r["mode"] == mode and r["details"][a]["delay"] is not None
            ]
            if vals:
                out[mode] = [median(r[k] for r in vals) for k in ("low", "delay")]
        table[a] = out
    return table


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    for a, r in totals(verified()).items():
        print(a, r)
