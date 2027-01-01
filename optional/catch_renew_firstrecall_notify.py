"""Replay each closed-tab worker observation against an independent expected roster."""

import json
from hashlib import sha256

from . import catch_renew_firstrecall_notify_cache as fixture
from . import catch_renew_firstrecall_notify_live as live

OUT = live.ROOT / "results/catch-renew-firstrecall-notify.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "15ad922c80f46ec6122122e70f39a2418390db05904ca64cb0bf32455878c0f5"


def need(value):
    if not value:
        raise ValueError("FirstRecall notification evidence mismatch")


def equal(a, b):
    need(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def clock(t):
    need(type(t) is int and 0 < t < 10**13)
    return t


def expected(mode, long, short):
    def e(seq, krw, until=long):
        return {"seq": seq, "until": until, "krw": krw}

    yield "peer", "B", e(1, 74000)
    yield "first", "A", e(1, 97000)
    yield "close", "A", e(2, None)
    yield "reverse", "A", e(1, 97000)
    yield "next", "A", e(3, 95000)
    yield "oldClose", "A", e(2, None)
    yield "duplicate", "A", e(3, 95000)
    yield "closeAgain", "A", e(4, None)
    yield "noConsent", "C", e(1, 66000)
    yield "limited", "D", e(1, 43000, short)
    yield "inspect", "D", None
    yield "overdue", "D", e(2, 41000, short)
    if mode == "versioned":
        yield "beforeKill", "A", e(5, 93000)
        yield "interrupt", "A", e(6, None)
        yield "reconcile", "A", None
    yield "restart", "A", e(3, 95000)
    yield "newSale", "A", e(7, 91000)
    yield "cleanup", "A", e(8, None)


def listing(current):
    return [
        ["OfferWatch.Recall." + slot, "OfferWatch", str(item["krw"]) + " KRW", item]
        for slot, item in sorted(current.items())
    ]


def verify(trial, pair, mode, metrics):
    need(trial["mode"] == mode and trial["browser"] == "153.0.8010.12")
    equal(trial["pair"], pair)
    for label in ("first", "reopened"):
        p = trial[label]
        equal(
            p,
            {
                "permission": "granted",
                "existing": label == "reopened",
                "scope": "/",
                "closed": clock(p["closed"]),
            },
        )
    timestamp = trial["first"]["closed"]
    rows = trial["rows"]
    deadline = clock(rows[0]["event"]["until"])
    short = clock(rows[9]["event"]["until"])
    withdrawal = clock(trial["withdrawnAt"])
    need(90000 <= deadline - timestamp < 90100)
    cards = {}
    versioned = mode == "versioned"
    for i, (row, (name, slot, evt)) in enumerate(
        zip(rows, expected(mode, deadline, short), strict=True), 1
    ):
        if name == "restart":
            need(timestamp < trial["reopened"]["closed"])
            timestamp = trial["reopened"]["closed"]
            cards = {}
        sent = clock(row["sent"])
        woke = clock(row["woke"])
        need(timestamp <= sent <= woke < deadline)
        allowed = name != "noConsent"
        base = {
            "mode": mode,
            "step": name,
            "slot": slot,
            "event": evt,
            "allowed": allowed,
            "prior": "stopped",
            "instance": i,
            "permission": "granted",
            "windows": 0,
            "sent": sent,
            "woke": woke,
            "before": listing(cards),
        }
        if name == "interrupt":
            timestamp = clock(row["interrupted"])
            need(woke <= timestamp)
            equal(row, base | {"interrupted": timestamp, "saved": evt})
            continue
        first = clock(row["first"])
        timestamp = clock(row["last"])
        need(woke <= first <= timestamp - 65 and timestamp < deadline)
        if name == "close":
            need(rows[1]["last"] <= withdrawal <= sent - 300)
        if name == "limited":
            need(0 < short - sent <= 850 and timestamp < short)
        if name in ("inspect", "overdue"):
            need(sent >= short + 120)
        requested = False
        closed = 0
        action = "plain"
        if versioned:
            if name in ("reverse", "oldClose", "restart"):
                action = "old"
            elif name == "duplicate":
                action = "repeat"
            elif evt is None:
                action = "inspect"
            else:
                action = "advance"
        old = action in ("old", "repeat")
        if not old and (evt is not None or versioned):
            if allowed and evt and evt["krw"] and evt["until"] > timestamp:
                cards[slot] = evt
                requested = True
            elif slot in cards:
                closed = 1
                cards.pop(slot)
        status = ("listed" if slot in cards else "empty") if versioned else "observed"
        response = {
            "action": action,
            "closed": closed,
            "requested": requested,
            "status": status,
        }
        equal(
            row,
            base
            | {
                "first": first,
                "last": timestamp,
                "immediate": listing(cards),
                "after": listing(cards),
                "result": response,
            },
        )
        metrics["events"] += 1
        metrics["showCalls"] += int(requested)
        if name == "close":
            metrics["removedWithPeer"] += int("A" not in cards and "B" in cards)
            metrics["fromInjectionMs"].append(first - sent)
            metrics["fromWithdrawalMs"].append(first - withdrawal)
        elif name in ("reverse", "restart"):
            metrics["replays"] += 1
            metrics["wrongReplays"] += int("A" in cards)
        elif name == "oldClose":
            metrics["replays"] += 1
            metrics["wrongReplays"] += int(cards.get("A", {}).get("seq") != 3)
        elif name == "inspect":
            metrics["expiredRemaining"] += int("D" in cards)
        elif name == "reconcile":
            metrics["recovered"] += int("A" not in cards and "B" in cards)
        elif name == "newSale":
            metrics["laterSale"] += int(cards["A"]["seq"] == 7)
    if versioned:
        metrics["interrupted"] += 1
        metrics["events"] += 1


def summarize(data):
    equal(data["sources"], live.pins())
    need(data["playwright"] == "1.64.1")
    order = [
        (p, m)
        for p in range(4)
        for m in (("versioned", "plain") if p % 2 else ("plain", "versioned"))
    ]
    total = {}
    for t, (pair, mode) in zip(data["trials"], order, strict=True):
        stats = total.setdefault(
            mode,
            {
                "profiles": 0,
                "events": 0,
                "removedWithPeer": 0,
                "showCalls": 0,
                "replays": 0,
                "wrongReplays": 0,
                "expiredRemaining": 0,
                "laterSale": 0,
                "interrupted": 0,
                "recovered": 0,
                "fromInjectionMs": [],
                "fromWithdrawalMs": [],
            },
        )
        verify(t, pair, mode, stats)
        stats["profiles"] += 1
    return {
        "total": total,
        "scope": "Local Chromium notification registrations after injected worker events. No external push provider, visible desktop, human delivery or checkout.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    summary = summarize(frozen())
    equal(summary, json.loads(OUT.read_bytes()))
    # Re-run the SQLite experiment. The companion Node test executes the worker
    # registration model against exactly these HTML and JSON packets.
    raw = RAW.with_name("catch-renew-firstrecall-notify-cache.json").read_bytes()
    need(
        sha256(raw).hexdigest()
        == "cc48fd4cc996aede25cfe1706ee3c309ea20ccf7a6ba44f3e0556ca4f640177d"
    )
    equal(fixture.sample(), json.loads(raw))
    saved = OUT.with_name("catch-renew-firstrecall-notify-cache.json").read_bytes()
    need(
        sha256(saved).hexdigest()
        == "6a1311ea482a93bd0a03d3c62425774e89323e10d0ec6038f01907aa68ec8683"
    )
    return summary


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
