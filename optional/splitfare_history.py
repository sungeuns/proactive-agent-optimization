"""Can shipping-band finalists preserve private first quotes? Anonymous replay only."""

import argparse
import hashlib
import json
from collections import Counter
from functools import cache
from typing import NamedTuple

from optional import relaytime_history as previous

TARGET = previous.RESULT.with_name("splitfare-history.json")
BASE_PIN = "fa10581ba951df895cabbaed1d88eb5c85e9825220f4834e47609aead74c0abb"
HOURS, LIST, FLOOR, PUBLIC = 48, 110000, 100000, 6000
EPOCH = 1800000000
CASES = {
    f"{fee}-{rule}": (fee, rule)
    for fee in (6000, 12000, 0)
    for rule in ("none", "even", "tenth")
}
CASES["6000-single"] = (6000, "single")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent shipping-band study")


def price(row, fee):
    net = LIST - row.amount
    return net + (fee if net < FLOOR else 0)


def ranking(row):
    return (-row.amount, -row.end, row.key)


def public(row):
    return (price(row, PUBLIC), -row.end, row.key)


def bands(active):
    free, paid = [], []
    for row in active:
        (paid if LIST - row.amount < FLOOR else free).append(row)
    return tuple(tuple(sorted(group, key=ranking)[:2]) for group in (free, paid))


def retain(rows):
    """Return unmodified records with their entire validity, not sliced windows."""
    edges = sorted({time for row in rows for time in (row.start, row.end)})
    keys = set()
    for t in edges[:-1]:
        for top in bands(o for o in rows if o.start <= t < o.end):
            keys.update(o.key for o in top)
    return tuple(row for row in rows if row.key in keys)


def unsure(finalists, excluded, omitted):
    return omitted and any(
        len(pair) == 2 and all(o.key in excluded for o in pair) for pair in finalists
    )


def lower_bound(finalists, excluded, fee):
    # Only invoked on incomplete schedules at uncertain instants.
    return min(
        price(pair[1], fee)
        for pair in finalists
        if len(pair) == 2 and all(o.key in excluded for o in pair)
    )


def winner(active, excluded, fee):
    best = min(
        ((price(o, fee), -o.end, o.key) for o in active if o.key not in excluded),
        default=None,
    )
    return (best[0], best[2]) if best and best[0] < LIST else None


def wire(**body):
    envelope = {"version": 1, "info": previous.INFO, **body}
    return len(json.dumps(envelope, separators=(",", ":")).encode())


def schedule(hours, rank):
    out = []
    for t, rows in enumerate(hours):
        if len(rows) <= rank:
            continue
        row = rows[rank]
        _, expires, code, amount = row.raw()
        start = EPOCH + 3600 * t
        if out and out[-1][2] == code and out[-1][1] == start:
            out[-1][1] += 3600
        else:
            out.append([start, start + 3600, code, amount, expires])
    return out


class Panel(NamedTuple):
    all_rows: tuple
    selected: tuple
    global_top: tuple
    local_top: tuple
    longest: int
    cost: dict


def prepare(rows):
    kept = retain(rows)
    full = tuple(tuple(o for o in rows if o.start <= t < o.end) for t in range(HOURS))
    selected = tuple(
        tuple(o for o in kept if o.start <= t < o.end) for t in range(HOURS)
    )
    top = tuple(
        tuple(sorted((o for o in batch if price(o, PUBLIC) < LIST), key=public)[:2])
        for batch in full
    )
    local = tuple(bands(batch) for batch in selected)
    require(local == tuple(bands(batch) for batch in full))
    leading = Counter(batch[0].key for batch in top if batch)
    longest = leading.most_common(1)[0][0] if leading else None
    first, second = schedule(top, 0), schedule(top, 1)
    cost = {
        "rawBytes": wire(offers=[o.raw() for o in rows]),
        "rawRows": len(rows),
        "keptBytes": wire(count=len(rows), offers=[o.raw() for o in kept]),
        "keptRows": len(kept),
        "topBytes": wire(slots=first),
        "topRows": len(first),
        "pairBytes": wire(slots=first, second=second),
        "pairRows": len(first) + len(second),
        "products": 1,
        "completeProducts": int(len(rows) == len(kept)),
    }
    return Panel(full, selected, top, local, longest, cost)


@cache
def setup(group, n):
    return prepare(previous.offers(group, n))


class Hour(NamedTuple):
    raw: tuple | None
    first: tuple | None
    pair: tuple | None
    seen: tuple | None
    uncertain: bool
    bound: int | None
    refetched: tuple | None = None


def restored(active, excluded, fee):
    """Recompute after a full read, independently of the linear price oracle."""
    leaders = bands(row for row in active if row.key not in excluded)
    candidates = []
    for band, extra in zip(leaders, (0, fee), strict=True):
        if band:
            row = band[0]
            value = LIST - row.amount + extra
            if value < LIST:
                candidates.append((value, -row.end, row.key))
    if not candidates:
        return None
    value, _, key = min(candidates)
    return value, key


def daily(panel, fee, rule):
    n = panel.cost["rawRows"]
    excluded = {
        "none": frozenset(),
        "single": frozenset((panel.longest,)),
        "even": frozenset(range(2, n + 1, 2)),
        "tenth": frozenset(range(10, n + 1, 10)),
    }[rule]
    omitted = panel.cost["keptRows"] < n
    outcomes = []
    for raw, seen, leaders, top in zip(
        panel.all_rows, panel.selected, panel.global_top, panel.local_top, strict=True
    ):
        uncertain = unsure(top, excluded, omitted)
        oracle = winner(raw, excluded, fee)
        visible = winner(seen, excluded, fee)
        require(uncertain or oracle == visible)
        outcomes.append(
            Hour(
                oracle,
                winner(leaders[:1], excluded, fee),
                winner(leaders, excluded, fee),
                visible,
                uncertain,
                lower_bound(top, excluded, fee) if uncertain else None,
                restored(raw, excluded, fee) if uncertain else visible,
            )
        )
    return tuple(outcomes)


@cache
def schedule_for(group, n, case):
    return daily(setup(group, n), *CASES[case])


def compare(target, actual):
    if target is None:
        require(actual is None)
        return None
    if actual is None:
        return "miss"
    require(actual[0] >= target[0])
    if actual[0] > target[0]:
        return "late"
    if actual == target:
        return "exact"
    require(actual[1] >= target[1])
    return "higher" if actual[1] > target[1] else "tie"


def local_only(table, allowed, cap):
    """Counterfactual local cache reads. Never issue public requests from this decision."""
    early = False
    for t in allowed:
        slot = table[t]
        if slot.uncertain:
            early = True
            if (
                slot.bound <= cap
                and slot.bound < LIST
                and (slot.seen is None or slot.bound <= slot.seen[0])
            ):
                return True, True
        if slot.seen is not None and slot.seen[0] <= cap:
            break
    return early, False


def trial(table, allowed, cap):
    """Check the full set of permitted instants for the public fallback."""
    fallback = any(table[t].uncertain for t in allowed)
    early, local = local_only(table, allowed, cap)
    found = [None] * 5
    for t in allowed:
        for i, value in enumerate((*table[t][:4], table[t].refetched)):
            if found[i] is None and value is not None and value[0] <= cap:
                found[i] = (t, *value)
    target = found[0]
    require(local <= early <= fallback)
    for fetch in (fallback, early, local):
        require((found[4] if fetch else found[3]) == target)
    return (
        fallback,
        early,
        local,
        target is not None,
        tuple(compare(target, x) for x in found[1:4]),
    )


def simulate(hist, sample, n):
    totals = Counter()
    results = {}
    cohort = list(previous.watches(sample, hist))
    for group, users in cohort:
        info = setup(group, n).cost
        totals.update(info)
        totals["watches"] += len(users)
    for case in CASES:
        counts = Counter()
        choices = {
            key: {"exact": 0, "higher": 0, "tie": 0, "late": 0, "miss": 0}
            for key in ("globalFirst", "globalPair", "retainedOnly")
        }
        memo = {}
        for group, users in cohort:
            tab = schedule_for(group, n, case)
            raw_cost = setup(group, n).cost["rawBytes"]
            shared = early_read = local_read = False
            for allowed, cap in users:
                key = group, allowed, cap
                if key not in memo:
                    memo[key] = trial(tab, allowed, cap)
                fallback, early, local, hit, status = memo[key]
                if early:
                    early_read = True
                    counts["earlyWatches"] += 1
                if local:
                    local_read = True
                    counts["localWatches"] += 1
                if fallback:
                    shared = True
                    counts["fallbackWatches"] += 1
                    counts["unsharedExtraBytes"] += raw_cost
                    counts["changedReceipt"] += status[2] not in ("exact", None)
                if hit:
                    counts["rawFirst"] += 1
                    for counter, flag in zip(choices.values(), status, strict=True):
                        counter[flag] += 1
                    if fallback or status[2] == "exact":
                        counts["withFallbackExact"] += 1
            if shared:
                counts["fallbackProducts"] += 1
                counts["sharedExtraBytes"] += raw_cost
            if early_read:
                counts["earlyProducts"] += 1
                counts["earlyExtraBytes"] += raw_cost
            if local_read:
                counts["localProducts"] += 1
                counts["localExtraBytes"] += raw_cost
            if any(row.uncertain for row in tab):
                counts["allHoursProducts"] += 1
                counts["allHoursExtraBytes"] += raw_cost
        require(counts["withFallbackExact"] == counts["rawFirst"])
        require(
            counts["changedReceipt"]
            <= counts["localWatches"]
            <= counts["earlyWatches"]
            <= counts["fallbackWatches"]
        )
        require(
            counts["localProducts"]
            <= counts["earlyProducts"]
            <= counts["fallbackProducts"]
        )
        require(
            counts["fallbackProducts"]
            <= counts["allHoursProducts"]
            <= totals["products"]
        )
        require(
            counts["fallbackProducts"] <= counts["fallbackWatches"] <= totals["watches"]
        )
        require(
            counts["changedReceipt"]
            == counts["rawFirst"] - choices["retainedOnly"]["exact"]
        )
        for counter in choices.values():
            require(sum(counter.values()) == counts["rawFirst"])
        results[case] = {
            **choices,
            **{
                k: counts[k]
                for k in (
                    "rawFirst",
                    "withFallbackExact",
                    "fallbackWatches",
                    "fallbackProducts",
                    "allHoursProducts",
                    "changedReceipt",
                    "sharedExtraBytes",
                    "unsharedExtraBytes",
                )
            },
            "cacheOnly": {
                k: counts[k]
                for k in (
                    "earlyWatches",
                    "earlyProducts",
                    "earlyExtraBytes",
                    "localWatches",
                    "localProducts",
                    "localExtraBytes",
                )
            },
            "publicCalls": totals["products"] + counts["fallbackProducts"],
            "sharedRows": totals["keptRows"] + counts["fallbackProducts"] * n,
            "sharedBytes": totals["keptBytes"] + counts["sharedExtraBytes"],
            "allHoursBytes": totals["keptBytes"] + counts["allHoursExtraBytes"],
        }
    return {"once": dict(totals), "contexts": results}


def check_old(result, old):
    sizes = result["once"]
    for case, context in (
        ("6000-none", "common"),
        ("6000-single", "single"),
        ("12000-none", "fee"),
        ("6000-even", "restricted"),
    ):
        trial = result["contexts"][case]
        truth = old[context]["all"]
        require(trial["rawFirst"] == truth["first"])
        require(
            sizes["products"] == truth["shared"]
            and sizes["rawBytes"] == truth["bytes"]
            and sizes["rawRows"] == truth["rows"]
        )
        for key, old_key, prefix in (
            ("globalFirst", "reprice", "top"),
            ("globalPair", "backup", "pair"),
        ):
            if context == "common" and key == "globalPair":
                continue
            ref = old[context]["schedule" if context == "common" else old_key]
            value = trial[key]
            require(
                sizes[prefix + "Bytes"] == ref["bytes"]
                and sizes[prefix + "Rows"] == ref["rows"]
            )
            require(
                value["exact"] + value["higher"] + value["tie"] == ref["first"]
                and value["late"] == ref["late"]
                and value["miss"] == ref["miss"]
            )


def report():
    source = previous.RESULT.read_bytes()
    require(hashlib.sha256(source).hexdigest() == BASE_PIN)
    old = json.loads(source)
    data = {"source_sha256": BASE_PIN, "samples": {}}
    for sample, hist in old["histograms"].items():
        out = {}
        for n in (4, 64, 512):
            case = simulate(hist, sample, n)
            check_old(case, old["samples"][sample]["density"][str(n)])
            out[str(n)] = case
        data["samples"][sample] = out
    return data


def canonical(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    config = parser.parse_args()
    outcome = report()
    if config.record:
        TARGET.write_bytes(canonical(outcome))
    require(TARGET.read_bytes() == canonical(outcome))
    for n, layer in outcome["samples"]["nov10"].items():
        print(n, layer["once"], layer["contexts"]["6000-even"])
