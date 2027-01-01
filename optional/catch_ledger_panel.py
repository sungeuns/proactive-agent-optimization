"""Check which public ID transitions are invisible at different field depths."""

import argparse
import hashlib
import json
import multiprocessing
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import NamedTuple

from . import catch_origin_panel as prior

retail = prior.retail
ROOT = retail.ROOT
PLAN = ROOT / "research/catch-ledger-panel-plan.ko.md"
OUT = ROOT / "results/measured/catch-ledger-panel.json"
PIN = "4705841c0eacf2fe18f881edcb1f37f0445df6a16209249d33e1c1248e714514"
GAPS = ("day", "calendar", "branchGap", "productGap")
MULT = ("single", "multi")
EVENTS = ("retain", "return", "first")
SKIP = {
    "promotionid",
    "promotionupdatedate",
    "promotionupdatetime",
    "promotionstartdate",
    "promotionstartdatetime",
    "promotionenddate",
    "promotionenddatetime",
}


def require(ok):
    if not ok:
        raise ValueError("Invalid ledger evidence")


class Capture(retail.nativehistory.Capture):
    """Compare fields locally. Do not persist any digest or individual record."""

    def __init__(self):
        super().__init__()
        self.more = {}

    def clear(self):
        super().clear()
        self.more.clear()

    def add(self, row):
        key = row["chainid"], row["storeid"], row["promotionid"]
        if key not in self:
            full = tuple(sorted((k, v) for k, v in row.items() if k not in SKIP))
            raw = json.dumps(full, ensure_ascii=False, separators=(",", ":")).encode()
            self.more[key] = row["promotiondescription"], hashlib.sha256(raw).digest()
        super().add(row)


class Terms(NamedTuple):
    price: int
    end: str
    start: str
    description: str
    extra: bytes


def observe(path, day, sha, size):
    cap = Capture()
    when, valid, audit = retail.nativehistory.h.read(path, cap)
    require(audit["sha256"] == sha and str(when) == day and audit["bytes"] == size)
    stores = defaultdict(lambda: defaultdict(dict))
    for key, offer in valid.items():
        if not offer.start <= when < offer.end or not cap[key]:
            continue
        graph = stores[key[:2]]
        for sku, price in cap[key].items():
            amount = price * 10000
            require(
                int(amount) == amount
                and 0 < amount < 2**53
                and key[-1] not in graph[sku]
            )
            graph[sku][key[-1]] = Terms(
                int(amount), str(offer.end), str(offer.start), *cap.more[key]
            )
    return stores


def match(old, current):
    """Longest matching prefix against any previous entry, never a synthetic mix."""
    return max(
        next((i for i, (a, b) in enumerate(zip(v, current, strict=True)) if a != b), 5)
        for v in old.values()
    )


@dataclass
class Branch:
    previous: dict = field(default_factory=dict)
    pair: set = field(default_factory=set)
    codes: set = field(default_factory=set)
    last: int = -1
    streak: int = 0

    def compare(self, i, day, graph, result):
        if self.last + 1 != i:
            self.streak = i
        current = set()
        clusters = defaultdict(set)
        for sku, now in graph.items():
            current.update(now)
            prev = self.previous.get(sku)
            self.previous[sku] = i, day, now
            if prev is None:
                result["base"]["initial" if self.last < 0 else "newSku"] += len(now)
                self.pair.update((sku, p) for p in now)
                continue
            j, then, old = prev
            require(i > j and day > then)
            if j + 1 == i:
                gap = "day" if (day - then).days == 1 else "calendar"
            else:
                gap = "branchGap" if j < self.streak else "productGap"
            multi = "single" if len(old) == len(now) == 1 else "multi"
            for p, v in now.items():
                if p in old:
                    kind = "retain"
                elif (sku, p) in self.pair:
                    kind = "return"
                else:
                    kind = "first"
                self.pair.add((sku, p))
                key = gap + "." + multi + "." + kind
                c = result["cells"].setdefault(key, Counter())
                c["rows"] += 1
                depth = match(old, v)
                c["m" + str(depth)] += 1
                if kind == "retain":
                    former = old[p]
                    if former[1:3] != v[1:3]:
                        c["dateChange"] += 1
                        if former.price == v.price:
                            c["samePriceDateChange"] += 1
                        if former.end <= v.start or former.start >= v.end:
                            c["disjoint"] += 1
                    if former[:3] == v[:3]:
                        c["unchanged"] += 1
                    continue
                if old.keys().isdisjoint(now):
                    c["replace"] += 1
                    if depth >= 3:
                        c["replaceSame"] += 1
                if kind == "first":
                    if p in self.codes:
                        c["knownCode"] += 1
                    if depth >= 3:
                        clusters[key].add(p)
                        if p in self.codes:
                            c["hiddenKnownCode"] += 1
                        if depth == 5:
                            clusters[key + "-full"].add(p)
        for label, codes in clusters.items():
            key, suffix = (
                (label[:-5], "Full") if label.endswith("-full") else (label, "")
            )
            c = result["cells"][key]
            c["groups" + suffix] += len(codes)
            c["branchDays" + suffix] += 1
        self.codes.update(current)
        self.last = i


def snapshot(state, i, day, stores):
    result = {"base": Counter(days=1), "cells": {}}
    for branch, graph in stores.items():
        if graph:
            state.setdefault(branch, Branch()).compare(i, day, graph, result)
    return result


def panel(files):
    days = []
    state = {}
    for i, f in enumerate(files):
        days.append(snapshot(state, i, date.fromisoformat(f[1]), observe(*f)))
    cut = len(days) * 2 // 3
    return {"early": retail.roll(days[:cut]), "late": retail.roll(days[cut:])}


def sources():
    require(retail.digest(prior.OUT) == PIN)
    return {
        "origin": PIN,
        "program": retail.digest(Path(__file__)),
        "plan": retail.digest(PLAN),
    }


def replay():
    inputs = sources()
    panels = {k: files for k, (_, files) in prior.bridge.source().items()}
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        series = dict(zip(panels, pool.map(panel, panels.values()), strict=True))
    require(inputs == sources())
    return {"sources": inputs, "series": series, "totals": prior.totals(series)}


def combine(row, gaps=GAPS, multiplicity=MULT, kinds=EVENTS):
    out = Counter()
    for key, counts in row["cells"].items():
        g, m, k = key.split(".")
        if g in gaps and m in multiplicity and k in kinds:
            out.update(counts)
    return out


def equal(c, depth):
    return sum(c.get("m" + str(i), 0) for i in range(depth, 6))


def check_row(row, reference):
    require(set(row) == {"base", "cells"})
    base = Counter(row["base"])
    require(set(base) <= {"days", "initial", "newSku"})
    links = {k: Counter(v) for k, v in reference["links"].items()}
    require(
        base["days"] == reference["scope"]["days"]
        and base["initial"] == links["first"]["rows"]
        and base["newSku"] == links["newSku"]["rows"]
    )
    legal = {f"{g}.{m}.{k}" for g in GAPS for m in MULT for k in EVENTS}
    require(row["cells"].keys() <= legal)
    for k, v in row["cells"].items():
        _g, m, event = k.split(".")
        c = Counter(v)
        fields = {"rows", *(f"m{i}" for i in range(6))}
        require(c["rows"] == equal(c, 0))
        if event == "retain":
            fields.update(
                ("dateChange", "samePriceDateChange", "disjoint", "unchanged")
            )
            require(
                max(c["disjoint"], c["samePriceDateChange"])
                <= c["dateChange"]
                <= c["rows"] - c["unchanged"]
            )
            require(c["samePriceDateChange"] + c["unchanged"] <= equal(c, 1))
            require(c["unchanged"] <= equal(c, 3))
            if m == "single":
                require(
                    c["unchanged"] == equal(c, 3)
                    and c["unchanged"] + c["samePriceDateChange"] == equal(c, 1)
                )
        else:
            fields.update(("replace", "replaceSame"))
            require(c["replaceSame"] <= min(c["replace"], equal(c, 3)))
            require(c["replace"] - c["replaceSame"] <= c["rows"] - equal(c, 3))
            if m == "single":
                require(c["replace"] == c["rows"])
            if event == "first":
                fields.update(
                    (
                        "knownCode",
                        "hiddenKnownCode",
                        "branchDays",
                        "groups",
                        "branchDaysFull",
                        "groupsFull",
                    )
                )
                require(c["hiddenKnownCode"] <= min(c["knownCode"], equal(c, 3)))
                require(
                    c["knownCode"] - c["hiddenKnownCode"] <= c["rows"] - equal(c, 3)
                )
                for suffix, depth in (("", 3), ("Full", 5)):
                    n = equal(c, depth)
                    require(c["branchDays" + suffix] <= c["groups" + suffix] <= n)
                    require(bool(c["branchDays" + suffix]) == bool(n))
                require(
                    c["branchDaysFull"] <= c["branchDays"]
                    and c["groupsFull"] <= c["groups"]
                )
        require(set(v) <= fields)
    changed = combine(row, kinds=("first", "return"))
    require(changed["rows"] == links["replace"]["rows"] + links["add"]["rows"])
    require(changed["replace"] == links["replace"]["rows"])
    require(changed["replaceSame"] == links["replace"]["sameTerms"])
    require(
        equal(changed, 3) == links["replace"]["sameTerms"] + links["add"]["sameTerms"]
    )
    back = combine(row, kinds=("return",))
    require(back["rows"] == links["replace"]["seenPair"] + links["add"]["seenPair"])
    require(back["replace"] == links["replace"]["seenPair"])
    signal = combine(row, multiplicity=("single",), kinds=("first",))
    require(
        signal["rows"] == links["replace"]["signal"]
        and signal["knownCode"] == links["replace"]["signalEstablishedId"]
        and equal(signal, 3) == links["replace"]["signalSameTerms"]
    )
    retained = combine(row, kinds=("retain",))
    edits = ("start", "extend", "shorten")
    require(retained["dateChange"] == sum(links[k]["rows"] for k in edits))
    require(
        retained["samePriceDateChange"] == sum(links[k]["samePrice"] for k in edits)
    )
    require(
        retained["rows"]
        == retained["dateChange"] + retained["unchanged"] + links["price"]["rows"]
    )
    require(retained["unchanged"] == links["return"]["rows"] + links["stable"]["rows"])
    for gaps, field_name in (
        (GAPS[1:], "calendarGap"),
        (GAPS[2:], "gap"),
        (("branchGap",), "branchGap"),
    ):
        require(
            combine(row, gaps)["rows"] == sum(c[field_name] for c in links.values())
        )
        require(
            combine(row, gaps, kinds=("first", "return"))["rows"]
            == links["replace"][field_name] + links["add"][field_name]
        )
    require(
        combine(row, GAPS[2:], kinds=("retain",))["unchanged"]
        == links["return"]["rows"]
    )


def validate(data):
    require(
        set(data) == {"sources", "series", "totals"} and data["sources"] == sources()
    )
    reference = prior.validate(json.loads(prior.OUT.read_bytes()))
    require(data["series"].keys() == reference["series"].keys())
    for k, series in data["series"].items():
        require(set(series) == set(prior.PERIODS))
        for period, row in series.items():
            check_row(row, reference["series"][k][period])
    totals = prior.totals(data["series"])
    require(
        json.dumps(data["totals"], sort_keys=True) == json.dumps(totals, sort_keys=True)
    )
    return data


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        evidence = validate(replay())
        with OUT.open("x") as stream:
            stream.write(
                json.dumps(evidence, sort_keys=True, separators=(",", ":")) + "\n"
            )
    else:
        evidence = validate(json.loads(OUT.read_bytes()))
        if args.replay:
            require(evidence == validate(replay()))
    for label, row in evidence["totals"].items():
        print(label, "days", row["base"]["days"])
        for gap in (*GAPS, "all"):
            gaps = GAPS if gap == "all" else (gap,)
            for m in MULT:
                n = combine(row, gaps, (m,))
                a = combine(row, gaps, (m,), ("first",))
                print(
                    gap,
                    m,
                    n["rows"],
                    equal(n, 3),
                    a["rows"],
                    *(equal(a, k) for k in range(1, 6)),
                    a["groups"],
                    a["branchDays"],
                )


if __name__ == "__main__":
    main()
