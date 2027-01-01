"""Blind-date CC0 replay. Verify all learned choices from stored aggregates offline."""

import argparse
import json
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import cache
from itertools import combinations

from . import catch_renew_unseen_fetch as source

check, sha = source.check, source.sha
OUT = source.OUT
FIRST_RESULT = "f9fbf94ab2e8e225d38bc85b2906f992aeffe314c55c9ddd3f5d06f868970606"
RESULT = "0891f335a84db199b84270f9cd0eca4e77f6af5e3e00bbc31f3cd1f7695325f7"
HORIZONS = (3, 5, 7, 9, 10)
CAPS = (100, 110)
TRAIN = source.DAYS[:11]
TEST = source.DAYS[11:]
DATES = {"train": TRAIN, "test": TEST}
FROZEN = {
    "catch-renew-external-inputs.json": "7edb2ac8ec3c261128af7e12785da8b9219a0f894e171d348e4b4ea86c991616",
    "catch-renew-notice.json": "532521fe6574a07eb75443ae5c29213f678d8d7bcc46dc7433da64fadecf7b30",
    "catch-renew-fallback.json": "8543722566a0b9350b76e8d14d1d0ef320b72ab5e97c46f2b9d7e472555c45ab",
}
PAST = (
    {date(2024, 3, 5) + timedelta(days=d) for d in range(71)}
    | {date(2024, 5, 15) + timedelta(days=2 * d) for d in range(22)}
    | {date(2024, 11, 17) + timedelta(days=d) for d in range(20)}
)
COUNTS = (
    "registered",
    "missing_last",
    "gap_witness",
    "gap_outside",
    "gap_unknown",
    "complete",
    "outside",
    "new",
)
CURRENT = ("within", "drop", "was")
BUCKETS = ("target", "same", "new")
STRATEGIES = ("latest", "even", "duration", "weekday", "unknown")
EVIDENCE = ("history", "lag1", "lag2", "combined1", "combined2")


def encode(x):
    return (
        json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def cents(value):
    if type(value) not in (Decimal, int):
        return None
    n = value * 100
    return int(n) if n >= 0 and int(n) == n else None


def eligible(row):
    """Normal or simple SPECIAL, as in the prior store-0 Coles experiment."""
    p = row.get("pricing") or {}
    unit = p.get("unit") or {}
    flags = row.get("restrictions") or {}
    if (
        row.get("availability") is not True
        or row.get("availabilityType") != "InStoreAndOnline"
        or unit.get("isWeighted") is not False
        or unit.get("quantity") != 1
        or p.get("onlineSpecial") is not False
        or any(
            p.get(k) is not None
            for k in ("multiBuyPromotion", "memberPriceInfo", "memberPrice")
        )
        or any(
            flags.get(k) is not False
            for k in (
                "liquorAgeRestrictionFlag",
                "tobaccoAgeRestrictionFlag",
                "restrictedByOrganisation",
            )
        )
    ):
        return None
    now, old = cents(p.get("now")), cents(p.get("was"))
    if not now or old is None:
        return None
    promo = p.get("promotionType")
    if (old == 0 and promo is None) or (old > now and promo == "SPECIAL"):
        return now, old
    return None


def parse(lines):
    accepted = {}
    seen = set()
    rows = dups = invalid = 0
    for raw in lines:
        r = json.loads(raw, parse_float=Decimal)
        if r["store"] != 0:
            continue
        rows += 1
        item, size = r.get("id"), r.get("size")
        if (
            type(item) is not int
            or item <= 0
            or not isinstance(size, str)
            or not size.strip()
        ):
            invalid += 1
            continue
        key = item, size
        if key in seen:
            dups += 1
            accepted.pop(key, None)
            continue
        seen.add(key)
        facts = eligible(r)
        if facts:
            accepted[key] = facts
    return accepted, {
        "rows": len(lines),
        "store_zero": rows,
        "invalid_keys": invalid,
        "duplicates": dups,
        "usable": len(accepted),
        "special": sum(w > 0 for _, w in accepted.values()),
    }


def load(day):
    from compression import zstd

    url, path = source.source(day)
    check(path.resolve() == path)
    blob = path.read_bytes()
    check(len(blob) == source.LIMIT)
    body = zstd.ZstdDecompressor().decompress(blob, max_length=64 * 1024**2)
    check(len(body) < 64 * 1024**2)
    data, counts = parse(body.split(b"\n")[:-1])
    return data, {"day": day, "url": url, "sha256": sha(blob), **counts}


def flags(prices, budget):
    return sum(1 << i for i, v in enumerate(prices) if v is not None and v > budget)


def observations(sequence, known, rate):
    n = dict.fromkeys(COUNTS, 0)
    n["registered"] = len(sequence[0])
    masks = {k: Counter() for k in BUCKETS}
    outcomes = {k: {"hit": 0, "false": 0} for k in CURRENT}
    for sku, (start, _) in sequence[0].items():
        if sku not in sequence[-1]:
            n["missing_last"] += 1
            continue
        now, was = sequence[-1][sku]
        cap = start * rate // 100
        mid = [panel[sku][0] if sku in panel else None for panel in sequence[1:-1]]
        mark = flags(mid, cap)
        if None in mid:
            field = (
                "gap_outside" if now > cap else "gap_witness" if mark else "gap_unknown"
            )
            n[field] += 1
            continue
        n["complete"] += 1
        unseen = sku not in known
        n["new"] += unseen
        if now > cap:
            n["outside"] += 1
            continue
        if mark:
            masks["target"][str(mark)] += 1
            if now == start:
                masks["same"][str(mark)] += 1
            if unseen:
                masks["new"][str(mark)] += 1
        for key, trigger in (
            ("within", True),
            ("drop", now < start),
            ("was", was > cap),
        ):
            if trigger:
                outcomes[key]["hit" if mark else "false"] += 1
    return {
        "counts": n,
        "masks": {k: dict(v) for k, v in masks.items()},
        "current": outcomes,
    }


def summarize(tables):
    prior = set().union(*(tables[d] for d in TRAIN))
    result = {}
    for name, days in DATES.items():
        result[name] = {
            str(rate): {
                str(h): {
                    d: observations(
                        [tables[t] for t in days[i : i + h + 1]], prior, rate
                    )
                    for i, d in enumerate(days[:-h])
                }
                for h in HORIZONS
            }
            for rate in CAPS
        }
    return result


def mask(positions):
    return sum(1 << (i - 1) for i in positions)


def counts(row, key="target"):
    return Counter({int(k): v for k, v in row["masks"][key].items()})


def matches(hist, selection):
    return sum(v for k, v in hist.items() if k & selection)


@cache
def even(h, k):
    return tuple(h * j // (k + 1) for j in range(1, k + 1))


@cache
def options(h, k):
    return tuple(combinations(range(1, h), k))


def choose(hist, h, k, worst=False):
    """Maximize overlap, break ties toward evenly spaced checks, then earlier times."""
    base = even(h, k)

    def score(idx):
        hits = matches(hist, mask(idx))
        distance = sum(abs(a - b) for a, b in zip(base, idx, strict=True))
        return (hits if worst else -hits, distance, idx)

    return min(options(h, k), key=score)


def weekday(day):
    return date.fromisoformat(day).weekday()


def combine(rows):
    together = Counter()
    for row in rows:
        together.update(counts(row))
    return together


def fit(train, h, k):
    fixed = choose(combine(train[str(h)].values()), h, k)
    days = {}
    open_days = {}
    everything = combine(row for group in train.values() for row in group.values())
    for w in range(7):
        same = combine(row for day, row in train[str(h)].items() if weekday(day) == w)
        mixed = combine(
            row
            for group in train.values()
            for day, row in group.items()
            if weekday(day) == w
        )
        active = same or mixed
        day_choice = choose(active, h, k)
        days[w] = day_choice if matches(active, mask(day_choice)) else fixed
        open_days[w] = choose(mixed or everything, max(HORIZONS), k)
    return fixed, days, open_days


def positions(schedule, h, k, day):
    duration, days, unknown = schedule
    w = weekday(day)
    return {
        "latest": tuple(range(h - k, h)),
        "even": even(h, k),
        "duration": duration,
        "weekday": days[w],
        "unknown": tuple(i for i in unknown[w] if i < h),
    }


def policies(slots, h):
    arms = {}
    for k, variants in slots.items():
        for name, idx in variants.items():
            arms[name + str(k)] = (mask(idx), len(idx))
    all_middle = (1 << (h - 1)) - 1
    arms["full"] = all_middle, h - 1
    arms["history"] = all_middle, 0
    for lag in (1, 2):
        partial = all_middle >> lag
        arms["lag" + str(lag)] = partial, 0
        arms["combined" + str(lag)] = partial | arms["weekday1"][0], 1
    return arms


def empty_score():
    return dict.fromkeys(("hit", "miss", "same", "new", "gain", "loss", "calls"), 0)


def accumulate(group, hist, same, new, bits, ref, calls):
    both = matches(hist, bits)
    group["hit"] += both
    group["miss"] += hist.total() - both
    group["same"] += matches(same, bits)
    group["new"] += matches(new, bits)
    group["gain"] += sum(n for m, n in hist.items() if m & bits and not m & ref)
    group["loss"] += sum(n for m, n in hist.items() if m & ref and not m & bits)
    group["calls"] += calls


def experiment(train, test, h):
    aggregate = combine(test.values())
    trained = {k: fit(train, h, k) for k in (1, 2)}
    after = {
        str(k): {
            kind: list(choose(aggregate, h, k, worst))
            for kind, worst in (("best", False), ("worst", True))
        }
        for k in (1, 2)
    }
    counts_all = Counter()
    current = {k: Counter() for k in CURRENT}
    scores = {}
    daily = {}
    single_loss = sum(n for m, n in aggregate.items() if m.bit_count() > 1)
    for day, row in test.items():
        n = row["counts"]
        counts_all.update(n)
        for k, v in row["current"].items():
            current[k].update(v)
        slots = {k: positions(trained[k], h, k, day) for k in (1, 2)}
        options_for_day = policies(slots, h)
        for k in (1, 2):
            for method, idx in after[str(k)].items():
                options_for_day[method + str(k)] = mask(idx), k
        ref = options_for_day["weekday1"][0]
        hist, same, new = (counts(row, key) for key in BUCKETS)
        for arm, (bits, visits) in options_for_day.items():
            accumulate(
                scores.setdefault(arm, empty_score()),
                hist,
                same,
                new,
                bits,
                ref,
                n["registered"] * (1 + visits),
            )
        daily[day] = {
            "weekday1": list(slots[1]["weekday"]),
            "weekday2": list(slots[2]["weekday"]),
            "unknown1": list(slots[1]["unknown"]),
            "unknown2": list(slots[2]["unknown"]),
            "target": hist.total(),
            "local": matches(hist, ref),
            "late": matches(hist, options_for_day["lag1"][0]),
            "combined": matches(hist, options_for_day["combined1"][0]),
        }
    return {
        "counts": dict(counts_all),
        "current": {k: dict(v) for k, v in current.items()},
        "target": aggregate.total(),
        "safe_after_one_loss": single_loss,
        "duration": {str(k): list(v[0]) for k, v in trained.items()},
        "hindsight": after,
        "methods": scores,
        "daily": daily,
    }


def compare(stats):
    return {
        r: {
            str(h): experiment(stats["train"][r], stats["test"][r][str(h)], h)
            for h in HORIZONS
        }
        for r in map(str, CAPS)
    }


def replay():
    check(sha(source.PLAN.read_bytes()) == source.PIN)
    raw = (source.DATA / "LICENSE").read_bytes()
    check(b"CC0 1.0 Universal" in raw)
    tables = {}
    inputs = []
    for day in source.DAYS:
        tables[day], record = load(day)
        inputs.append(record)
    stats = summarize(tables)
    first = {
        "plan": source.FIRST_PIN,
        "prior": FROZEN,
        "inputs": inputs,
        "license": sha(raw),
        "range": [0, source.LIMIT - 1],
        "stats": stats,
        "results": compare(stats),
    }
    check(sha(encode(first)) == FIRST_RESULT)
    more = coverage(tables)
    first["extension"] = {"plan": source.PIN, "evidence": more, "scores": robust(more)}
    return first


def profile(seq):
    total = Counter()
    partial = Counter()
    complete = Counter()
    missing_last = unknown = outside = 0
    for key, (cap, _) in seq[0].items():
        mid = [plate[key][0] if key in plate else None for plate in seq[1:-1]]
        high = flags(mid, cap)
        total[str(high)] += 1
        if key not in seq[-1]:
            missing_last += 1
        elif seq[-1][key][0] > cap:
            outside += 1
        elif high:
            (partial if None in mid else complete)[str(high)] += 1
        elif None in mid:
            unknown += 1
    return {
        "total": dict(total),
        "complete": dict(complete),
        "partial": dict(partial),
        "no_return": missing_last,
        "unknown": unknown,
        "outside": outside,
    }


def coverage(tables):
    return {
        name: {
            str(h): {
                d: profile([tables[t] for t in days[i : i + h + 1]])
                for i, d in enumerate(days[:-h])
            }
            for h in (HORIZONS if name == "train" else range(3, 11))
        }
        for name, days in DATES.items()
    }


def histogram(row, kind):
    return Counter({int(k): v for k, v in row[kind].items()})


def meets(row):
    return histogram(row, "partial") + histogram(row, "complete")


def collapse(groups):
    return {
        h: sum((meets(x) for x in days.values()), Counter())
        for h, days in groups.items()
    }


def common_schedule(groups, k, oracle=False):
    target = collapse(groups)
    count = {
        h: sum(sum(row["total"].values()) for row in ds.values())
        for h, ds in groups.items()
    }

    def score(which):
        pos = mask(which)
        hits = [(matches(hist, pos), hist.total()) for hist in target.values() if hist]
        lowest = min((Fraction(hit, n) for hit, n in hits), default=Fraction(0))
        calls = sum(n * sum(i < int(h) for i in which) for h, n in count.items())
        return (0 if oracle else -lowest, -sum(n for n, _ in hits), calls, which)

    return min(options(10, k), key=score)


def paired(days, bits):
    scored = Counter(complete=0, partial=0)
    for row in days.values():
        for cls in scored:
            scored[cls] += matches(histogram(row, cls), bits)
    return dict(scored)


def client(days, h, positions):
    checks = tuple(i for i in positions if i < h)
    scored = paired(days, mask(checks))
    calls = saved = 0
    for row in days.values():
        all_masks = histogram(row, "total")
        calls += all_masks.total() * (1 + len(checks))
        if len(checks) == 2:
            saved += matches(all_masks, mask(checks[:1]))
    return {**scored, "calls": calls, "early_calls": calls - saved}


def outages(days, h, which):
    local = mask(which)
    all_high = (1 << (h - 1)) - 1
    stats = []
    for first in range(9):
        seller = direct = both = 0
        for day, row in days.items():
            t = TEST.index(day)
            blocked = mask(i for i in range(1, h) if first <= i + t < first + 3)
            visible = all_high ^ blocked
            freq = meets(row)
            seller += matches(freq, visible)
            direct += matches(freq, local)
            both += matches(freq, visible | local)
        stats.append(
            {"begin": TEST[first], "seller": seller, "direct": direct, "union": both}
        )
    return stats


def robust(more):
    schedules = {}
    for k in (1, 2):
        schedules["learned" + str(k)] = list(common_schedule(more["train"], k))
        schedules["post" + str(k)] = [3, 6][:k]
        schedules["oracle" + str(k)] = list(common_schedule(more["test"], k, True))
    one = schedules["learned1"]
    rows = {}
    for d, days in more["test"].items():
        h = int(d)
        metadata = {
            k: sum(v[k] for v in days.values())
            for k in ("no_return", "unknown", "outside")
        }
        real = paired(days, (1 << (h - 1)) - 1)
        billed = sum(sum(v["total"].values()) for v in days.values())
        direct = {name: client(days, h, idx) for name, idx in schedules.items()}
        delayed = {}
        for lag in (1, 2, 3):
            kept = ((1 << (h - 1)) - 1) >> lag
            delayed[str(lag)] = {
                "seller": paired(days, kept),
                "union": paired(days, kept | mask(one)),
            }
        rows[d] = {
            "target": real,
            "registered": billed,
            "status": metadata,
            "local": direct,
            "lag": delayed,
            "loss": outages(days, h, one),
        }
    combined = []
    for i in range(9):
        combined.append(
            {
                "begin": TEST[i],
                **{
                    kind: sum(row["loss"][i][kind] for row in rows.values())
                    for kind in ("seller", "direct", "union")
                },
            }
        )
    return {"schedule": schedules, "periods": rows, "outages": combined}


def additional_comparison(groups, schedule):
    """Repeated outages, including the strongest fixed hindsight schedule."""
    scored = [outages(days, int(d), schedule) for d, days in groups.items()]
    return [
        {k: sum(r[i][k] for r in scored) for k in ("seller", "direct", "union")}
        for i in range(9)
    ]


def values(group):
    check(all(type(v) is int and v >= 0 for v in group.values()))


def audit_stats(data, capacity):
    check(set(data) == set(DATES))
    for part, days in DATES.items():
        check(set(data[part]) == set(map(str, CAPS)))
        for arm in data[part].values():
            check(set(arm) == set(map(str, HORIZONS)))
            for length, records in arm.items():
                h = int(length)
                check(set(records) == set(days[:-h]))
                for day, item in records.items():
                    n = item["counts"]
                    check(set(n) == set(COUNTS))
                    values(n)
                    check(n["registered"] == capacity[day])
                    check(
                        n["registered"]
                        == n["missing_last"]
                        + n["gap_unknown"]
                        + n["gap_witness"]
                        + n["gap_outside"]
                        + n["complete"]
                    )
                    check(n["new"] <= n["complete"] and n["outside"] <= n["complete"])
                    if part == "train":
                        check(not n["new"])
                    masks = counts(item)
                    for key in BUCKETS:
                        hist = counts(item, key)
                        values(hist)
                        check(
                            all(
                                0 < k < 1 << (h - 1) and 0 < v <= masks[k]
                                for k, v in hist.items()
                            )
                        )
                    check(counts(item, "new").total() <= n["new"])
                    eligible = n["complete"] - n["outside"]
                    truth = masks.total()
                    check(
                        item["current"]["within"]
                        == {"hit": truth, "false": eligible - truth}
                    )
                    for row in item["current"].values():
                        values(row)
                        check(row["hit"] <= truth and row["false"] <= eligible - truth)
    return data


def audit_results(stats, results):
    check(results == compare(stats))
    for cases in results.values():
        for length, t in cases.items():
            h = int(length)
            rows = t["methods"]
            n = t["target"]
            enrolled = t["counts"]["registered"]
            baseline = rows["weekday1"]["hit"]
            for key, r in rows.items():
                values(r)
                check(
                    r["hit"] + r["miss"] == n
                    and r["hit"] == baseline + r["gain"] - r["loss"]
                )
                check(r["new"] <= r["hit"] and r["same"] <= r["hit"])
                check(enrolled <= r["calls"] <= h * enrolled)
                if key not in (
                    "history",
                    "lag1",
                    "lag2",
                    "full",
                ) and not key.startswith("unknown"):
                    budget = 1 if key.startswith("combined") else int(key[-1])
                    check(r["calls"] == (1 + budget) * enrolled)
            check(rows["history"]["hit"] == rows["full"]["hit"] == n)
            check(
                rows["history"]["calls"] == enrolled
                and rows["full"]["calls"] == h * enrolled
            )
            check(0 <= t["safe_after_one_loss"] <= rows["lag1"]["hit"])
            for k in ("1", "2"):
                check(
                    rows["combined" + k]["hit"] >= max(baseline, rows["lag" + k]["hit"])
                )
                check(rows["combined" + k]["loss"] == 0)
                for name in ("duration", "latest", "even"):
                    check(
                        rows["worst" + k]["hit"]
                        <= rows[name + k]["hit"]
                        <= rows["best" + k]["hit"]
                    )


def audit_extra(extra, stats, capacity):
    check(extra["plan"] == source.PIN)
    groups = extra["evidence"]
    for part, days in DATES.items():
        scopes = HORIZONS if part == "train" else range(3, 11)
        check(set(groups[part]) == set(map(str, scopes)))
        for k, byday in groups[part].items():
            h = int(k)
            check(set(byday) == set(days[:-h]))
            for day, row in byday.items():
                n = capacity[day]
                all_masks = histogram(row, "total")
                values(all_masks)
                check(
                    all_masks.total() == n
                    and all(0 <= b < 1 << (h - 1) for b in all_masks)
                )
                truth = meets(row)
                check(all(b > 0 and 0 < v <= all_masks[b] for b, v in truth.items()))
                check(
                    truth.total() + row["outside"] + row["no_return"] + row["unknown"]
                    <= n
                )
                if h in HORIZONS:
                    original = stats[part]["100"][k][day]
                    c = original["counts"]
                    check(histogram(row, "complete") == counts(original))
                    check(histogram(row, "partial").total() == c["gap_witness"])
                    check(
                        row["unknown"] == c["gap_unknown"]
                        and row["no_return"] == c["missing_last"]
                    )
                    check(row["outside"] == c["outside"] + c["gap_outside"])
    scores = extra["scores"]
    check(scores == robust(groups))
    for row in scores["periods"].values():
        gt = row["target"]
        for arm in row["local"].values():
            check(
                row["registered"]
                <= arm["early_calls"]
                <= arm["calls"]
                <= 3 * row["registered"]
            )
            check(all(arm[k] <= gt[k] for k in gt))
        for data in row["lag"].values():
            for k, v in gt.items():
                check(
                    max(data["seller"][k], row["local"]["learned1"][k])
                    <= data["union"][k]
                    <= v
                )
        for case in row["loss"]:
            check(
                max(case["seller"], case["direct"]) <= case["union"] <= sum(gt.values())
            )


def validate(doc):
    plan = source.PLAN.read_bytes()
    check(
        sha(plan) == source.PIN
        and sha(plan.split("\n## 1차 뒤".encode())[0])
        == doc["plan"]
        == source.FIRST_PIN
    )
    check(doc["prior"] == FROZEN and doc["range"] == [0, source.LIMIT - 1])
    check(
        max(TRAIN) < min(TEST)
        and not PAST.intersection(map(date.fromisoformat, source.DAYS))
    )
    check(
        doc["license"]
        == "f4e7f373b9b996950337e8d41a4a2939c2d90b7725e9baf3d5084a22717ad328"
    )
    inputs = doc["inputs"]
    check(len({r["sha256"] for r in inputs}) == len(source.DAYS))
    for day, r in zip(source.DAYS, inputs, strict=True):
        check(day == r["day"] and r["url"] == source.source(day)[0])
        check(0 <= r["special"] <= r["usable"] <= r["store_zero"] <= r["rows"])
        check(r["usable"] + r["duplicates"] + r["invalid_keys"] <= r["store_zero"])
    caps = {r["day"]: r["usable"] for r in inputs}
    stats = audit_stats(doc["stats"], caps)
    audit_results(stats, doc["results"])
    audit_extra(doc["extension"], stats, caps)
    check(
        sha(encode({k: v for k, v in doc.items() if k != "extension"})) == FIRST_RESULT
    )
    check(sha(encode(doc)) == RESULT)
    return doc


def verify():
    data = OUT.read_bytes()
    obj = json.loads(data)
    check(data == encode(obj))
    return validate(obj)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--replay", action="store_true", help="Python 3.14 with local CC0 sample files"
    )
    result = verify()
    if cli.parse_args().replay:
        check(encode(replay()) == encode(result))
    print(
        "panels",
        len(result["inputs"]),
        "usable",
        sum(r["usable"] for r in result["inputs"]),
    )
    for h in HORIZONS:
        entry = result["results"]["100"][str(h)]
        print(
            h,
            entry["target"],
            {
                k: entry["methods"][k]["hit"]
                for k in ("even1", "weekday1", "weekday2", "history")
            },
        )
    extension = result["extension"]

    for method in ("learned1", "learned2", "oracle1", "oracle2"):
        chosen = extension["scores"]["schedule"][method]
        print(
            method,
            chosen,
            "at worst outage",
            min(
                additional_comparison(extension["evidence"]["test"], chosen),
                key=lambda r: r["seller"],
            ),
        )
