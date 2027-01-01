"""Score the first DOM amount for each attached policy, never a subsequent correction."""

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from itertools import pairwise
from statistics import median

from . import catch_renew_dropstart_live as live

OUT = live.ROOT / "results/measured/catch-renew-dropstart.json"
PIN = "c5a8169a99cb60a63cabe293709199cef1e70337b86c08b855f28535dec8682d"
MODES = live.MODES


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def need(ok):
    if not ok:
        raise ValueError("inconsistent watch or first alert")


def target(c):
    amount = c["check"]["amount"]
    return amount if amount is not None and amount <= 110000 else None


def first(c, mode):
    i = MODES.index(mode)
    return next(
        ((s["at"], s["values"][i]) for s in c["samples"] if s["values"][i] is not None),
        None,
    )


def status(c, observed, slack=0):
    goal = target(c)
    p = c["plan"]
    if observed is None:
        return "quiet" if goal is None else "missed"
    t, amount = observed
    if goal is None or amount != goal or not p["open"] <= t < p["close"]:
        return "wrong"
    return "late" if t > p["close"] - slack else "valid"


def scores(cases, slack=0):
    need(type(slack) is int and 0 <= slack <= 620)
    out = {}
    for m in MODES:
        counts = Counter()
        pending = []
        for c in cases:
            display = first(c, m)
            outcome = status(c, display, slack)
            counts[outcome] += 1
            counts["eligible"] += target(c) is not None
            if outcome == "valid":
                counts["beforeResume"] += display[0] < c["resume"]
                pending.append(c["plan"]["close"] - display[0])
        out[m] = dict(counts) | {"medianLeft": median(pending) if pending else None}
    return out


def stamp(ms):
    return (
        datetime.fromtimestamp(ms / 1000, timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def packet(p, fixed):
    total = p["price"] + p["fee"]
    stock = p["stock"]
    scope = "OW-D/1/guest/KRW"
    dates = {k: p[k] for k in ("open", "close")}
    article = (
        f'<article data-watch="{scope}" data-version="{p["version"]}">'
        f'<time datetime="{stamp(p["open"])}">시작</time>'
        f'<time datetime="{stamp(p["close"])}">종료</time>'
        f'<data value="{total}">{total}원</data>'
        f'<data value="{stock}">{"구매 가능" if stock else "품절"}</data>'
        f'<data value="{int(fixed)}">{"조건 유지" if fixed else "변경 가능"}</data></article>'
    )
    body = {
        "scope": scope,
        "version": p["version"],
        **dates,
        "total": total,
        "stock": stock,
        "fixed": fixed,
    }
    return {
        "current": p["html"],
        "basic": '{"price":120000}',
        "dates": dates,
        "sticker": dates | {"price": p["price"]},
        "markup": article,
        "json": json.dumps(body, separators=(",", ":")),
    }


def predictions(c, op, at):
    p = c["plan"]
    if op == "alarm":
        if not p["open"] + 20 <= at < p["close"]:
            return {}
        shown = {"sticker": p["price"]} if p["price"] <= 110000 else {}
        total = p["price"] + p["fee"]
        if total <= 110000 and p["stock"]:
            shown.update(markup=total, json=total)
            if c["fixed"]:
                shown["firm"] = total
        return shown
    q = c["fresh"]
    if q["amount"] is None or q["amount"] > 110000 or at >= q["end"] + 250:
        return {}
    return {
        m: q["amount"]
        for m in MODES
        if m in ("current", "basic") or (p["open"] <= q["at"] and at < p["close"])
    }


def audit_case(c, expected, version):
    need(all(c[k] == v for k, v in expected.items()))
    k = c["scene"]
    p = c["plan"]
    initial = live.BASE if k in live.CHANGED else live.EDITS[k]
    live.woo.validate_schedule(p, [*initial, 500, 620], True)
    need(p["version"] == version + 1)
    need((c["change"] is not None) == (k in live.CHANGED))
    if k in live.CHANGED:
        change = c["change"]
        live.woo.validate_schedule(
            change, [*live.EDITS[k], p["open"], p["close"]], False
        )
        need(
            change["version"] == version + 2
            and c["worker"][3]["at"] <= change["armed"] < p["open"]
        )
    active = c["change"] or p
    for key in ("pre", "check", "post", "fresh"):
        live.woo.validate_quote(c[key], p if key == "pre" else active)
    need(c["pre"]["at"] < p["open"] <= c["check"]["at"] < p["close"] <= c["post"]["at"])
    need(
        c["pre"]["end"] <= c["cut"] < p["open"]
        and c["resume"] >= p["open"] + c["gap"] - 1
    )
    need(c["resume"] <= c["fresh"]["at"] and c["check"]["end"] <= c["fresh"]["at"])
    need(c["packet"] == packet(p, c["fixed"]))
    w = c["worker"]
    ops = (
        ["enroll", "plan", "offline", "failed"]
        + (["failed"] if c["restart"] else [])
        + ["alarm", "cart"]
    )
    need(
        [s["op"] for s in w] == ops and all(x["at"] <= y["at"] for x, y in pairwise(w))
    )
    need(all(s["error"] == "ECONNREFUSED" for s in w if s["op"] == "failed"))
    need(
        w[0]["at"]
        <= p["armed"]
        <= w[1]["at"]
        <= c["cut"]
        <= w[2]["at"]
        <= w[3]["at"]
        < p["open"]
    )
    need(
        w[1]["result"] == {"status": "armed", "wake": p["open"] + 20}
        and w[-2]["wake"] == p["open"] + 20
    )
    need({m["pid"] for m in w[:4]} == {w[0]["pid"]})
    need({m["pid"] for m in w[4:]} == {w[-1]["pid"]})
    need((w[0]["pid"] != w[-1]["pid"]) == c["restart"])
    if c["restart"]:
        need(
            w[3]["at"]
            <= c["killed"]
            < p["open"]
            <= w[4]["at"]
            <= c["restored"]
            <= w[-2]["at"]
        )
    else:
        need(c["killed"] is c["restored"] is None)
    a, b = c["requests"]
    need(
        a["url"] == "/plan"
        and b["url"] == "/cart"
        and a["bytes"] > 0
        and b["bytes"] > 0
    )
    need(
        p["armed"] <= a["at"] <= w[1]["at"]
        and c["fresh"]["end"] <= b["at"] <= w[-1]["at"]
    )
    shown = {}
    trigger, confirm = c["updates"]
    need(
        p["open"] + 20
        <= w[-2]["at"]
        <= trigger["at"]
        <= c["resume"]
        <= w[-1]["at"]
        <= confirm["at"]
        <= c["stop"]
    )
    for event, update in zip(w[-2:], c["updates"], strict=True):
        op = event["op"]
        observed = event["result"]["added"]
        need(event["result"]["status"] == "evaluated")
        need(set(observed) == set(update["modes"]) and not set(observed) & set(shown))
        times = {r["at"] for r in observed.values()}
        need(len(times) <= 1)
        tick = next(iter(times), event["at"])
        need((p["open"] + 20 if op == "alarm" else b["at"]) <= tick <= event["at"])
        wanted = predictions(c, op, tick)
        need(
            observed
            == {
                m: {"amount": v, "source": op, "at": tick}
                for m, v in wanted.items()
                if m not in shown
            }
        )
        for m, row in observed.items():
            shown[m] = (update["at"], row["amount"])
    samples = c["samples"]
    need(
        not c["errors"]
        and samples[0]["at"] < c["cut"] < c["resume"] < samples[-1]["at"] <= c["stop"]
    )
    need(all(x["at"] <= y["at"] for x, y in pairwise(samples)))
    for i, m in enumerate(MODES):
        seen = False
        for s in samples:
            value = s["values"][i]
            if value is None:
                need(not seen and (m not in shown or s["at"] <= shown[m][0]))
            else:
                need(m in shown and s["at"] >= shown[m][0] and value == shown[m][1])
                seen = True
        need(seen == (m in shown))
    return active["version"]


def report(data):
    need(data["sources"] == live.sources() and len(data["runs"]) == 2)
    cases = []
    for n, r in enumerate(data["runs"], 1):
        need(tuple(r["modes"]) == MODES and r["shop"] == n)
        v = 0
        for c, expected in zip(r["cases"], live.design(n), strict=True):
            v = audit_case(c, expected, v)
            cases.append(c)
    out = {"all": scores(cases)}
    for k in ("restart", "fixed", "change"):
        for on in (False, True):
            out[k + str(int(on))] = scores([c for c in cases if bool(c[k]) == on])
    for ms in (100, 250, 500):
        out[str(ms)] = scores(cases, ms)
    for gap in (80, 450, 780):
        out["gap" + str(gap)] = scores([c for c in cases if c["gap"] == gap])
    return out


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen()), ensure_ascii=False))
