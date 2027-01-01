"""Bounded packets for simultaneous and staggered cohorts on 27 frozen price scans."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from functools import lru_cache

from tools.sale_times import require, unique

from . import boundary_history as prior
from . import store_prices as src

OUT = src.ROOT / "results/frontier-market.json"
PLAN = src.ROOT / "research/frontier-market-plan.ko.md"
PIN = "d43ddf10c73b6d52ee30b5bb3f1fb4f8e5ff059d7ff1315b054bfc6d73639daf"
WIDTHS = (5, 10, 20, 50, 100, 200)
JOINS = (0, 3, 5)
METHODS = ("all", "change", "price", "total", "either", "front", "second")
CAP = 3072
PEAK = 1 << 4
SIZES = (
    "packets",
    "rows",
    "overflow",
    "bytes",
    "copies",
    "reads",
    "received",
    "parts",
    "splitBytes",
    "splitCopies",
    "splitReceived",
    "largest",
)
METRICS = ("first", "costFirst", "lost4", "blindFirst")
LAYOUTS = ("initial", "separate", "union")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compact(obj):
    return json.dumps(obj, separators=(",", ":")).encode("ascii")


def forecast(amount, threshold, step):
    if amount is None:
        return None
    fee = (threshold * 15 + 50) // 100 if step % 2 == 0 and amount < threshold else 0
    return amount, amount + fee


def policy(path, join):
    """Post-registration past only. No subscriber ceiling is used here."""
    base = path[join][0]
    masks = [0] * len(METHODS)
    previous = []
    for t in range(join + 1, len(path)):
        current = path[t]
        if not current or current[0] >= base:
            continue
        price, total = current
        cheaper = all(p > price for p, _ in previous)
        less = all(d > total for _, d in previous)
        newer = not previous or price < previous[-1][0] or total < previous[-1][1]
        depth = sum(p <= price and d <= total for p, d in previous)
        for m, yes in enumerate(
            (True, newer, cheaper, less, cheaper or less, depth == 0, depth < 2)
        ):
            if yes:
                masks[m] |= 1 << t
        previous.append(current)
    return tuple(masks)


def goals(path, join):
    base = path[join][0]
    both = cost = 0
    for t in range(join + 1, len(path)):
        entry = path[t]
        if entry and entry[0] < base and 10 * entry[1] <= 9 * base:
            cost |= 1 << t
            if 5 * entry[0] <= 4 * base:
                both |= 1 << t
    return both, cost


def envelope(scope, join, step, stamp, depth, rows):
    return compact(["front-1", scope, join, step, stamp, stamp + 3600, depth, rows])


def charge(widths, header, users, counts):
    """Use exact UTF-8 lengths. One extra byte per row except the first."""
    n = len(widths)
    size = header + sum(widths) + n - 1
    overflow = size > CAP
    parts = 1
    if overflow:
        used = header
        for length in widths:
            require(header + length <= CAP)
            if used > header and used + 1 + length > CAP:
                parts += 1
                used = header
            used += length + (used > header)
    split = size + (parts - 1) * (header - 1)
    full = size + (header + 2) * overflow
    counts[0] += 1
    counts[1] += n
    counts[2] += overflow
    counts[3] += full
    counts[4] += users
    counts[5] += users * overflow
    counts[6] += users * full
    counts[7] += parts
    counts[8] += split
    counts[9] += users * parts
    counts[10] += users * split
    counts[11] = max(counts[11], size)


def trigger(path, joins, aggs):
    by_start = {j: policy(path, j) for j in joins}
    for join, masks in by_start.items():
        q, c = goals(path, join)
        if not c:
            continue
        first = q & -q
        cheapest = c & -c
        for m, mask in enumerate(masks):
            target = aggs[join][m]
            target[0] += bool(mask & first)
            target[1] += bool(mask & cheapest)
            target[2] += bool(q & mask & ~PEAK)
            target[3] += bool(first & by_start[0][m])
    return by_start


def packet_summary():
    return {
        w: {layout: [[0] * len(SIZES) for _ in METHODS] for layout in LAYOUTS}
        for w in WIDTHS
    }


def collect(paths, region, season, stamps, totals, agg, joined):
    """Content is the same for every group width. Distinct SKU vectors share exact cost work."""
    for start in range(0, len(paths), max(WIDTHS)):
        batch = paths[start : start + max(WIDTHS)]
        members = {j: [] for j in JOINS}
        messages = defaultdict(list)
        for pos, (sku, path) in enumerate(batch):
            joins = [j for j in JOINS if path[j]]
            for j in joins:
                members[j].append(pos)
                joined[j] += 1
            schedules = trigger(path, joins, agg)
            combined = [0] * len(METHODS)
            lengths = {}
            for join, plans in schedules.items():
                for m, mask in enumerate(plans):
                    combined[m] |= mask
                    while mask:
                        step = mask.bit_length() - 1
                        mask ^= 1 << step
                        if step not in lengths:
                            p, total = path[step]
                            lengths[step] = len(compact([sku, str(p), str(total)]))
                        messages[join, step, m].append((pos, lengths[step]))
            for m, mask in enumerate(combined):
                while mask:
                    step = mask.bit_length() - 1
                    mask ^= 1 << step
                    messages[-1, step, m].append((pos, lengths[step]))
        for w in WIDTHS:
            out = totals[w]
            users = {
                (j, g): n
                for j, ids in members.items()
                for g, n in Counter(i // w for i in ids).items()
            }
            for (join, t, m), items in messages.items():
                bundles = defaultdict(list)
                for pos, length in items:
                    bundles[pos // w].append(length)
                for g, lengths in bundles.items():
                    if join < 0:
                        n = sum(users.get((j, g), 0) for j in JOINS if j < t)
                        counts = out["union"][m]
                    else:
                        n = users[join, g]
                        counts = out["separate"][m]
                    charge(
                        lengths,
                        header(
                            region, season, max(0, join), t, stamps[t], 1 + (m == 6)
                        ),
                        n,
                        counts,
                    )
                    if join == 0:
                        charge(
                            lengths,
                            header(region, season, 0, t, stamps[t], 1 + (m == 6)),
                            n,
                            out["initial"][m],
                        )


@lru_cache(maxsize=1024)
def header(region, season, join, step, stamp, depth):
    return len(
        envelope(
            ["market", region.upper(), src.REGIONS[region], season],
            join,
            step,
            stamp,
            depth,
            [],
        )
    )


def panel(season, files):
    stamps = [prior.seconds(f["end"]) for f in files]
    scans = [src.scan(src.ROOT / "artifacts/steam", f)[0] for f in files]
    totals = packet_summary()
    joined = Counter()
    scores = {j: [[0] * len(METRICS) for _ in METHODS] for j in JOINS}
    base = scans[0]
    for i, region in enumerate(src.MARKETS):
        keys = sorted(
            (k for k in base if k % 8 == i),
            key=lambda k: hashlib.sha256(f"carry-market/{k}".encode()).digest(),
        )
        median = sorted(base[k] for k in keys)[(len(keys) - 1) // 2]
        paths = [
            (f"SKU{j:07}", [forecast(s.get(k), median, t) for t, s in enumerate(scans)])
            for j, k in enumerate(keys)
        ]
        collect(paths, region, season, stamps, totals, scores, joined)

    def methods(data, labels):
        return {
            k: dict(zip(labels, vals, strict=True))
            for k, vals in zip(METHODS, data, strict=True)
        }

    return {
        "joined": [joined[j] for j in JOINS],
        "scores": {str(j): methods(data, METRICS) for j, data in scores.items()},
        "packets": {
            str(w): {mode: methods(agg, SIZES) for mode, agg in layouts.items()}
            for w, layouts in totals.items()
        },
    }


def throughput(data):
    """Per 1,000 experiments. A relay gets all publications once."""
    answer = {}
    for mode in LAYOUTS:
        for depth in ("front", "second"):
            key = mode + "-" + depth
            answer[key] = {}
            for w in WIDTHS:
                counts = [p["packets"][str(w)][mode][depth] for p in data.values()]
                pub = sum(r["bytes"] for r in counts)
                rx = sum(r["received"] for r in counts)
                answer[key][str(w)] = [
                    1000 * pub + devices * rx for devices in (1, 10, 100, 1000)
                ]
    return answer


def generate():
    files = prior.manifest()
    panels = {}
    for i, name in enumerate(src.EVENTS):
        panels[name] = panel(name, files[i * 9 : i * 9 + 9])
    return {
        "manifest": prior.MANIFEST_HASH,
        "plan": digest(PLAN.read_bytes()),
        "panels": panels,
        "per1000": throughput(panels),
    }


def validate(data):
    prior.manifest()
    ref = json.loads(prior.REPORT.read_bytes(), object_pairs_hook=unique)["panels"]
    require(
        data["manifest"] == prior.MANIFEST_HASH
        and data["plan"] == digest(PLAN.read_bytes())
    )
    require(tuple(data["panels"]) == tuple(src.EVENTS))
    require(data["per1000"] == throughput(data["panels"]))
    for name, p in data["panels"].items():
        initial = sum(ref[name]["registrations"])
        require(
            p["joined"][0] == initial
            and len(p["joined"]) == len(JOINS)
            and all(0 < n <= initial for n in p["joined"])
        )
        require(tuple(p["scores"]) == tuple(map(str, JOINS)))
        for j, rows in p["scores"].items():
            require(tuple(rows) == METHODS)
            valid = rows["all"]
            for method, s in rows.items():
                require(
                    tuple(s) == METRICS
                    and all(type(v) is int and v >= 0 for v in s.values())
                )
                require(
                    s["first"]
                    <= valid["first"]
                    <= valid["costFirst"]
                    <= p["joined"][JOINS.index(int(j))]
                )
                require(
                    s["costFirst"] <= valid["costFirst"]
                    and s["lost4"] <= valid["lost4"] <= valid["first"]
                )
                require(s["blindFirst"] <= valid["first"])
                if j == "0":
                    require(s["blindFirst"] == s["first"])
                if method in ("change", "front", "second"):
                    require(s["first"] == valid["first"])
                if method not in ("price",):
                    require(s["costFirst"] == valid["costFirst"])
            require(rows["second"]["lost4"] == valid["lost4"])
        require(tuple(p["packets"]) == tuple(map(str, WIDTHS)))
        for width, layouts in p["packets"].items():
            require(tuple(layouts) == LAYOUTS)
            for layout, rows in layouts.items():
                require(tuple(rows) == METHODS)
                for method, s in rows.items():
                    require(
                        tuple(s) == SIZES
                        and all(type(v) is int and v >= 0 for v in s.values())
                    )
                    require(
                        s["overflow"]
                        <= s["packets"]
                        <= s["rows"]
                        <= int(width) * s["packets"]
                    )
                    require(
                        s["parts"] >= s["packets"] + s["overflow"]
                        and s["splitBytes"] <= s["parts"] * CAP
                    )
                    require(s["reads"] <= s["copies"] <= s["splitCopies"])
                    require(
                        s["received"] >= s["bytes"]
                        and s["splitReceived"] >= s["splitBytes"]
                    )
                    require((s["largest"] > CAP) == bool(s["overflow"]))
                    if not s["overflow"]:
                        require(
                            s["copies"] == s["splitCopies"]
                            and s["bytes"] == s["splitBytes"]
                            and s["received"] == s["splitReceived"]
                        )
                    require(s["rows"] == p["packets"]["5"][layout][method]["rows"])
                require(
                    rows["price"]["rows"]
                    <= rows["either"]["rows"]
                    <= rows["front"]["rows"]
                    <= rows["second"]["rows"]
                    <= rows["all"]["rows"]
                )
                require(rows["total"]["rows"] <= rows["either"]["rows"])
            for m in METHODS:
                for field in ("packets", "rows"):
                    require(
                        layouts["initial"][m][field]
                        <= layouts["union"][m][field]
                        <= layouts["separate"][m][field]
                    )


def encode(data):
    return (json.dumps(data, indent=2) + "\n").encode()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    raw = OUT.read_bytes()
    validate(json.loads(raw, object_pairs_hook=unique))
    require(digest(raw) == PIN)
    if args.replay:
        require(encode(generate()) == raw)
    print(OUT.name, PIN)


if __name__ == "__main__":
    main()
