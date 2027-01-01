"""Rebuild each funding decision from the stock snapshots, committed rows and cart views."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstgrant_native_live as live
from . import catch_renew_firstgrant_native_shared_live as shared

need = live.need
OUT = live.ROOT / "results/catch-renew-firstgrant-native.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "7c1bd8b2b83bbd72ac7f8f01efec72a7a4fded11ca79b181894d42f2dbef0055"
PAIR_PIN = "7898350e9ca0f8c1ccf90c9b7907629c5364b8ab29afc01070a70c14dadc777c"
PAIR_RAW = RAW.with_name("catch-renew-firstgrant-native-shared.json")
RATE = 5000
STOCK_FAILURE = "woocommerce_rest_product_out_of_stock"


def same(actual, expected):
    need(
        json.dumps(actual, sort_keys=True, allow_nan=False)
        == json.dumps(expected, sort_keys=True, allow_nan=False)
    )


def integer(x, minimum=0):
    need(type(x) is int and x >= minimum)
    return x


def capacity(limits):
    budget, a, b = limits
    return min(integer(budget) // RATE, integer(a), integer(b))


def cart(trace, key, fee=0, *, sold=False, prime=False):
    slot, t0, t1, codes, size, items, totals, method = trace
    same(slot, key)
    need(integer(t0, 1) <= integer(t1, 1) and integer(size, 1))
    same(codes, [200, 200, 201, 201, 200] if prime else [200])
    same(items, [[0, 1, 60000, 60000], [1, 1, 50000, 50000]])
    same(totals, [110000, 0, fee, 110000 + fee, [STOCK_FAILURE] if sold else []])
    same(method, "flat_rate" if fee else "free_shipping")


def ledger(row, limits, records, prior):
    same(row["limits"], limits)
    same(row["woo"], [[qty, 0, qty > 0] for qty in limits[1:]])
    same(row["reserved"], 0)
    at = integer(row["at"], prior)
    end = integer(row["end"], at)
    entries = []
    active = []
    for r in records.values():
        entries.append([r["n"], r["issued_ms"], r["until_ms"], r["revoked"]])
        need(r["issued_ms"] <= at)
        if not r["revoked"] and at < r["until_ms"]:
            need(end < r["until_ms"])
            active.append(r["n"])
    same(row["entries"], sorted(entries))
    same(row["active"], sorted(active))
    return end


def request(entry, slot):
    cart(entry["trace"], slot)
    times = [
        integer(entry[k], 1)
        for k in ("start", "read", "ready", "begin", "check", "end")
    ]
    need(times == sorted(times))
    need(entry["trace"][2] <= times[0] // 10**6)
    return times


def receipt(entry, ttl):
    record = entry["record"]
    seq = integer(record["n"], 1)
    ms = integer(record["issued_ms"], entry["check"] // 1000)
    need(ms <= entry["end"] // 1000)
    same(record, {"n": seq, "issued_ms": ms, "until_ms": ms + ttl, "revoked": 0})
    return record


def issued(row, limits, original, seq0):
    name = row["name"]
    duplicate = name == "repeat"
    free = name == "startTogether"
    locked = row["locked"]
    barrier = integer(row["unlock"], 1)
    requests = row["requests"]
    need(len(requests) == 4)
    need(max(e["start"] for e in requests) < min(e["end"] for e in requests))
    cap = capacity(limits)
    records = {}
    repeated = []
    for i, e in enumerate(requests):
        private = 0 if duplicate else i
        slot = row["cid"] * 10 + private
        start, read, ready, begin, _, _ = request(e, slot)
        need(row["prime"][private][2] <= start // 10**6)
        same(e["barrier"], barrier)
        if free:
            need(start <= barrier <= read)
        else:
            need(ready <= barrier <= begin)
            same(e["filled"], 0)
        same(e["snapshot"], original)
        seen = integer(e["filled"])
        count = integer(e["taken"])
        need(seen <= count <= 3)
        if locked:
            same(e["limits"], limits)
            need(count <= cap)
        else:
            same(e["limits"], original)
            same(seen, count)
        if duplicate and count:
            need(e["decision"] == "repeat")
            repeated.append(e["record"])
        elif count < capacity(e["limits"]):
            need(e["decision"] == "granted" and private not in records)
            records[private] = receipt(e, row["ttl"])
        else:
            need(e["decision"] == "full" and e["record"] is None)
    if duplicate:
        same(repeated, [records[0]] * 3)
    if locked:
        same(len(records), cap)
        ordered = sorted(requests, key=lambda e: e["check"])
        same([e["taken"] for e in ordered], [min(i, cap) for i in range(4)])
    elif not free:
        same(len(records), 4)
    else:
        need(1 <= len(records) <= 4)
    same(
        sorted(r["n"] for r in records.values()), list(range(seq0, seq0 + len(records)))
    )
    return records


def views(row, records, label, prior, *, sold=False, offset=None):
    if offset is None:
        offset = row["cid"] * 10
    subsidy = 0
    last = prior
    for i, r in enumerate(row[label]):
        grant = records.get(i)
        at = integer(r["at_ms"], prior)
        visible = bool(grant and not grant["revoked"])
        period = [grant["issued_ms"], grant["until_ms"]] if visible else [0, 0]
        same([r["issued_ms"], r["until_ms"]], period)
        if visible:
            same([r["n"], r["revoked"]], [grant["n"], 0])
        else:
            need("n" not in r and "revoked" not in r)
        applied = visible and period[0] <= at < period[1] and not sold
        same(r["ok"], applied)
        same(r["saved"], RATE if applied else 0)
        cart(r["cart"], offset + i, 0 if applied else RATE, sold=sold)
        need(prior // 1000 <= r["cart"][1] <= r["cart"][2] <= at // 1000)
        last = max(last, at)
        subsidy += int(applied)
    need(len(row[label]) == 4)
    return last, subsidy


def retries(row, label, idx, records, t, seq):
    winner, loser = row[label]
    prior = records[idx]
    other = (idx + 1) % 4
    for e, k in [(winner, idx), (loser, other)]:
        times = request(e, row["cid"] * 10 + k)
        need(e["barrier"] is None and t <= times[0] // 1000)
        same(e["limits"], [5000, 4, 4])
        same(e["snapshot"], e["limits"])
        same(e["filled"], int(label == "again"))
        same(e["taken"], e["filled"])
        t = times[-1] // 1000
    same(winner["record"], prior)
    if label == "again":
        need(t < prior["until_ms"])
        same(
            [winner["decision"], loser["decision"], loser["record"]],
            ["repeat", "full", None],
        )
    else:
        need(winner["start"] // 1000 >= prior["until_ms"])
        same([winner["decision"], loser["decision"]], ["expired", "granted"])
        record = receipt(loser, row["ttl"])
        same(record["n"], seq)
        records[other] = record
    return t


def wave(row, num, params, previous, seq):
    name, start, change, locked = params
    ttl = 4000 if name == "expire" else 10000
    same([row["name"], row["cid"], row["locked"], row["ttl"]], [name, num, locked, ttl])
    t = ledger(row["init"], start, {}, previous)
    need(len(row["prime"]) == 4)
    for i, trace in enumerate(row["prime"]):
        cart(trace, num * 10 + i, prime=True)
        need(t // 1000 <= trace[1] <= trace[2] <= row["unlock"] // 10**6)
    need(("adjust" in row) == bool(change))
    if change:
        t = ledger(row["adjust"], change, {}, t)
        need(
            max(e["ready"] for e in row["requests"]) // 1000
            <= row["adjust"]["at"]
            <= t
            <= row["unlock"] // 1000
        )
    limits = change or start
    records = issued(row, limits, start, seq)
    count = len(records)
    seq += count
    t = ledger(
        row["issued"], limits, records, max(e["end"] for e in row["requests"]) // 1000
    )
    need(len(row["issued"]["active"]) == count)
    special = name in ("repeat", "expire")
    need(("again" in row) == special)
    if special:
        idx = next(iter(records))
        t = retries(row, "again", idx, records, t, seq)
    if name == "after":
        limits = (20000, 1, 4)
        t = ledger(row["decline"], limits, records, t)
    same(row["raised"], [5000, 110001])
    sold = not all(limits[1:])
    t, benefits = views(row, records, "view", t, sold=sold)
    t = ledger(row["afterView"], limits, records, t)
    same(benefits, 0 if sold else count)
    need(len(row["afterView"]["active"]) == count)
    if name == "after":
        records = {
            i: record | {"revoked": int(record["n"] > seq - count)}
            for i, record in records.items()
        }
        t = ledger(row["trim"], limits, records, t)
        t, trimmed = views(row, records, "limited", t)
        t = ledger(row["return"], start, records, t)
        limits = start
        t, returned = views(row, records, "restored", t)
        same([trimmed, returned], [1, 1])
    if name == "expire":
        t, expired = views(row, records, "expired", t)
        t = ledger(row["empty"], limits, records, t)
        same([expired, row["empty"]["active"]], [0, []])
        same(row["reset"], [5000, 110000])
        t = retries(row, "next", idx, records, t, seq)
        seq += 1
        same(row["raisedAgain"], [5000, 110001])
        t, reassigned = views(row, records, "reissued", t)
        same(reassigned, 1)
    end = ledger(row["final"], limits, records, t)
    cap = capacity(change or start)
    budget, a, b = change or start
    first = min(e["begin"] for e in row["requests"])
    stats = Counter(
        waves=1,
        requests=4,
        possible=cap,
        granted=count,
        over=max(count - cap, 0),
        under=max(cap - count, 0),
        exceededWaves=int(count > cap),
        budgetAboveKRW=max(0, RATE * count - budget),
        excessA=max(0, count - a),
        excessB=max(0, count - b),
        freeAfterChange=benefits,
        stockErrors=4 if sold else 0,
        shippingKRW=RATE * benefits,
    )
    delay = [e["end"] - e["begin"] for e in row["requests"]]
    spread = max(e["begin"] for e in row["requests"]) - first
    return stats, delay, spread, end, seq


def summarize(data):
    same(data["sources"], live.sources())
    totals = {"snapshot": Counter(), "locked": Counter()}
    starts = {k: Counter() for k in totals}
    counters = {}
    durations = {k: [] for k in totals}
    bursts = {k: [] for k in totals}
    for store, zone in zip(data["stores"], live.ZONES, strict=True):
        v = store["version"]
        same([v["wordpress"], v["woocommerce"], v["timezone"]], ["7.2", "11.4.1", zone])
        same(store["engines"], ["InnoDB"] * 3)
        same(store["orders"], 0)
        need(len(store["seed"]["ids"]) == len(set(store["seed"]["ids"])) == 2)
        end, seq = 0, 1
        for i, (row, case) in enumerate(
            zip(store["waves"], live.schedule(zone), strict=True), 1
        ):
            results, times, spread, end, seq = wave(row, i, case, end, seq)
            need(end < store["seed"]["end"] * 1000)
            mode = "locked" if case[3] else "snapshot"
            name = case[0]
            counters.setdefault(name, {}).setdefault(mode, Counter()).update(results)
            if name == "startTogether":
                starts[mode].update(results)
            elif name not in ("repeat", "expire", "after"):
                totals[mode].update(results)
                durations[mode].extend(times)
                bursts[mode].append(spread)
    return {
        "total": totals,
        "startTogether": starts,
        "byCase": counters,
        "decisionUs": durations,
        "startSpreadUs": bursts,
        "orders": 0,
        "wooReservations": 0,
        "scope": "Four parallel private guest requests per campaign. Only the synthetic campaign ledger allocates stock and shipping capacity.",
    }


def two_campaigns(row, j, params, previous, seq):
    name, a, b, left, right, pooled = params
    same([row["name"], row["pooled"]], [name, pooled])
    limits = [[left, a, b], [right, a, b]]
    cap = min(a, b, min(2, left // RATE) + min(2, right // RATE))
    t = previous
    for init, scope in zip(row["init"], limits, strict=True):
        t = ledger(init, scope, {}, t)
    offset = 1000 + 4 * j
    need(len(row["prime"]) == len(row["requests"]) == 4)
    for i, p in enumerate(row["prime"]):
        cart(p, offset + i, prime=True)
        need(t // 1000 <= p[1] <= p[2] <= row["unlock"] // 10**6)
    records = {}
    counts = [0, 0]
    for i, e in sorted(enumerate(row["requests"]), key=lambda pair: pair[1]["check"]):
        idx = i // 2
        start, _, ready, begin, _, _ = request(e, offset + i)
        need(row["prime"][i][2] <= start // 10**6)
        need(ready <= row["unlock"] <= begin)
        same(e["barrier"], row["unlock"])
        same(e["snapshot"], limits[idx])
        same(e["limits"], limits[idx])
        other = counts[1 - idx] if pooled else 0
        same([e["filled"], e["taken"], e["other"]], [0, counts[idx], other])
        expected = (counts[idx] + 1) * RATE <= limits[idx][0] and counts[
            idx
        ] + other < min(a, b)
        if expected:
            same(e["decision"], "granted")
            record = receipt(e, 10000)
            same(record["n"], seq)
            seq += 1
            records[i] = record
            counts[idx] += 1
        else:
            need(e["decision"] == "full" and e["record"] is None)
    total = sum(counts)
    if pooled:
        same(total, cap)
    same(row["raised"], [RATE, 110001])
    t, saved = views(
        row,
        records,
        "view",
        max(e["end"] for e in row["requests"]) // 1000,
        offset=offset,
    )
    same(saved, total)
    for idx, (final, scope) in enumerate(zip(row["final"], limits, strict=True)):
        own = {k: r for k, r in records.items() if k // 2 == idx}
        t = ledger(final, scope, own, t)
        same(len(final["active"]), counts[idx])
    return (
        Counter(
            waves=1,
            requests=4,
            possible=cap,
            granted=total,
            over=max(0, total - cap),
            exceededWaves=int(total > cap),
            under=max(0, cap - total),
            excessA=max(0, total - a),
            excessB=max(0, total - b),
            freeAfterChange=saved,
            shippingKRW=saved * RATE,
            left=counts[0],
            right=counts[1],
        ),
        t,
        seq,
    )


def pairs(data):
    same(data["sources"], shared.sources())
    summary = {"local": Counter(), "pooled": Counter()}
    cases = {}
    for store, zone in zip(data["stores"], live.ZONES, strict=True):
        v = store["version"]
        same([v["wordpress"], v["woocommerce"], v["timezone"]], ["7.2", "11.4.1", zone])
        need(len(store["seed"]["ids"]) == len(set(store["seed"]["ids"])) == 2)
        same(store["engines"], ["InnoDB"] * 3)
        same(store["orders"], 0)
        end, seq = 0, 1
        for j, (row, params) in enumerate(
            zip(store["waves"], shared.schedule(zone), strict=True)
        ):
            stats, end, seq = two_campaigns(row, j, params, end, seq)
            need(end < store["seed"]["end"] * 1000)
            key = "pooled" if params[-1] else "local"
            summary[key].update(stats)
            cases.setdefault(params[0], {}).setdefault(key, Counter()).update(stats)
    return {"total": summary, "byCase": cases, "orders": 0, "wooReservations": 0}


def frozen_pairs():
    raw = PAIR_RAW.read_bytes()
    need(sha256(raw).hexdigest() == PAIR_PIN)
    return json.loads(raw)


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    result = summarize(frozen()) | {"paired": pairs(frozen_pairs())}
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
