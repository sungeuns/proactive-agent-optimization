"""Compare shared public catalog pages to actual order compositions, in aggregate."""

import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import retail

ROOT = retail.ROOT
PLAN = ROOT / "research/catch-pool-history-plan.ko.md"
FILE = ROOT / "results/measured/catch-pool-history.json"
START = date(2011, 7, 4)
WEEKS = 21
LABELS = ("all", "tenth", "hundredth", "head", "tail")
PAGES = {"popular": 100, "code": 100, "small": 20}
KEYS = (
    "agents",
    "wanted",
    "signals",
    "unique",
    "personal",
    "identical",
    "distinct_items",
    "union",
    "personal_one",
    "personal_hits",
    "residual",
    "residual_slots",
    "covered",
    "hot_hits",
    "plus_hits",
)
PUBLIC = (
    "active",
    "slots",
    "groups",
    "catalog",
    "local",
    "local_slots",
    "chosen",
    "hits",
)


def need(cond):
    if not cond:
        raise ValueError("Invalid pooled history")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source(rows):
    counts = Counter()
    prior = Counter()
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    days = defaultdict(lambda: defaultdict(set))
    train = set()
    for invoice, code, qty, when, price, country in rows:
        counts["lines"] += 1
        if (
            country != "United Kingdom"
            or invoice.upper().startswith("C")
            or qty <= 0
            or price <= 0
            or not re.fullmatch("[0-9]{5}[A-Za-z]*", code)
        ):
            continue
        counts["uk_valid"] += 1
        d = (when.date() - START).days
        if d < -7:
            train.add((invoice, code))
        elif d < 7 * WEEKS:
            groups[d][invoice][code].add(price)
            days[d][code].add(price)
    prior.update(s for _, s in train)
    counts["training_pairs"] = len(train)
    counts["training_catalog"] = len(prior)
    return counts, prior, groups, days


def layout(keys, width):
    page = {s: i // width for i, s in enumerate(keys)}
    return page, Counter(page.values())


def batches(items):
    names = sorted(items)
    return [tuple(names[i : i + 100]) for i in range(0, len(names), 100)]


def cost(orders, layouts, head=frozenset()):
    exact = set()
    union = set()
    needed = {k: set() for k in layouts}
    basic = Counter(dict.fromkeys(KEYS, 0))
    public = {k: Counter(dict.fromkeys(PUBLIC, 0)) for k in layouts}
    for items in orders:
        parts = batches(items)
        need(parts)
        # Post-hoc. An unconditional top-100 page plus private remainder.
        extra = batches(items.keys() - head)
        hot = sum(v for s, v in items.items() if s in head)
        basic.update(
            residual=len(extra),
            residual_slots=sum(map(len, extra)),
            covered=int(not extra),
            hot_hits=hot,
            plus_hits=hot + (sum(items[s] for s in extra[0]) if extra else 0),
        )
        exact.update(parts)
        union.update(items)
        basic.update(
            agents=1,
            wanted=len(items),
            signals=sum(items.values()),
            personal=len(parts),
            personal_one=len(parts[0]),
            personal_hits=sum(items[s] for s in parts[0]),
        )
        for name, (by, size) in layouts.items():
            out = public[name]
            touched = Counter(by[s] for s in items)
            chosen = min(touched, key=lambda g: (-touched[g], g))
            needed[name].update(touched)
            out.update(
                local=len(touched),
                local_slots=sum(size[i] for i in touched),
                chosen=touched[chosen],
                hits=sum(v for s, v in items.items() if by[s] == chosen),
            )
    basic.update(
        unique=len(union),
        identical=len(exact),
        distinct_items=sum(map(len, exact)),
        union=len(batches(union)),
    )
    for name, (_, size) in layouts.items():
        public[name].update(
            active=len(needed[name]),
            slots=sum(size[i] for i in needed[name]),
            groups=len(size),
            catalog=sum(size.values()),
        )
    return {"base": dict(basic), **{k: dict(v) for k, v in public.items()}}


def summarize(rows):
    counts, prior, groups, days = source(rows)
    rank = sorted(prior, key=lambda s: (-prior[s], s))
    keys = {"popular": rank, "code": sorted(prior), "small": rank.copy()}
    history = []
    seen = set()
    for w in range(WEEKS):
        t = w * 7
        head = set(sorted(prior, key=lambda s: (-prior[s], s))[:100])
        samples = {k: [] for k in LABELS}
        for day in range(t - 7, t):
            new = sorted(days[day].keys() - prior.keys())
            for key in keys.values():
                key.extend(new)
            for invoice, cart in sorted(groups[day].items()):
                need(invoice not in seen)
                seen.add(invoice)
                prior.update(cart.keys())
                items = {}
                for s, prices in cart.items():
                    items[s] = sum(
                        1
                        for d in range(t, t + 7)
                        if len(prices) == 1
                        and len(days[d].get(s, ())) == 1
                        and min(days[d][s]) < min(prices)
                    )
                samples["all"].append(items)
                sample = (
                    int(hashlib.sha256(("pool:" + invoice).encode()).hexdigest(), 16)
                    % 100
                )
                if sample < 10:
                    samples["tenth"].append(items)
                if sample < 1:
                    samples["hundredth"].append(items)
                for name, want in (("head", True), ("tail", False)):
                    sub = {s: n for s, n in items.items() if (s in head) == want}
                    if sub:
                        samples[name].append(sub)
        layouts = {k: layout(keys[k], v) for k, v in PAGES.items()}
        history.append({k: cost(v, layouts, head) for k, v in samples.items()})
    return {
        "source": retail.SHA256,
        "plan": digest(PLAN),
        "counts": dict(counts),
        "history": history,
    }


def nonnegative(table, keys):
    need(set(table) == set(keys))
    need(all(type(v) is int and v >= 0 for v in table.values()))


def check_cost(record):
    need(set(record) == set(PAGES) | {"base"})
    base = record["base"]
    nonnegative(base, KEYS)
    need(base["agents"] <= base["personal"] <= base["wanted"])
    need(
        base["union"]
        == (base["unique"] + 99) // 100
        <= base["identical"]
        <= base["personal"]
    )
    need(
        base["unique"]
        <= base["distinct_items"]
        <= min(100 * base["identical"], base["wanted"])
    )
    need(
        base["agents"]
        <= base["personal_one"]
        <= min(base["wanted"], 100 * base["agents"])
    )
    need(base["personal_hits"] <= base["signals"] <= 7 * base["wanted"])
    need(
        base["covered"] <= base["agents"]
        and base["agents"] - base["covered"] <= base["residual"] <= base["personal"]
    )
    need(
        base["residual"]
        <= base["residual_slots"]
        <= min(base["wanted"], base["residual"] * 100)
    )
    need(base["hot_hits"] <= base["plus_hits"] <= base["signals"])
    for name, width in PAGES.items():
        v = record[name]
        nonnegative(v, PUBLIC)
        need(v["groups"] == (v["catalog"] + width - 1) // width)
        need(v["catalog"] == record["popular"]["catalog"])
        need(base["union"] <= v["active"] <= min(v["groups"], v["local"]))
        need(base["unique"] <= v["slots"] <= min(v["catalog"], v["active"] * width))
        need(base["personal"] <= v["local"] <= base["wanted"])
        need(base["wanted"] <= v["local_slots"] <= width * v["local"])
        need(
            base["agents"]
            <= v["chosen"]
            <= min(base["personal_one"], width * base["agents"])
        )
        need(v["hits"] <= min(7 * v["chosen"], base["signals"]))
    need(record["popular"]["active"] <= record["small"]["active"])
    need(record["popular"]["slots"] >= record["small"]["slots"])
    need(record["popular"]["chosen"] >= record["small"]["chosen"])


def verify(data):
    need(set(data) == {"source", "plan", "counts", "history"})
    need(data["source"] == retail.SHA256 and data["plan"] == digest(PLAN))
    need(data["counts"]["lines"] == 541909 and len(data["history"]) == WEEKS)
    prior = data["counts"]["training_catalog"]
    totals = {k: {m: Counter() for m in ("base", *PAGES)} for k in LABELS}
    for week in data["history"]:
        need(set(week) == set(LABELS))
        for k, v in week.items():
            check_cost(v)
            need(v["popular"]["catalog"] == week["all"]["popular"]["catalog"] >= prior)
            for m in totals[k]:
                totals[k][m].update(v[m])
        prior = week["all"]["popular"]["catalog"]
        for key in ("agents", "wanted", "signals", "unique", "personal"):
            need(
                week["all"]["base"][key]
                >= week["tenth"]["base"][key]
                >= week["hundredth"]["base"][key]
            )
        for key in ("wanted", "signals", "unique"):
            need(
                week["all"]["base"][key]
                == week["head"]["base"][key] + week["tail"]["base"][key]
            )
    need(digest(FILE) == PIN and FILE.read_bytes() == encode(data) + b"\n")
    return totals


PIN = "a3f0c63842320b7fe8ebf7eb88e81730bce2745ae5a3eceffd4ac218ce3c2a36"


def main():
    need(sys.argv[1:] in ([], ["--replay"]))
    current = json.loads(FILE.read_bytes())
    report = verify(current)
    if sys.argv[1:]:
        need(summarize(retail.read_orders()) == current)
        print("All source rows reproduced")
    print(encode(report).decode())


if __name__ == "__main__":
    main()
