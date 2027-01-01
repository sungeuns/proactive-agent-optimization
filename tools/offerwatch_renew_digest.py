"""Offline seller summary and private candidate checks. No URLs, accounts or notifications."""

import argparse
import json
import re
import sys

from tools import offerwatch_renew_calendar as cal

check = cal.check
VERSION = "active-1"


def encode(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def valid_store(name):
    check(type(name) is str and re.fullmatch("[A-Za-z0-9_-]{1,48}", name))


def publish(raw, *, store, latest=False):
    """The latest-only comparison is explicitly labeled and cannot substitute for active."""
    valid_store(store)
    check(type(latest) is bool)
    _, paths, _ = cal.parse(raw)
    start, end, all_rows = json.loads(cal.pack(raw))
    rows = [
        p
        for p in all_rows
        if len(p) == 6 and p[2] < p[5] and (not latest or paths[p[0]][-2] < 0)
    ]
    return encode(["latest-1" if latest else VERSION, store, start, end, rows])


def check_record(sku, regular, unit):
    check(type(sku) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", sku))
    check(
        all(type(k) is int and 1 <= k <= cal.MAX for k in (regular, unit))
        and unit <= regular
    )


def restore(raw, *, store, sample, latest=False):
    """Join a trusted digest to a separate matching price observation, never across clocks."""
    valid_store(store)
    check(type(raw) is bytes and len(raw) <= cal.LIMIT and type(latest) is bool)
    source = json.loads(raw.decode("ascii"))
    check(type(source) is list and len(source) == 5 and raw == encode(source))
    version, issuer, a, b, rows = source
    check(version == ("latest-1" if latest else VERSION) and issuer == store)
    check(type(sample) is list and len(sample) == 3)
    start, end, current = sample
    check(
        all(type(n) is int for n in (start, end, a, b))
        and 1 < start == a <= end == b <= cal.MAX
    )
    check(type(current) is list and 1 <= len(current) <= 100)
    table = {}
    for entry in current:
        check(type(entry) is list and len(entry) == 3)
        check_record(*entry)
        check(entry[0] not in table)
        table[entry[0]] = entry[:]
    check(type(rows) is list and len(rows) <= len(table))
    last = ""
    for entry in rows:
        check(type(entry) is list and len(entry) == 6)
        sku, regular, unit, left, right, prior = entry
        check_record(sku, regular, unit)
        check(sku > last and table.get(sku) == entry[:3])
        check(all(type(n) is int and 1 <= n <= cal.MAX for n in (left, right, prior)))
        check(left <= right < start and unit < min(regular, prior))
        table[sku] = entry
        last = sku
    return encode([a, b, [table[key] for key in sorted(table)]])


def review(raw, *, store, sample, watches, now, until, consent, limit, latest=False):
    check(consent is True and type(limit) is int and 1 <= limit <= 100)
    packet = restore(raw, store=store, sample=sample, latest=latest)
    a, b, rows = json.loads(packet)
    check(type(now) is int and type(until) is int and b <= now < until <= cal.MAX)
    check(type(watches) is dict and 1 <= len(watches) <= len(rows))
    check(set(watches) <= {p[0] for p in rows})
    candidates = []
    for row in rows:
        sku = row[0]
        if sku not in watches:
            continue
        watch = watches[sku]
        check(type(watch) is list and len(watch) == 2)
        since, cap = watch
        check(
            type(since) is int
            and type(cap) is int
            and 0 < since < a
            and 0 < cap <= cal.MAX
        )
        if len(row) == 6 and row[3] > since and row[2] <= cap:
            candidates.append((row[2], sku))
    names = [sku for _, sku in sorted(candidates)]
    return {"check": names[:limit], "deferred": names[limit:], "sent": 0, "orders": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["publish", "compare-last", "review"])
    parser.add_argument("store")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(cal.LIMIT + 1)
        check(len(raw) <= cal.LIMIT)
        if args.action == "review":
            data = json.loads(raw)
            check(type(data) is list and len(data) == 7)
            doc, sample, watches, now, until, consent, limit = data
            result = encode(
                review(
                    encode(doc),
                    store=args.store,
                    sample=sample,
                    watches=watches,
                    now=now,
                    until=until,
                    consent=consent,
                    limit=limit,
                )
            )
        else:
            result = publish(
                raw, store=args.store, latest=args.action == "compare-last"
            )
    except (ValueError, TypeError, RecursionError, OverflowError):
        print('{"status":"hold"}')
        raise SystemExit(2) from None
    sys.stdout.buffer.write(result + b"\n")


if __name__ == "__main__":
    main()
