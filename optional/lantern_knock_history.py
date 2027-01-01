"""Replay seller-side change filters under per-product read limits."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import unique

from . import nativehistory as native
from . import shift_history as source

OUT = source.OUT.with_name("lantern-knock-history.json")
PLAN = source.PLAN.with_name("lantern-knock-history-plan.ko.md")
FOLLOW = PLAN.with_name("lantern-knock-history-follow-plan.ko.md")
PINS = {
    FOLLOW: "6db0bd636a423339af8ca0c9089165225235ef735c672eab634bddddd266dadb",
    PLAN: "84e99f17260cb80bc8f453a46d30d80b120055e4be6980af8d64dce912f1879c",
    native.OUT: "a714f0824992d486ce36e64abd40ddc02c19e0e785a7c88057a0425d511b9a07",
    source.OUT: "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6",
}
SIGNALS = ("row", "body", "dates_amount", "dates", "amount", "gap_amount")
PIN = "8dd6b65cf509bf403b2eae6bd9de8b9de213e3faa6fe7c9e8392a7088f07ab8c"


def require(ok):
    if not ok:
        raise ValueError("Unexpected change trace or summary")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    require(all(digest(path) == value for path, value in PINS.items()))
    return {p.name: v for p, v in PINS.items()}


class Capture(native.Capture):
    def __init__(self):
        super().__init__()
        self.times = {}

    def clear(self):
        super().clear()
        self.times.clear()

    def add(self, row):
        k = row["chainid"], row["storeid"], row["promotionid"]
        stamps = row.get("promotionupdatetime"), row.get("promotionupdatedate")
        self.times.setdefault(k, set()).add(stamps)
        super().add(row)


class Frame(NamedTuple):
    branches: set
    products: dict


def frame(day, offers, raw):
    lines = defaultdict(set)
    for k, offer in offers.items():
        if offer.start <= day < offer.end:
            times = frozenset(raw.times[k])
            for sku, amount in raw[k].items():
                lines[k[:2], sku].add((k[2], offer, amount, times))
    return Frame({k[:2] for k in offers}, dict(lines))


def load(folder, seller):
    files = json.loads(source.OUT.read_bytes())["sellers"][seller]["files"]
    data = {}
    for v in source.VERSIONS:
        name = f"{seller}-{v}.csv"
        capture = Capture()
        day, offers, audit = source.read(folder / name, capture)
        require(audit["sha256"] == files[name]["sha256"])
        data[day] = frame(day, offers, capture)
    require(len(data) == 13 and list(data) == sorted(data))
    return data


def project(lines):
    body = {(pid, offer, amount) for pid, offer, amount, _ in lines}
    local = {(o.start, o.end, a) for _, o, a in body}
    return (lines, body, local, {(s, e) for s, e, _ in local}, {a for _, _, a in local})


def trace(series, product):
    prior = project(series[0].products[product])
    require(len(prior[-1]) == 1)
    baseline = next(iter(prior[-1]))
    previous = prior[-1]
    lower = 0
    changed = [0] * len(SIGNALS)
    for i, page in enumerate(series[1:]):
        visible = page.products.get(product, set())
        current = project(visible)
        rates = current[-1]
        if len(rates) == 1 and min(rates) < baseline:
            lower |= 1 << i
        if previous != rates:
            changed[-1] |= 1 << i
        previous = rates
        if product[0] in page.branches:
            for j, (before, after) in enumerate(zip(prior, current, strict=True)):
                if before != after:
                    changed[j] |= 1 << i
            prior = current
    return (lower, *changed)


def cohort(series):
    patterns = Counter(
        trace(series, p)
        for p, lines in series[0].products.items()
        if len(project(lines)[-1]) == 1
    )
    return [[*key, n] for key, n in sorted(patterns.items())]


def play(lower, requests, budget):
    """Read current terms, even if an earlier change produced the request."""
    first = lower & -lower
    count = 0
    while requests and count < budget:
        tick = requests & -requests
        count += 1
        if tick & lower:
            return count, 1, int(tick == first), 0
        requests ^= tick
    return count, 0, 0, int(bool(requests & first))


def score(rows, width, column=None, fixed=0, lag=0, budget=2):
    counters = Counter(
        dict.fromkeys(("signals", "reads", "caught", "immediate", "blocked"), 0)
    )
    for row in rows:
        lower, n = row[0], row[-1]
        signals = row[column] if column is not None else fixed
        requests = (signals << lag) & ((1 << width) - 1)
        counters["signals"] += n * signals.bit_count() if column is not None else 0
        results = play(lower, requests, budget)
        for name, value in zip(
            ("reads", "caught", "immediate", "blocked"), results, strict=True
        ):
            counters[name] += n * value
    return dict(counters)


def evaluate(rows, width):
    require(type(rows) is list and rows)
    total = eligible = 0
    keys = set()
    for row in rows:
        require(type(row) is list and len(row) == len(SIGNALS) + 2)
        require(all(type(v) is int and 0 <= v < 2**width for v in row[:-1]))
        require(type(row[-1]) is int and 1 <= row[-1] <= 100000)
        key = tuple(row[:-1])
        require(key not in keys)
        keys.add(key)
        lower, raw, body, local, dates, amount, gap = key
        require(
            raw & body == body
            and body & local == local
            and local & (dates | amount) == dates | amount
        )
        starts = lower & ~(lower << 1)
        require(starts & gap == starts)
        require(not lower or (lower & -lower) & amount)
        total += row[-1]
        eligible += row[-1] if lower else 0

    def pair(i, j):
        return {
            "positions": [i, j],
            **score(rows, width, fixed=(1 << (i - 1)) | (1 << (j - 1))),
        }

    pairs = [pair(*positions) for positions in combinations(range(1, width + 1), 2)]
    signals = {}
    for column, name in enumerate(SIGNALS, 1):
        signals[name] = {
            "all": score(rows, width, column, budget=width),
            "two": score(rows, width, column),
            "next": score(rows, width, column, lag=1),
        }
    require(signals["amount"]["all"]["immediate"] == eligible)
    return {
        "registered": total,
        "opportunities": eligible,
        "every": score(rows, width, fixed=(1 << width) - 1, budget=width),
        "regular": pair(width // 2, width),
        "best_ever": max(
            pairs, key=lambda x: (x["caught"], x["immediate"], -x["reads"])
        ),
        "best_first": max(
            pairs, key=lambda x: (x["immediate"], x["caught"], -x["reads"])
        ),
        "signals": signals,
    }


FILTERS = SIGNALS[:-1]
WINDOWS = ((0, 12), *((i, 6) for i in range(7)))


def repeat(series):
    """Count branches and products separately. Never carry a watch into a later window."""
    seen = {key: set() for key in ("registered", "eligible", *FILTERS)}
    before = {key: [0, 0, 0] for key in FILTERS}
    reads = Counter(dict.fromkeys(FILTERS, 0))
    for product, lines in series[0].products.items():
        if len(project(lines)[-1]) != 1:
            continue
        seen["registered"].add(product)
        lower, *signals = trace(series, product)
        if lower:
            seen["eligible"].add(product)
        for key, requests in zip(FILTERS, signals[:-1], strict=True):
            n, hit, _, _ = play(lower, requests, 2)
            reads[key] += n
            if hit:
                seen[key].add(product)
            if lower:
                earlier = (requests & ((lower & -lower) - 1)).bit_count()
                before[key][min(earlier, 2)] += 1

    def count(group):
        return [len(group), len({sku for _, sku in group}), len({b for b, _ in group})]

    eligible = seen["eligible"]
    local = seen["dates_amount"]
    return {
        "registered": count(seen["registered"]),
        "eligible": count(eligible),
        "by_filter": {
            key: {
                "reads": reads[key],
                "earlier": before[key],
                "caught": count(seen[key]),
                "missed": count(eligible - seen[key]),
                "local_gain": count(local - seen[key]),
                "local_loss": count(seen[key] - local),
            }
            for key in FILTERS
        },
    }


def check_windows(windows, cohorts, prior):
    require(set(windows) == set(source.SELLERS))
    for seller, cells in windows.items():
        require(set(cells) == {f"{i}+{w}" for i, w in WINDOWS})
        for i, w in WINDOWS:
            row = cells[f"{i}+{w}"]
            require(set(row) == {"registered", "eligible", "by_filter"})
            require(set(row["by_filter"]) == set(FILTERS))
            n = row["registered"][0]
            m = row["eligible"][0]
            require(0 <= m <= n <= 100000)
            require(
                all(
                    a <= b
                    for a, b in zip(row["eligible"], row["registered"], strict=True)
                )
            )
            require(i + w < len(prior[seller]["dates"]))
            scores = None
            if i + w == 12:
                scores = cohorts[str(i)][seller]["scores"]
                require((n, m) == (scores["registered"], scores["opportunities"]))
            groups = [row["registered"], row["eligible"]]
            local = row["by_filter"]["dates_amount"]["caught"][0]
            for key, entry in row["by_filter"].items():
                require(
                    set(entry)
                    == {
                        "reads",
                        "earlier",
                        "caught",
                        "missed",
                        "local_gain",
                        "local_loss",
                    }
                )
                require(type(entry["reads"]) is int and 0 <= entry["reads"] <= 2 * n)
                times = entry["earlier"]
                require(
                    len(times) == 3
                    and all(type(x) is int and x >= 0 for x in times)
                    and sum(times) == m
                )
                caught = entry["caught"][0]
                missed = entry["missed"][0]
                require(caught + missed == m and times[2] <= missed)
                # Every first low changes the product's amount set. All
                # supersets of that filter must also notice that transition.
                if key != "dates":
                    require(times[2] == missed)
                require(entry["reads"] >= caught + 2 * times[2])
                for yes, no, eligible in zip(
                    entry["caught"], entry["missed"], row["eligible"], strict=True
                ):
                    require(max(yes, no) <= eligible <= yes + no)
                gain, loss = entry["local_gain"][0], entry["local_loss"][0]
                require(
                    caught + gain - loss == local and gain <= missed and loss <= caught
                )
                if key == "dates_amount":
                    require(gain == loss == 0)
                if scores:
                    target = scores["signals"][key]["two"]
                    require(
                        (entry["reads"], caught) == (target["reads"], target["caught"])
                    )
                groups.extend(
                    entry[k] for k in ("caught", "missed", "local_gain", "local_loss")
                )
            for group in groups:
                require(
                    len(group) == 3 and all(type(x) is int and x >= 0 for x in group)
                )
                a, b, c = group
                require(max(b, c) <= a <= b * c and a <= n)


def report(traces, windows):
    prior = json.loads(native.OUT.read_bytes())["sellers"]
    require(set(traces) == set(source.SELLERS))
    result = {
        "inputs": inputs(),
        "columns": ["lower", *SIGNALS, "count"],
        "cohorts": {},
    }
    for offset in (0, 6):
        key = str(offset)
        weighted = Counter()
        data = {}
        for seller in source.SELLERS:
            require(set(traces[seller]) == {"0", "6"})
            rows = traces[seller][key]
            scores = evaluate(rows, 12 - offset)
            old = prior[seller]
            if not offset:
                require(scores["registered"] == old["registered"]["registered"])
                require(scores["opportunities"] == old["registered"]["ever_lower"])
            for row in rows:
                weighted[tuple(row[:-1])] += row[-1]
            data[seller] = {
                "dates": old["dates"][offset:],
                "rows": rows,
                "scores": scores,
            }
        combined = [[*p, n] for p, n in sorted(weighted.items())]
        data["all"] = evaluate(combined, 12 - offset)
        result["cohorts"][key] = data
    check_windows(windows, result["cohorts"], prior)
    result["windows"] = windows
    return result


def replay(folder):
    inputs()
    traces = {}
    windows = {}
    prior = json.loads(native.OUT.read_bytes())["sellers"]
    for seller in source.SELLERS:
        data = load(folder, seller)
        require(list(map(str, data)) == prior[seller]["dates"])
        frames = list(data.values())
        traces[seller] = {str(i): cohort(frames[i:]) for i in (0, 6)}
        windows[seller] = {
            f"{i}+{w}": repeat(frames[i : i + w + 1]) for i, w in WINDOWS
        }
        del frames, data
    return report(traces, windows)


def verify(data):
    traces = {
        seller: {k: v[seller]["rows"] for k, v in data["cohorts"].items()}
        for seller in source.SELLERS
    }
    require(
        json.dumps(report(traces, data["windows"]), sort_keys=True)
        == json.dumps(data, sort_keys=True)
    )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    require(digest(OUT) == PIN)
    data = verify(json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    if args.replay:
        require(replay(args.replay) == data)
    print(
        "Lantern Knock history verified", data["cohorts"]["0"]["all"]["opportunities"]
    )


if __name__ == "__main__":
    main()
