"""Which quantity edits had a date or a prior peer edit to prompt a recheck?"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

from . import lantern_duet_history as d
from . import lantern_window_history as w

h, a = w.h, w.h.a
OUT = h.ROOT / "results/lantern-rescue-history.json"
PLAN = h.PLAN.with_name("lantern-rescue-history-plan.ko.md")
PIN = "042a3d7736f6268b3e4303c1eac62809b3d7b40ec943f8df89c2a0c04059ac8e"
FAIR = ("same", "restart", "replacement")
OTHER = ("appeared", "unseen", "gone", "overlap", "unclear")
COLUMNS = ("state", "signals", "minimum", "maximum", "cross", "forecast", "n")
AUTUMN = ("citymarketshops-682.csv", "citymarketshops-689.csv")
DAY = timedelta(days=1)


def sources():
    return {
        p.name: w.digest(p)
        for p in (
            PLAN,
            h.OUT,
            w.OUT,
            a.OUT,
            *(Path(m.__file__) for m in (d, w, h, a, a.h, a.c, w.source)),
        )
    }


class Rule(NamedTuple):
    scope: int
    floor: int
    cap_scope: int
    cap: int | None


class Listing(NamedTuple):
    pid: str
    start: date
    end: date
    rule: Rule | None
    reason: str = ""


def field(parts, key):
    values = [
        (i, w.source.numeric(p[key]))
        for i, p in enumerate(parts)
        if p.get(key) not in (None, *w.source.MISSING)
    ]
    if not values:
        return (-1, None)
    if len(values) == 1:
        i, n = values[0]
        if n is not None and n == n.to_integral_value():
            return i, int(n)
    return None


def rule(layers, items):
    if len(items) != 1:
        return None, "repeat"
    parts = (*layers, *items)
    if any(
        w.source.category(row.get(k)) not in ("absent", "blank", "zero")
        for row in parts
        for k in ("isweightedpromo", "bisweighted")
    ):
        return None, "weighted"
    low, high = (field(parts, name) for name in ("minqty", "maxqty"))
    if not low:
        return None, "low_ambiguous"
    if not low[1]:
        return None, "low_zero" if low[1] == 0 else "low_missing"
    if not high or (high[1] and high[1] < low[1]):
        return None, "high_conflict"
    return Rule(*low, *high), ""


def rules(row):
    if not w.source.decode(row.get("groups", row.get("promotionitems", ""))):
        return None
    layers, members, _ = d.parts([None, None, row])
    return {code: rule(layers, lines) for code, lines in members.items()}


def read(path, stamp, valid):
    """Same calendar and conflicts as Window, retaining not-yet-active notices too."""
    day = date.fromisoformat(stamp)
    snap = a.Snapshot(day)
    rows = {}
    old = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in a.c.restore(csv.DictReader(stream)):
                m = a.h.PATTERN.fullmatch(row.pop("file_name"))
                require(m)
                if date.fromisoformat(m[3]) != day:
                    continue
                snap.add(row, m)
                key = (row["chainid"], row["storeid"], row["promotionid"])
                if key in snap.offers:
                    rows.setdefault(key, row)
    finally:
        csv.field_size_limit(old)
    active, future = {}, defaultdict(lambda: defaultdict(list))
    audit = Counter()
    cache = {}
    for (chain, branch, pid), offer in snap.offers.items():
        key = (chain, branch)
        if (*key, pid) in snap.blocked:
            continue
        audit["valid"] += 1
        if day >= offer.end:
            continue
        live = offer.start <= day
        name = "active" if live else "future"
        audit[name] += 1
        target = active.setdefault(key, defaultdict(list)) if live else future[key]
        row = rows[*key, pid]
        cache_key = tuple(
            row.get(k)
            for k in (
                "groups",
                "promotionitems",
                "minqty",
                "maxqty",
                "isweightedpromo",
                "bisweighted",
            )
        )
        if cache_key not in cache:
            cache[cache_key] = rules(row)
        table = cache[cache_key]
        if table is None:
            audit[name + "_unparsed"] += 1
            continue
        for code, marks in table.items():
            target[code].append(Listing(pid, offer.start, offer.end, *marks))
    require(audit["valid"] == valid)
    audit["branches"] = len(active)
    return day, active, future, audit


def direction(x, y):
    return "same" if x == y else "up" if x < y else "down"


def marks(x, y):
    low = "moved" if x.scope != y.scope else direction(x.floor, y.floor)
    if x.cap is None and y.cap is None:
        high = "blank"
    elif x.cap is None:
        high = "added"
    elif y.cap is None:
        high = "missing"
    elif x.cap_scope != y.cap_scope:
        high = "moved"
    elif not min(x.cap, y.cap):
        high = "zero" if x.cap == y.cap else "zero_change"
    else:
        high = direction(x.cap, y.cap)
    # Crossings are of the floor only. A known lower cap vetoes the candidate.
    cross = sum(
        1 << (k - 1)
        for k in (1, 2, 3)
        if low == "down" and y.floor <= k < x.floor and (y.cap is None or y.cap >= k)
    )
    return low, high, cross


def identity(prev, now):
    if prev.pid != now.pid:
        return "replacement"
    return "same" if prev.start == now.start else "restart"


def peers(previous, current):
    hints = defaultdict(set)
    for place in previous.keys() & current.keys():
        left, right = previous[place], current[place]
        for code in left.keys() & right.keys():
            if len(left[code]) == len(right[code]) == 1:
                old, new = left[code][0], right[code][0]
                if (
                    old.rule
                    and new.rule
                    and identity(old, new) == "same"
                    and old.rule != new.rule
                ):
                    hints[place[0], code, old.pid, old.start, old.rule].add(place)
    return hints


def forecast(left, announced, target, hint=False):
    """Computed exclusively with a prior bulletin and a requested check date."""
    scheduled = [x for x in announced if x.start <= target]
    kept = [x for x in left if x.end > target]
    flags = int(len(kept) < len(left)) + 2 * bool(scheduled) + 4 * hint
    return flags, kept + [x for x in scheduled if x.end > target]


def observed(before, after):
    if not before:
        return "appeared" if after else "unseen"
    if not after:
        return "gone"
    if len(before) != 1 or len(after) != 1:
        return "overlap"
    x, y = before[0], after[0]
    if not x.rule or not y.rule:
        return "unclear"
    return identity(x, y)


def score(left, now, prediction):
    signals, predicted = prediction
    matched = "unknown"
    if not predicted and not now:
        matched = "absent"
    elif len(predicted) == len(now) == 1 and now[0].rule and predicted[0].rule:
        matched = (
            "yes"
            if (
                identity(predicted[0], now[0]) == "same"
                and predicted[0].rule == now[0].rule
            )
            else "no"
        )
    elif not predicted or not now:
        matched = "no"
    group = observed(left, now)
    delta = marks(left[0].rule, now[0].rule) if group in FAIR else ("-", "-", 0)
    return group, signals, *delta, matched


def branch_hint(baseline, future, target):
    return any(x.end <= target for lines in baseline.values() for x in lines) or any(
        x.start <= target for lines in future.values() for x in lines
    )


def compare(prev, old, new):
    day, before, planned, _ = old
    target, current, _, _ = new
    require(target > day)
    neighbors = peers(prev, before)
    events, sizes, unsure = Counter(), [], Counter()
    decrease, rises = set(), set()
    for place in before.keys() & current.keys():
        baseline = before[place]
        future = planned.get(place, {})
        today = current[place]
        wide = branch_hint(baseline, future, target)
        sizes.append(
            [
                len(baseline),
                len(today),
                len(today.keys() - baseline.keys()),
                len(baseline.keys() - today.keys()),
                int(wide),
            ]
        )
        for code in baseline.keys() | today.keys() | future.keys():
            left, now = baseline.get(code, []), today.get(code, [])
            peer = False
            if len(left) == 1 and left[0].rule:
                (x,) = left
                lookup = (place[0], code, x.pid, x.start, x.rule)
                peer = bool(neighbors.get(lookup, set()) - {place})
            prediction = forecast(left, future.get(code, []), target, peer)
            if not left and not now and not (prediction[0] & 2):
                continue
            label = score(left, now, prediction)
            events[label[0], label[1] + 8 * wide, *label[2:]] += 1
            if label[0] == "unclear":
                unsure[left[0].reason or now[0].reason] += 1
            if label[0] == "same" and label[2] in ("down", "up"):
                group = decrease if label[2] == "down" else rises
                group.add((place[0], left[0].pid, left[0].start))
    return {
        "before": str(day),
        "after": str(target),
        "windows": sorted(sizes),
        "declines": len(decrease),
        "rises": len(rises),
        "unclear": dict(unsure),
        "events": [[*label, n] for label, n in sorted(events.items())],
    }


def series(paths, daily):
    audit, windows = {}, []
    prev, old = {}, None
    for path, stamp, valid, sha in paths:
        require(w.digest(path) == sha)
        current = read(path, stamp, valid)
        audit[stamp] = dict(current[3])
        if old and (not daily or current[0] - old[0] == DAY):
            windows.append(compare(prev, old, current))
            prev = old[1]
        else:
            prev = {}
        old = current
    return {"audit": audit, "windows": windows}


def counts(windows):
    total = defaultdict(Counter)
    for row in windows:
        for group, mask, low, high, cross, exact, n in row["events"]:
            groups = [
                group,
                "baseline" if group not in ("appeared", "unseen") else "outside",
            ]
            if group in FAIR:
                groups.append("comparable")
                if low != "same":
                    groups.extend([f"min_{low}", f"{group}_min_{low}"])
                if high not in ("blank", "same", "zero"):
                    groups.extend([f"cap_{high}", f"{group}_cap_{high}"])
                if low in ("up", "down") or high in ("up", "down"):
                    groups.extend(["numeric", group + "_numeric"])
                if low == "down" or high == "up":
                    groups.append("eased")
                for k in (1, 2, 3):
                    if cross & (1 << (k - 1)):
                        groups.extend([f"cross_{k}", f"{group}_cross_{k}"])
                        if high not in ("blank", "missing", "zero", "moved"):
                            groups.append(f"cap_checked_{k}")
            labels = ["all", "hint" if mask & 7 else "none", "forecast_" + exact]
            if mask & 8:
                labels.append("branch")
            if mask & 3:
                labels.append("calendar")
            if mask & 1:
                labels.append("expiry")
            if mask & 2:
                labels.append("start")
                if exact == "yes":
                    labels.append("start_exact")
            if mask & 4:
                labels.append("peer")
            for name in groups:
                total[name].update(dict.fromkeys(labels, n))
    return {k: dict(v) for k, v in total.items()}


def summaries(sellers):
    combined = [r for name in h.SELLERS for r in sellers[name]["windows"]]
    return {s: counts(v["windows"]) for s, v in sellers.items()} | {
        "daily": counts(combined)
    }


def gather(folder):
    manifest = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))[
        "sellers"
    ]
    results = {}
    for seller in h.SELLERS:
        files = manifest[seller]["files"]
        chosen = {}
        for name, meta in sorted(files.items()):
            require(w.digest(h.FOLDER / name) == meta["sha256"])
            chosen[meta["day"]] = (
                h.FOLDER / name,
                meta["day"],
                meta["valid"],
                meta["sha256"],
            )
        results[seller] = series([chosen[t] for t in sorted(chosen)], True)
    fall = json.loads(a.OUT.read_bytes(), object_pairs_hook=unique)["sellers"][
        "citymarketshops"
    ]["samples"]
    results["fall"] = series(
        [
            (folder / name, fall[name]["day"], fall[name]["valid_keys"], a.SHA[name])
            for name in AUTUMN
        ],
        False,
    )
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "columns": list(COLUMNS),
        "sellers": results,
        "summary": summaries(results),
    }


def validate(block):
    rows = block["events"]
    require(rows == sorted(rows) and len(rows) == len({tuple(v[:-1]) for v in rows}))
    for state, mask, low, high, cross, exact, n in rows:
        require(state in FAIR + OTHER and exact in ("yes", "no", "unknown", "absent"))
        require(type(mask) is int and 0 <= mask < 16 and type(n) is int and n > 0)
        require(not mask & 3 or mask & 8)
        require(type(cross) is int and 0 <= cross < 8 and (not cross or low == "down"))
        if state in FAIR:
            require(low in ("moved", "same", "up", "down"))
            require(
                high
                in (
                    "same",
                    "up",
                    "down",
                    "moved",
                    "blank",
                    "zero",
                    "zero_change",
                    "added",
                    "missing",
                )
            )
            require(exact != "absent")
            if not mask & 3:
                require(
                    (exact == "yes")
                    == (
                        state == "same"
                        and low == "same"
                        and high in ("same", "blank", "zero")
                    )
                )
        else:
            require(low == high == "-")
        if state in ("appeared", "unseen"):
            require(mask & 7 in (0, 2) and (state != "unseen" or mask & 7 == 2))
        if state == "gone":
            require(exact in ("absent", "no"))
    out = counts([block])
    for k, group in (("declines", "same_min_down"), ("rises", "same_min_up")):
        x = block[k]
        n = out.get(group, {}).get("all", 0)
        require(type(x) is int and 0 <= x <= n and bool(x) == bool(n))
    windows = block["windows"]
    require(sum(block["unclear"].values()) == out.get("unclear", {}).get("all", 0))
    require(windows == sorted(windows))
    for size in windows:
        require(len(size) == 5 and all(type(x) is int and x >= 0 for x in size))
        i, j, u, v, wide = size
        require(i - v == j - u >= 0 and wide < 2)
    for i, k in ((0, "baseline"), (2, "appeared"), (3, "gone")):
        require(out.get(k, {}).get("all", 0) == sum(v[i] for v in windows))
        require(out.get(k, {}).get("branch", 0) == sum(v[i] * v[4] for v in windows))


def check(data):
    prior = w.load()
    require(data["sources"] == sources() and data["license"] == prior["license"])
    require(data["columns"] == list(COLUMNS))
    require(set(data["sellers"]) == set(h.SELLERS) | {"fall"})
    for seller, snapshot in data["sellers"].items():
        windows = snapshot["windows"]
        audit = snapshot["audit"]
        for row in windows:
            validate(row)
        if seller == "fall":
            require(
                [(b["before"], b["after"]) for b in windows]
                == [("2026-10-04", "2026-10-10")]
            )
            require(set(audit) == {"2026-10-04", "2026-10-10"})
            require([audit[day]["valid"] for day in sorted(audit)] == [7756, 7361])
        else:
            regular = prior["sellers"][seller]
            require(set(audit) == set(regular["audit"]))
            for day, meta in audit.items():
                expected = regular["audit"][day]
                require(
                    all(meta[k] == expected[k] for k in ("active", "branches", "valid"))
                )
                require(meta.get("active_unparsed", 0) == expected["unparsed"])
            require([r["after"] for r in windows] == sorted(regular["windows"]))
            for row in windows:
                require(
                    date.fromisoformat(row["after"]) - date.fromisoformat(row["before"])
                    == DAY
                )
                sizes = regular["windows"][row["after"]]
                require([v[:4] for v in row["windows"]] == sorted(v[:4] for v in sizes))
    require(summaries(data["sellers"]) == data["summary"])
    return data


def load():
    require(w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", metavar="AUTUMN_FOLDER", type=Path)
    args = parser.parse_args()
    stored = load()
    if args.replay:
        require(check(gather(args.replay)) == stored)
    for panel in ("daily", "fall"):
        stats = stored["summary"][panel]
        for scope in (
            "baseline",
            "comparable",
            "numeric",
            "same_numeric",
            "eased",
            "appeared",
        ):
            cnt = stats.get(scope, {})
            print(
                panel,
                scope,
                "all",
                cnt.get("all", 0),
                "prior date cue",
                cnt.get("calendar", 0),
                "peer edit",
                cnt.get("peer", 0),
            )


if __name__ == "__main__":
    main()
