"""One static file per day or a smaller current-price response. Offline PriceCatcher replay."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict

from tools.sale_times import require

from . import pricewindow_panel as prior
from .pricewindow_retry import signals

OUT = prior.OUT.with_name("aisle-panel.json")
PIN = "571792faf69eccda7788f0192e5d5d965c77dab5977230965bff0017bd8c0d37"
KS = (1, 16, 64, 256)
WIDTHS = (1, 3, 10)
DAYS = range(16, 30)
BANDS = ("small", "medium", "large")
LEVEL = 6


def fnv(sku):
    n = 2166136261
    for b in sku.encode("ascii"):
        n = ((n ^ b) * 16777619) & 0xFFFFFFFF
    return n


def bucket(h, k):
    require(k in KS)
    return h >> (33 - k.bit_length())


def rounded(n):
    return (n + 63) // 64 * 64


def head(day, k, i):
    return [1, "market", "MY", "MYR", "one", day, day * 86400, (day + 1) * 86400, k, i]


def price(p):
    return f"{p // 100}.{p % 100:02d}" if p is not None else None


def pack(v):
    return json.dumps(v, separators=(",", ":")).encode("ascii")


def wire(d, k, i, rows):
    return pack([*head(d, k, i), rows])


def gz(b):
    return gzip.compress(b, compresslevel=LEVEL, mtime=0)


def recover(body, d, k, compressed=False, hashes=None):
    require(len(body) % (64 * k) == 0)
    size = len(body) // k
    data = {}
    for i in range(k):
        part = body[i * size : (i + 1) * size]
        if compressed:
            raw = gzip.decompress(part)
        else:
            require(part[-1:] == b"\n")
            raw = part[:-1].rstrip(b" ")
        v = json.loads(raw)
        require(v[:-1] == head(d, k, i))
        rows = v[-1]
        require(rows == sorted(rows))
        for name, p in rows:
            h = hashes[name] if hashes is not None else fnv(name)
            require(name not in data and bucket(h, k) == i)
            data[name] = p
    return data


def blocks(d, k, rows, hashes):
    groups = [[] for _ in range(k)]
    for name, p in rows.items():
        groups[bucket(hashes[name], k)].append([name, p])
    raw = [wire(d, k, i, g) for i, g in enumerate(groups)]
    packed = [gz(b) for b in raw]
    width = rounded(max(map(len, raw)) + 1)
    compressed = rounded(max(map(len, packed)))
    plain = b"".join(b.ljust(width - 1, b" ") + b"\n" for b in raw)
    zipped = b"".join(b.ljust(compressed, b"\0") for b in packed)
    require(recover(plain, d, k, hashes=hashes) == rows)
    require(recover(zipped, d, k, True, hashes) == rows)
    return {
        "width": width,
        "compressed": compressed,
        "raw": sum(map(len, raw)),
        "gzip": sum(map(len, packed)),
        "empty": sum(not g for g in groups),
    }


def plans(reg, hashes):
    keys = sorted(reg, key=lambda name: hashlib.sha256(name.encode()).digest())
    out = {}
    for width in WIDTHS:
        n = len(keys) // width
        groups = [keys[i * width : (i + 1) * width] for i in range(n)]
        out[str(width)] = {
            "sets": n,
            "requests": {
                str(k): sum(
                    len({bucket(hashes[name], k) for name in g}) for g in groups
                )
                for k in KS
            },
            "batch": 0,
            "single": 0,
        }
    return keys, out


def row_size(name, p):
    # Compact [“sku”,“price”] or [“sku”,null], plus its adjacent comma.
    return len(name) + (len(p) + 8 if p is not None else 10)


def sizes(d, k):
    return [len(wire(d, k, i, [])) for i in range(k)]


def local_width(entries, overhead, k):
    counts = Counter()
    for h, n in entries:
        counts[bucket(h, k)] += n
    # Nonempty lines replace one phantom comma by LF. Empty lines have just LF.
    longest = overhead[-1] + 1
    for i, n in counts.items():
        longest = max(longest, overhead[i] + n)
    return rounded(longest)


def store_scores(catalog, names, hashes, history):
    shops = defaultdict(list)
    for i, (shop, _) in catalog.items():
        shops[shop].append(i)
    headers = {d: {k: sizes(d, k) for k in KS} for d in range(15, 30)}
    samples = defaultdict(list)
    for aliases in shops.values():
        if not any(i in history[15] for i in aliases):
            continue
        aliases.sort(key=names.get)
        total = Counter()
        for d in range(15, 30):
            r = [[names[i], price(history[d][i])] for i in aliases if i in history[d]]
            entries = [(hashes[name], row_size(name, p)) for name, p in r]
            widths = {k: local_width(entries, headers[d][k], k) for k in KS}
            raw = wire(d, 1, 0, r)
            require(widths[1] == rounded(len(raw) + 1))
            if d == 15:
                chosen = min(KS, key=widths.get)
                continue
            total.update({str(k): v for k, v in widths.items()})
            total["full"] += len(gz(raw))
            total["chosen"] += widths[chosen]
        band = BANDS[0 if len(aliases) <= 20 else 1 if len(aliases) <= 100 else 2]
        samples[band].append(dict(total))
    return samples


def distributions(samples):
    out = {}
    for band in (*BANDS, "all"):
        rows = (
            samples[band] if band != "all" else [s for b in BANDS for s in samples[b]]
        )
        if not rows:
            continue
        out[band] = r = {"stores": len(rows), "full": sum(v["full"] for v in rows)}
        for m in ("1", "16", "64", "256", "chosen"):
            ratios = sorted(v["full"] * 1000 // v[m] for v in rows)
            r[m] = {
                "bytes": sum(v[m] for v in rows),
                "wins": sum(v[m] < v["full"] for v in rows),
                "wins512": sum(v[m] + 14 * 512 < v["full"] for v in rows),
                "ratio_milli": [
                    ratios[(len(rows) * p - 1) // 100] for p in (10, 50, 90)
                ],
            }
    return out


def measure(month):
    catalog, days, _ = prior.load(month)
    print(month, "loaded", flush=True)
    names = {i: f"{a}-{b}" for i, (a, b) in catalog.items()}
    hashes = {name: fnv(name) for name in names.values()}
    reg = {names[i]: price(p) for i, p in days[15].items()}
    keys, groups = plans(reg, hashes)
    shared = signals(days)
    rows = []
    seen = set()
    for d in DAYS:
        now = {
            name: price(days[d][i])
            for i, name in sorted(names.items(), key=lambda x: x[1])
            if i in days[d]
        }
        blocks_by_k = {str(k): blocks(d, k, now, hashes) for k in KS}
        full = blocks_by_k["1"]["gzip"]
        delta = prior.prior.difference(days[d - 1], days[d])
        require(prior.apply(days[d - 1], delta) == days[d])

        def packed(prices, d=d):
            items = sorted([names[i], price(p)] for i, p in prices.items())
            return len(gz(wire(d, 1, 0, items)))

        change = packed(delta)
        first = {names[i] for i, p in days[d].items() if p < days[15].get(i, 0)} - seen
        require(first <= {names[i] for i in shared[d]["w14"]})
        plain = len(wire(d, 1, 0, [])) - 1
        lengths = [row_size(n, now.get(n)) for n in keys]
        require(
            plain + sum(lengths)
            == len(wire(d, 1, 0, sorted([n, now.get(n)] for n in keys)))
        )
        for w in WIDTHS:
            spec = groups[str(w)]
            n = spec["sets"]
            total = sum(lengths[: w * n])
            spec["batch"] += total + plain * n
            spec["single"] += total + plain * w * n
        rows.append(
            {
                "day": d,
                "observed": len(now),
                "active": len(reg) - len(seen),
                "first": len(first),
                "blocks": blocks_by_k,
                "full": full,
                "change": change,
                "adaptive": min(full, change),
                "w14": packed(shared[d]["w14"]),
                "singles": sum(
                    plain + l for l, n in zip(lengths, keys) if n not in seen
                ),
            }
        )
        seen.update(first)
    print(month, "market", flush=True)
    samples = store_scores(catalog, names, hashes, days)
    print(month, "stores", flush=True)
    return {
        "registered": len(reg),
        "first": len(seen),
        "plans": groups,
        "days": rows,
        "stores": distributions(samples),
    }, samples


def capture():
    samples = defaultdict(list)
    months = {}
    for m in prior.prior.PINS:
        months[m], panel = measure(m)
        for b, values in panel.items():
            samples[b].extend(values)
    return {
        "pins": prior.prior.PINS,
        "months": months,
        "stores": distributions(samples),
    }


def pool(months):
    all_days = [d for m in months.values() for d in m["days"]]
    market = {
        name: sum(d[name] for d in all_days)
        for name in ("full", "change", "adaptive", "w14", "active", "first")
    }
    market["registered"] = sum(m["registered"] for m in months.values())
    market["raw"] = sum(d["blocks"]["1"]["raw"] for d in all_days)
    market["blocks"] = {}
    for key in map(str, KS):
        cols = [d["blocks"][key] for d in all_days]
        totals = {name: sum(b[name] for b in cols) for name in cols[0]}
        market["blocks"][key] = totals
    watchers = {}
    for width in (*WIDTHS, 0):
        label = str(width) if width else "stop"
        totals = Counter()
        for m in months.values():
            spec = m["plans"][str(width or 1)]
            totals["sets"] += spec["sets"]
            if width:
                totals["single"] += spec["single"]
                totals["batch"] += spec["batch"]
            for d in m["days"]:
                n = spec["sets"] if width else d["active"]
                if not width:
                    totals["single"] += d["singles"]
                    totals["batch"] += d["singles"]
                totals["days"] += n
                for method in ("full", "change", "adaptive", "w14"):
                    totals[method] += d[method] * n
                totals["raw"] += d["blocks"]["1"]["raw"] * n
                for k in map(str, KS):
                    requests = spec["requests"][k] if width else n
                    b = d["blocks"][k]
                    totals["requests" + k] += requests
                    totals["range" + k] += b["width"] * requests
                    totals["packed" + k] += b["compressed"] * requests
        watchers[label] = dict(totals)
    return {"market": market, "watchers": watchers}


def verify(data):
    prev = prior.OUT.read_bytes()
    require(hashlib.sha256(prev).hexdigest() == prior.PIN)
    ref = json.loads(prev)
    require(
        data["pins"] == prior.prior.PINS and set(data["months"]) == set(data["pins"])
    )
    require(pool(data["months"]) == data["summary"])
    for m, v in data["months"].items():
        r = ref["months"][m]
        require(v["registered"] == r["score"]["one"]["registered"])
        require(v["first"] == r["score"]["one"]["first"])
        require(v["stores"]["all"]["stores"] == r["sellers"]["stores"])
        n = v["registered"]
        for d, expected in zip(v["days"], r["days"][1:], strict=True):
            require(
                (d["day"], d["observed"]) == (expected["day"], expected["observed"])
            )
            require(d["active"] == n and 0 <= d["first"] <= n)
            n -= d["first"]
            require(d["adaptive"] == min(d["full"], d["change"]))
            require(d["full"] == d["blocks"]["1"]["gzip"])
            for k in KS:
                b = d["blocks"][str(k)]
                require(0 <= b["empty"] <= k)
                require(b["width"] % 64 == b["compressed"] % 64 == 0)
                require(0 < b["raw"] + k <= b["width"] * k)
                require(0 < b["gzip"] <= b["compressed"] * k)
        require(v["registered"] - n == v["first"])
        for w in WIDTHS:
            spec = v["plans"][str(w)]
            require(spec["sets"] == v["registered"] // w)
            require(spec["batch"] <= spec["single"])
            hits = [spec["requests"][str(k)] for k in KS]
            require(
                hits == sorted(hits)
                and hits[0] == spec["sets"]
                and hits[-1] <= spec["sets"] * w
            )
    total = data["stores"]["all"]
    for band, values in data["stores"].items():
        for field in ("stores", "full"):
            require(
                values[field]
                == sum(
                    m["stores"].get(band, {}).get(field, 0)
                    for m in data["months"].values()
                )
            )
        for k in ("1", "16", "64", "256", "chosen"):
            a = values[k]
            require(0 <= a["wins512"] <= a["wins"] <= values["stores"])
            require(sorted(a["ratio_milli"]) == a["ratio_milli"])
            for field in ("bytes", "wins", "wins512"):
                require(
                    a[field]
                    == sum(
                        m["stores"][band][k][field]
                        for m in data["months"].values()
                        if band in m["stores"]
                    )
                )
    require(sum(data["stores"][b]["stores"] for b in BANDS) == total["stores"])
    return data


def build():
    data = capture()
    data["summary"] = pool(data["months"])
    return verify(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--replay", action="store_true")
    flags.add_argument("--write", action="store_true")
    args = p.parse_args()
    if args.write:
        OUT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print("Aisle panel", digest)
    if not args.write:
        require(digest == PIN)
    saved = verify(json.loads(raw))
    if args.replay:
        require(build() == saved)


if __name__ == "__main__":
    main()
