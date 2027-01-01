"""Reconstruct per-branch promotion pages from two grouped PromoFull panels."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import activation_history as src

OUT = src.OUT.with_name("lantern-folio-scale.json")
PLAN = OUT.parents[1] / "research/lantern-folio-scale-plan.ko.md"
VERSIONS = {
    "goodpharm": list(range(755, 763)),
    "netivhased": [755, *range(757, 763)],
}
PIN = "acc0e134f81b34c32756dce2cd703e307175b2e55ab0951ab4b24584e4faec65"
MODES = ("ascending", "descending", "rotate", "start", "changed")
PAGE = 100


def require(ok):
    if not ok:
        raise ValueError("Inconsistent Folio scale evidence")


def canonical(data):
    return (
        json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        + "\n"
    ).encode()


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
        return h.hexdigest()


def lines(row):
    """One item from a single group. Exclude a code if its own rates disagree."""
    if (
        row["clubid"] != "0"
        or row["additionaliscoupon"] != "0"
        or row["additionalrestrictions"] != "''"
    ):
        return {}
    group = json.loads(row["groups"])["group"]
    if type(group) is not dict or group.get("minpurchaseamount") != "NO_BODY":
        return {}
    items = group["promotionitems"]["promotionitem"]
    found = defaultdict(set)
    for line in items if type(items) is list else [items]:
        code = line["itemcode"]
        if not re.fullmatch("[0-9]+", code) or not code.strip("0"):
            continue
        if line.get("bisweighted") != "0" or not re.fullmatch(
            r"1(?:\.0+)?", line["minqty"]
        ):
            continue
        amount = line.get("discountedprice", "")
        if re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,4})?", amount):
            cents = Decimal(amount) * 100
            if cents > 0 and cents == int(cents):
                found[code].add(int(cents))
    return found


def record(row, day, match):
    key = row["chainid"], row["storeid"]
    if (
        key != match.group(1, 2)
        or not key[0].strip("0")
        or not row["promotionid"].isdecimal()
    ):
        return None
    if any(
        row[f"promotion{edge}hour"] != "''"
        or row[f"promotion{edge}datetime"][10:] != "T00:00:00.000"
        for edge in ("start", "end")
    ):
        return None
    start, end = (
        date.fromisoformat(row[f"promotion{e}datetime"][:10]) for e in ("start", "end")
    )
    if start >= end:
        return None
    data = lines(row) if start <= day < end else {}
    return key, row["promotionid"], start.toordinal(), data


def simplify(offers):
    """Mark branch/SKU conflicts after collecting all valid promotion IDs."""
    branch = defaultdict(lambda: defaultdict(dict))
    for (store, _), observation in offers.items():
        if observation is None:
            continue
        created, rates, _ = observation
        listing = branch[store]
        for code, amounts in rates.items():
            for amount in amounts:
                listing[code][amount] = max(created, listing[code].get(amount, 0))
    panel = {}
    conflicts = 0
    for store, items in branch.items():
        panel[store] = {
            k: next(iter(v.items())) for k, v in items.items() if len(v) == 1
        }
        conflicts += len(items) - len(panel[store])
    return panel, conflicts


def parse(path):
    require(0 < path.stat().st_size < 96_000_000)
    old_limit = csv.field_size_limit(32_000_000)
    latest = date.min
    offers = {}
    dates = Counter()
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in src.c.restore(csv.DictReader(f)):
                m = src.h.PATTERN.fullmatch(row.pop("file_name"))
                require(m)
                day = date(int(m[3][:4]), int(m[3][4:6]), int(m[3][6:]))
                dates[str(day)] += 1
                if day > latest:
                    latest = day
                    offers.clear()
                if day != latest:
                    continue
                result = record(row, day, m)
                if not result:
                    continue
                store, event, created, rates = result
                key = store, event
                if key in offers and offers[key] is None:
                    continue
                token = hashlib.sha256(
                    json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
                ).digest()
                if key in offers and token != offers[key][2]:
                    offers[key] = None
                else:
                    offers[key] = created, rates, token
    finally:
        csv.field_size_limit(old_limit)
    panel, conflicts = simplify(offers)
    require(panel and sum(map(len, panel.values())))
    info = {
        "bytes": path.stat().st_size,
        "sha256": digest(path),
        "dates": dict(dates),
        "day": str(latest),
        "conflicts": conflicts,
        "blocked_events": sum(v is None for v in offers.values()),
    }
    return info, panel


def pages(count, size=PAGE):
    return max(1, (count + size - 1) // size)


def select(items, changed, t, size=PAGE):
    codes = sorted(items)
    shift = (t % pages(len(codes), size)) * size
    picks = [
        codes[:size],
        codes[-size:],
        codes[shift : shift + size],
        sorted(codes, key=lambda k: -items[k][1])[:size],
        sorted(codes, key=lambda k: -changed[k])[:size],
    ]
    masks = Counter()
    for i, group in enumerate(picks):
        for sku in group:
            masks[sku] |= 1 << i
    return masks


def timeline(panels):
    before = {}
    age = {}
    history = defaultdict(set)
    deferred = {}
    rows = []
    for t, current in enumerate(panels):
        newage = {}
        checks = {}
        candidates = {}
        stores = []
        for store, items in current.items():
            old = before.get(store, {})
            changes = {
                k
                for k, (price, _) in items.items()
                if k not in old or price != old[k][0]
            }
            remove = len(old.keys() - items.keys())
            recent = newage[store] = {
                k: (t if k in changes else age[store][k]) for k in items
            }
            checks[store] = select(items, recent, t)
            stores.append([len(items), len(changes), remove, int(store in before)])
            if store in before:
                for code in changes:
                    price = items[code][0]
                    if code in old:
                        if price >= old[code][0]:
                            continue
                        kind = "lower"
                    else:
                        kind = "return" if code in history[store] else "first"
                    candidates[store, code] = (kind, price, checks[store][code])
            history[store].update(items)
        if t:
            rows[-1]["pairs"] = finalize(deferred, current, checks)
        reductions = [key for key, record in candidates.items() if record[0] == "lower"]
        rows.append(
            {
                "counts": sorted(stores),
                "absent_branches": len(before.keys() - current.keys()),
                "lower_stores": len({s for s, _ in reductions}),
                "lower_codes": len({k for _, k in reductions}),
            }
        )
        before, age, deferred = current, newage, candidates
    rows[-1]["pairs"] = finalize(deferred, None, None)
    return rows


def finalize(candidates, nxt, checks):
    grouped = Counter()
    for (store, sku), (kind, price, mask) in candidates.items():
        retry = 0
        if nxt is None:
            later = "end"
        elif store not in nxt:
            later = "gap"
        elif sku not in nxt[store]:
            later = "absent"
        elif price != nxt[store][sku][0]:
            later = "repriced"
        else:
            later = "same"
            retry = checks[store][sku]
        grouped[kind, later, mask, retry] += 1
    return [[*key, n] for key, n in sorted(grouped.items())]


def source(folder):
    output = {}
    for seller, versions in VERSIONS.items():
        files = []

        def read_series(versions=versions, seller=seller, files=files):
            for v in versions:
                info, state = parse(folder / f"{seller}-{v}.csv")
                files.append({"version": v, **info})
                yield state

        output[seller] = {"files": files, "days": timeline(read_series())}
    return output


def pages_cost(counts, size):
    full = delta = branch = tall = volume = warm = warm_delta = 0
    for n, c, d, b in counts:
        full += pages(n, size)
        delta += pages(c + d, size)
        if b:
            warm += pages(n, size)
            warm_delta += pages(c + d, size)
        branch += 1
        tall += int(n > size)
        volume += n
    return {
        "branch_days": branch,
        "multi": tall,
        "items": volume,
        "full": full,
        "delta": delta,
        "paired_full": warm,
        "paired_delta": warm_delta,
        "changed_pages": sum(pages(c, size) for _, c, _, b in counts if b),
        "paired_branches": sum(b for _, _, _, b in counts),
        "overflow": sum(int(c > size) for _, c, _, b in counts if b),
    }


def histogram(items):
    return dict(sorted(Counter(str(x) for x in items).items()))


def group(rows):
    values = Counter()
    found = {k: Counter() for k in MODES}
    for gap, (kind, state, mask, again, n) in rows:
        require(
            kind in ("lower", "return", "first")
            and state in ("same", "gap", "end", "repriced", "absent")
        )
        require(type(n) is int and n > 0 and type(mask) is type(again) is int)
        require(0 <= mask < 32 and 0 <= again < 32 and (again == 0 or state == "same"))
        require((gap == 0) == (state == "end"))
        values["events"] += n
        values[kind] += n
        values[state] += n
        if gap == 1:
            values["next_day"] += n
            if state == "same":
                values["next_day_same"] += n
        for i, m in enumerate(MODES):
            bit = 1 << i
            if mask & bit:
                found[m]["first"] += n
            if gap:
                found[m]["paired_first"] += n * int(bool(mask & bit))
                found[m]["paired_combined"] += n * int(bool((mask | again) & bit))
                found[m]["rescued"] += n * int(bool(again & bit) and not mask & bit)
                if gap == 1:
                    found[m]["next_day_combined"] += n * int(bool((mask | again) & bit))
    return {"events": dict(values), "found": {k: dict(v) for k, v in found.items()}}


def analyze(seller, report):
    files, days = report["files"], report["days"]
    require(
        [f["version"] for f in files] == VERSIONS[seller] and len(files) == len(days)
    )
    dates = [date.fromisoformat(f["day"]) for f in files]
    require(dates == sorted(set(dates)))
    counts = []
    pairs = []
    adjacent = []
    for i, (meta, day) in enumerate(zip(files, days, strict=True)):
        require(
            meta["day"] == max(meta["dates"])
            and re.fullmatch("[0-9a-f]{64}", meta["sha256"])
        )
        require(0 < meta["bytes"] < 96_000_000 and min(meta["dates"].values()) > 0)
        require(day["counts"] and day["counts"] == sorted(day["counts"]))
        for current, add, remove, prior in day["counts"]:
            require(
                all(type(v) is int and v >= 0 for v in (current, add, remove, prior))
            )
            require(add <= current and prior in (0, 1))
            if not prior:
                require(current == add and remove == 0)
        require(
            sum(n for *_, n in day["pairs"])
            <= sum(a for _, a, _, prior in day["counts"] if prior)
        )
        require(i or not day["pairs"])
        require(
            day["absent_branches"] + sum(row[3] for row in day["counts"])
            == (len(days[i - 1]["counts"]) if i else 0)
        )
        cuts = sum(n for kind, *_, n in day["pairs"] if kind == "lower")
        require(
            all(
                0 <= day[key] <= cuts and bool(day[key]) == bool(cuts)
                for key in ("lower_stores", "lower_codes")
            )
        )
        gap = (dates[i + 1] - dates[i]).days if i + 1 < len(days) else 0
        counts.extend(day["counts"])
        pairs.extend((gap, entry) for entry in day["pairs"])
        if i and (dates[i] - dates[i - 1]).days == 1:
            adjacent.extend((gap, entry) for entry in day["pairs"])
    sizes = sorted(n for n, *_ in counts)
    return {
        "input_bytes": sum(f["bytes"] for f in files),
        "input_rows": sum(sum(f["dates"].values()) for f in files),
        "branches": [len(day["counts"]) for day in days],
        "absent_branches": sum(row["absent_branches"] for row in days),
        "page_counts": histogram(pages(v) for v in sizes),
        "median_low": sizes[(len(sizes) - 1) // 2],
        "maximum": max(sizes),
        "requests": {str(size): pages_cost(counts, size) for size in (20, 50, 100)},
        "all": group(pairs),
        "adjacent": group(adjacent),
        "seen": group([r for r in pairs if r[1][0] != "first"]),
        "lower": group([r for r in pairs if r[1][0] == "lower"]),
    }


def package(data):
    require(set(data) == set(VERSIONS))
    return {
        "plan_sha256": digest(PLAN),
        "source": data,
        "results": {k: analyze(k, v) for k, v in data.items()},
    }


def verify():
    require(digest(OUT) == PIN)
    raw = OUT.read_bytes()
    doc = json.loads(raw)
    require(raw == canonical(package(doc["source"])))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(canonical(package(source(args.replay))) == canonical(doc))
    for key, result in doc["results"].items():
        print(key, result["requests"]["100"], result["all"]["events"])
