"""Anonymous costs and endpoint recovery after several missed public promotion editions."""

import argparse
import json
import zlib
from collections import Counter
from datetime import date
from functools import partial
from pathlib import Path

from . import lantern_folio_scale as scale

OUT = scale.OUT.with_name("lantern-catchup-history.json")
PLAN = scale.PLAN.with_name("lantern-catchup-history-plan.ko.md")
EXT = PLAN.with_name("lantern-catchup-history-extra-plan.ko.md")
PIN = "d6ce123a2d063ad9291ef3d460fdb1d50c54ee147933c06211a3a98a78d2236f"
FIELDS = ("added", "lower", "higher", "removed")
EXTRA = ("pages", "rows", "body", "compressed", "exact", "wrong", "stale")
METRICS = FIELDS + EXTRA
BUDGETS = ("one", "two", "all")
POLICIES = (
    "full",
    "latest",
    "forward",
    "backward",
    "net",
    "two",
    "three",
    "five",
    "recent",
    "fallback",
    "archived",
    "powers",
)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent catch-up history")


def differences(old, new):
    return {k: new.get(k) for k in old.keys() | new.keys() if old.get(k) != new.get(k)}


def classes(old, new):
    results = {name: set() for name in FIELDS}
    for key, amount in differences(old, new).items():
        if key not in old:
            name = "added"
        elif amount is None:
            name = "removed"
        elif amount < old[key]:
            name = "lower"
        else:
            name = "higher"
        results[name].add(key)
    return results


def pages(data, age=None):
    order = sorted(data, key=None if age is None else lambda k: (-age[k], k))
    for i in range(0, max(len(order), 1), scale.PAGE):
        row = [(k, data[k]) for k in order[i : i + scale.PAGE]]
        body = scale.canonical(row)[:-1]
        yield row, len(body), len(zlib.compress(body, 6))


def combine(chain):
    latest = {}
    age = {}
    for i, change in enumerate(chain):
        latest.update(change)
        age.update(dict.fromkeys(change, i))
    return latest, age


def simulate(old, new, labels, stream, *, full=False, reverse=False):
    require(stream)
    state = old.copy()
    touched = set()
    raw = zipped = rows = 0
    readings = []
    for i, (pairs, size, compressed) in enumerate(stream, 1):
        raw += size
        zipped += compressed
        rows += len(pairs)
        for code, amount in pairs:
            if reverse and code in touched:
                continue
            touched.add(code)
            if amount is None:
                state.pop(code, None)
            else:
                state[code] = amount
        if full and i == len(stream):
            for code in old.keys() - touched:
                state.pop(code, None)
        if i in (1, 2, len(stream)):
            found = [
                sum(state.get(k) == new.get(k) for k in labels[name]) for name in FIELDS
            ]
            missing = differences(state, new)
            stale = sum(k in state for k in missing)
            readings.append(
                [*found, i, rows, raw, zipped, int(not missing), len(missing), stale]
            )
    while len(readings) < 3:
        readings.append(readings[-1])
    return readings


def compare(history, start, end, *, observe=None):
    require(
        0 <= start < end < len(history)
        and all(d is not None for d in history[start : end + 1])
    )
    old, new = history[start], history[end]
    labels = classes(old, new)
    ds = []
    for j in range(end - 1, -1, -1):
        if history[j] is None:
            break
        ds.append(differences(history[j], history[j + 1]))
    gap = end - start
    steps = [list(pages(d)) for d in ds[:gap]]
    chain, _ = combine(reversed(ds[:gap]))
    net = differences(old, new)
    current = list(pages(new))
    modes = {
        "full": current,
        "latest": steps[0],
        "forward": [p for d in reversed(steps) for p in d],
        "backward": [p for d in steps for p in d],
        "net": list(pages(net)),
    }
    for n, tag in ((2, "two"), (3, "three"), (5, "five")):
        joined, age = combine(reversed(ds[:n]))
        modes[tag] = list(pages(joined))
        if n == 3:
            modes["recent"] = list(pages(joined, age))
    power = 1 << (gap - 1).bit_length()
    modes["powers"] = list(pages(combine(reversed(ds[:power]))[0]))
    modes["archived"] = []
    for delta in reversed(range(0, gap, 3)):
        packet = list(pages(combine(reversed(ds[delta : delta + 3]))[0]))
        modes["archived"].extend(packet)
        if observe:
            observe("archived", end - delta, 3, packet)
    if observe:
        observe("full", end, 0, current)
        observe("powers", end, power, modes["powers"])
        observe(
            "fallback",
            end,
            3 if gap <= 3 else 0,
            modes["three" if gap <= 3 else "full"],
        )
        observe("net", end, gap, modes["net"])
        for delta, packet in enumerate(steps):
            observe("forward", end - delta, 1, packet)
    scores = {
        tag: simulate(
            old, new, labels, stream, full=tag == "full", reverse=tag == "backward"
        )
        for tag, stream in modes.items()
    }
    scores["fallback"] = scores["three" if gap <= 3 else "full"]
    counts = {
        "branches": 1,
        **{k: len(v) for k, v in labels.items()},
        "restored": sum(k in old for k in chain.keys() - net.keys()),
        "transient": sum(k not in old for k in chain.keys() - net.keys()),
        "updated_again": sum(map(len, ds[:gap])) - len(chain),
        "lower_branches": int(bool(labels["lower"])),
        "through_lower": sum(
            all(code in sample for sample in history[start : end + 1])
            for code in labels["lower"]
        ),
        "overflow": int(len(modes["three"]) > 1),
    }
    return counts, scores, labels["lower"]


def add(total, mode):
    for name, matrix in mode.items():
        if name not in total:
            total[name] = [[0] * len(METRICS) for _ in BUDGETS]
        for a, b in zip(total[name], matrix, strict=True):
            for i, x in enumerate(b):
                a[i] += x


def timeline(panels, days, *, shared=False):
    require(len(panels) == len(days))
    output = []
    reuse = {}
    reduced = {str(g): set() for g in range(1, len(days))}
    for start in range(len(panels) - 1):
        for end in range(start + 1, len(panels)):
            counts = Counter()
            total = {}
            lower = set()

            def cache(store, tag, head, width, batch):
                key = (store, head, width)
                metrics = (
                    len(batch),
                    sum(x for _, x, _ in batch),
                    sum(z for _, _, z in batch),
                )
                seen = reuse.setdefault(tag, {})
                require(seen.setdefault(key, metrics) == metrics)

            for store in panels[start]:
                history = [panel.get(store) for panel in panels]
                if history[end] is None:
                    counts["absent"] += 1
                    continue
                if any(section is None for section in history[start : end + 1]):
                    counts["gap"] += 1
                    continue
                stats, scores, drops = compare(
                    history,
                    start,
                    end,
                    observe=partial(cache, store) if shared else None,
                )
                counts.update(stats)
                add(total, scores)
                lower.update(drops)
                reduced[str(end - start)].update((store, k) for k in drops)
            counts["lower_codes"] = len(lower)
            output.append(
                {
                    "start": start,
                    "end": end,
                    "days": (days[end] - days[start]).days,
                    "totals": dict(counts),
                    "methods": total,
                }
            )
    if not shared:
        return output
    return {
        "windows": output,
        "distinct": {
            k: [len(pairs), len({code for _, code in pairs})]
            for k, pairs in reduced.items()
        },
        "origin": {
            tag: [len(group), *(sum(dim) for dim in zip(*group.values(), strict=True))]
            for tag, group in reuse.items()
        },
    }


def reconstruct(folder):
    proven = scale.verify()["source"]
    raw = {}
    for seller, section in proven.items():
        editions = section["files"]
        series = []
        dates = []
        for f in editions:
            version = f["version"]
            info, panel = scale.parse(folder / f"{seller}-{version}.csv")
            require(info == {k: v for k, v in f.items() if k != "version"})
            series.append(
                {s: {k: v[0] for k, v in items.items()} for s, items in panel.items()}
            )
            dates.append(date.fromisoformat(info["day"]))
        raw[seller] = timeline(series, dates, shared=True)
    return raw


def check(matrix, counts, *, exact):
    require(type(matrix) is list and len(matrix) == 3)
    prev = None
    for cap, values in zip((1, 2, None), matrix, strict=True):
        require(type(values) is list and len(values) == len(METRICS))
        row = dict(zip(METRICS, values, strict=True))
        require(all(type(x) is int and x >= 0 for x in values))
        require(all(row[k] <= counts[k] for k in FIELDS))
        require(row["exact"] <= counts["branches"] <= row["pages"])
        require(
            row["stale"] <= row["wrong"]
            and row["wrong"] >= counts["branches"] - row["exact"]
        )
        require(
            row["rows"] <= row["pages"] * scale.PAGE and row["body"] >= 2 * row["pages"]
        )
        require(
            row["compressed"] > 0
            and (not cap or row["pages"] <= cap * counts["branches"])
        )
        if prev:
            require(
                all(prev[k] <= row[k] for k in ("pages", "rows", "body", "compressed"))
            )
            if prev["pages"] == row["pages"]:
                require(prev == row)
        prev = row
    if exact:
        require(row["wrong"] == 0 and row["exact"] == counts["branches"])
        require(all(row[k] == counts[k] for k in FIELDS))


def analyze(panel, meta):
    rows = panel["windows"]
    days = [date.fromisoformat(f["day"]) for f in meta["files"]]
    pairs = [(a, b) for a in range(len(days)) for b in range(a + 1, len(days))]
    by_step = {}
    for (a, b), obs in zip(pairs, rows, strict=True):
        gap = b - a
        require(
            (a, b, (days[b] - days[a]).days) == (obs["start"], obs["end"], obs["days"])
        )
        c = obs["totals"]
        scores = obs["methods"]
        require(all(type(v) is int and v >= 0 for v in c.values()))
        require(
            0 < c["branches"]
            and c["branches"] + c.get("gap", 0) + c.get("absent", 0)
            == len(meta["days"][a]["counts"])
        )
        require(
            c["through_lower"] <= c["lower"]
            and c["lower_codes"] <= c["lower"]
            and c["lower_branches"] <= min(c["branches"], c["lower"])
        )
        require(set(scores) == set(POLICIES))
        bounded = {"latest": 1, "two": 2, "three": 3, "recent": 3, "five": 5}
        for tag, matrix in scores.items():
            check(matrix, c, exact=gap <= bounded.get(tag, gap))
        require(scores["fallback"] == scores["three" if gap <= 3 else "full"])
        require(scores["forward"][-1] == scores["backward"][-1])
        require(scores["net"][-1][5] == sum(c[k] for k in FIELDS))
        require(
            scores["forward"][-1][5]
            == scores["net"][-1][5]
            + c["updated_again"]
            + c["restored"]
            + c["transient"]
        )
        if gap == 1:
            require(scores["latest"] == scores["net"] == scores["forward"])
        for bucket in [str(gap), "all"] + (
            ["daily", f"daily{gap}"] if obs["days"] == gap else []
        ):
            group = by_step.setdefault(bucket, {"totals": Counter(), "methods": {}})
            group["totals"].update(c)
            group["totals"]["pairs"] += 1
            add(group["methods"], scores)
    require(
        set(panel["origin"])
        == {"full", "forward", "net", "archived", "powers", "fallback"}
    )
    for tag, (n, p, b, z) in panel["origin"].items():
        totals = by_step["all"]["methods"][tag][-1]
        require(0 < n <= p <= totals[4] and 0 < b <= totals[6] and 0 < z <= totals[7])
        if tag == "net":
            require([p, b, z] == [totals[j] for j in (4, 6, 7)])
    require(set(panel["distinct"]) == {str(i) for i in range(1, len(days))})
    for key, (pairs, codes) in panel["distinct"].items():
        require(0 <= codes <= pairs <= by_step[key]["totals"]["lower"])
    return by_step


def package(raw):
    original = scale.verify()["source"]
    require(set(raw) == set(original))
    return {
        "plan_sha256": scale.digest(PLAN),
        "posthoc_sha256": scale.digest(EXT),
        "source_sha256": scale.PIN,
        "metrics": METRICS,
        "budgets": BUDGETS,
        "series": raw,
        "totals": {k: analyze(v, original[k]) for k, v in raw.items()},
    }


def verify():
    require(scale.digest(OUT) == PIN)
    raw = OUT.read_bytes()
    doc = json.loads(raw)
    require(raw == scale.canonical(package(doc["series"])))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(
            scale.canonical(package(reconstruct(args.replay))) == scale.canonical(doc)
        )
    for seller, groups in doc["totals"].items():
        cohort = groups["3"]
        total = cohort["totals"]
        pairs, codes = doc["series"][seller]["distinct"]["3"]
        print(
            seller,
            "g=3",
            f"branch_windows={total['branches']}",
            f"lower_observations={total['lower']}",
            f"distinct_lower_branch_codes={pairs}",
            f"distinct_lower_codes={codes}",
        )
        for policy in ("full", "latest", "forward", "three", "net"):
            score = cohort["methods"][policy][-1]
            print(
                f"  {policy} exact={score[8]} pages={score[4]} "
                f"compressed_body_bytes={score[7]}"
            )
