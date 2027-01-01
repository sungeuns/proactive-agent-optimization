"""Observed same-store price reentry without a tariff model. Local replay only."""

import argparse
import gzip
import json
from collections import Counter
from datetime import date
from itertools import combinations, pairwise

from . import catch_renew_gaps as g

check, encode, sha = g.check, g.encode, g.sha
PLAN = g.PLAN.with_name("catch-renew-natural-plan.ko.md")
OUT = g.OUT.with_name("catch-renew-natural.json")
FIRST_PIN = "c0e5612251f5bb56a64b3ed5f3e63e17561dcd3ff6b42c410938328be6396a8d"
FIRST_RESULT = "837781c5a3ef328bde6d673e18f85b9e7eb5d6be26bb7247bbed60003720af32"
PIN = "9d2385c0e113e0c6c2770081d1c0fa85064000dcba9a8c19ca1fc0aefe129204"
RESULT = "3ee988872fa1dc7f1bc9cb1bbf1e2a7c12ecb5f13d02ed3db2771afacdb8c6a1"
RATES = ("100", "105", "110", "120")
LABELS = ("all", *RATES)
MIDDLE = range(1, 5)
METHODS = ("undated", "dated", "one", "two", "all")
SUBSETS = tuple(
    tuple(sum(1 << b for b in x) for x in combinations(range(4), sz)) for sz in range(5)
)
CATEGORIES = ("same", "cheaper", "dearer", "tiny", "moderate", "large")
GROUPS = {
    "train": ("interleaved", range(7)),
    "crossing": ("interleaved", range(7, 12)),
    "test": ("interleaved", range(12, 16)),
    "interleaved": ("interleaved", range(16)),
    "later": ("later", range(1)),
}


def limits(prices):
    """Closed lower and open upper endpoint in integer cents. Gaps give a subset."""
    lo = max(prices[0], prices[-1])
    hi = max((v for v in prices[1:-1] if v is not None), default=0)
    return lo, max(lo, hi)


def mask_at(prices, cap):
    return sum(
        1 << (i - 1) for i in MIDDLE if prices[i] is not None and prices[i] > cap
    )


def widths(prices):
    """Partition all applicable integer budgets by locations of direct evidence."""
    lower, top = limits(prices)
    if top > lower:
        for higher in sorted({p for p in prices[1:-1] if p is not None and p > lower}):
            yield mask_at(prices, lower), higher - lower
            lower = higher


def records(prices):
    """Keep the latest of equal peaks. Costs and history gaps are not encoded here."""
    threshold = prices[-1]
    result = []
    for i in reversed(MIDDLE):
        value = prices[i]
        if value is not None and value > threshold:
            result.append((i, value))
            threshold = value
    return result


def offers(points, start):
    """Highest supported price after enrollment, or zero when no evidence exists."""
    latest = points[-1] if points else (0, 0)
    accepted = [price for t, price in points if t > start]
    return {
        "undated": latest[1],
        "dated": latest[1] if latest[0] > start else 0,
        "one": accepted[0] if accepted else 0,
        "two": accepted[min(1, len(accepted) - 1)] if accepted else 0,
        "all": accepted[-1] if accepted else 0,
    }


def share_init():
    return {
        "rows": [0] * 5,
        "arms": {
            mode: {m: {"hit": 0, "false": 0, "miss": 0} for m in METHODS}
            for mode in ("all", "100")
        },
    }


def share_update(group, p, count):
    points = records(p)
    group["rows"][len(points)] += count
    if not points:
        return
    for start in range(4):
        low = max(p[start], p[-1])
        target = max(0, max(p[start + 1 : -1]) - low)
        within = p[start] >= p[-1]
        found = offers(points, start)
        check(max(0, found["all"] - low) == target)
        for method, high in found.items():
            actual = max(0, high - low)
            for label, goal, predicted in (
                ("all", target, actual),
                ("100", int(within and target > 0), int(within and actual > 0)),
            ):
                row = group["arms"][label][method]
                row["hit"] += count * min(goal, predicted)
                row["false"] += count * max(0, predicted - goal)
                row["miss"] += count * max(0, goal - predicted)


def evidence():
    return {
        "windows": 0,
        "units": 0,
        "categories": dict.fromkeys(CATEGORIES, 0),
        "gap_known": 0,
        "gap_units": 0,
    }


def add(row, p, count, width):
    if width < 1:
        return
    a, b = p[0], p[-1]
    row["windows"] += count
    row["units"] += count * width
    row["categories"]["same" if a == b else "cheaper" if b < a else "dearer"] += count
    high = max(p[1:-1])
    row["categories"][
        "tiny"
        if high * 100 <= a * 105
        else "moderate"
        if high * 100 <= a * 120
        else "large"
    ] += count


def batch(by_date):
    totals = dict.fromkeys(
        ("registered", "missing_last", "clock", "complete", "gap"), 0
    )
    roll = share_init()
    observed = {name: evidence() for name in LABELS}
    for name in RATES:
        observed[name].update(
            {"outside": 0, "down": 0, "gap_outside": 0, "gap_unknown": 0}
        )
    hist = {name: {} for name in LABELS}
    curve = {"complete": Counter(), "gap": Counter()}
    for day, (counts, seq) in by_date:
        weekday = str(date.fromisoformat(day).weekday())
        for h in hist.values():
            h.setdefault(weekday, [0] * 16)
        for k in totals:
            totals[k] += counts[k]
        for p, n in seq.items():
            lower, top = limits(p)
            gap = None in p
            if top > lower:
                x = curve["gap" if gap else "complete"]
                x[lower] += n
                x[top] -= n
            if gap:
                for name, row in observed.items():
                    if name == "all":
                        if top > lower:
                            row["gap_known"] += n
                            row["gap_units"] += n * (top - lower)
                    else:
                        budget = p[0] * int(name) // 100
                        if p[5] > budget:
                            row["gap_outside"] += n
                        elif budget < top:
                            row["gap_known"] += n
                            row["gap_units"] += n
                        else:
                            row["gap_unknown"] += n
                continue
            share_update(roll, p, n)
            add(observed["all"], p, n, top - lower)
            for mask, span in widths(p):
                hist["all"][weekday][mask] += n * span
            for name in RATES:
                budget = p[0] * int(name) // 100
                row = observed[name]
                if p[5] > budget:
                    row["outside"] += n
                    continue
                if p[5] < p[0]:
                    row["down"] += n
                if budget < top:
                    add(row, p, n, 1)
                    hist[name][weekday][mask_at(p, budget)] += n
    return {
        "counts": totals,
        "observed": observed,
        "deltas": {
            k: [[c, n] for c, n in sorted(v.items()) if n] for k, v in curve.items()
        },
        "shared": roll,
        "masks": hist,
    }


def hits(hist, keep):
    return sum(w for m, w in enumerate(hist) if m & keep)


def pool(hist):
    return [sum(x) for x in zip(*hist.values(), strict=True)]


def train(hist):
    def choose(counts):
        return [
            max(options, key=lambda mask: hits(counts, mask)) for options in SUBSETS
        ]

    return {
        "fixed": choose(pool(hist)),
        "weekday": {d: choose(h) for d, h in hist.items()},
    }


def compare(hist, learned):
    overall = pool(hist)
    fixed = learned["fixed"]
    observed = [hits(overall, mask) for mask in range(16)]
    rows = []
    for size, options in enumerate(SUBSETS):
        absent = 4 - size
        runs = [((1 << absent) - 1) << start for start in range(size + 1)]
        rows.append(
            {
                "minimum": min(observed[m] for m in options),
                "maximum": max(observed[m] for m in options),
                "sum": sum(observed[m] for m in options),
                "positions": len(options),
                "arbitrary": sum(
                    n for m, n in enumerate(overall) if m.bit_count() > absent
                ),
                "consecutive": sum(
                    n
                    for m, n in enumerate(overall)
                    if all(m & (15 ^ run) for run in runs)
                ),
                "fixed": observed[fixed[size]],
                "weekday": sum(
                    hits(row, learned["weekday"].get(day, fixed)[size])
                    for day, row in hist.items()
                ),
            }
        )
    return {"retained": rows, "subsets": observed}


def windows(tables, start):
    part = tables[start : start + 6]
    seq = Counter()
    counts = Counter(registered=len(part[0]))
    for sku in part[0]:
        rows = [t.get(sku) for t in part]
        if rows[-1] is None:
            counts["missing_last"] += 1
            continue
        stamps = [r[1] for r in rows if r]
        if any(a >= b for a, b in pairwise(stamps)):
            counts["clock"] += 1
            continue
        p = tuple(r[0] if r else None for r in rows)
        counts["gap" if None in p else "complete"] += 1
        seq[p] += 1
    return counts, seq


def replay():
    previous = g.verify()
    check(sha(PLAN.read_bytes()) == PIN)
    samples, supplement = {}, {}
    for key, source in previous["samples"].items():
        tables = []
        for meta in source["inputs"]:
            m, full = g.load(meta["day"])
            check(m == meta)
            tables.append(full.get(int(source["store"]), {}))
        supplement[key] = shipping(tables)
        per_day = [
            (g.DATES[key][i], windows(tables, i)) for i in range(len(tables) - 5)
        ]
        for group, (period, indices) in GROUPS.items():
            if period == key:
                samples[group] = batch(per_day[i] for i in indices)
    learned = {name: train(h) for name, h in samples["train"]["masks"].items()}
    for row in samples.values():
        row["choice"] = {
            name: compare(h, learned[name]) for name, h in row["masks"].items()
        }
    return {
        "plan": PIN,
        "source": g.RESULT,
        "learned": learned,
        "samples": samples,
        "shipping": supplement,
    }


SHIPPERS = ("suffix", "dated", "scoped", "single")
SIZES = ("json", "packed", "json_gzip", "packed_gzip")


def scoped(p):
    """Keep one witness per eligible start. Published rows do not name the starts."""
    pairs = set()
    for s in range(4):
        if p[s] is None:
            continue
        high, t = max(
            ((p[i], i) for i in range(s + 1, 5) if p[i] is not None), default=(0, 0)
        )
        if high > max(p[s], p[5]):
            pairs.add((t, high))
    return sorted(pairs, reverse=True)


def pack(rows):
    out = bytearray()
    for row in rows:
        for n in row:
            check(type(n) is int and n >= 0)
            while n >= 128:
                out.append(128 | (n & 127))
                n >>= 7
            out.append(n)
    return bytes(out)


def unpack(blob):
    rows = []
    pair = []
    x = shift = 0
    for b in blob:
        x |= (b & 127) << shift
        if b >= 128:
            shift += 7
            continue
        check(not shift or b)
        pair.append(x)
        x = shift = 0
        if len(pair) == 2:
            check(0 < pair[1] < 16)
        if len(pair) >= 2 and len(pair) == 2 + pair[1].bit_count():
            check(min(pair) > 0)
            rows.append(pair)
            pair = []
    check(not shift and not pair)
    return rows


def size(frame):
    rows = []
    previous = 0
    for sku, points in sorted(frame.items()):
        check(sku > previous)
        bits = sum(1 << (4 - i) for i, _ in points)
        row = [sku - previous, bits, *[v for _, v in points]]
        check(
            [
                (i, v)
                for i, v in zip(
                    (i for i in reversed(MIDDLE) if bits & (1 << (4 - i))),
                    row[2:],
                    strict=True,
                )
            ]
            == points
        )
        rows.append(row)
        previous = sku
    raw = json.dumps(rows, separators=(",", ":")).encode()
    binary = pack(rows)
    check(unpack(binary) == json.loads(raw) == rows)
    sizes = {}
    for key, body in (("json", raw), ("packed", binary)):
        compressed = gzip.compress(body, compresslevel=9, mtime=0)
        check(gzip.decompress(compressed) == body)
        sizes[key] = len(body)
        sizes[key + "_gzip"] = len(compressed)
    return sizes


def ship_init():
    return {
        "returned": 0,
        "clock": 0,
        "starts": 0,
        "opportunities": 0,
        "units": 0,
        "methods": {
            m: {"items": 0, "rows": 0, "miss": 0, "units_missed": 0} for m in SHIPPERS
        },
    }


def grade(p, group, sku, frames):
    starts = [s for s in range(4) if p[s] is not None]
    group["starts"] += len(starts)
    all_rows = records(p)
    if not all_rows:
        check(not scoped(p))
        return
    needed = scoped(p)
    check(set(needed) <= set(all_rows))
    options = {
        "suffix": all_rows,
        "dated": all_rows[-1:],
        "scoped": needed,
        "single": needed[-1:],
    }
    for name, points in options.items():
        if points:
            frames[name][sku] = points
            group["methods"][name]["items"] += 1
            group["methods"][name]["rows"] += len(points)
    for start in starts:
        cap = p[start]
        lower = max(cap, p[5])
        actual = max((x for x in p[start + 1 : 5] if x is not None), default=0)
        span = max(0, actual - lower)
        target = int(span > 0 and cap == lower)
        group["opportunities"] += target
        group["units"] += span
        for name, points in options.items():
            high = max((v for i, v in points if i > start), default=0)
            check(high <= actual)
            row = group["methods"][name]
            row["miss"] += int(target and high <= cap)
            row["units_missed"] += span - max(0, high - lower)


def shipping(tables):
    keys = set().union(*tables)
    check(len({int(k) for k in keys}) == len(keys))
    groups = {"complete": ship_init(), "partial": ship_init()}
    plates = []
    for i in range(len(tables) - 5):
        frame = {m: {} for m in SHIPPERS}
        segment = tables[i : i + 6]
        for sku in segment[5]:
            rows = [t.get(sku) for t in segment]
            group = groups["partial" if None in rows else "complete"]
            group["returned"] += 1
            stamps = [x[1] for x in rows if x]
            if stamps != sorted(set(stamps)):
                group["clock"] += 1
                continue
            grade(tuple(x[0] if x else None for x in rows), group, int(sku), frame)
        plates.append({m: size(f) for m, f in frame.items()})
    return {"groups": groups, "plates": plates}


def at_cap(deltas, cap):
    """Exact window count at a caller-supplied absolute budget, in integer cents."""
    check(type(cap) is int and cap >= 0)
    return sum(delta for first, delta in deltas if first <= cap)


def area(deltas, count):
    level = total = prior = 0
    for first, change in deltas:
        check(type(first) is type(change) is int and first > prior and change)
        total += level * (first - prior)
        prior = first
        level += change
        check(0 <= level <= count)
    check(level == 0)
    return total


def audit_batch(data, schedule, group):
    n = data["counts"]
    check(n["registered"] == n["missing_last"] + n["clock"] + n["gap"] + n["complete"])
    obs = data["observed"]
    all_caps = obs["all"]
    check(area(data["deltas"]["complete"], all_caps["windows"]) == all_caps["units"])
    check(area(data["deltas"]["gap"], all_caps["gap_known"]) == all_caps["gap_units"])
    check(
        all_caps["windows"] - all_caps["categories"]["dearer"] == obs["100"]["windows"]
    )
    source, indices = GROUPS[group]
    weekdays = {str(date.fromisoformat(g.DATES[source][i]).weekday()) for i in indices}
    for name in LABELS:
        rec = obs[name]
        cat = rec["categories"]
        g.values(cat, CATEGORIES)
        count = rec["windows"]
        check(count == cat["same"] + cat["cheaper"] + cat["dearer"])
        check(count == cat["tiny"] + cat["moderate"] + cat["large"])
        check(0 <= count <= min(rec["units"], all_caps["windows"]) <= n["complete"])
        check(
            0
            <= rec["gap_known"]
            <= min(rec["gap_units"], all_caps["gap_known"])
            <= n["gap"]
        )
        if name != "all":
            check(count == rec["units"] and rec["gap_units"] == rec["gap_known"])
            check(
                rec["gap_known"] + rec["gap_outside"] + rec["gap_unknown"] == n["gap"]
            )
            check(0 <= rec["outside"] <= n["complete"] - count)
            check(
                cat["cheaper"]
                <= rec["down"]
                == obs["100"]["down"]
                <= n["complete"] - rec["outside"]
            )
        h = data["masks"][name]
        check(set(h) == weekdays)
        for values in h.values():
            check(len(values) == 16 and values[0] == 0)
            check(all(type(v) is int and v >= 0 for v in values))
        check(sum(pool(h)) == rec["units"])
        check(compare(h, schedule[name]) == data["choice"][name])
        for size, summary in enumerate(data["choice"][name]["retained"]):
            check(summary["arbitrary"] <= summary["consecutive"] <= rec["units"])
            check(
                summary["arbitrary"]
                <= summary["minimum"]
                <= summary["fixed"]
                <= summary["maximum"]
                <= rec["units"]
            )
            check(summary["arbitrary"] <= summary["weekday"] <= rec["units"])
            check(
                summary["sum"]
                == sum(
                    n * sum(bool(k & mask) for k in SUBSETS[size])
                    for mask, n in enumerate(pool(h))
                )
            )
    for low, high in pairwise(RATES):
        check(obs[low]["outside"] >= obs[high]["outside"])
        check(obs[low]["gap_outside"] >= obs[high]["gap_outside"])
    shared = data["shared"]
    check(sum(shared["rows"]) == n["complete"])
    for mode, arms in shared["arms"].items():
        truth = arms["all"]["hit"]
        check(truth >= obs[mode]["units"])
        for m, b in arms.items():
            g.values(b, ("hit", "miss", "false"))
            check(b["hit"] + b["miss"] == truth)
            check(not b["false"] or m == "undated")
        check(not arms["all"]["miss"] and not arms["undated"]["miss"])
        check(arms["one"]["miss"] >= arms["two"]["miss"])


def audit_shipping(s, base, original):
    n = base["counts"]
    for mode, group in s["groups"].items():
        good = group["returned"] - group["clock"]
        check(0 <= group["starts"] <= 4 * good)
        check(0 <= group["opportunities"] <= min(group["units"], group["starts"]))
        arms = group["methods"]
        check(set(arms) == set(SHIPPERS))
        for m, row in arms.items():
            g.values(row, ("items", "rows", "miss", "units_missed"))
            check(
                row["items"] <= min(good, row["rows"])
                and row["rows"] <= 4 * row["items"]
            )
            check(
                row["miss"] <= row["units_missed"] <= group["units"]
                and row["miss"] <= group["opportunities"]
            )
            if m in ("scoped", "suffix"):
                check(row["units_missed"] == 0)
            if m in ("single", "dated"):
                check(row["items"] == row["rows"])
        check(
            arms["single"]["items"]
            == arms["scoped"]["items"]
            <= arms["dated"]["items"]
            == arms["suffix"]["items"]
        )
        check(arms["scoped"]["rows"] <= arms["suffix"]["rows"])
        if mode == "complete":
            check(good == n["complete"] and group["starts"] == 4 * good)
            check(
                arms["suffix"]["rows"]
                == sum(i * v for i, v in enumerate(base["shared"]["rows"]))
            )
            check(arms["suffix"]["items"] == good - base["shared"]["rows"][0])
            for label, column, missed in (
                ("100", "opportunities", "miss"),
                ("all", "units", "units_missed"),
            ):
                truth = base["shared"]["arms"][label]
                check(
                    group[column] == truth["all"]["hit"]
                    and arms["dated"][missed] == truth["dated"]["miss"]
                )
        else:
            check(
                good >= n["gap"]
                and group["opportunities"] >= base["observed"]["100"]["gap_known"]
            )
    check(
        sum(b["returned"] for b in s["groups"].values())
        == sum(x["usable"].get(original["store"], 0) for x in original["inputs"][5:])
    )
    check(len(s["plates"]) == len(original["inputs"]) - 5)
    for plate in s["plates"]:
        check(set(plate) == set(SHIPPERS))
        for sizes in plate.values():
            g.values(sizes, SIZES)
            check(sizes["json"] >= 2 and sizes["packed_gzip"] >= 20)
    for method in SHIPPERS:
        rows = sum(b["methods"][method]["rows"] for b in s["groups"].values())
        items = sum(b["methods"][method]["items"] for b in s["groups"].values())
        check(sum(b[method]["packed"] for b in s["plates"]) >= rows + 2 * items)


def validate(doc):
    prior = g.verify()
    check(set(doc) == {"plan", "source", "learned", "samples", "shipping"})
    plan = PLAN.read_bytes()
    check(sha(plan) == doc["plan"] == PIN and doc["source"] == g.RESULT)
    check(sha(plan.split("\n## 1차 뒤".encode())[0]) == FIRST_PIN)
    samples = doc["samples"]
    check(set(samples) == set(GROUPS) and set(doc["shipping"]) == set(g.DATES))
    check(doc["learned"] == {k: train(samples["train"]["masks"][k]) for k in LABELS})
    for name, row in samples.items():
        audit_batch(row, doc["learned"], name)
    for key, source in prior["samples"].items():
        row = samples[key]
        check(all(source["counts"][k] == v for k, v in row["counts"].items()))
        baseline = source["scores"]["flat"]["counts"]
        same = row["observed"]["100"]
        check(
            same["windows"] == baseline["target"]
            and same["outside"] == baseline["now_over"]
        )
        check(same["categories"]["same"] == baseline["same_price"])
        check(
            same["gap_known"] == baseline["gap_witness"]
            and same["gap_unknown"] == baseline["gap_unknown"]
        )
        audit_shipping(doc["shipping"][key], row, source)
    full = samples["interleaved"]
    for k, v in full["counts"].items():
        check(v == sum(samples[t]["counts"][k] for t in ("train", "crossing", "test")))
    for mode in LABELS:
        check(
            pool(full["masks"][mode])
            == [
                sum(x)
                for x in zip(
                    *(
                        pool(samples[t]["masks"][mode])
                        for t in ("train", "crossing", "test")
                    ),
                    strict=True,
                )
            ]
        )
    first = {k: v for k, v in doc.items() if k != "shipping"}
    first["plan"] = FIRST_PIN
    check(sha(encode(first)) == FIRST_RESULT)
    check(sha(encode(doc)) == RESULT)
    return doc


def verify():
    raw = OUT.read_bytes()
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    cli.add_argument(
        "--cents", type=int, help="Count known windows at this AUD-cent cap"
    )
    args = cli.parse_args()
    stored = verify()
    if args.replay:
        check(encode(replay()) == encode(stored))
    for group in ("interleaved", "test", "later"):
        stats = stored["samples"][group]
        print(
            group,
            "complete",
            stats["counts"]["complete"],
            "rates",
            {mode: stats["observed"][mode]["windows"] for mode in LABELS},
        )
        if args.cents is not None:
            print(
                "cap",
                args.cents,
                {k: at_cap(v, args.cents) for k, v in stats["deltas"].items()},
            )
