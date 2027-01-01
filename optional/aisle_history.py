"""Current-only deterministic public groups. Anonymous daily aggregates only."""

import argparse
import base64
import csv
import gzip
import hashlib
import json
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

from optional import since_history as s

OUT = s.OUT.with_name("aisle-history.json")
BASE = "698b60a2590f262b526a99f251495667cf7b0fdb9c85efcf299f972505bf6f6f"
WIDTHS = (1, 16, 64, 256)
TITLES = ("1", "16", "64", "256", "W14")
HEADERS = (0, 300, 1000)


def require(ok):
    if not ok:
        raise ValueError("Invalid current-group replay")


def fnv(sku):
    require(sku.isascii() and sku.isdecimal())
    value = 2166136261
    for b in sku.encode("ascii"):
        value = ((value ^ b) * 16777619) & 0xFFFFFFFF
    return value


def bucket(code, k):
    require(k in WIDTHS)
    return code >> (33 - k.bit_length())


def single(name, price):
    # ["sku"] request and [["sku",price]] reply. Use zero when unobserved.
    return 11 + 2 * len(name) + len(str(price or 0))


def delta(p):
    return max(3, len(str(p or 0))) + 3 - len(str(p or 0))


def fixed_width(day, k, parts):
    prefix = [1, "market", "US", "USD", "one", day, 86400 * day, 86400 * (day + 1), k]
    # len(canonical(...)) already includes one LF; replace the two-byte [].
    largest = max(
        len(canonical([*prefix, i, []])) - 2 + size + extra
        for i, (_, size, extra) in enumerate(parts)
    )
    return ((largest + 63) // 64) * 64


def publication(catalog, names, order):
    tables = [[[[0, 0, 0] for _ in range(n)] for n in (*WIDTHS, 1)] for _ in range(28)]
    for item, values in catalog.items():
        raw = [v or 0 for v in values]
        size = 6 + len(names[item])
        for t in s.DATES:
            p = raw[t]
            if not p:
                continue
            length = size + len(str(p))
            extra = delta(p)
            for parts, key in zip(tables[t], order[item], strict=False):
                row = parts[key]
                row[0] += 1
                row[1] += length
                row[2] += extra
            if p < max(raw[max(0, t - 14) : t]):
                row = tables[t][-1][0]
                row[0] += 1
                row[1] += length
                row[2] += extra
    for t in s.DATES:
        for parts in tables[t]:
            for row in parts:
                row[1] += 1 if row[0] else 2
    return tables


def compute(catalog, names, agents, visits):
    order = {}
    for item in catalog:
        code = fnv(names[item])
        order[item] = tuple(bucket(code, k) for k in WIDTHS)
    tables = publication(catalog, names, order)
    logs = {
        mode: (
            [Counter() for _ in range(28)],
            [Counter() for _ in range(28)],
            [[[0] * k for k in WIDTHS] for _ in range(28)],
        )
        for mode in s.MODES
    }
    enrolled = registered = 0
    totals = [[Counter() for _ in range(28)] for _ in s.MODES]
    hits = [Counter() for _ in s.MODES]
    for user, watches in agents.items():
        active = [defaultdict(list) for _ in s.MODES]
        for item, r in watches:
            enrolled += 1
            prices = catalog[item]
            registered += single(names[item], prices[r])
            cap = 95 * prices[r] // 100
            for loc, (slots, wake) in enumerate(
                zip(active, s.checks(r, user, item, visits), strict=True)
            ):
                while wake:
                    m = wake & -wake
                    wake -= m
                    t = m.bit_length() - 1
                    p = prices[t]
                    hit = bool(p and p <= cap)
                    slots[t].append((item, hit))
                    if hit:
                        hits[loc]["first"] += 1
                        hits[loc]["bytes"] += single(names[item], p)
                        require(
                            all(
                                tables[t][j][key][0] > 0
                                for j, key in enumerate(order[item])
                            )
                        )
                        break
        for loc, (data, slots) in enumerate(zip(logs.values(), active, strict=True)):
            days, exact, groups = data
            for t, targets in slots.items():
                days[t][len(targets)] += 1
                for item, hit in targets:
                    exact[t][item] += 1
                if len(targets) == 1:
                    for dist, b in zip(groups[t], order[targets[0][0]], strict=True):
                        dist[b] += 1
                else:
                    for i, dist in enumerate(groups[t]):
                        keys = {order[item][i] for item, _ in targets}
                        if len(keys) == WIDTHS[i]:
                            totals[loc][t][WIDTHS[i]] += 1
                        for b in keys:
                            dist[b] += 1
    result = {}
    for mode, (days, exact, groups) in logs.items():
        profile = []
        hist = Counter()
        privacy = {label: Counter() for label in TITLES}
        for t in s.DATES:
            hist.update(days[t])
            users = sum(days[t].values())
            private = Counter()
            for item, count in exact[t].items():
                price = catalog[item][t]
                size = single(names[item], price)
                private["cache"] += size
                private["items"] += 1
                private["body"] += size * count
                private["decimal"] += (size + delta(price)) * count
                private["direct"] += count
                if not price:
                    private["unknown"] += count
            access = []
            for label, parts, demand in zip(
                TITLES, tables[t], [*groups[t], [users]], strict=True
            ):
                usage = Counter()
                if label != "W14":
                    width = fixed_width(t + 1, int(label), parts)
                    usage["width"] = width
                    usage["allGets"] = totals[s.MODES.index(mode)][t][int(label)]
                    require(width * int(label) <= 16 * 1024 * 1024)
                for (rows, size, extra), count in zip(parts, demand, strict=True):
                    usage["published"] += rows
                    usage["publicBytes"] += size
                    usage["files"] += 1
                    if count:
                        usage["shared"] += 1
                        usage["origin"] += rows
                        usage["originBytes"] += size
                        usage["reads"] += count
                        usage["received"] += count * rows
                        usage["body"] += count * size
                        usage["decimal"] += count * (size + extra)
                        privacy[label][rows] += count
                access.append(dict(usage))
            profile.append({"users": users, "exact": dict(private), "feeds": access})
        result[mode] = {
            "hits": dict(hits[s.MODES.index(mode)]),
            "days": profile,
            "hist": sorted(hist.items()),
            "privacy": {k: sorted(v.items()) for k, v in privacy.items()},
        }
    return {"modes": result, "registered": enrolled, "registrationBytes": registered}


def archive(root, k):
    rel, pin, *_ = s.prior.source.SOURCES[k]
    path = root / Path(rel).name
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == pin)
    windows = s.prior.source.starts(k)
    index = {
        (anchor + timedelta(days=t)).isoformat(): (i, t)
        for i, anchor in enumerate(windows)
        for t in range(28)
    }
    panels = [(defaultdict(lambda: [None] * 28), {}, {}, {}) for _ in windows]
    with gzip.open(path, "rt", newline="", encoding="utf8") as f:
        reader = csv.reader(f)
        require(next(reader) == s.prior.pool.HEADER.split(","))
        for timestamp, action, sku, _, _, _, amount, owner, _ in reader:
            if action not in ("view", "purchase"):
                continue
            where = index.get(timestamp[:10])
            if where is None:
                continue
            i, t = where
            catalog, profiles, visits, names = panels[i]
            user, item = int(owner), int(sku)
            if t < 14:
                profiles[user, item] = profiles.get((user, item), 0) | (
                    1 << (t + 14 * (action == "purchase"))
                )
            if action == "view":
                require(names.setdefault(item, sku) == sku)
                price = s.prior.cents(amount)
                raw = catalog[item]
                raw[t] = price if raw[t] in (None, price) else 0
                key = (user << 5) | t
                visits[key] = item if visits.get(key, item) == item else -1
    out = []
    for catalog, profiles, visits, names in panels:
        agents = s.register(catalog, profiles)
        profiles.clear()
        out.append(compute(catalog, names, agents, visits))
        catalog.clear()
        visits.clear()
    return out


def replay(root, workers):
    if workers == 1:
        return {k: archive(root, k) for k in s.prior.STORES}
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("fork")
    ) as pool:
        jobs = {k: pool.submit(archive, root, k) for k in s.prior.STORES}
        return {k: v.result() for k, v in jobs.items()}


def canonical(x):
    return (json.dumps(x, separators=(",", ":"), sort_keys=True) + "\n").encode()


def pack(data):
    raw = canonical(data)
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "daily": base64.b64encode(zlib.compress(raw, 9)).decode(),
    }


PIN = "a7db06c59dc5256ede8c90ec893c13cbe2c8da821978504796b2771abc7f8cf3"


def unpack(blob):
    raw = zlib.decompress(base64.b64decode(blob["daily"], validate=True))
    require(hashlib.sha256(raw).hexdigest() == blob["sha256"] == PIN)
    return json.loads(raw)


def stats(hist):
    count = sum(hist.values())

    def quantile(q):
        running = 0
        for size, n in sorted(hist.items()):
            running += n
            if 100 * running >= q * count:
                return size
        return 0

    return {
        "count": count,
        "rows": sum(n * r for n, r in hist.items()),
        "min": min(hist, default=0),
        "max": max(hist, default=0),
        **{f"p{p}": quantile(p) for p in (5, 50, 95, 99)},
        "empty": hist[0],
        "single": hist[1],
        "le10": sum(c for x, c in hist.items() if x <= 10),
        "le50": sum(c for x, c in hist.items() if x <= 50),
    }


def charge(method, pre_rows, pre_bytes):
    requests = method["reads"]
    body = method["body"]
    method["modeled"] = {str(h): body + h * requests for h in HEADERS}
    method["plusChecks"] = {
        str(h): body + pre_bytes + h * (requests + pre_rows) for h in HEADERS
    }
    if "originBytes" in method:
        method["sharedModeled"] = {
            str(h): method["originBytes"] + h * method["shared"] for h in HEADERS
        }


def summarize(samples, mode, old):
    hist = Counter()
    private = Counter()
    metrics = [Counter() for _ in TITLES]
    sizes = [Counter() for _ in TITLES]
    enrolled = hits = check_bytes = 0
    for sample in samples:
        view = sample["modes"][mode]
        enrolled += sample["registered"]
        hits += view["hits"].get("first", 0)
        check_bytes += sample["registrationBytes"] + view["hits"].get("bytes", 0)
        hist.update(dict(view["hist"]))
        for size, label in zip(sizes, TITLES, strict=True):
            size.update(dict(view["privacy"][label]))
        require(len(view["days"]) == 26)
        for day in view["days"]:
            private.update(day["exact"])
            reads = [m.get("reads", 0) for m in day["feeds"]]
            require(reads[0] == reads[-1] == day["users"])
            require(
                sorted(reads[:-1]) == reads[:-1]
                and reads[-2] <= day["exact"].get("direct", 0)
            )
            for totals, entry in zip(metrics, day["feeds"], strict=True):
                totals.update(entry)
                if "width" in entry:
                    width = entry["width"]
                    n = entry["files"]
                    totals["fixedBody"] += width * entry.get("reads", 0)
                    totals["fixedPublished"] += width * n
                    totals["fixedOrigin"] += width * entry.get("shared", 0)
                    totals["get"] += entry.get("reads", 0) - (n - 1) * entry["allGets"]
                    totals["head"] += day["users"]
                    totals["maxWidth"] = max(width, totals["maxWidth"])
    outcomes = old["outcomes"]
    require(enrolled == outcomes["watches"] and hits == outcomes.get("eligible", 0))
    lists = stats(hist)
    require(private["direct"] == outcomes["direct"] == lists["rows"])
    require(private["unknown"] == outcomes["emptyToday"])
    methods = {}
    for label, totals, size in zip(TITLES, metrics, sizes, strict=True):
        current = stats(size)
        require(
            totals["reads"] == current["count"]
            and totals["received"] == current["rows"]
        )
        require(
            totals["shared"] <= totals["files"]
            and totals["origin"] <= totals["published"]
        )
        if label in ("1", "W14"):
            ref = old["costs"]["all" if label == "1" else "high"]
            for new, field in (
                ("origin", "origin"),
                ("reads", "deliveries"),
                ("received", "received"),
                ("published", "prepared"),
            ):
                require(totals[new] == ref.get(field, 0))
        else:
            require(totals["published"] == metrics[0]["published"])
        methods[label] = {**totals, "scope": current}
    individual = private["direct"]
    calls = lists["count"]
    methods["exact"] = {
        "reads": individual,
        "decimal": private["decimal"],
        "received": individual,
        "body": private["body"],
        "shared": private["items"],
        "origin": private["items"],
        "originBytes": private["cache"],
    }
    methods["batch"] = {
        "reads": calls,
        "decimal": private["decimal"] - 2 * (individual - calls),
        "received": individual,
        "body": private["body"] - 2 * (individual - calls),
    }
    for method in methods.values():
        charge(method, enrolled + hits, check_bytes)
        method["decimalModeled"] = {
            str(h): method["decimal"] + method["reads"] * h for h in HEADERS
        }
        if "fixedBody" in method:
            method["padded"] = {
                str(h): method["fixedBody"] + (method["head"] + method["get"]) * h
                for h in HEADERS
            }
            method["paddedPlusChecks"] = {
                str(h): method["padded"][str(h)] + check_bytes + h * (enrolled + hits)
                for h in HEADERS
            }
    return {
        "registered": enrolled,
        "first": hits,
        "extraBytes": check_bytes,
        "unknown": private["unknown"],
        "lists": lists,
        "methods": methods,
    }


def report(blob):
    data = unpack(blob)
    ref = s.OUT.read_bytes()
    require(hashlib.sha256(ref).hexdigest() == BASE)
    samples = json.loads(ref)["samples"]
    return {
        "inputs": blob,
        "prior": BASE,
        "samples": {
            k: {mode: summarize(data[k], mode, samples[k][mode]) for mode in s.MODES}
            for k in s.prior.STORES
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, choices=(1, 2), default=1)
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--record", action="store_true")
    args = cli.parse_args()
    blob = (
        pack(replay(args.archives, args.workers))
        if args.archives
        else json.loads(OUT.read_bytes())["inputs"]
    )
    result = report(blob)
    if args.record:
        OUT.write_bytes(canonical(result))
    require(OUT.read_bytes() == canonical(result))
    for key, row in result["samples"]["nov"].items():
        print(key, row["first"], row["lists"], row["methods"]["256"]["modeled"])
