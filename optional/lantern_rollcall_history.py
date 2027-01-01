"""Offline merchant list sizes and two-read policy replay on pinned public data."""

import argparse
import json
import zlib
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import lantern_chime_history as h

OUT = h.OUT.with_name("lantern-rollcall-history.json")
PLAN = h.PLAN.with_name("lantern-rollcall-history-plan.ko.md")
SHIFT_PIN = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
PIN = "0b7d453c1f9072ef1f19465d10137a39e23628ee9ca815c8d23e495bf139a9a2"
OVERHEAD = 256


def require(ok):
    if not ok:
        raise ValueError("Invalid Rollcall cost evidence")


def sizes(value):
    raw = json.dumps(
        value, separators=(",", ":"), ensure_ascii=False, sort_keys=True
    ).encode()
    return [len(raw), len(zlib.compress(raw, 6))]


class Capture(h.Capture):
    """The common reader mutates each source row after this callback."""

    def __init__(self):
        super().__init__()
        self.rows = {}

    def clear(self):
        self.rows.clear()
        super().clear()

    def add(self, row):
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k not in self:
            self.rows[k] = row.copy()
        super().add(row)


def sources():
    require(h.digest(h.archive.OUT) == SHIFT_PIN)
    files = h.archive.verify(json.loads(h.archive.OUT.read_bytes()))["sellers"][
        "citymarketshops"
    ]["files"]
    return {
        "oct": {r[0]: r[2] for r in h.verify()["files"]},
        "dec": {
            v: files[f"citymarketshops-{v}.csv"]["sha256"] for v in h.archive.VERSIONS
        },
    }


def panel(folder, name, manifest):
    watched = defaultdict(dict)
    files = []
    rows = defaultdict(list)
    body = defaultdict(list)
    shard = defaultdict(list)
    for version, fingerprint in manifest.items():
        path = folder / f"citymarketshops-{version}.csv"
        require(0 < path.stat().st_size <= 96_000_000)
        units = Capture()
        d, offers, rec = h.archive.read(path, units)
        require(rec["sha256"] == fingerprint)
        stores = defaultdict(list)
        for k in sorted(offers):
            stores[k[:2]].append(k[2])
        files.append(
            [
                version,
                str(d),
                rec["bytes"],
                len(stores),
                len(offers),
                sizes(list(stores)),
                sizes([[*s, ids] for s, ids in stores.items()]),
            ]
        )
        # The cutoff for October is known from the earlier calendar study.
        before = d < date(2026, 10, 5) if name == "oct" else version == 749
        if before:
            for k, offer in offers.items():
                eligible = (
                    d < offer.start if name == "oct" else offer.start <= d < offer.end
                )
                if eligible:
                    for sku, price in units[k].items():
                        if name == "oct":
                            require(offer.start == date(2026, 10, 5))
                        watched[k].setdefault(sku, price)
        # Retain one pre-window snapshot for the lagged directory.
        if before and version != (682 if name == "oct" else 749):
            continue
        for s in {k[:2] for k in watched}:
            shard[s].append(sizes(stores.get(s, []))[1])
        for k, items in watched.items():
            o = offers.get(k)
            body[k].append(sizes(units.rows[k])[1] if o else 0)
            for sku, price in items.items():
                live = (
                    o is not None
                    and o.start <= d < o.end
                    and units[k].get(sku) == price
                )
                rows[k, sku].append(
                    "3" if live else "2" if o else "1" if k[:2] in stores else "0"
                )
    ranks = {s: i for i, s in enumerate(sorted(shard))}
    # One equivalence class per set of coalescible detail checks and outcomes.
    groups = Counter()
    for k, items in watched.items():
        traces = Counter("".join(rows[k, sku]) for sku in items)
        groups[ranks[k[:2]], tuple(body[k]), tuple(sorted(traces.items()))] += 1
    return {
        "files": files,
        "shards": [shard[s] for s in ranks],
        "groups": [
            [fold, list(b), list(map(list, t)), n]
            for (fold, b, t), n in sorted(groups.items())
        ],
    }


def reconstruct(root):
    source = sources()
    return {
        "plan": h.digest(PLAN),
        "oct": panel(root / "chime-history", "oct", source["oct"]),
        "dec": panel(root / "shift-history", "dec", source["dec"]),
    }


def play(days, trace, late, mode, wait=0, limit=2):
    """Index 0 precedes eligibility. Lists reveal presence only, never a price."""
    require(
        mode
        in {
            "direct",
            "branch",
            "id",
            "retry_id",
            "shard",
            "retry_shard",
            "id_lag",
            "id_loss",
            "branch_lag",
            "branch_loss",
        }
    )
    require(len(days) == len(trace) >= 2 and set(trace) <= set("0123"))
    checks = []
    reads = []
    for t in range(1, len(days)):
        if days[t] < days[1] + late or (checks and days[t] < days[checks[0]] + wait):
            continue
        if mode != "direct" and (not mode.startswith("retry_") or checks):
            i = t - int(mode.endswith("_lag"))
            failed = mode.endswith("_loss") and len(reads) % 2 == 1
            reads.append((t, None if failed else i))
            if not failed and trace[i] < ("1" if mode.startswith("branch") else "2"):
                continue
        checks.append(t)
        if trace[t] == "3":
            return reads, checks, t
        if len(checks) == limit:
            break
    return reads, checks, None


def costs(events, total):
    """Count network transfers with and without identical-read coalescing.

    Each event is (interested subscriptions, compressed body length) -> copies.
    For subsets, use the hypergeometric probability of at least one requester.
    """
    result = {}
    for name in ("separate", "shared", 1, 8, 64):
        if isinstance(name, int) and name > total:
            continue
        calls = volume = 0
        for (active, size), count in sorted(events.items()):
            require(0 < active <= total and size >= 0)
            if name == "separate":
                weight = active
            elif name == "shared":
                weight = 1
            else:
                absent = 1
                for i in range(min(name, total - active + 1)):
                    absent *= (total - active - i) / (total - i)
                weight = 1 - absent
            calls += weight * count
            volume += weight * count * (OVERHEAD + size)
        result[str(name)] = [round(calls, 3), round(volume, 3)]
    return result


def score(days, files, shards, groups, late, mode, wait=0, limit=2):
    totals = Counter()
    details = Counter()
    lists = Counter()
    column = 5 if mode.startswith("branch") else 6
    for branch, body, traces, n in groups:
        demand = Counter()
        for trace, m in traces:
            reads, checks, hit = play(days, trace, late, mode, wait, limit)
            ref = play(days, trace, late, "direct")[2]
            first = next(
                (
                    i
                    for i in range(1, len(days))
                    if days[i] >= days[1] + late and trace[i] == "3"
                ),
                None,
            )
            totals["enrolled"] += n * m
            totals["available"] += n * m * (first is not None)
            totals["found"] += n * m * (hit is not None)
            totals["first"] += n * m * (hit is not None and hit == first)
            totals["gained"] += n * m * (hit is not None and ref is None)
            totals["lost"] += n * m * (hit is None and ref is not None)
            for t in checks:
                demand[t] += m
            for t, i in reads:
                scope = branch if mode.endswith("shard") else None
                lists[scope, t, i] += n * m
        for t, active in demand.items():
            details[active, body[t]] += n
    signals = Counter()
    for (branch, _, i), active in lists.items():
        if i is None:
            size = 0
        elif branch is None:
            size = files[i][column][1]
        else:
            size = shards[branch][i]
        signals[active, size] += 1
    totals["detail_calls"] = sum(active * n for (active, _), n in details.items())
    totals["list_calls"] = sum(lists.values())
    totals["shared_detail_calls"] = sum(details.values())
    totals["shared_list_calls"] = len(lists)
    return dict(totals) | {"cost": costs(details + signals, totals["enrolled"])}


def inputs(panel, versions, start):
    files = panel["files"]
    require([f[0] for f in files] == list(versions))
    days = [h.num(date.fromisoformat(f[1])) for f in files]
    require(days == sorted(days))
    files = files[start:]
    days = days[start:]
    shards = panel["shards"]
    require(all(len(series) == len(days) and min(series) > 0 for series in shards))
    for branch, body, traces, n in panel["groups"]:
        require(
            0 <= branch < len(shards) and len(body) == len(days) and n > 0 and traces
        )
        for trace, m in traces:
            require(m > 0 and len(trace) == len(days))
            require(
                all(
                    (v >= "2") == bool(size)
                    for v, size in zip(trace, body, strict=True)
                )
            )
    return days, files, shards, panel["groups"]


def evaluate(raw):
    require(raw["plan"] == h.digest(PLAN))
    days, files, shards, groups = inputs(raw["oct"], h.VERSIONS, 7)
    dec = inputs(raw["dec"], h.archive.VERSIONS, 0)
    train = [g for g in groups if g[0] % 2 == 0]
    test = [g for g in groups if g[0] % 2 == 1]
    result = {}
    for late in (0, 2):
        train_results = []
        for gap in range(1, 8):
            row = score(days, files, shards, train, late, "direct", wait=gap)
            train_results.append([row["found"], row["first"]])
        wait = max(range(1, 8), key=lambda gap: train_results[gap - 1])
        results = {"wait": wait, "train": train_results}
        for label, data in (
            ("all", (days, files, shards, groups)),
            ("holdout", (days, files, shards, test)),
            ("dec", dec),
        ):
            policies = {
                mode: score(*data, late, mode)
                for mode in (
                    "direct",
                    "branch",
                    "id",
                    "retry_id",
                    "shard",
                    "retry_shard",
                    "id_lag",
                    "id_loss",
                    "branch_lag",
                    "branch_loss",
                )
            }
            policies["trained"] = score(*data, late, "direct", wait)
            policies["wait4"] = score(*data, late, "direct", 4)
            # Extra sensitivity: put the directory budget into additional details.
            for limit in (3, 4):
                policies[f"direct{limit}"] = score(*data, late, "direct", limit=limit)
            results[label] = policies
        result[str(late)] = results
    return result


def package(raw):
    return raw | {"metrics": evaluate(raw)}


def verify(path=OUT):
    require(h.digest(path) == PIN)
    data = json.loads(path.read_bytes())
    expected = data.pop("metrics")
    require(expected == evaluate(data))
    require(path.read_bytes() == h.canonical(data | {"metrics": expected}))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    original = verify()
    if args.replay:
        require(reconstruct(args.replay) == original)
    print(
        "Rollcall archive verified",
        len(original["oct"]["files"]),
        len(original["dec"]["files"]),
    )
