"""Measured serialization of anonymous daily public price drops and simulated costs."""

import json
import struct
import sys
import zlib
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_watchtray_long as long

need = long.need
OUT = long.OUT.with_name("catch-renew-watchtray-wake.json")
PIN = "bb9de1f4c839f0024bb22411b9f5ab0c1f046acedf626f2d2ef8dd704481d582"
QUANTITIES = (1, 10, 100, 0)
VENUES = ("daily", "fall", "history")
HEAD = struct.Struct(">IIII")
CURRENT = struct.Struct(">II")
FALL = struct.Struct(">III")
SLOT = struct.Struct(">BI")
SINGLE = HEAD.size * 2 + 4 + CURRENT.size


def source_record(item, t, series):
    price = series[t]
    payload = CURRENT.pack(item, price)
    top = price
    points = []
    for d in range(1, min(t, 13) + 1):
        value = series[t - d]
        if value <= 0:
            points.append(SLOT.pack(d, 0))
            break
        if value > top:
            points.append(SLOT.pack(d, value))
            top = value
    return payload, payload + bytes([len(points)]) + b"".join(points)


def publish(shop, catalog):
    totals = {k: Counter() for k in VENUES}
    signals = defaultdict(list)
    for t in range(84):
        packets = [[], [], []]
        for item, series in catalog:
            price = series[t]
            if price <= 0:
                continue
            current, older = source_record(item, t, series)
            packets[0].append(current)
            packets[2].append(older)
            if t and series[t - 1] > price:
                packets[1].append(FALL.pack(item, series[t - 1], price))
        for kind, (name, body) in enumerate(zip(VENUES, packets, strict=True), 1):
            blob = HEAD.pack(shop, t, kind, len(body)) + b"".join(body)
            if name == "fall":
                a, b, c, length = HEAD.unpack_from(blob)
                need((a, b, c, length) == (shop, t, 2, len(body)))
                for item, previous, amount in FALL.iter_unpack(blob[HEAD.size :]):
                    need(previous > amount > 0)
                    signals[item].append((b, previous, amount))
            gz = len(zlib.compress(blob, 6, wbits=31))
            totals[name].update(
                pages=1,
                empty=int(not body),
                rows=len(body),
                raw=len(blob),
                gzip=gz,
                wire=HEAD.size + min(len(blob), gz),
            )
    return totals, signals


def confirm(series, cap, signals, delay):
    """Always look up the separate day slot. The feed amounts cannot authorize display."""
    initial = True
    result = Counter()
    for t, before, amount in signals:
        if not before > cap >= amount > 0:
            continue
        if initial:
            initial = False
            continue
        if t + delay >= len(series):
            result["outside"] += 1
            continue
        price = series[t + delay]
        result[
            "unknown"
            if price <= 0
            else "over"
            if price > cap
            else "same"
            if amount == price
            else "changed"
        ] += 1
    return result


def events(series, cap):
    z = Counter()
    first = None
    prior = 0
    for t, p in enumerate(series):
        if p <= 0:
            continue
        if t and p <= cap:
            previous = series[t - 1]
            if first is not None and previous <= 0 and prior > cap:
                z["bridgeUnknown"] += 1
            if previous > cap:
                if first is None:
                    first = t
                    z["closed"] += 1
                else:
                    z["hits"] += 1
                    end = t + 1
                    while end < len(series) and 0 < series[end] <= cap:
                        end += 1
                    z["period14"] += min(14, end - t)
                    z["missing" + str(t % 7)] += 1
                    if t + 1 == len(series):
                        label = "outside"
                    elif series[t + 1] <= 0:
                        label = "unknown"
                    elif series[t + 1] > cap:
                        label = "over"
                    elif series[t + 1] != p:
                        label = "changed"
                    else:
                        label = "same"
                    z[label] += 1
                    if label in ("same", "changed"):
                        z["retry" + str(t % 7)] += 1
        prior = p
    return z


def reading(series):
    start = next(i for i, p in enumerate(series) if p > 0)
    private = 0
    for t in range(start + 1, len(series)):
        private += SINGLE
        if series[t] > 0:
            top = series[t]
            private += 1
            for dist in range(1, min(t, 13) + 1):
                p = series[t - dist]
                if p <= 0:
                    private += 5
                    break
                if p > top:
                    private += 5
                    top = p
    return {
        "items": 1,
        "private14": private,
        "privateDaily": SINGLE * (len(series) - 1 - start),
    }


def capture():
    products, audit = long.read()
    need(audit == long.frozen()["audit"])
    by_shop = defaultdict(list)
    for (shop, item), seq in products.items():
        by_shop[shop].append((item, seq))
    print("premises", len(by_shop), file=sys.stderr, flush=True)
    pages = {k: Counter() for k in VENUES}
    costs = {str(n): Counter() for n in QUANTITIES}
    scores = {str(rate): {str(n): Counter() for n in QUANTITIES} for rate in (90, 98)}
    for pos, (shop, catalog) in enumerate(by_shop.items()):
        if pos % 1000 == 0:
            print(pos, file=sys.stderr, flush=True)
        catalog.sort()
        volume, signals = publish(shop, catalog)
        for k, v in volume.items():
            pages[k].update(v)
        catalog.sort(key=lambda x: next(i for i, p in enumerate(x[1]) if p > 0))
        local = Counter()
        recorded = {rate: Counter() for rate in scores}
        for n, (item, seq) in enumerate(catalog, 1):
            local.update(reading(seq))
            start = next(p for p in seq if p > 0)
            if any(a > b > 0 for a, b in pairwise(seq)):
                for rate in scores:
                    cap = start * int(rate) // 100
                    z = events(seq, cap)
                    now = confirm(seq, cap, signals[item], 0)
                    late = confirm(seq, cap, signals[item], 1)
                    need(now["same"] == z["hits"] == sum(now.values()))
                    need(
                        all(
                            z[k] == late[k]
                            for k in ("same", "changed", "unknown", "over", "outside")
                        )
                    )
                    recorded[rate].update(z)
            for q in QUANTITIES:
                if n != (min(q, len(catalog)) if q else len(catalog)):
                    continue
                costs[str(q)].update(local)
                costs[str(q)]["premises"] += 1
                costs[str(q)]["full"] += q > 0 and n == q
                for rate in scores:
                    scores[rate][str(q)].update(recorded[rate])
    return {
        "base": long.PIN,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "pages": pages,
        "sizes": costs,
        "scores": scores,
        "credit": "KPDN and DOSM Malaysia PriceCatcher CC BY 4.0. Aggregate simulated messages. Noncommercial research.",
    }


def burden(data, rate, n, subscribers=1):
    """Fourteen times expected total bytes. The common cost is never dropped."""
    need(type(subscribers) is int and subscribers > 0)
    p = data["pages"]
    s = data["sizes"][str(n)]
    a = Counter(data["scores"][str(rate)][str(n)])
    shared = 14 * SINGLE * (s["items"] + a["closed"]) * subscribers
    direct = 14 * SINGLE * a["hits"] * subscribers
    return {
        "daily": shared + 14 * p["daily"]["wire"] + direct,
        "fall": shared + 14 * p["fall"]["wire"] + direct,
        "history": shared + p["history"]["wire"] + SINGLE * a["period14"] * subscribers,
        "private14": shared + s["private14"] * subscribers,
        "privateDaily": shared + 14 * s["privateDaily"] * subscribers,
    }


def break_even(data, rate, n):
    current = burden(data, rate, n)
    cost = 14 * data["pages"]["fall"]["wire"]
    larger = current["private14"] - current["fall"] + cost
    return (cost + larger - 1) // larger if larger > 0 else None


def failure(stats):
    z = Counter(stats)
    return {
        "sent": z["hits"],
        "nextDay": z["same"] + z["changed"],
        "dropped": [z["hits"] - z["missing" + str(i)] for i in range(7)],
        "retried": [
            z["hits"] - z["missing" + str(i)] + z["retry" + str(i)] for i in range(7)
        ],
    }


def validate(data):
    reference = long.frozen()
    need(data["base"] == long.PIN and set(data["scores"]) == {"90", "98"})
    places = data["sizes"]["0"]["premises"]
    need(data["sizes"]["0"]["items"] == reference["audit"]["items"])
    need(data["sizes"]["1"]["items"] == places)
    for page in data["pages"].values():
        need(page["pages"] == places * 84 and 0 <= page["empty"] <= places * 84)
        need(
            0
            < page["wire"]
            <= page["pages"] * HEAD.size + min(page["raw"], page["gzip"])
        )
    for name, width in (("daily", 8), ("fall", 12)):
        p = data["pages"][name]
        need(p["raw"] == p["pages"] * HEAD.size + p["rows"] * width)
    need(
        data["pages"]["daily"]["rows"]
        == data["pages"]["history"]["rows"]
        == sum(reference["audit"]["used"])
    )
    for rate, groups in data["scores"].items():
        target = long.ab.combine(reference["results"][rate]["84"]["14"])["counts"]
        need(
            groups["0"]["hits"] * 14 == target["eligible"]
            and groups["0"]["closed"] * 14 == target["paths"]
        )
        need(groups["0"]["period14"] == target["possible"])
        last = 0
        for q in QUANTITIES:
            z = Counter(groups[str(q)])
            need(z["hits"] >= last and z["hits"] <= z["period14"] <= z["hits"] * 14)
            last = z["hits"]
            need(
                sum(z[k] for k in ("outside", "unknown", "over", "changed", "same"))
                == z["hits"]
            )
            f = failure(z)
            need(sum(f["dropped"]) == z["hits"] * 6)
            need(sum(f["retried"]) == z["hits"] * 6 + f["nextDay"])
            need(
                all(
                    0 <= a <= b <= z["hits"]
                    for a, b in zip(f["dropped"], f["retried"], strict=True)
                )
            )
            limit = break_even(data, rate, q)
            if limit:
                cost = burden(data, rate, q, limit)
                need(cost["fall"] <= cost["private14"])
                if limit > 1:
                    cost = burden(data, rate, q, limit - 1)
                    need(cost["fall"] > cost["private14"])
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    print(
        json.dumps(
            {rate: failure(groups["0"]) for rate, groups in data["scores"].items()},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
