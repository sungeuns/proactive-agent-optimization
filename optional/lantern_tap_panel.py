"""Daily drop feeds, partitioned delivery and privacy cost on seller panels."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from itertools import groupby
from math import comb
from pathlib import Path

from . import lantern_peak_pair as pair
from . import lantern_peak_panel as peak

OUT = peak.OUT.with_name("lantern-tap-panel.json")
PLAN = peak.PLAN.with_name("lantern-tap-panel-plan.ko.md")
PIN = "542c9f150b58b510069ebdc97c6cc49d81e0d34bed18fc7c77b634850bd78dcd"
SIZES = (1, 3, 10, 20)
SPANS = (7, 14, 21)
ACTIONS = ("drop", "new", "gone", "back", "flags")
MODES = ("item", "group4", "all")


def require(ok):
    if not ok:
        raise ValueError("inconsistent seller feed panel")


def chance(n, m, k):
    return 1 - comb(n - m, k) / comb(n, k)


def changed(old, now, seen):
    for code in old.keys() - now.keys():
        yield code, "gone"
    for code, value in now.items():
        if code not in old:
            yield code, "back" if code in seen else "new"
        elif old[code][2:] != value[2:]:
            yield code, "flags"
        elif sum(old[code][:2]) > sum(value[:2]):
            yield code, "drop"


def session(days):
    initial = days[0]
    slot = {code: i for i, code in enumerate(sorted(initial))}
    seen = set(initial)
    intact = set(initial)
    caps = {q: 95 * sum(v[:2]) // 100 for q, v in initial.items()}
    counts = defaultdict(Counter)
    for q in initial:
        counts[q]["initial"] = 1
    for i, now in enumerate(days[1:], 1):
        old = days[i - 1]
        for code in sorted(now.keys() - seen):
            slot[code] = len(slot)
        for code, act in changed(old, now, seen):
            c = counts[code]
            c[act] += 1
            c["active"] |= 1 << i
            if act == "drop":
                c["strict"] |= 1 << i
                if code in initial and code not in intact:
                    c["after_break"] += 1
                if code in intact and sum(old[code][:2]) > caps[code] >= sum(
                    now[code][:2]
                ):
                    c["entries"] += 1
            elif code in intact:
                intact.remove(code)
                c["first_break"] = 1
        seen.update(now)
    return {q: slot[q] // 4 for q in counts}, counts


def totals(items):
    ans = Counter(channels=1)
    strict = active = 0
    for c in items:
        for key in (*ACTIONS, "initial", "first_break", "entries", "after_break"):
            ans[key] += c[key]
        strict |= c["strict"]
        active |= c["active"]
    ans["bursts"] = strict.bit_count()
    ans["messages"] = active.bit_count()
    return ans


def aggregate(days, anchored):
    slots, items = session(days)
    groups = defaultdict(list)
    for code, c in items.items():
        groups[slots[code]].append(c)
    all_cost = totals(items.values())
    all_cost["observed"] = sum(map(len, days[1:]))
    all_cost["distinct"] = len(items)
    all_cost["largest"] = max(map(len, days))
    prices = {g: totals(cs) for g, cs in groups.items()}
    result = {}
    for cohort, pool in (("first", anchored), ("visible", days[0])):
        n = len(pool)
        members = Counter(slots[q] for q in pool)
        cost = totals(items[q] for q in pool)
        cost["bursts"] = cost["drop"]
        cost["messages"] = sum(cost[act] for act in ACTIONS)
        cost["channels"] = n
        if cohort == "first":
            require(not cost["first_break"])
        for k in SIZES:
            if n < k:
                continue
            item = {key: v * k / n for key, v in cost.items()}
            group = Counter()
            for g, m in members.items():
                weight = chance(n, m, k)
                for key, v in prices[g].items():
                    group[key] += weight * v
            result[cohort, k] = {"item": item, "group4": group, "all": all_cost}
    return result


def scan(rows, run):
    lo, hi = map(peak.prior.day_number, peak.patrol.WINDOWS[int(run)])
    sellers = defaultdict(lambda: defaultdict(dict))
    first = defaultdict(dict)
    for code, dates in peak.prior.products(rows):
        for day, (_, offers, _) in sorted(dates.items()):
            if lo <= day <= hi:
                for seller, row in offers.items():
                    if not isinstance(row, str):
                        sellers[seller][day][code] = row
                        first[seller].setdefault(code, day)
    world = Counter(sellers=len(sellers), valid=0)
    audit = defaultdict(Counter)
    costs = defaultdict(Counter)
    distinct = Counter()
    for seller, calendar in sellers.items():
        world["valid"] += sum(map(len, calendar.values()))
        world["seller_days"] += len(calendar)
        world["products"] += len(first[seller])
        world["max_size"] = max(world["max_size"], max(map(len, calendar.values())))
        prior = set()
        for day, now in sorted(calendar.items()):
            world.update(
                a
                for _, a in changed(calendar.get(day - 1, {}), now, prior)
                if a in ("drop", "flags", "new", "back")
            )
            prior.update(now)
        anchors = defaultdict(set)
        for code, start in first[seller].items():
            value = calendar[start][code]
            for j in range(1, 22):
                now = calendar.get(start + j, {}).get(code)
                if now is None or value[2:] != now[2:]:
                    break
                if j in SPANS:
                    anchors[start, j].add(code)
        retained = set()
        for (start, span), registered in sorted(anchors.items()):
            days = [calendar[d] for d in range(start, start + span + 1)]
            for (cohort, k), measures in aggregate(days, registered).items():
                key = f"{span}/{cohort}/{k}"
                retained.add(key)
                cnt = audit[key]
                cnt["sessions"] += 1
                n = len(registered) if cohort == "first" else len(days[0])
                for name in ("drop", "entries", "first_break", "after_break"):
                    cnt["pool_" + name] += round(measures["item"][name] * n / k)
                cnt["eligible"] += (
                    len(registered) if cohort == "first" else len(days[0])
                )
                all_cost = measures["all"]
                for name in ("drop", "bursts", "messages"):
                    cnt["ten_" + name] += 10 * all_cost[name] <= k * span
                extra = sum(all_cost[a] for a in ACTIONS)
                cnt["ten_extended"] += 10 * extra <= k * span
                cnt["ten_join"] += 10 * (extra + len(days[0])) <= k * (span + 1)
                cnt["ten_drop_join"] += 10 * (all_cost["drop"] + len(days[0])) <= k * (
                    span + 1
                )
                cnt["max_size"] = max(cnt["max_size"], len(days[0]))
                cnt["peak_drop"] = max(cnt["peak_drop"], all_cost["drop"])
                cnt["minimum_k"] += max(1, (10 * all_cost["drop"] + span - 1) // span)
                cnt["silent"] += not all_cost["drop"]
                for mode, c in measures.items():
                    costs[key].update({mode + "_" + name: v for name, v in c.items()})
        distinct.update(retained)
    return {
        "world": world,
        "groups": {
            k: {
                **v,
                "sellers": distinct[k],
                "cost": {n: round(x, 7) for n, x in sorted(costs[k].items())},
            }
            for k, v in sorted(audit.items())
        },
    }


def source(path):
    with gzip.open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    require(digest == peak.prior.verify()["source"]["daily_sha256"])
    with gzip.open(path, "rb") as f:
        lines = (line.rstrip(b"\n").split(b"\t") for line in f)
        return {
            key.decode(): scan(rows, key.decode())
            for key, rows in groupby(lines, key=lambda row: row[0])
            if key != b"#"
        }


def ratio(base, cost):
    return round(base / cost, 4) if cost else None


def review(key, a):
    horizon, cohort, size = key.split("/")
    k = int(size)
    h = int(horizon)
    s = a["sessions"]
    base = s * k * h
    registered = s * k * (h + 1)
    c = a["cost"]
    require(
        0 < a["sellers"] <= s
        and k * s <= a["eligible"] <= c["all_initial"] <= s * a["max_size"]
    )
    require(c["all_initial"] + c["all_new"] == c["all_distinct"])
    require(c["all_channels"] == s and c["item_initial"] == c["item_channels"] == k * s)
    require(c["item_new"] == 0 and c["all_observed"] >= s * h)
    require(
        c["all_first_break"] <= c["all_initial"]
        and c["all_first_break"] <= c["all_flags"] + c["all_gone"]
    )
    for field in ("drop", "entries", "first_break", "after_break"):
        require(c["item_" + field] <= a["pool_" + field] + 1e-6)
        if cohort == "visible":
            require(a["pool_" + field] <= c["all_" + field])
    if cohort == "first":
        require(not (a["pool_after_break"] or a["pool_first_break"]))
    else:
        require(a["eligible"] == c["all_initial"])
    for name in (*ACTIONS, "initial", "entries", "first_break", "after_break"):
        require(
            c["item_" + name] <= c["group4_" + name] + 1e-6 <= c["all_" + name] + 2e-6
        )
    for name in (
        "ten_drop",
        "ten_bursts",
        "ten_messages",
        "ten_extended",
        "ten_join",
        "ten_drop_join",
        "silent",
    ):
        require(0 <= a[name] <= s)
    require(a["silent"] <= a["ten_drop"] <= a["ten_bursts"])
    require(a["ten_join"] <= a["ten_drop_join"] <= a["ten_drop"])
    require(a["ten_join"] <= a["ten_extended"] <= a["ten_messages"] <= a["ten_bursts"])
    if h == 7:
        require(a["ten_drop_join"] == 0)
    outputs = {}
    for mode in MODES:
        row = {
            name: c[mode + "_" + name]
            for name in (
                *ACTIONS,
                "initial",
                "channels",
                "bursts",
                "messages",
                "entries",
                "after_break",
            )
        }
        extra = sum(row[a] for a in ACTIONS)
        require(row["bursts"] <= row["drop"] + 1e-6 and row["messages"] <= extra + 1e-6)
        require(row["entries"] + row["after_break"] <= row["drop"] + 1e-6)
        require(row["bursts"] <= row["messages"] + 1e-6)
        require(row["messages"] <= h * row["channels"] + 1e-5)
        outputs[mode] = {
            "strict_rows": ratio(base, row["drop"]),
            "strict_messages": ratio(base, row["bursts"]),
            "strict_signup": ratio(registered, row["drop"] + row["initial"]),
            "extended_rows": ratio(base, extra),
            "extended_messages": ratio(base, row["messages"]),
            "extended_signup": ratio(registered, extra + row["initial"]),
            "extended_messages_signup": ratio(
                registered, row["messages"] + row["channels"]
            ),
            "outside_pct": round(100 * (1 - c["item_drop"] / row["drop"]), 4)
            if row["drop"]
            else None,
        }
    return {"base": base, "with_signup": registered, **outputs}


def package(raw):
    existing = peak.verify()
    reference = existing["source"]
    prior = peak.prior.verify()["source"]["panels"]
    paired = pair.verify()["results"]
    require(set(raw) == {"1", "2"})
    result = {}
    for run, data in raw.items():
        w = data["world"]
        prev = reference["panels"][run]
        require(
            w["products"] == w["new"] == prev["series"] and w["valid"] == prev["valid"]
        )
        require(
            w["valid"]
            == w["new"] + w["back"] + w["flags"] + prior[run]["audit"]["pairs"]
        )
        groups = data["groups"]
        require(
            set(groups)
            == {
                f"{h}/{kind}/{k}"
                for h in SPANS
                for kind in ("visible", "first")
                for k in SIZES
            }
        )
        for h in SPANS:
            a = groups[f"{h}/first/1"]
            b = groups[f"{h}/visible/1"]
            require(a["sessions"] == b["sessions"] and a["eligible"] <= b["eligible"])
            if h in (14, 21):
                other = prev["periods"][str(h)]
                require(
                    a["eligible"] == other["audit"]["complete"]
                    and a["sellers"] == other["sellers"]
                )
                original = existing["results"][run][str(h)]["schedules"]["7"]["5"]
                require(a["pool_entries"] == original["started"])
            if h == 21:
                require(a["pool_drop"] == paired[run]["5"]["drops"])
        result[run] = {key: review(key, a) for key, a in groups.items()}
    return {
        "daily_sha256": reference["daily_sha256"],
        "plan_sha256": peak.patrol.digest(PLAN),
        "credit": peak.patrol.CREDIT,
        "source": raw,
        "results": result,
    }


def verify(path=None):
    require(peak.patrol.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    raw = source(path) if path else doc["source"]
    require(peak.prior.canonical(package(raw)) == OUT.read_bytes())
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=peak.patrol.CACHE)
    args = parser.parse_args()
    for key, data in verify(args.replay)["results"].items():
        print(key, data["21/visible/20"])
