"""Recover explicit broker refusals and retry missing quotes with banked checks."""

import argparse
import json
from collections import Counter
from pathlib import Path

from . import catch_renew_bank as bank

PLAN = bank.ROOT / "research/catch-renew-bank-sync-plan.ko.md"
PLAN_HASH = "53ef771a99bc95b3751e245796e01db5fb97eab584a3218687313c5dd2cb53a4"
RESULT = bank.ROOT / "results/measured/catch-renew-bank-sync.json"
PIN = "3329c98052025103b5dc315ecbf31aac3237669b06fb135e68578f83911aefeb"
POLICIES = ("two", "repair", "repeat", "range", "tomorrow", "weekday")
COST = ("attempts", "bytes", "refused", "reply", "restored")
FIELDS = (
    "hit",
    "same",
    "checks",
    "fallback",
    "missing",
    "extra",
    "lost",
    "gain_repair",
    "loss_repair",
    "max_daily",
    "max_week",
)


def need(ok):
    if not ok:
        raise ValueError("unexpected broker replay")


def publish(prices, drops, cap, key, dates, offset, accept):
    """The transport alone knows acceptance. Record only the first accepted copy."""
    costs = {k: Counter(dict.fromkeys(COST, 0)) for k in ("two", "repeat", "range")}
    notices = {k: {} for k in costs}
    for day, high, after in drops:
        origin = (*key, dates[day + offset])
        original = bank.wire(*origin, high, after)
        # A status fits in one digit regardless of the outcome (0 or 1).
        reply = bank.wire(*origin, 0)
        for name, bill in costs.items():
            low = after
            for t in range(day, min(day + (1 if name == "two" else 8), len(prices))):
                if name == "range" and t > day:
                    if prices[t] <= 0:
                        continue
                    low = max(low, prices[t])
                    if low >= high:
                        break
                bill["attempts"] += 1
                bill["bytes"] += (
                    original if low == after else bank.wire(*origin, high, low)
                )
                if name != "two":
                    bill["reply"] += reply
                if not accept(t):
                    bill["refused"] += 1
                    continue
                bill["restored"] += t != day
                if low <= cap < high:
                    # Days of origination are sorted, so the newest wins.
                    notices[name][t] = day
                break
    return {k: sorted(v.items()) for k, v in notices.items()}, costs


def paid(prices, events, method):
    """The calendar is known. The price sequence is consulted only after spending."""
    n = len(prices)
    balance = 0
    retry = None
    visits = []
    j = 0
    for start in range(0, n, 7):
        if start + 7 <= n:
            balance = min(balance + 1, 2)
        stop = min(start + 7, n)
        while j < len(events) and events[j][0] < stop or retry and retry[0] < stop:
            if retry and (j == len(events) or retry[0] < events[j][0]):
                day, origin = retry
                fallback = True
            else:
                day, origin = events[j]
                j += 1
                fallback = False
            retry = None
            if not balance:
                continue
            balance -= 1
            visits.append((day, origin, fallback))
            if not fallback and prices[day] <= 0:
                again = day + 1 if method == "tomorrow" else origin + 7
                if day < again < n:
                    retry = again, origin
    return visits


def replay(panel, dates):
    stats = {
        s: {k: Counter(dict.fromkeys(FIELDS, 0)) for k in POLICIES} for s in bank.SCENES
    }
    load = {s: {k: [0] * len(dates) for k in POLICIES} for s in bank.SCENES}
    costs = {
        s: {k: Counter(dict.fromkeys(COST, 0)) for k in ("two", "repeat", "range")}
        for s in ("clear", "burst")
    }
    totals = Counter(watches=0, episodes=0, grants=0, drops=0)
    for key, prices in panel.items():
        first = next((i for i, v in enumerate(prices) if v > 0), None)
        if first is None:
            continue
        cap = prices[first] * 95 // 100
        mark = next(
            (i for i in range(first + 7, len(prices), 7) if 0 < prices[i] <= cap), None
        )
        if mark is None:
            continue
        offset = mark + 1
        raw = prices[offset:]
        truth, drops, total = bank.trace(raw, prices[mark], cap)
        totals.update(watches=1, episodes=total, grants=len(raw) // 7, drops=len(drops))
        phase = key[0] * 131 + key[1] + offset
        feeds = {}
        for outage in (True, False):
            messages, bills = publish(
                raw,
                drops,
                cap,
                key,
                dates,
                offset,
                lambda t, b=outage, p=phase: not b or (p + t) % 15 >= 3,
            )
            feeds[outage] = messages
            for k, r in bills.items():
                costs["burst" if outage else "clear"][k].update(r)
        if len(raw) < 7:
            continue
        for scenario, (lag, outage) in bank.SCENES.items():
            events = {
                k: [(day + lag, origin) for day, origin in items]
                for k, items in feeds[outage].items()
            }
            base = repair = 0
            for method in POLICIES:
                src = (
                    method
                    if method in events
                    else ("two" if method == "repair" else "range")
                )
                if method in ("tomorrow", "weekday"):
                    paid_rows = paid(raw, events[src], method)
                    visits = [(d, o) for d, o, _ in paid_rows]
                    fallback = sum(flag for _, _, flag in paid_rows)
                else:
                    rule = "repair" if method == "repair" else "quiet"
                    visits = (
                        bank.visits(len(raw), events[src], 2, True, rule)
                        if events[src] or method == "repair"
                        else []
                    )
                    fallback = sum(o is None for _, o in visits)
                hit, _, _, same, _, peak, _ = bank.evaluate(raw, truth, visits)
                if method == "two":
                    base = hit
                elif method == "repair":
                    repair = hit
                row = stats[scenario][method]
                row["hit"] += hit.bit_count()
                row["same"] += same.bit_count()
                row["fallback"] += fallback
                row["checks"] += len(visits)
                row["max_week"] = max(row["max_week"], peak)
                row["extra"] += (hit & ~base).bit_count()
                row["lost"] += (base & ~hit).bit_count()
                if method != "two":
                    row["gain_repair"] += (hit & ~repair).bit_count()
                    row["loss_repair"] += (repair & ~hit).bit_count()
                if method == "repair":
                    stats[scenario]["two"]["gain_repair"] += (
                        base & ~repair
                    ).bit_count()
                    stats[scenario]["two"]["loss_repair"] += (
                        repair & ~base
                    ).bit_count()
                for d, _ in visits:
                    row["missing"] += raw[d] <= 0
                    load[scenario][method][d + offset] += 1
    for s, rows in stats.items():
        for k, r in rows.items():
            r["max_daily"] = max(load[s][k])
    return {"runs": stats, "costs": costs, "counts": totals}


def collect(cache):
    out = {"plan": bank.digest(PLAN)}
    for y in (2024, 2025):
        panel, dates, meta, _ = bank.read(cache, y, 3)
        out[str(y)] = {"meta": meta, **replay(panel, dates)}
        del panel
    return json.loads(json.dumps(out))


def verify(out):
    need(out["plan"] == bank.digest(PLAN) == PLAN_HASH)
    ref = bank.verified()["data"]
    for y in ("2024", "2025"):
        part = out[y]
        prev = ref[y + "Q3"]
        c = prev["counts"]
        need(
            part["meta"] == prev["meta"]
            and part["counts"]
            == {k: c[k] for k in ("watches", "episodes", "grants", "drops")}
        )
        need(set(part["costs"]) == {"clear", "burst"})
        for label, bills in part["costs"].items():
            need(set(bills) == {"two", "repeat", "range"})
            for method, b in bills.items():
                need(
                    set(b) == set(COST)
                    and all(type(v) is int and v >= 0 for v in b.values())
                )
                need(c["drops"] <= b["attempts"] <= 8 * c["drops"])
                need(
                    b["restored"]
                    == b["attempts"]
                    - b["refused"]
                    - c["drops"]
                    + bills["two"]["refused"]
                )
                if method == "two":
                    need(
                        b["bytes"] == sum(prev["costs"]["pair"])
                        and b["reply"] == 0
                        and b["attempts"] == c["drops"]
                    )
                else:
                    need(
                        b["reply"] >= b["attempts"]
                        and b["bytes"] >= bills["two"]["bytes"]
                    )
                if label == "clear":
                    need(b["attempts"] == c["drops"] and b["refused"] == 0)
        need(set(part["runs"]) == set(bank.SCENES))
        for scenario, rows in part["runs"].items():
            need(set(rows) == set(POLICIES))
            for k, r in rows.items():
                need(
                    set(r) == set(FIELDS)
                    and all(type(v) is int and v >= 0 for v in r.values())
                )
                need(
                    r["same"]
                    <= r["hit"]
                    <= r["checks"] - r["missing"]
                    <= r["checks"]
                    <= c["grants"]
                )
                need(r["hit"] <= c["episodes"] and r["max_week"] <= 2)
                need(max(r["fallback"], r["max_daily"]) <= r["checks"])
                need(
                    r["hit"]
                    == rows["two"]["hit"] + r["extra"] - r["lost"]
                    == rows["repair"]["hit"] + r["gain_repair"] - r["loss_repair"]
                )
                if k in ("two", "repair"):
                    p = prev["results"][scenario][k]
                    need(
                        all(r[f] == p[f] for f in ("hit", "checks", "fallback", "same"))
                    )
                    need(r["max_daily"] == p["days_max"] and r["max_week"] == p["peak"])
                if k in ("two", "repeat", "range"):
                    need(not r["fallback"])
            if scenario in ("now", "late"):
                need(rows["two"] == rows["repeat"] == rows["range"])
            if scenario in ("now", "burst"):
                need(rows["tomorrow"] == rows["weekday"] == rows["range"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=bank.CACHE)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.write:
        data = collect(args.cache)
        verify(data)
        RESULT.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print(bank.digest(RESULT))
        return
    need(bank.digest(RESULT) == PIN)
    data = json.loads(RESULT.read_bytes())
    verify(data)
    if args.replay:
        need(data == collect(args.cache))
    print(
        "Explicit refusal, quote retries, same-episode checks and signal costs verified"
    )


if __name__ == "__main__":
    main()
