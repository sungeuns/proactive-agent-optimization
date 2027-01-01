"""Offline CC0 replay of missing tariff observations and delivery-budget reentry."""

import argparse
import json
import random
from collections import defaultdict
from functools import cache

from . import catch_renew_external as e

check, encode, sha = e.check, e.encode, e.sha
ROOT = e.ROOT
DATA = ROOT / "artifacts/renew-gaps"
OUT = ROOT / "results/measured/catch-renew-gaps.json"
PLAN = ROOT / "research/catch-renew-gaps-plan.ko.md"
FIRST_PIN = "77ee9f339d85f3eb027478b739c5d9fffc9a9a1a72d95373fce9544d1a7c7051"
FIRST_RESULT = "9f865a70f9fea6e45df3cddf6ae3fc433c4e8ae92201aae34fef65735ab6ff4e"
PIN = "9bda8af55d7c8345da55e712181c3d3e712f0e05fb8524c4b7c0556f5a730757"
RESULT = "02f31e277cc008b2139f2782e4b0897b2590254323fb1747402705070ff93930"
DATES = {
    "interleaved": tuple(
        f"2024-{m:02}-{d:02}"
        for m, ds in ((3, (24, 26, 28)), (4, range(1, 30, 2)), (5, (1, 3, 5, 7)))
        for d in ds
        if not (m == 4 and d == 9)
    ),
    "later": tuple(f"2024-11-{d}" for d in range(18, 24)),
}
POLICIES = ("flat", "pulse", "offset", "aligned", "fast")
RANDOM_FEES = ("pulse", "fast")
FIXED = ("current", "lag", "unit_peak", "fee_peak", "total_peak")
SPARSE = (
    "strict",
    "direct",
    "nearest",
    "carry",
    "separate",
    "floor",
    "epoch",
    "repair",
)
SAFE = (
    "unit_peak",
    "fee_peak",
    "total_peak",
    "strict",
    "direct",
    "floor",
    "epoch",
    "repair",
)
MIDDLE = (1, 2, 3, 4)
SCOPES = ("1", "2")
OUTCOME = ("hit", "false", "miss")
COUNTS = ("registered", "missing_last", "clock", "gap", "complete", "changing")
EVENTS = (
    "gap_witness",
    "gap_over",
    "gap_unknown",
    "target",
    "now_over",
    "same_price",
    "high_unchanged",
)
UNITS = e.RANGE


def filename(day):
    check(any(day in days for days in DATES.values()))
    return day + ".zst.part"


def parse(lines):
    tables = defaultdict(dict)
    seen = set()
    duplicate = 0
    for line in lines:
        row = json.loads(line)
        k, store, stamp = row["productId"], row["store"], row["timestamp"]
        check(
            type(k) is str
            and k.isascii()
            and k.isdecimal()
            and type(store) is int
            and type(stamp) is int
            and stamp > 0
        )
        if (store, k) in seen:
            tables[store].pop(k, None)
            duplicate += 1
            continue
        seen.add((store, k))
        if e.classify(row) in ("normal", "discount"):
            tables[store][k] = (row["price"], stamp)
    return dict(tables), duplicate


def load(day):
    from compression import zstd

    path = DATA / filename(day)
    check(path.resolve() == path and path.is_file())
    blob = path.read_bytes()
    check(len(blob) == UNITS)
    raw = zstd.ZstdDecompressor().decompress(blob, max_length=96 * 1024**2)
    check(len(raw) < 96 * 1024**2)
    lines = raw.split(b"\n")[:-1]
    tables, dup = parse(lines)
    return {
        "day": day,
        "url": e.SITE + day + ".jsonl.zst",
        "sha256": sha(blob),
        "rows": len(lines),
        "duplicates": dup,
        "usable": {str(k): len(v) for k, v in sorted(tables.items())},
    }, tables


def select(records):
    stores = {key for r in records for key in r["usable"]}

    def rank(k):
        values = [r["usable"].get(k, 0) for r in records]
        return (sum(v >= 500 for v in values), min(values), sum(values), -int(k))

    return max(stores, key=rank)


def fees(policy, sku, prices):
    if policy == "flat":
        return [150] * len(prices)
    if policy == "fast":
        rng = random.Random(272900000 + int(sku))
        return [rng.choice((0, 100, 200, 300)) for _ in prices]
    if policy == "pulse":
        rng = random.Random(272000000 + int(sku))
        costs = [rng.choice((0, 100, 200, 300)) for _ in range(len(prices) // 2 + 1)]
        return [costs[(t + int(sku) % 2) // 2] for t in range(len(prices))]
    first = next(v for v in prices if v is not None)
    sign = -1 if policy == "offset" else 1
    check(policy in ("aligned", "offset"))
    return [
        None if v is None else max(0, min(300, 150 + sign * (v - first)))
        for v in prices
    ]


def tariff_ids(f):
    epochs = [0]
    for i in range(1, len(f)):
        epochs.append(epochs[-1] + int(f[i] != f[i - 1]))
    return epochs


def records(phase, budget):
    check(phase in range(4) and budget in (1, 2))
    return (0, 1 + phase, 5) if budget == 1 else (0, 1 + phase, 1 + (phase + 2) % 4, 5)


@cache
def schedule(phase, budget):
    seen = records(phase, budget)
    nearest = [min(seen, key=lambda j: (abs(i - j), j)) for i in MIDDLE]
    carry = [max(j for j in seen if j <= i) for i in MIDDLE]
    return seen, nearest, carry


def sparse(prices, observed, epochs, phase, budget):
    """Decide from the surviving values, with an optional one-row lookup."""
    seen, near, carry = schedule(phase, budget)
    cap = prices[0] + observed[0]
    if prices[5] + observed[5] > cap:
        return set(), None
    answer = set()
    if max(prices[i] + observed[i] for i in seen) > cap:
        answer.add("direct")
    if max(prices[i] + observed[near[i - 1]] for i in MIDDLE) > cap:
        answer.add("nearest")
    if max(prices[i] + observed[carry[i - 1]] for i in MIDDLE) > cap:
        answer.add("carry")
    high = max(prices[1:5])
    if high + max(observed.values()) > cap:
        answer.add("separate")
    if "direct" in answer or high > cap:
        answer.add("floor")
    evidence = {}
    for i in seen:
        value = observed[i]
        if epochs[i] in evidence:
            check(evidence[epochs[i]] == value)
        evidence[epochs[i]] = value
    unknown = []
    for i in MIDDLE:
        if epochs[i] in evidence:
            if prices[i] + evidence[epochs[i]] > cap:
                answer.add("epoch")
        elif prices[i] + 300 > cap:
            unknown.append(i)
    if "floor" in answer or "epoch" in answer:
        answer.update(("epoch", "repair"))
        return answer, None
    retry = max(unknown, key=lambda i: (prices[i], i), default=None)
    return answer, retry


def evaluate(prices, f, phase):
    check(len(prices) == len(f) == 6 and all(0 <= x <= 300 for x in f))
    totals = [v + s for v, s in zip(prices, f, strict=True)]
    cap = totals[0]
    truth = totals[5] <= cap < max(totals[1:5])
    fixed = set()
    if totals[5] <= cap:
        if max(prices[1:5]) + f[5] > cap:
            fixed.add("current")
        if max(prices[i] + f[i - 1] for i in MIDDLE) > cap:
            fixed.add("lag")
        for arm, series in (
            ("unit_peak", prices),
            ("fee_peak", f),
            ("total_peak", totals),
        ):
            peak = max(MIDDLE, key=lambda j: (series[j], j))
            if totals[peak] > cap:
                fixed.add(arm)
    check(("total_peak" in fixed) == truth)
    epochs = tariff_ids(f)
    scans = {}
    for b in (1, 2):
        obs = {i: f[i] for i in records(phase, b)}
        chosen, query = sparse(prices, obs, epochs, phase, b)
        if query is not None and prices[query] + f[query] > cap:
            chosen.add("repair")
        scans[str(b)] = (chosen, query)
    return truth, totals[5] > cap, fixed, scans


def counters():
    return {
        "counts": dict.fromkeys(EVENTS, 0),
        "complete": {method: dict.fromkeys(OUTCOME, 0) for method in FIXED},
        "sparse": {
            s: {
                "asks": 0,
                "methods": {method: dict.fromkeys(OUTCOME, 0) for method in SPARSE},
            }
            for s in SCOPES
        },
    }


def update(group, truth, found):
    for method, counts in group.items():
        if method in found:
            counts["hit" if truth else "false"] += 1
        elif truth:
            counts["miss"] += 1


def extras(prices, f, phase, budget, chosen, query):
    """A token-free single query and unresolved cases after the tagged lookup."""
    seen = records(phase, budget)
    cap = prices[0] + f[0]
    if prices[-1] + f[-1] > cap:
        return False, False, False
    candidate = None
    if "floor" not in chosen:
        possible = [i for i in MIDDLE if i not in seen and prices[i] + 300 > cap]
        candidate = max(possible, key=lambda i: (prices[i], i), default=None)
    hit = "floor" in chosen or (
        candidate is not None and prices[candidate] + f[candidate] > cap
    )
    unresolved = False
    if query is not None and "repair" not in chosen:
        tags = tariff_ids(f)
        known = {tags[k] for k in (*seen, query)}
        unresolved = any(tags[i] not in known and prices[i] + 300 > cap for i in MIDDLE)
    return candidate is not None, hit, unresolved


def market(days):
    frames = []
    meta = []
    for day in days:
        row, table = load(day)
        frames.append(table)
        meta.append(row)
    store = select(meta)
    selected = [p.get(int(store), {}) for p in frames]
    del frames
    universe = sorted(set().union(*selected))
    counts = dict.fromkeys(COUNTS, 0)
    scores = {k: counters() for k in POLICIES}
    extra = {
        k: {
            s: dict.fromkeys(
                ("untagged_calls", "untagged_hit", "untagged_false", "unknown"), 0
            )
            for s in SCOPES
        }
        for k in RANDOM_FEES
    }
    for sku in universe:
        rows = [table.get(sku) for table in selected]
        raw = [r[0] if r else None for r in rows]
        tariffs = {k: fees(k, sku, raw) for k in POLICIES}
        for start in range(len(days) - 5):
            if not rows[start]:
                continue
            counts["registered"] += 1
            if not rows[start + 5]:
                counts["missing_last"] += 1
                continue
            interval = rows[start : start + 6]
            dates = [r[1] for r in interval if r]
            if dates != sorted(set(dates)):
                counts["clock"] += 1
                continue
            prices = raw[start : start + 6]
            is_gap = None in prices
            counts["gap" if is_gap else "complete"] += 1
            if not is_gap:
                counts["changing"] += int(len(set(prices)) > 1)
            for policy, s in scores.items():
                f = tariffs[policy][start : start + 6]
                c = s["counts"]
                if is_gap:
                    cap = prices[0] + f[0]
                    if prices[5] + f[5] > cap:
                        c["gap_over"] += 1
                    elif any(
                        prices[i] is not None and prices[i] + f[i] > cap for i in MIDDLE
                    ):
                        c["gap_witness"] += 1
                    else:
                        c["gap_unknown"] += 1
                    continue
                truth, over, fixed, scans = evaluate(prices, f, (int(sku) + start) % 4)
                c["target"] += int(truth)
                c["now_over"] += int(over)
                c["same_price"] += int(truth and prices[5] == prices[0])
                c["high_unchanged"] += int(truth and len(set(prices)) == 1)
                update(s["complete"], truth, fixed)
                for b, (found, query) in scans.items():
                    subset = s["sparse"][b]
                    subset["asks"] += int(query is not None)
                    update(subset["methods"], truth, found)
                    if policy in extra:
                        called, hit, wait = extras(
                            prices, f, (int(sku) + start) % 4, int(b), found, query
                        )
                        check(not (truth and "repair" not in found) or wait)
                        data = extra[policy][b]
                        data["untagged_calls"] += int(called)
                        data["untagged_hit"] += int(hit and truth)
                        data["untagged_false"] += int(hit and not truth)
                        data["unknown"] += int(wait)
    return {
        "store": store,
        "inputs": meta,
        "counts": counts,
        "scores": scores,
        "extra": extra,
    }


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    return {
        "plan": PIN,
        "range": [0, UNITS - 1],
        "classification": sha((ROOT / "optional/catch_renew_external.py").read_bytes()),
        "samples": {group: market(days) for group, days in DATES.items()},
    }


def values(row, names):
    check(
        set(row) == set(names) and all(type(v) is int and v >= 0 for v in row.values())
    )


def audit(policy, group, n):
    c = group["counts"]
    check(set(group) == {"counts", "complete", "sparse"})
    values(c, EVENTS)
    check(c["gap_witness"] + c["gap_over"] + c["gap_unknown"] == n["gap"])
    target = c["target"]
    within = n["complete"] - c["now_over"]
    check(c["high_unchanged"] <= c["same_price"] <= target <= within)
    check(c["high_unchanged"] <= n["complete"] - n["changing"])
    if policy not in RANDOM_FEES:
        check(not c["high_unchanged"])

    def verify_rows(rows, names):
        check(set(rows) == set(names))
        for name, r in rows.items():
            values(r, OUTCOME)
            check(r["hit"] + r["miss"] == target and r["false"] <= within - target)
            if name in SAFE:
                check(not r["false"])

    fixed = group["complete"]
    verify_rows(fixed, FIXED)
    check(fixed["total_peak"]["hit"] == target)
    if policy not in RANDOM_FEES:
        check(fixed["unit_peak"]["hit"] == target)
    if policy == "flat":
        check(fixed["current"] == fixed["lag"] == fixed["total_peak"])
    check(set(group["sparse"]) == set(SCOPES))
    previous = None
    for budget in SCOPES:
        s = group["sparse"][budget]
        check(set(s) == {"asks", "methods"} and type(s["asks"]) is int)
        rows = s["methods"]
        verify_rows(rows, SPARSE)
        h = {k: v["hit"] for k, v in rows.items()}
        check(
            not h["strict"] and h["direct"] <= h["floor"] <= h["epoch"] <= h["repair"]
        )
        check(h["repair"] - h["epoch"] <= s["asks"] <= within - h["epoch"])
        check(h["direct"] <= h["nearest"] <= h["separate"])
        check(h["direct"] <= h["carry"] <= h["separate"])
        check(rows["nearest"]["false"] <= rows["separate"]["false"])
        check(rows["carry"]["false"] <= rows["separate"]["false"])
        if policy == "flat":
            check(
                all(
                    rows[name] == fixed["total_peak"]
                    for name in ("nearest", "carry", "separate", "epoch", "repair")
                )
            )
        if previous:
            check(
                all(
                    previous[k]["hit"] <= h[k]
                    for k in ("direct", "floor", "epoch", "separate")
                )
            )
            check(previous["separate"]["false"] <= rows["separate"]["false"])
        previous = rows


def validate(doc):
    check(sha(PLAN.read_bytes()) == doc["plan"] == PIN)
    prior = PLAN.read_bytes().split("\n## 1차 이후".encode())[0]
    check(sha(prior) == FIRST_PIN)
    check(
        doc["classification"]
        == sha((ROOT / "optional/catch_renew_external.py").read_bytes())
    )
    check(
        set(doc) == {"plan", "classification", "range", "samples"}
        and doc["range"] == [0, UNITS - 1]
    )
    check(set(doc["samples"]) == set(DATES))
    seen = set()
    for name, batch in doc["samples"].items():
        check(set(batch) == {"store", "inputs", "counts", "scores", "extra"})
        records = batch["inputs"]
        check([r["day"] for r in records] == list(DATES[name]))
        for m in records:
            check(set(m) == {"day", "url", "rows", "duplicates", "usable", "sha256"})
            check(
                m["day"] not in e.DATES and m["url"] == e.SITE + m["day"] + ".jsonl.zst"
            )
            check(type(m["rows"]) is type(m["duplicates"]) is int)
            check(0 <= m["duplicates"] <= m["rows"])
            check(len(m["sha256"]) == 64 and m["sha256"] not in seen)
            seen.add(m["sha256"])
            check(
                all(
                    k.isdecimal() and type(v) is int and v >= 0
                    for k, v in m["usable"].items()
                )
            )
            check(sum(m["usable"].values()) + m["duplicates"] <= m["rows"])
        shop = batch["store"]
        check(select(records) == shop)
        n = batch["counts"]
        values(n, COUNTS)
        check(n["registered"] == sum(m["usable"].get(shop, 0) for m in records[:-5]))
        check(
            n["missing_last"] + n["clock"] + n["gap"] + n["complete"] == n["registered"]
        )
        check(n["changing"] <= n["complete"])
        check(set(batch["scores"]) == set(POLICIES))
        for policy, group in batch["scores"].items():
            audit(policy, group, n)
        check(set(batch["extra"]) == set(RANDOM_FEES))
        for k, totals in batch["extra"].items():
            group = batch["scores"][k]
            check(set(totals) == set(SCOPES))
            for b, data in totals.items():
                values(
                    data,
                    ("untagged_calls", "untagged_hit", "untagged_false", "unknown"),
                )
                sparse_group = group["sparse"][b]
                methods = sparse_group["methods"]
                floor = methods["floor"]["hit"]
                within = n["complete"] - group["counts"]["now_over"]
                check(not data["untagged_false"])
                check(sparse_group["asks"] <= data["untagged_calls"] <= within - floor)
                check(floor <= data["untagged_hit"] <= floor + data["untagged_calls"])
                check(data["untagged_hit"] <= group["counts"]["target"])
                check(
                    methods["repair"]["miss"]
                    <= data["unknown"]
                    <= within - methods["repair"]["hit"]
                )
    check(len(seen) == 27)
    original = json.loads(encode(doc))
    original["plan"] = FIRST_PIN
    for record in original["samples"].values():
        del record["scores"]["fast"], record["extra"]
    check(sha(encode(original)) == FIRST_RESULT)
    return doc


def verify():
    raw = OUT.read_bytes()
    doc = json.loads(raw)
    check(sha(raw) == RESULT and encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = verify()
    if cli.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for key, market_data in doc["samples"].items():
        pulse = market_data["scores"]["pulse"]
        scores = pulse["sparse"]["1"]["methods"]
        print(
            key,
            market_data["store"],
            market_data["counts"],
            pulse["counts"],
            {k: row["hit"] for k, row in scores.items()},
        )
