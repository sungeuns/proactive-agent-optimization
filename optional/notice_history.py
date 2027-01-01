"""Offline price corrections for pending single-item and ranked comparison alerts."""

import argparse
import calendar
import csv
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
from multiprocessing import get_context

from optional import basket_history, directory_transfer
from optional import directory_history as lab

RESULT = lab.ROOT / "results/notice-history.json"
LOOKUP = "d6aec637e83edad3c839a370e6868540d55c260a9c33606445563aa2bde40d33"
PINS = {
    "2025-01": lab.DAILY,
    **directory_transfer.PIN,
    "2026-11": basket_history.MONTHS["2026-11"],
    "appliances": lab.ONLINE,
}
EXPECTED = "6b5198934ba6df06ebdf8c4337acdfb8dcd7c1af69bbfd2966dcce8581660c69"
SCOPES = ("item", "direction", "higher", "group", "category", "shop")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent notice replay")


def lookup():
    path = lab.SOURCES / "lookup_item.csv"
    require(lab.digest(path.read_bytes()) == LOOKUP)
    groups = {}
    with path.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            key = int(row["item_code"])
            tags = tuple(row[k] for k in ("item_group", "item_category", "unit"))
            if all(tags):
                require(key not in groups)
                groups[key] = tags
    return groups


def triples(old, now, tags):
    """Select on the two pre-delivery observations, never on future availability."""
    order = defaultdict(list)
    for item in old.keys() & now.keys():
        if item in tags:
            order[tags[item]].append((old[item], item))
    for items in order.values():
        items.sort()
        i = 0
        while i + 2 < len(items):
            if items[i + 2][0] * 4 <= items[i][0] * 5:
                yield tuple(x[1] for x in items[i : i + 3])
                i += 3
            else:
                i += 1


def withdraw(order, selected, limit, updates, missing=()):
    """Only price-bearing notices and (optionally) explicit coverage failures."""
    for item in order:
        if item in missing:
            return True
        if item == selected:
            return item in updates
        if item in updates and updates[item] <= limit[item]:
            return True
    raise ValueError("Selected product not watched")


def classify(out, order, selected, limit, future, changed, lower, category):
    """Ordered alternatives. Confirmed contradictions outrank partial missingness."""
    index = order.index(selected)
    better = order[:index]
    affected = selected in changed
    rerank = any(i in future and future[i] <= limit[i] for i in better)
    unknown = any(i not in future for i in order[: index + 1])
    out["n"] += 1
    out["incomplete"] += unknown
    out["rerank_only"] += rerank and not affected
    out["higher_only"] += rerank and not affected and selected in future
    out["price_changed"] += affected
    if affected:
        out["still_eligible"] += future[selected] <= limit[selected]
    wrong = affected or rerank
    outcome = "wrong" if wrong else "unknown" if unknown else "valid"
    out[outcome] += 1
    cap_wrong = rerank or (affected and future[selected] > limit[selected])
    cap_outcome = (
        "cap_wrong" if cap_wrong else "cap_unknown" if unknown else "cap_valid"
    )
    out[cap_outcome] += 1
    above = int(affected) + sum(i in changed for i in better)
    counts = (
        int(affected),
        int(affected) + sum(i in lower for i in better),
        above,
        above + sum(i in changed for i in order[index + 1 :]),
        category,
        len(changed),
    )
    for scope, n in zip(SCOPES, counts, strict=True):
        if n:
            out[scope + "_raw"] += n
            out[scope + "_" + outcome] += 1
            out[scope + "_" + cap_outcome] += 1
    # Do not provide this rule with the unobserved prices or with the truth label.
    updates = {item: future[item] for item in order if item in changed}
    gaps = {item for item in order if item not in future}
    require(withdraw(order, selected, limit, updates) == wrong)
    out["gap_blocked"] += withdraw(order, selected, limit, updates, gaps)


class Aggregate:
    def __init__(self):
        self.total = Counter()
        self.by_site = defaultdict(Counter)
        self.by_day = defaultdict(Counter)

    def put(self, site, day, counts):
        if counts:
            self.total.update(counts)
            self.by_site[site].update(counts)
            self.by_day[day].update(counts)

    def export(self):
        summary = {"all": self.total}
        for label, rows in (("site", self.by_site), ("day", self.by_day)):
            summary[label + "s"] = len(rows)
            most = max(rows.values(), key=lambda r: r["n"], default=Counter())
            summary["top_" + label] = most
        return summary


def replay(frames, tags, per_day):
    stats = Counter()
    groups = {
        kind: Aggregate()
        for kind in (("single", "triple10", "triple5") if tags else ("single",))
    }
    old = next(frames)
    now = next(frames)
    day = 1
    for future in frames:
        day += 1
        for s, book in now.items():
            prev = old.get(s, {})
            final = future.get(s, {})
            changed = {i for i, p in book.items() if i in final and final[i] != p}
            lower = {i for i in changed if final[i] < book[i]}
            tags_changed = Counter(tags[i] for i in changed if i in tags)
            stats["common"] += len(book.keys() & final.keys())
            stats["book"] += len(book)
            stats["items"] += len(changed)
            stats["shops"] += bool(changed)
            stats["categories"] += len(tags_changed)
            stats["untagged_changes"] += sum(i not in tags for i in changed)
            limits = {i: p * 9 // 10 for i, p in prev.items() if i in book}
            stats["eligible_pairs"] += len(limits)
            active = {i for i, q in limits.items() if book[i] <= q}
            if active:
                row = Counter()
                for i in active:
                    classify(
                        row,
                        (i,),
                        i,
                        limits,
                        final,
                        changed,
                        lower,
                        tags_changed[tags[i]] if i in tags else int(i in changed),
                    )
                    if i in tags and tags[i][0] == "BARANGAN SEGAR":
                        stats["fresh"] += 1
                        stats["fresh_seen"] += i in final
                groups["single"].put(s, (day - 1) // per_day, row)
                stats["active_shop_slots"] += 1
                stats["published_while_active"] += len(changed)
                stats["batched_while_active"] += bool(changed)
            if not tags:
                continue
            rows = {name: Counter() for name in ("triple10", "triple5")}
            loose = {i: prev[i] * 95 // 100 for i in limits}
            for tri in triples(prev, book, tags):
                stats["triples"] += 1
                for name, cap in (("triple10", limits), ("triple5", loose)):
                    chosen = {i for i in tri if book[i] <= cap[i]}
                    if chosen:
                        for order in permutations(tri):
                            pick = next(i for i in order if i in chosen)
                            classify(
                                rows[name],
                                order,
                                pick,
                                cap,
                                final,
                                changed,
                                lower,
                                tags_changed[tags[pick]],
                            )
            for name, row in rows.items():
                groups[name].put(s, (day - 1) // per_day, row)
        old, now = now, future
    # The last index lacks a follow-up. Count separately to match the prior panel.
    for s, book in now.items():
        for i, p in book.items():
            if p * 10 <= old.get(s, {}).get(i, 0) * 9:
                stats["tail"] += 1
                stats["tail_fresh"] += i in tags and tags[i][0] == "BARANGAN SEGAR"
    return {"events": stats, "panels": {k: g.export() for k, g in groups.items()}}


def run(month):
    if month == "appliances":
        data = replay(lab.appliances(), {}, 4)
    else:
        y, m = map(int, month.split("-"))
        frames = lab.daily(month, PINS[month], calendar.monthrange(y, m)[1])
        data = replay(frames, lookup(), 1)
    return data | {"sha256": PINS[month]}


def score(counts, scope, cap_only=False):
    c = Counter(counts)
    label = "cap_" if cap_only else ""
    lost = c[scope + "_" + label + "valid"]
    blocked_bad = c[scope + "_" + label + "wrong"]
    blocked_gap = c[scope + "_" + label + "unknown"]
    return {
        "raw": c[scope + "_raw"],
        "sent": lost + blocked_bad + blocked_gap,
        "lost": lost,
        "wrong_left": c[label + "wrong"] - blocked_bad,
        "unknown_left": c[label + "unknown"] - blocked_gap,
    }


def loss_bounds(counts, smaller):
    # Shop alerts are a superset. Unknowns blocked in both arms share one outcome.
    h = score(counts, smaller)
    s = score(counts, "shop")
    both = counts["unknown"] - h["unknown_left"]
    extra = h["unknown_left"] - s["unknown_left"]
    require(h["lost"] > 0 and extra >= 0)
    return (s["lost"] + both) / (h["lost"] + both), (s["lost"] + extra) / h["lost"]


def volume(c, published, watchers, scope, per_alert=0):
    """One publication per observed change, equal rank weights, per correction cost."""
    return published + watchers * (score(c, scope)["raw"] + c["n"] * per_alert) / 6


def combined(data, kind, keys):
    c = Counter()
    for key in keys:
        c.update(data[key]["panels"][kind]["all"])
    return c


def sensitivity(data):
    keys = [k for k in data if k != "appliances"]
    c = combined(data, "triple10", keys)
    publications = sum(data[k]["events"]["items"] for k in keys)
    for month in keys:
        rows = data[month]["panels"]["triple10"]["all"]
        print(
            month,
            "shop / higher, valid suppressed",
            rows["shop_valid"],
            rows["higher_valid"],
        )
    for key in ("top_day", "top_site"):
        rest = c.copy()
        for month in keys:
            rest.subtract(data[month]["panels"]["triple10"][key])
        print("without", key, rest["shop_valid"] / rest["higher_valid"])
    print("range", loss_bounds(c, "higher"))
    print("cap only", c["shop_cap_valid"], c["higher_cap_valid"])
    for n in (1, 15, 16, 37, 38):
        print(
            "watchers",
            n,
            "shop, group, higher",
            *(volume(c, publications, n, arm) for arm in ("shop", "group", "higher")),
        )
    online = data["appliances"]["panels"]["single"]["all"]
    print("appliances", score(online, "item"), score(online, "shop"))


def verify(data):
    require(set(data) == set(PINS))
    old = json.loads((lab.ROOT / "results/grocery.json").read_text())
    for month, p in data.items():
        require(p["sha256"] == PINS[month])
        stats = Counter(p["events"])
        single = Counter(p["panels"]["single"]["all"])
        if month in ("2025-01", "appliances"):
            fresh = month == "2025-01"
            ref = old["fresh_daily" if fresh else "appliances_six_hourly"][
                "thresholds_by_lag"
            ]["1"]["10"]
            require(
                (
                    stats["fresh"] + stats["tail_fresh"]
                    if fresh
                    else single["n"] + stats["tail"]
                )
                == ref["drops"]
            )
            require(
                (stats["fresh_seen"] if fresh else single["n"] - single["unknown"])
                == ref["observed"]
            )
        require(stats["shops"] <= stats["items"] <= stats["common"] <= stats["book"])
        for name, group in p["panels"].items():
            for part in ("all", "top_site", "top_day"):
                c = Counter(group[part])
                require(c["n"] == c["valid"] + c["unknown"] + c["wrong"])
                require(c["wrong"] == c["price_changed"] + c["rerank_only"])
                require(c["gap_blocked"] == c["wrong"] + c["unknown"])
                require(c["n"] % 6 == 0 if name != "single" else c["rerank_only"] == 0)
                require(c["n"] == c["cap_valid"] + c["cap_unknown"] + c["cap_wrong"])
                require(c["cap_wrong"] <= c["wrong"] and c["cap_valid"] >= c["valid"])
                prev = Counter()
                for scope in SCOPES:
                    s = score(c, scope)
                    require(
                        s["raw"] >= s["sent"] >= prev["sent"]
                        and s["raw"] >= prev["raw"]
                    )
                    require(s["lost"] >= prev["lost"])
                    require(
                        s["wrong_left"] == (c["rerank_only"] if scope == "item" else 0)
                    )
                    relaxed = score(c, scope, True)
                    require(
                        relaxed["sent"] == s["sent"] and relaxed["lost"] >= s["lost"]
                    )
                    require(relaxed["wrong_left"] == s["wrong_left"])
                    prev = s
                require(score(c, "item")["lost"] == 0)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--replay", action="store_true")
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    if args.save or args.replay:
        with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
            data = dict(zip(PINS, pool.map(run, PINS), strict=True))
        verify(data)
        if args.save:
            RESULT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        else:
            require(json.loads(RESULT.read_bytes()) == data)
    else:
        data = json.loads(RESULT.read_bytes())
    verify(data)
    digest = hashlib.sha256(RESULT.read_bytes()).hexdigest()
    if not args.save:
        require(digest == EXPECTED)
    print(digest)
    for name in ("single", "triple10", "triple5"):
        c = combined(data, name, [m for m in data if m != "appliances"])
        print(name, c["n"], c["valid"], c["wrong"], c["unknown"])
        for k in SCOPES:
            print(k, score(c, k))
    sensitivity(data)


if __name__ == "__main__":
    main()
