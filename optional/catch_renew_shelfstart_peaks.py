"""Replay observed quotes under explicit bounds. No merchant or network calls."""

import hashlib
import itertools
import json
import sys
from array import array
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "artifacts/prices-grocery"
RESULT = ROOT / "results/measured/catch-renew-shelfstart-peaks.json"
WOO = RESULT.with_name("catch-renew-shelfstart-woo.json")
FIRST = date(2024, 7, 1)
DAYS = 92
PHASES = ("before", "inside", "current")
NAMES = (
    "observed",
    "rises",
    "distinct",
    "records",
    "loose",
    "opportunities",
    "extra",
    "returns",
    "endpoints",
)


def require(ok):
    if not ok:
        raise ValueError("inconsistent trial")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def panel():
    sources, pairs, bad = [], {}, set()
    days = {(FIRST + timedelta(days=i)).isoformat().encode(): i for i in range(DAYS)}
    for month in ("07", "08", "09"):
        path = CACHE / f"pricecatcher_2024-{month}.csv"
        rows = duplicates = conflicts = 0
        with path.open("rb") as f:
            require(next(f).strip() == b"date,premise_code,item_code,price")
            for row in f:
                day, shop, item, price = row.rstrip().split(b",")
                at = days[day]
                require(
                    day[5:7] == month.encode() and shop.isdigit() and item.isdigit()
                )
                whole, _, frac = price.partition(b".")
                require(
                    whole.isdigit()
                    and (not frac or frac.isdigit())
                    and not frac[2:].strip(b"0")
                )
                cents = 100 * int(whole) + int(frac[:2].ljust(2, b"0"))
                key = (int(shop), int(item))
                if key not in pairs:
                    pairs[key] = array("i", [-1]) * DAYS
                vector = pairs[key]
                if vector[at] != -1:
                    if vector[at] == cents:
                        duplicates += 1
                    else:
                        bad.add(key)
                        conflicts += 1
                vector[at] = cents
                rows += 1
        sources.append(
            {
                "file": path.name,
                "sha256": digest(path),
                "rows": rows,
                "duplicates": duplicates,
                "conflicts": conflicts,
            }
        )
    total = len(pairs)
    for key in bad:
        del pairs[key]
    return sources, total, len(bad), pairs


def summarize(seq):
    """Counts include mandatory first and last checks, quotes equal totals here."""
    a, z = seq[0], seq[-1]
    peak = a
    prev = a
    rises = records = loose = 2
    visited = set()
    reference = max(seq[:-1])
    for p in seq[1:-1]:
        if p > prev:
            rises += 1
        if p > a:
            visited.add(p)
        if p + 1 > peak:
            loose += 1
        if p > peak:
            records += 1
            peak = p
        prev = p
    require(peak == reference == max(visited, default=a))
    return (
        len(seq),
        rises,
        2 + len(visited),
        records,
        loose,
        int(peak > z),
        int(peak > max(a, z)),
        int(peak > a >= z),
        2,
    )


def cohort(pairs, lo, hi, step=None, complete=False, deferred=False):
    sums = [0] * len(NAMES)
    n = windows = 0
    for v in pairs.values():
        if v[lo] < 0 or v[hi] < 0 or (complete and -1 in v):
            continue
        n += 1
        if step == 1:
            # One interval per adjacent pair of observations, no interior.
            observed = [x for x in v[lo : hi + 1] if x >= 0]
            obs = len(observed)
            changes = sum(x > y for x, y in itertools.pairwise(observed))
            series = (obs, obs, obs, obs, obs, changes, 0, 0, obs)
            windows += obs - 1
            for i, x in enumerate(series):
                sums[i] += x
            continue
        start = lo
        while start < hi:
            end = min(start + (step or hi - lo), hi)
            if deferred:
                while v[end] < 0:
                    end += 1
            seq = [x for x in v[start : end + 1] if x >= 0]
            require(v[start] >= 0 and v[end] >= 0)
            windows += 1
            for i, x in enumerate(summarize(seq)):
                sums[i] += x - int(start != lo and (i < 5 or i == 8))
            start = end
    return dict(pairs=n, windows=windows, **dict(zip(NAMES, sums)))


def replay():
    sources, total, bad, pairs = panel()
    out = {}
    for key, lo, hi in [
        ("quarter", 0, 91),
        ("jul", 0, 30),
        ("aug", 31, 61),
        ("sep", 62, 91),
    ]:
        out[key] = cohort(pairs, lo, hi)
    for k, step in [("full", None), ("weekly", 7), ("daily", 1)]:
        out[k] = cohort(pairs, 0, 91, step, True)
    out["after_seven"] = cohort(pairs, 0, 91, 7, deferred=True)
    out["each_observation"] = cohort(pairs, 0, 91, 1, deferred=True)
    coverage = [sum(v[i] >= 0 for v in pairs.values()) for i in range(DAYS)]
    return {
        "sources": sources,
        "pair_union": total,
        "conflicts": bad,
        "strata": out,
        "daily_counts": coverage,
        "woo": woo(),
    }


def replay_cart(totals, upper):
    """None total is a known rejection. Do not call this with unknown evidence."""
    require(len(totals) == len(upper) >= 2)
    peak = totals[0]
    reads = 2
    for bill, bound in zip(totals[1:-1], upper[1:-1]):
        if bound is None or peak is None or bound > peak:
            reads += 1
            if bill is not None and (peak is None or peak < bill):
                peak = bill
    return peak, reads


def woo():
    runs = json.loads(WOO.read_bytes())["runs"]
    output = []
    for run in runs:
        rows = {}
        for case, world in run["worlds"].items():
            for zone in ("04524", "63122"):
                for margin in (0, 1, None):
                    misses = []
                    count = violations = 0
                    seen = []
                    for sku in sorted(run["ids"]):
                        totals, quoted = [], []
                        for phase in PHASES:
                            cart = world[phase]["carts"][zone][sku]
                            require(cart["status"] in (201, 400))
                            totals.append(cart.get("total"))
                            require((totals[-1] is None) == (cart["status"] == 400))
                            unit = world[phase]["public"]["items"][sku][1]
                            rate = 4000 + int(zone == "63122" and phase == "inside")
                            quoted.append(
                                None if margin is None else unit + rate + margin
                            )
                        peak, reads = replay_cart(totals, quoted)
                        count += reads
                        if (
                            totals[1] is not None
                            and quoted[1] is not None
                            and totals[1] > quoted[1]
                        ):
                            violations += 1
                        z = totals[-1]
                        exact = max(x for x in totals[:-1] if x is not None)
                        if z is not None and z <= 100000 < exact:
                            seen.append(sku)
                        if z is not None and max(peak, z) != max(exact, z):
                            misses.append(sku)
                    rows[f"{case}-{zone}-{margin}"] = {
                        "reads": count,
                        "misses": misses,
                        "violations": violations,
                        "exact": seen,
                    }
        output.append(rows)
    require(len(output) == 2 and output[0] == output[1])
    return output[0]


def verified():
    require(
        digest(RESULT)
        == "b7747844908e1d9e2eef8d06aba14498a861854c02d9c7bc6fae01145198098c"
    )
    require(
        digest(ROOT / "research/catch-renew-shelfstart-peaks-plan.ko.md")
        == "d0b9cf60d76ff870d46c10a8712d53bf9177ed65a1324da0c61db563f015bf0e"
    )
    data = json.loads(RESULT.read_bytes())
    require(data["woo"] == woo())
    for row in data["strata"].values():
        require(
            row["endpoints"]
            <= row["records"]
            <= min(row["distinct"], row["loose"], row["rises"])
        )
        require(max(row["distinct"], row["rises"], row["loose"]) <= row["observed"])
        require(
            0
            <= row["returns"]
            <= row["extra"]
            <= row["opportunities"]
            <= row["windows"]
        )
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        RESULT.write_text(json.dumps(replay(), sort_keys=True, indent=2) + "\n")
    result = verified()
    if sys.argv[1:] == ["--replay"]:
        require(replay() == result)
    print(digest(RESULT), result["strata"])
