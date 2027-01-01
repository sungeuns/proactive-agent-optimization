"""Public price groups vs exact interests. Only --record and --replay need local CSVs."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict

from tools.sale_times import require, unique

from . import aisle_panel as aisle
from . import when_groups as prior

OUT = prior.OUT.with_name("carry-cost.json")
PIN = "8247a90327f83bbf949c1b59d87ac3ce2f53f67b72ab891082cc946467c54e8c"
PRIMARY = "3219dce0115905c1a3f65aac23c4c9d0b67f2c84ae67c4f68ea65bfdabf91832"
PARTS = (1, 4, 16, 64)
MODES = ("drop", "echo", "whole", "below")
LIMIT = 3072
COUNTS = ("one", "five")
FIELDS = ("sends", "rows", "raw", "gzip", "smaller", "rawOver", "gzipOver")


def section(sku, n):
    require(n in PARTS)
    return aisle.fnv(sku) >> (33 - n.bit_length())


def guarded(groups, reg):
    return max(
        n
        for n, row in groups.items()
        if all(len(reg.intersection(keys)) not in range(1, 5) for keys in row.values())
    )


def outage(month, store, day):
    digest = hashlib.sha256(f"carry/{month}/{store}/{day}".encode("ascii")).digest()
    return int.from_bytes(digest, "big") % 5 == 0


def empty():
    return {"shops": 0, "published": Counter(), "one": Counter(), "five": Counter()}


def add(dst, source):
    dst["shops"] += source["shops"]
    for arm in ("published", *COUNTS):
        dst[arm].update(source[arm])


def subscriber_counts(keys, reg, device, active):
    users = {device[i] for i in keys if i in device}
    return [len(active.intersection(keys)), len(users)], len(reg.intersection(keys))


def packet(d, n, index, rows):
    plain = aisle.wire(d, n, index, rows)
    raw = len(plain)
    gz = len(aisle.gz(plain))
    return (1, len(rows), raw, gz, min(raw, gz), int(raw > LIMIT), int(gz > LIMIT))


def features(keys, days, lost):
    """Iterate forward using the last observed price. Missing ends a run, not history."""
    last = {}
    for day in days[1:16]:
        last.update((k, day[k]) for k in keys if k in day)
    reg = days[15]
    seen = set()
    run = set()
    prev = set()
    records = []
    for d in range(16, 30):
        today = {k: days[d][k] for k in keys if k in days[d]}
        falls = {k for k, p in today.items() if p < last[k]}
        below = {k for k, p in today.items() if p < reg.get(k, 0)}
        first = below - seen
        require(first <= falls)
        run = (run & below) | first
        below_high = falls | {
            k
            for k, p in today.items()
            if any(p < prior_day.get(k, 0) for prior_day in days[d - 14 : d])
        }
        require(below <= below_high)
        records.append(
            (
                d,
                {k: aisle.price(p) for k, p in today.items()},
                falls,
                prev | falls,
                first,
                run,
                d in lost,
                below_high,
            )
        )
        prev = falls
        last.update(today)
        seen.update(first)
    return records


def process(n, sections, reg, device, active, records, names, daily=False):
    modes = ("daily",) if daily else MODES
    reports = {mode: empty() for mode in modes}
    for r in reports.values():
        r["shops"] = 1
    for index, keys in sections.items():
        counts, size = subscriber_counts(keys, reg, device, active)
        meters = {mode: [0] * len(FIELDS) for mode in modes}
        metrics = {mode: Counter() for mode in modes}
        recovered = {mode: set() for mode in modes}
        single = active.intersection(keys)
        watched = {k for k in keys if k in device}
        firsts = set()
        arrived = set()
        for d, today, falls, echo, first, run, missing, below_high in records:
            drops = [k for k in keys if k in falls]
            if not daily and not drops:
                continue
            new = first.intersection(watched)
            firsts.update(new)
            if not missing:
                arrived.update(new)
            for mode in modes:
                if mode == "drop":
                    chosen = drops
                elif mode == "below":
                    chosen = [k for k in keys if k in below_high]
                elif mode == "echo":
                    chosen = [k for k in keys if k in echo and k in today]
                else:
                    chosen = [k for k in keys if k in today]
                params = packet(d, n, index, [[names[k], today[k]] for k in chosen])
                stored = meters[mode]
                for i, v in enumerate(params):
                    stored[i] += v
                metric = metrics[mode]
                metric["five"] += len({device[k] for k in drops if k in watched})
                metric["one"] += len(single.intersection(drops))
                if not missing:
                    recovered[mode].update(run.intersection(chosen) & watched)
        for mode, report in reports.items():
            meter = meters[mode]
            report["published"].update(dict(zip(FIELDS, meter, strict=True)))
            for arm, count in zip(COUNTS, counts, strict=True):
                if not count:
                    continue
                out = report[arm]
                out.update({k: x * count for k, x in zip(FIELDS, meter, strict=True)})
                out["subscriptions"] += count
                out["singletons"] += count * (size == 1)
                out["small"] += count * (size < 5)
                out["candidates"] += count * size
                out["matched"] += metrics[mode][arm]
                out["first"] += len(firsts) if arm == "five" else len(firsts & single)
                out["survive"] += (
                    len(arrived) if arm == "five" else len(arrived & single)
                )
                picks = recovered[mode]
                out["episode"] += len(picks) if arm == "five" else len(picks & single)
    return reports


def month_record(month, catalog, days):
    bundles = defaultdict(list)
    for group in prior.assign(month, catalog, days[15]):
        keys = [k for k, _ in group]
        bundles[catalog[keys[0]][0]].append(keys)
    names = {k: f"{s}-{i}" for k, (s, i) in catalog.items()}
    inventory = defaultdict(list)
    for k, (store, _) in catalog.items():
        if store in bundles:
            inventory[store].append(k)
    result = {"devices": 0, "chosen": Counter(), "plans": {}}

    def record(label, reports):
        rows = result["plans"].setdefault(label, {m: empty() for m in reports})
        for mode, r in reports.items():
            add(rows[mode], r)

    for shop, sets in bundles.items():
        result["devices"] += len(sets)
        active = {s[0] for s in sets}
        device = {i: j for j, s in enumerate(sets) for i in s}
        ids = sorted(inventory[shop], key=names.get)
        reg = {k for k in ids if k in days[15]}
        groups = {n: defaultdict(list) for n in PARTS}
        for k in ids:
            for n in PARTS:
                groups[n][section(names[k], n)].append(k)
        chosen = guarded(groups, reg)
        result["chosen"][str(chosen)] += 1
        lost = {d for d in range(16, 30) if outage(month, shop, d)}
        records = features(ids, days, lost)
        for n, parts in groups.items():
            table = process(n, parts, reg, device, active, records, names)
            record(str(n), table)
            if n == chosen:
                record("guard", table)
            if n == 1:
                record(
                    "daily",
                    process(n, parts, reg, device, active, records, names, True),
                )
        # A hypothetical publicly assigned table for each five-SKU set.
        # Use a single independently named file per set, like one shop-wide block.
        for i, s in enumerate(sets):
            each = process(
                1,
                {0: sorted(s, key=names.get)},
                reg,
                {k: i for k in s},
                {s[0]},
                records,
                names,
            )
            record("exact", each)
    return result


def pool(months):
    result = {"devices": 0, "chosen": Counter(), "plans": {}}
    for row in months.values():
        result["devices"] += row["devices"]
        result["chosen"].update(row["chosen"])
        for name, modes in row["plans"].items():
            datasets = result["plans"].setdefault(name, {m: empty() for m in modes})
            for mode, r in modes.items():
                add(datasets[mode], r)
    return result


def build():
    pins = aisle.prior.prior.PINS
    months = {}
    for name in pins:
        catalog, days, _ = aisle.prior.load(name)
        months[name] = month_record(name, catalog, days)
        del catalog, days
        print(name, months[name]["devices"], flush=True)
    return {"months": months, "pins": pins, "total": pool(months)}


def verify(data):
    refs = json.loads(
        prior.OUT.with_name("mend-groups.json").read_bytes(), object_pairs_hook=unique
    )
    require(data["pins"] == aisle.prior.prior.PINS)
    require(set(data["months"]) == set(data["pins"]))
    require(data["total"] == pool(data["months"]))
    for name, m in data["months"].items():
        ref = refs["months"][name]
        devices = m["devices"]
        require(devices == ref["groups"])
        plans = m["plans"]
        daily = plans["daily"]["daily"]
        require(daily["five"]["first"] == ref["eligible"])
        require(sum(m["chosen"].values()) == daily["shops"])
        require(set(plans) == {"daily", "exact", "guard", "1", "4", "16", "64"})
        require(
            plans["exact"]["drop"]["five"]["sends"]
            == ref["scores"]["2"]["none"]["drop"]["separate"]
        )
        for label, policies in plans.items():
            require(set(policies) == ({"daily"} if label == "daily" else set(MODES)))
            for record in policies.values():
                require(
                    record["shops"] == (devices if label == "exact" else daily["shops"])
                )
                for arm in ("published", *COUNTS):
                    values = record[arm]
                    require(all(type(x) is int and x >= 0 for x in values.values()))
                    require(values["smaller"] <= min(values["gzip"], values["raw"]))
                    require(
                        max(values["rawOver"], values["gzipOver"]) <= values["sends"]
                    )
                    if arm == "published":
                        continue
                    require(values["first"] == daily[arm]["first"])
                    require(values["survive"] == daily[arm]["survive"])
                    require(
                        values["survive"]
                        <= values["episode"]
                        <= daily[arm]["episode"]
                        <= values["first"]
                    )
                    require(values["matched"] <= values["sends"])
                    require(
                        values["singletons"]
                        <= values["small"]
                        <= values["subscriptions"]
                        <= values["candidates"]
                    )
                    if label == "guard":
                        require(values["small"] == 0)
                    if label == "daily":
                        require(values["sends"] == 14 * devices)
            if label == "daily":
                continue
            for arm in COUNTS:
                a, b, c, e = (policies[k][arm] for k in MODES)
                require(a["sends"] == b["sends"] == c["sends"] == e["sends"])
                require(a["rows"] <= e["rows"] <= c["rows"])
                require(e["episode"] == c["episode"])
                require(a["rows"] <= b["rows"] <= c["rows"])
                require(a["episode"] <= b["episode"] <= c["episode"])
    before = json.loads(json.dumps(data))
    for row in [*before["months"].values(), before["total"]]:
        for table in row["plans"].values():
            table.pop("below", None)
    require(
        hashlib.sha256(
            (json.dumps(before, sort_keys=True, indent=2) + "\n").encode()
        ).hexdigest()
        == PRIMARY
    )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--record", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.record:
        OUT.write_text(json.dumps(build(), sort_keys=True, indent=2) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    result = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(result == build())
    print("Carry group costs", digest, result["total"]["devices"])


if __name__ == "__main__":
    main()
