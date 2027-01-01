"""Replay expired price filters on local PriceLens V1 CSV data. No live access."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from zipfile import ZipFile

RESULT = Path(__file__).resolve().parents[1] / "results/fresh-history.json"
SHA = "1cd18b03a5b8abf0dc2192700f13c05b12462cd1b95250f2b91b5b9231d4c001"
STARTS = ("2026-04-01", "2026-06-01", "2026-08-01")
METHODS = ("direct", "lag_1", "lag_3", "lag_7", "near", "third", "change", "drop")
WIDTHS = (4, 16, 64, 100)
COUNTS = ("checks", "on_first", "first_run", "by_end")
WIRE = ("public", "members", "rows", "unshared_rows", "private")
PROVIDERS = ("STARTECH", "TECHLAND", "APPLE_GADGETS", "COMPUTER_VILLAGE")
FLAG = ("false", "true")


def require(ok):
    if not ok:
        raise ValueError("Invalid price panel or replay totals")


def read(archive):
    with ZipFile(archive) as z:
        (src,) = [n for n in z.namelist() if n.endswith("/data/prices.csv")]
        require(z.getinfo(src).file_size == 124204534)
        with z.open(src) as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == SHA)
        with z.open(src) as stream:
            return panel(
                csv.reader(io.TextIOWrapper(stream, encoding="utf-8", newline=""))
            )


def panel(rows):
    require(
        next(rows)
        == [
            "obs_id",
            "product_id",
            "provider",
            "recorded_at",
            "price_poisha",
            "price_bdt",
            "obs_seq",
            "is_change",
            "carried_forward",
            "price_outlier",
            "price_implausible",
            "product_median_bdt",
        ]
    )
    meta = Counter()
    keys = set()
    out = defaultdict(dict)
    # Use the timestamp (including fractional seconds) to resolve multiple readings.
    for oid, product, store, stamp, poisha, _, _, _, copied, rare, high, _ in rows:
        meta["rows"] += 1
        require(
            store in PROVIDERS
            and copied in FLAG
            and rare in (*FLAG, "")
            and high in FLAG
        )
        key = (store, int(product))
        keys.add(key)
        if copied == "true":
            meta["copied"] += 1
            continue
        price = int(poisha)
        if high == "true" or price <= 0 or price > 1_000_000_000:
            meta["invalid"] += 1
            continue
        day = date.fromisoformat(stamp[:10]).toordinal()
        t = stamp[11:].partition(".")
        time = t[0] + t[2].ljust(6, "0")
        meta["unknown_rare"] += rare == ""
        rare = rare != "false"
        meta["rare_or_unknown"] += rare
        value = (time, int(oid), price, rare)
        # Separate streams so that dropping a flagged reading can recover an
        # earlier clean reading on the same day in the sensitivity analysis.
        cell = out[key].setdefault(day, [None, None])
        if cell[0] is None or value > cell[0]:
            cell[0] = value
        if not rare and (cell[1] is None or value > cell[1]):
            cell[1] = value
    meta["keys"] = len(keys)
    meta["key_days"] = sum(len(d) for d in out.values())
    meta["clean_key_days"] = sum(
        c[1] is not None for times in out.values() for c in times.values()
    )
    return dict(meta), out


def calendar(panel, start, clean):
    day0 = date.fromisoformat(start).toordinal() + 7
    result = defaultdict(dict)
    for (store, sku), days in panel.items():
        available = {
            d - day0: cell[clean][2]
            for d, cell in days.items()
            if -7 <= d - day0 < 28 and cell[clean] is not None
        }
        signup = max((d for d in available if d < 0), default=None)
        if signup is None:
            continue
        observed = sorted((d, p) for d, p in available.items() if d >= 0)
        result[store][sku] = (available[signup], observed)
    return result


def watch(anchor, points, discount):
    """Use price history only up through the prior date, except for the change signals."""
    threshold = anchor * (100 - discount) // 100
    past = [anchor]
    checks = dict.fromkeys(METHODS, 0)
    found = {}
    flags = {}
    for i, (d, p) in enumerate(points):
        recent = past[-1]

        def old(lag):
            return past[-lag] if len(past) >= lag else anchor

        decide = {
            "direct": True,
            "lag_1": recent <= threshold,
            "lag_3": old(3) <= threshold,
            "lag_7": old(7) <= threshold,
            "near": recent * 10 <= threshold * 11,
            "third": recent <= threshold or (i + 1) % 3 == 0,
            "change": p != recent,
            "drop": p < recent,
        }
        flags[d] = p != recent
        for k in METHODS:
            if k not in found and decide[k]:
                checks[k] += 1
                if p <= threshold:
                    found[k] = d
        past.append(p)
    # This boundary is used only in scoring. Unobserved days are never imputed.
    first = found.get("direct", 28)
    end = next((d for d, p in points if d > first and p > threshold), 28)
    by = {}
    for name in METHODS:
        event = found.get(name, 28)
        by[name] = {
            "checks": checks[name],
            "on_first": int(event == first < 28),
            "first_run": int(event < end),
            "by_end": int(event < 28),
        }
    return first, flags, by


def batch(group):
    """Each row supplies an observed day, its public change bit and private first match."""
    daily = defaultdict(list)
    for first, flags in group:
        for d, changed in flags.items():
            daily[d].append(changed)
    counts = {name: Counter(dict.fromkeys(WIRE, 0)) for name in ("every", "changed")}
    for day, bits in daily.items():
        active = sum(first >= day for first, _ in group)
        if not active:
            continue
        hits = sum(first == day for first, _ in group)
        require(not hits or any(bits))
        for method, tally in counts.items():
            if method == "changed" and not any(bits):
                continue
            tally.update(
                public=1,
                members=active,
                rows=len(bits),
                unshared_rows=len(bits) * active,
                private=hits,
            )
    return counts


def one_store(watches, discount, measure_groups=True):
    out = Counter(registered=len(watches), observed=0, days=0, eligible=0)
    totals = {k: Counter() for k in METHODS}
    groups = []
    for sku in sorted(watches):
        anchor, points = watches[sku]
        first, flags, by = watch(anchor, points, discount)
        groups.append((first, flags))
        out.update(
            observed=int(bool(points)), days=len(points), eligible=int(first < 28)
        )
        for k in METHODS:
            totals[k].update(by[k])
    result = {"watches": dict(out), "checks": totals}
    if measure_groups:
        result["groups"] = {}
        for size in WIDTHS:
            stats = {"every": Counter(), "changed": Counter()}
            for pos in range(0, len(groups), size):
                for key, tally in batch(groups[pos : pos + size]).items():
                    stats[key].update(tally)
            result["groups"][str(size)] = stats
    return result


def merge(entries):
    head, *tail = entries
    if isinstance(head, dict):
        return {k: merge([head[k], *(v[k] for v in tail)]) for k in head}
    return head + sum(tail)


def study(path):
    meta, panel = read(path)
    splits = {}
    reports = {}
    for clean in (False, True):
        periods = {s: calendar(panel, s, clean) for s in STARTS}
        for rate in (5,) if clean else (5, 1, 10):
            grouped = not clean and rate == 5
            runs = []
            for start, items in periods.items():
                for seller, entries in sorted(items.items()):
                    r = one_store(entries, rate, grouped)
                    runs.append(r)
                    if grouped:
                        splits[start + "/" + seller] = r
            reports["clean" if clean else str(rate)] = merge(runs)
    out = {"source": SHA, "meta": meta, "splits": splits, "reports": reports}
    validate(out)
    return out


def validate(data):
    require(
        data["source"] == SHA
        and data["meta"]["rows"] == 1274246
        and data["meta"]["keys"] == 26658
    )
    require(merge(list(data["splits"].values())) == data["reports"]["5"])
    for row in [*data["splits"].values(), *data["reports"].values()]:
        info = row["watches"]
        total = info["eligible"]
        require(0 <= total <= info["observed"] <= min(info["days"], info["registered"]))
        methods = row["checks"]
        require(set(methods) == set(METHODS))
        for name, case in methods.items():
            require(set(case) == set(COUNTS))
            require(
                0 <= case["on_first"] <= case["first_run"] <= case["by_end"] <= total
            )
            require(case["by_end"] <= case["checks"] <= info["days"])
            if name in ("direct", "change", "drop"):
                require(case["on_first"] == total)
            if name.startswith("lag_"):
                require(case["on_first"] == 0)
        require(
            methods["drop"]["checks"]
            <= methods["change"]["checks"]
            <= methods["direct"]["checks"]
        )
        for size, group in row.get("groups", {}).items():
            for totals in group.values():
                require(set(totals) == set(WIRE) and totals["private"] == total)
                require(
                    totals["public"]
                    <= totals["members"]
                    <= totals["public"] * int(size)
                )
                require(
                    totals["public"] <= totals["rows"] <= totals["public"] * int(size)
                )
                require(
                    totals["rows"]
                    <= totals["unshared_rows"]
                    <= totals["rows"] * int(size)
                )
            require(all(group["changed"][k] <= group["every"][k] for k in WIRE))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    data = json.loads(RESULT.read_text())
    validate(data)
    if args.archive:
        require(data == study(args.archive))
    print(json.dumps(data["reports"]["5"], indent=2))


if __name__ == "__main__":
    main()
