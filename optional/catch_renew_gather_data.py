"""Distinct products arriving in staggered bursts, from two local REES46 histories."""

import argparse
import json
from collections import Counter, defaultdict, deque
from datetime import date, timedelta
from hashlib import sha256
from itertools import groupby
from pathlib import Path

from . import catch_renew_relaycart_history as base

OUT = base.OUT.with_name("catch-renew-gather-data.json")
PIN = "9e8614717067d329b64dafa692b9f3aa88238965f9be011f54328899db9db2e0"
WAITS = (0, 1, 5, 30, 60, 300)
CAPS = (8, 64)
DAY = 86400
KINDS = ("panel", "panel10", "public", "private")
SPLIT = {"cosmetics": "2019-12-01", "electronics": "2021-01-01"}


def check(condition):
    if not condition:
        raise ValueError("Invalid staggered event replay")


def sources():
    code = Path(__file__).read_bytes()
    pin = f'\nPIN = "{PIN}"'.encode()
    check(code.count(pin) == 1)
    return {
        "script": sha256(code.replace(pin, b'\nPIN = ""')).hexdigest(),
        "reader": sha256(Path(base.__file__).read_bytes()).hexdigest(),
        "reference": base.PIN,
        "credit": base.credit(),
        "waitSeconds": list(WAITS),
        "caps": list(CAPS),
        "split": SPLIT,
    }


def seconds(s):
    hh, mm, ss = map(int, s.split(":"))
    check(0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60)
    return (hh * 60 + mm) * 60 + ss


def board(history):
    # Choose before the new day begins. No knowledge of today's active products.
    totals = Counter()
    for counts in history:
        totals.update(counts)
    return set(sorted(totals, key=lambda k: (-totals[k], k))[:64])


def batches(arrivals, cap, wait):
    """A row is (UTC second, SKU, requests to serve, first contradictory view or DAY).
    The page is refreshed only at dispatch. Same-second rows already share one SKU.
    """
    pending = []
    keys = set()
    deadline = 0
    for row in arrivals:
        now, key, _, _ = row
        if pending and now > deadline:
            yield deadline, pending, len(keys)
            pending = []
            keys.clear()
        if not pending:
            deadline = min(now + wait, DAY - 1)
        pending.append(row)
        keys.add(key)
        if len(keys) == cap:
            yield now, pending, cap
            pending = []
            keys.clear()
    if pending:
        yield deadline, pending, len(keys)


def metrics(arrivals, cap, wait):
    calls = products = seconds_sum = within5 = within30 = across = large = 0
    for at, pending, size in batches(arrivals, cap, wait):
        calls += 1
        products += size
        large += size >= 32
        for now, _, users, changed in pending:
            lag = at - now
            seconds_sum += users * lag
            if at >= changed:
                across += users
            elif lag <= 30:
                within30 += users
                if lag <= 5:
                    within5 += users
    return Counter(
        calls=calls,
        items=products,
        waitSum=seconds_sum,
        within5=within5,
        within30=within30,
        changed=across,
        atLeast32=large,
    )


def demand(history, sku, visits, trigger, seen, today, store):
    """Match the previous cart experiment at 10% simulated opt-in."""
    at, price = trigger
    active = {user for clock, user, _, _ in visits if clock <= at}
    watchers = 0
    for owner, (_, _, _, added, anchor) in base.audience(history, sku).items():
        if owner in active or seen.get((sku, owner), 0) >= added:
            continue
        if price * 100 <= anchor * 95:
            seen[sku, owner] = today
            watchers += base.draw(store, owner)[0] < 10
    return watchers


def streams(history, selected, day, visits, previous, seen, store):
    closing = {}
    drops = []
    all_cart = Counter()
    sampled = Counter()
    for sku, events in visits.items():
        end, trigger, _ = base.changes(events, previous.get(sku))
        if end:
            closing[sku] = end
        if trigger and len(history) == 14:
            at, amount = trigger
            users = demand(history, sku, events, trigger, seen, day, store)
            changed = next(
                (
                    seconds(t)
                    for t, _, kind, p in events
                    if t > at and not kind and p != amount
                ),
                DAY,
            )
            drops.append((seconds(at), sku, users, changed))
        if sku in selected and len(history) == 14:
            for clock, owner, kind, _ in events:
                if kind == 1:
                    key = (seconds(clock), sku)
                    all_cart[key] += 1
                    if base.draw(store, owner)[0] < 10:
                        sampled[key] += 1

    def ordered(c):
        return [(t, k, n, DAY) for (t, k), n in sorted(c.items())]

    drops.sort()
    return closing, {
        "panel": ordered(all_cart),
        "panel10": ordered(sampled),
        "public": drops,
        "private": [r for r in drops if r[2]],
    }


def fresh():
    return {
        "days": 0,
        "cartCount": 0,
        "series": {
            kind: {
                "demand": 0,
                "rows": 0,
                "seconds": 0,
                "cases": {str(cap): {str(w): Counter() for w in WAITS} for cap in CAPS},
            }
            for kind in KINDS
        },
    }


def append(record, series, carts):
    record["days"] += 1
    record["cartCount"] += sum(carts.values())
    for name, rows in series.items():
        m = record["series"][name]
        m["rows"] += len(rows)
        m["seconds"] += len({r[0] for r in rows})
        m["demand"] += sum(r[2] for r in rows)
        for cap in CAPS:
            for w in WAITS:
                m["cases"][str(cap)][str(w)].update(metrics(rows, cap, w))


def replay(folder):
    reference = read_reference()
    doc = {"sources": sources(), "stores": {}}
    for store in base.FILES:
        files = base.report()
        expected = date.fromisoformat(base.START[store])
        history = deque(maxlen=14)
        carts = deque(maxlen=14)
        seen = {}
        previous = {}
        records = doc["stores"][store] = {"early": fresh(), "late": fresh()}
        for day, lines in groupby(base.rows(folder, store, files), lambda r: r[0]):
            check(day == expected.isoformat())
            visits = defaultdict(list)
            counts = Counter()
            selected = board(carts)
            for _, sku, clock, user, kind, amount in lines:
                visits[sku].append((clock, user, kind, amount))
                if kind == 1:
                    counts[sku] += 1
            previous, daily = streams(
                history, selected, expected.toordinal(), visits, previous, seen, store
            )
            if len(history) == 14:
                check(len(selected) == 64)
                append(
                    records["early" if day < SPLIT[store] else "late"], daily, counts
                )
            history.append((expected.toordinal(), visits))
            carts.append(counts)
            expected += timedelta(days=1)
        check(expected == date.fromisoformat(base.STOP[store]) + timedelta(days=1))
        check(files["files"] == reference[store]["files"])
    verify(doc)
    return doc


def read_reference():
    raw = base.OUT.read_bytes()
    check(sha256(raw).hexdigest() == base.PIN)
    return json.loads(raw)["stores"]


def verify(doc):
    check(doc["sources"] == sources())
    reference = read_reference()
    check(doc["stores"].keys() == reference.keys())
    for store, records in doc["stores"].items():
        check(set(records) == {"early", "late"})
        for label, rec in records.items():
            series = rec["series"]
            check(set(series) == set(KINDS))
            check(
                0
                < series["panel10"]["demand"]
                <= series["panel"]["demand"]
                <= rec["cartCount"]
            )
            check(series["public"]["demand"] == series["private"]["demand"])
            check(series["public"]["rows"] >= series["private"]["rows"])
            month = [
                row
                for m, row in reference[store]["months"].items()
                if (m < SPLIT[store][:7]) == (label == "early")
            ]
            check(series["public"]["rows"] == sum(r["drops"] for r in month))
            check(
                series["private"]["rows"]
                == sum(r["cart"]["10"]["events"] for r in month)
            )
            check(
                series["private"]["demand"]
                == sum(r["cart"]["10"]["watchers"] for r in month)
            )
            for name, m in series.items():
                check(0 <= m["seconds"] <= m["rows"])
                for cap in CAPS:
                    prev = m["rows"]
                    for w in WAITS:
                        a = m["cases"][str(cap)][str(w)]
                        check(all(type(x) is int and x >= 0 for x in a.values()))
                        check(a["calls"] <= prev)
                        prev = a["calls"]
                        check(
                            a["calls"] <= a["items"] <= min(m["rows"], a["calls"] * cap)
                        )
                        check(a["atLeast32"] * 32 <= a["items"])
                        check(
                            a["within5"] <= a["within30"] <= m["demand"] - a["changed"]
                        )
                        check(a["waitSum"] <= w * m["demand"])
                        if name in ("private", "public") or not w:
                            check(a["items"] == m["rows"])
                        if w <= 5:
                            check(a["within5"] + a["changed"] == m["demand"])
                        if not w:
                            check(
                                a["within5"] == m["demand"]
                                and m["seconds"] <= a["calls"]
                            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    parser.add_argument(
        "--archives",
        type=Path,
        default=base.source.REPORT.parent.parent / "artifacts/rees46",
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    check(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    verify(doc)
    if args.raw:
        check(doc == replay(args.archives))
    print(
        "Staggered arrival counts",
        {
            k: sum(r["series"]["private"]["rows"] for r in v.values())
            for k, v in doc["stores"].items()
        },
    )


if __name__ == "__main__":
    main()
