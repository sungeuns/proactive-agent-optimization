"""Prefix-only, aggregate counts of promotion review units in the pinned retail panel."""

import argparse
import json
import multiprocessing
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import catch_bridge_cost as bridge

retail = bridge.retail
ROOT = retail.ROOT
PLAN = ROOT / "research/catch-origin-panel-plan.ko.md"
OUT = ROOT / "results/measured/catch-origin-panel.json"
PIN = "11958911eef5dca3b167dbe593ae7559f7115b0cf9368b5a6aa7cde4db960b77"
PERIODS = ("early", "late")
KINDS = (
    "first",
    "newSku",
    "replace",
    "add",
    "start",
    "extend",
    "shorten",
    "price",
    "return",
    "stable",
)
SCOPES = (
    "first",
    "newSku",
    "review",
    "residual",
    "branchOnly",
    "combined",
    "allReturns",
)


def require(ok):
    if not ok:
        raise ValueError("Invalid promotion-origin panel")


def classify(old, current, promo, gap):
    if promo not in old:
        return "replace" if old.keys().isdisjoint(current) else "add"
    (start, end), price = old[promo]
    (a, b), amount = current[promo]
    if a != start:
        return "start"
    if b != end:
        return "extend" if b > end else "shorten"
    if amount != price:
        return "price"
    return "return" if gap else "stable"


def windows(items):
    return tuple(sorted((key, dates) for key, (dates, _) in items.items()))


@dataclass
class Branch:
    """Track the last observation even across missing products or branches."""

    products: dict = field(default_factory=dict)
    last_pair: dict = field(default_factory=dict)
    campaigns: dict = field(default_factory=dict)
    last: int = -1
    streak: int = -1

    def groups(self, index, day, graph, out):
        if self.last != index - 1 or self.last < 0:
            self.streak = index
        groups = defaultdict(list)
        for sku, offers in graph.items():
            now = {p: (w, price) for p, w, price in offers}
            require(len(now) == len(offers))
            prev, prior_day, old, history = self.products.get(sku, (-1, None, {}, ()))
            gap = prev >= 0 and prev + 1 != index
            trail = (index, tuple(sorted(offers)), history)
            self.products[sku] = index, day, now, trail
            for p, w, price in offers:
                earlier = self.last_pair.get((sku, p))
                self.last_pair[sku, p] = (index, w)
                if old:
                    kind = classify(old, now, p, gap)
                else:
                    kind = "first" if self.last < 0 else "newSku"
                r = out["links"][kind]
                r["rows"] += 1
                if gap:
                    r["gap"] += 1
                    r["branchGap"] += int(prev < self.streak)
                    r["wholeGap"] += int(prev == self.last)
                if old and (day - prior_day).days > 1:
                    r["calendarGap"] += 1
                if kind == "stable":
                    continue
                scope = kind if not old else "review"
                signal = False
                if kind in ("add", "replace"):
                    r["seenPair"] += int(earlier is not None)
                    r["sameTerms"] += int((w, price) in old.values())
                    signal = len(now) == len(old) == 1 and earlier is None
                    if signal:
                        r["signal"] += 1
                        r["signalSameTerms"] += int((w, price) in old.values())
                        r["signalEstablishedId"] += int(p in self.campaigns)
                elif old:
                    r["samePrice"] += int(old[p][1] == price)
                elif kind == "newSku":
                    r["establishedId"] += int(p in self.campaigns)
                # Share the origin question only. Product pricing stays separate.
                key = (
                    scope,
                    signal,
                    p,
                    kind,
                    prev,
                    gap and prev < self.streak,
                    earlier,
                    windows(old),
                    windows(now),
                )
                groups[key].append((sku, trail))
        self.last = index
        return groups

    def observe_campaigns(self, index, board, r):
        for p, (dates, items) in board.items():
            r["all"] += 1
            if p in self.campaigns:
                prior, old, skus = self.campaigns[p]
                r["repeated"] += 1
                r["gap"] += int(prior + 1 < index)
                r["changedDates"] += int(old != dates)
                r["disjointDates"] += int(old[1] <= dates[0] or dates[1] <= old[0])
                r["disjointSkus"] += int(skus.isdisjoint(items))
            self.campaigns[p] = index, dates, set(items)


def snapshot(branches, index, day, stores):
    out = {
        "campaigns": Counter(),
        "links": {k: Counter() for k in KINDS},
        "cost": {k: Counter() for k in SCOPES},
    }
    across = defaultdict(list)
    central = defaultdict(set)
    for (chain, shop), graph in stores.items():
        if not graph:
            continue
        branch = branches.setdefault((chain, shop), Branch())
        previous_branch = branch.last
        groups = branch.groups(index, day, graph, out)
        board = bridge.basket(graph, graph)
        r = out["campaigns"]
        branch.observe_campaigns(index, board, r)
        signatures = {
            p: (dates, tuple(sorted(items.items())))
            for p, (dates, items) in board.items()
        }
        for p, signature in signatures.items():
            across[chain, p].append(signature)
        local = defaultdict(Counter)
        for key, members in groups.items():
            scope, signal, p, kind, prev = key[:5]
            signature = (chain, key, signatures[p], tuple(sorted(members)))
            targets = [scope]
            if scope == "review":
                whole_gap_return = kind == "return" and previous_branch == prev
                if not signal:
                    targets.append("residual")
                if not whole_gap_return:
                    targets.append("branchOnly")
                    if not signal:
                        targets.append("combined")
                        if kind != "return":
                            targets.append("allReturns")
            for target in targets:
                local[target].update(rows=len(members), groups=1)
                central[target].add(signature)
        for scope, tally in local.items():
            n, k = tally["rows"], tally["groups"]
            out["cost"][scope].update(tally)
            out["cost"][scope].update(
                branchDays=1, ten=int(n >= 10 * k), hundred=int(n >= 100 * k)
            )
    for scope, signatures in central.items():
        out["cost"][scope]["central"] = len(signatures)
    r = out["campaigns"]
    r["numbers"] = len(across)
    for signatures in across.values():
        if len(signatures) > 1:
            r["shared"] += 1
            r["conflict"] += int(len(set(signatures)) > 1)
            r["datesConflict"] += int(len({dates for dates, _ in signatures}) > 1)
            same_skus = len({tuple(k for k, _ in rows) for _, rows in signatures}) == 1
            r["skusConflict"] += int(not same_skus)
            r["amountsConflict"] += int(
                same_skus and len({rows for _, rows in signatures}) > 1
            )
    return out


def panel(files):
    branches = {}
    days = []
    for i, entry in enumerate(files):
        counts, stores, _ = bridge.observe(*entry)
        data = snapshot(branches, i, date.fromisoformat(entry[1]), stores)
        data["scope"] = counts
        days.append(data)
    split = len(days) * 2 // 3
    return {"early": retail.roll(days[:split]), "late": retail.roll(days[split:])}


def sources():
    require(retail.digest(bridge.OUT) == PIN)
    return {
        "scope": PIN,
        "plan": retail.digest(PLAN),
        "program": retail.digest(Path(__file__)),
        "reader": retail.digest(Path(bridge.__file__)),
    }


def totals(series):
    periods = {k: retail.roll(row[k] for row in series.values()) for k in PERIODS}
    return periods | {"all": retail.roll(periods.values())}


def replay():
    inputs = sources()
    files = {k: paths for k, (_, paths) in bridge.source().items()}
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        series = dict(zip(files, pool.map(panel, files.values()), strict=True))
    require(inputs == sources())
    return {"sources": inputs, "series": series, "totals": totals(series)}


def check_row(row, files):
    require(set(row) == {"scope", "campaigns", "links", "cost"})
    require(set(row["links"]) == set(KINDS) and set(row["cost"]) == set(SCOPES))
    for block in (
        row["scope"],
        row["campaigns"],
        *row["links"].values(),
        *row["cost"].values(),
    ):
        require(all(type(x) is int and x >= 0 for x in block.values()))
    require(
        row["scope"]["days"] == len(files)
        and row["scope"]["filesBytes"] == sum(f[3] for f in files)
    )
    r = Counter(row["campaigns"])
    require(r["all"] == row["scope"]["included"])
    require(
        r["datesConflict"]
        <= r["conflict"]
        <= r["shared"]
        <= min(r["numbers"], r["all"] - r["numbers"])
    )
    require(
        r["skusConflict"] + r["amountsConflict"]
        <= r["conflict"]
        <= r["skusConflict"] + r["amountsConflict"] + r["datesConflict"]
    )
    require(r["disjointDates"] <= r["changedDates"] <= r["repeated"] <= r["all"])
    require(max(r["disjointSkus"], r["gap"]) <= r["repeated"])
    links = {k: Counter(v) for k, v in row["links"].items()}
    for kind, r in links.items():
        allowed = {"rows", "gap", "calendarGap", "branchGap", "wholeGap"}
        if kind == "newSku":
            allowed.add("establishedId")
        if kind in ("add", "replace"):
            allowed.update(("seenPair", "sameTerms"))
        if kind == "replace":
            allowed.update(("signal", "signalSameTerms", "signalEstablishedId"))
        if kind in ("start", "shorten", "extend", "price", "return"):
            allowed.add("samePrice")
        require(r.keys() <= allowed)
        require(
            r["wholeGap"] <= r["branchGap"] <= r["gap"] <= r["calendarGap"] <= r["rows"]
        )
        require(r["signalSameTerms"] <= min(r["sameTerms"], r["signal"]))
        require(
            r["signalEstablishedId"] <= r["signal"]
            and r["signal"] + r["seenPair"] <= r["rows"]
        )
        require(max(r["sameTerms"], r["samePrice"], r["establishedId"]) <= r["rows"])
    require(
        links["stable"]["gap"] == 0
        and links["return"]["rows"] == links["return"]["gap"]
    )
    counts = {k: links[k]["rows"] for k in ("first", "newSku")}
    counts["review"] = sum(links[k]["rows"] for k in KINDS[2:-1])
    counts["residual"] = counts["review"] - links["replace"]["signal"]
    counts["branchOnly"] = counts["review"] - links["return"]["wholeGap"]
    counts["combined"] = counts["residual"] - links["return"]["wholeGap"]
    counts["allReturns"] = counts["residual"] - links["return"]["rows"]
    for scope, block in row["cost"].items():
        c = Counter(block)
        require(
            c.keys() <= {"rows", "groups", "central", "branchDays", "ten", "hundred"}
        )
        require(counts[scope] == c["rows"] and c["central"] <= c["groups"] <= c["rows"])
        require(c["hundred"] <= c["ten"] <= c["branchDays"] <= c["groups"])
        require(bool(c["rows"]) == bool(c["central"]) == bool(c["branchDays"]))
        require(c["groups"] + 9 * c["ten"] + 90 * c["hundred"] <= c["rows"])
    for k in ("central", "groups", "branchDays"):
        c = {scope: block.get(k, 0) for scope, block in row["cost"].items()}
        require(c["allReturns"] <= c["combined"] <= c["residual"] <= c["review"])
        require(c["combined"] <= c["branchOnly"] <= c["review"])


def validate(data):
    require(set(data) == {"sources", "series", "totals"})
    require(data["sources"] == sources())
    reference = bridge.validate(json.loads(bridge.OUT.read_bytes()))
    files = bridge.source()
    require(set(data["series"]) == set(files))
    for key, row in data["series"].items():
        require(set(row) == set(PERIODS))
        days = files[key][1]
        split = len(days) * 2 // 3
        check_row(row["early"], days[:split])
        check_row(row["late"], days[split:])
        combined = retail.roll(row.values())
        earlier = reference["series"][key]
        require(combined["scope"] == earlier["scope"])
        require(
            sum(v.get("rows", 0) for v in combined["links"].values())
            == earlier["sizes"]["all"]["pairs"]
        )
    require(data["totals"] == totals(data["series"]))
    return data


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = validate(replay())
        OUT.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
    else:
        data = validate(json.loads(OUT.read_bytes()))
        if args.replay:
            require(data == validate(replay()))
    for key, row in data["totals"].items():
        print(
            key,
            row["scope"]["days"],
            "lists. Rows / local groups / hypothetical pooled groups",
        )
        for scope in SCOPES:
            c = Counter(row["cost"][scope])
            print(scope, c["rows"], c["groups"], c["central"])


if __name__ == "__main__":
    main()
