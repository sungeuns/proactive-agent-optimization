"""Exact public price schedules under several fee visibility contracts. Aggregates only."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import stow_transfer as old
from .fold import digest

OUT = old.OUT.with_name("sieve-transfer.json")
PLAN = old.PLAN.with_name("sieve-transfer-plan.ko.md")
PIN = "b127a437c770e3d8ac9af2d0f50f0525c7f7c900e581b1dbccacf323d6c74d50"
RATES = old.RATES
SCENARIOS = old.SCENARIOS
RULES = ("drop2", "five2")
POLICIES = {
    "full": ("none", "none"),
    "sku": ("sku", "none"),
    "unit": ("none", "unit"),
    "shipping": ("none", "shipping"),
    "floor": ("none", "floor"),
    "sku_unit": ("sku", "unit"),
    "sku_shipping": ("sku", "shipping"),
    "sku_floor": ("sku", "floor"),
    "shared": ("class", "none"),
    "shared_floor": ("class", "floor"),
    "stale": ("stale", "none"),
}
MEASURES = (
    "rows",
    "over",
    "dominated",
    "reuse",
    "carts",
    "posts",
    "lost",
    "extra",
    "wrong",
)


def boundary(unit, epoch, proof):
    """A certified minimum only. Unknown waiver applicability forces a zero floor for delivery."""
    if proof == "unit" or epoch == 1:
        return unit
    return unit + (250 if unit < 2000 else 0) + (100 if proof == "floor" else 0)


def schedule(observations, high, rule, policy, quote, free):
    memo, proof = POLICIES[policy]
    ceiling = {
        k: (v - 1 if rule == "drop2" else v * 95 // 100) for k, v in high.items()
    }
    require(rule in RULES)
    minima, saved, issued = {}, {}, {}
    counts = dict.fromkeys(MEASURES, 0)
    for tick, sku, p in observations:
        counts["rows"] += 1
        epoch = tick // 28
        prior = minima.setdefault(sku, [])
        if proof != "none":
            lower = boundary(p, epoch, proof)
            if lower > ceiling[sku]:
                counts["over"] += 1
                continue
            if len(prior) == 2 and lower >= prior[-1]:
                counts["dominated"] += 1
                continue
        key = None
        if memo == "sku":
            key = (sku, epoch, p < 2000)
        elif memo == "class":
            key = (sku in free, epoch, p < 2000)
        elif memo == "stale":
            key = (sku, p)
        if key is not None and key in saved:
            value = p + saved[key]
            counts["reuse"] += 1
        else:
            value = quote(tick, sku)
            counts["carts"] += 1
            if key is not None:
                saved[key] = value - p
        if value <= ceiling[sku] and (len(prior) < 2 or value < prior[-1]):
            issued[tick, sku] = value
            prior.append(value)
            prior.sort()
            del prior[2:]
    counts["posts"] = len(issued)
    return issued, counts


def changes(observations):
    last = {}
    out = Counter(first=0, unit=0, revision=0, both=0, same=0)
    for t, k, p in observations:
        now = (p, t // 28, p < 2000)
        if k not in last:
            key = "first"
        else:
            old_state = last[k]
            change_price = p != old_state[0]
            change_version = now[1:] != old_state[1:]
            key = (("same", "revision"), ("unit", "both"))[change_price][change_version]
        out[key] += 1
        last[k] = now
    return dict(out)


def sample(users, daily, slots, free):
    watched = {k for watches in users for k, _, _ in watches}
    highs = {k: v[0] for k, v in old.anchor.anchors(daily, watched).items()}
    obs = [
        (t, k, p)
        for t, slot in enumerate(slots)
        for k, p in slot.items()
        if p and k in watched
    ]
    gold, passing = {}, {rule: {} for rule in RULES}
    eligible = {}
    for k in watched:
        ledger = old.basis.announcements(slots, k, k in free, 0, 1)
        eligible[k] = [(r[0], r[3]) for r in ledger]
        gold.update({(r[0], k): r[3] for r in ledger})
        for rule, ticks in old.schedules(ledger, highs[k]).items():
            if rule in RULES:
                passing[rule].update({(t, k): gold[t, k] for t in ticks})
    output = {"changes": changes(obs)}
    for rule, target in passing.items():
        results = {}
        for method in POLICIES:
            sent, rec = schedule(
                obs, highs, rule, method, lambda t, k: gold[t, k], free
            )
            if method != "stale":
                require(sent == target)
            rec["lost"] = len(target.keys() - sent.keys())
            rec["extra"] = len(sent.keys() - target.keys())
            rec["wrong"] = sum(
                target[k] != sent[k] for k in target.keys() & sent.keys()
            )
            results[method] = rec
        counts = Counter(first=0, second=0, attempts=0, bundles=0)
        when = {k: set() for k in watched}
        for t, k in target:
            when[k].add(t)
        for watches in users:
            ticks = set()
            for sku, cap, _ in watches:
                due = [t for t, p in eligible[sku] if p <= cap][:2]
                require(all(t in when[sku] for t in due))
                counts["first"] += int(bool(due))
                counts["second"] += int(len(due) > 1)
                counts["attempts"] += len(when[sku])
                ticks.update(when[sku])
            counts["bundles"] += len(ticks)
        output[rule] = {"watch": dict(counts), "policies": results}
    return output


def window(panel):
    people, daily, slots = panel
    cohort = old.enroll(people, daily)
    free = {
        k
        for _, w in cohort
        for k, _, _ in w
        if old.pool.assignment("unsignalled-products", k)[0] < 5
    }
    output = {}
    for scenario, path in zip(SCENARIOS, (slots, old.adjust(slots)), strict=True):
        output[scenario] = {
            str(r): sample([w for draw, w in cohort if draw < r], daily, path, free)
            for r in RATES
        }
    return output


def sources():
    return {
        p.name: digest(p)
        for p in [PLAN, old.OUT, Path(old.__file__), Path(old.basis.__file__)]
    }


def build(path):
    panels, counts = old.panels(path)
    return {
        "source": old.SHA,
        "sources": sources(),
        "data": counts,
        "windows": {date: window(panel) for date, panel in panels.items()},
    }


def totals(data, scenario, rate, rule="drop2"):
    changes_, watches = Counter(), Counter()
    policies = {m: Counter() for m in POLICIES}
    for win in data["windows"].values():
        row = win[scenario][str(rate)]
        changes_.update(row["changes"])
        watches.update(row[rule]["watch"])
        for m, counts in row[rule]["policies"].items():
            policies[m].update(counts)
    return changes_, watches, policies


def costs(stats, watches, policies, setup="owner"):
    entry = {"owner": stats["users"], "prior": 0, "cart": 3 * stats["pairs"]}[setup]
    common = entry + 3 * watches["first"]
    fixed = common + watches["bundles"]
    direct = common + stats["read_bundles"] + 3 * stats["learn"]
    return {
        "poll": direct,
        "allowed": (direct // 10 - fixed) // 3,
        "previous": fixed + 3 * stats["prep"],
        **{m: fixed + 3 * p["carts"] for m, p in policies.items() if m != "stale"},
    }


def check(data):
    ref = old.load()
    require(
        data["source"] == old.SHA
        and data["sources"] == sources()
        and data["data"] == ref["data"]
    )
    require(set(data["windows"]) == set(ref["windows"]))
    for date, win in data["windows"].items():
        require(set(win) == set(SCENARIOS))
        for scenario, rows in win.items():
            prev = ref["windows"][date][scenario]
            require(set(rows) == set(map(str, RATES)))
            for rate, row in rows.items():
                status = row["changes"]
                require(set(status) == {"first", "unit", "revision", "same", "both"})
                require(all(type(n) is int and n >= 0 for n in status.values()))
                require(status["first"] <= prev[rate]["counts"]["products"])
                for rule in RULES:
                    watch = row[rule]["watch"]
                    reference = prev[rate]["methods"][rule]
                    require(set(watch) == {"first", "second", "attempts", "bundles"})
                    require(
                        all(
                            type(n) is int and n == reference[k]
                            for k, n in watch.items()
                        )
                    )
                    policies = row[rule]["policies"]
                    require(set(policies) == set(POLICIES))
                    for name, rec in policies.items():
                        require(set(rec) == set(MEASURES))
                        require(all(type(n) is int and n >= 0 for n in rec.values()))
                        require(
                            rec["rows"]
                            == sum(status.values())
                            == sum(
                                rec[k] for k in ("over", "dominated", "reuse", "carts")
                            )
                        )
                        require(rec["posts"] <= rec["rows"])
                        require(
                            rec["posts"] + rec["lost"] - rec["extra"]
                            == reference["posts"]
                        )
                        require(rec["wrong"] <= rec["posts"] - rec["extra"])
                        memo, proof = POLICIES[name]
                        if name != "stale":
                            require(rec["lost"] == rec["extra"] == rec["wrong"] == 0)
                        if memo == "none":
                            require(rec["reuse"] == 0)
                        if proof == "none":
                            require(rec["over"] == rec["dominated"] == 0)
                    for seq in (
                        ("shared_floor", "shared", "sku", "full"),
                        (
                            "shared_floor",
                            "sku_floor",
                            "sku_shipping",
                            "sku_unit",
                            "sku",
                        ),
                        ("sku_floor", "floor", "shipping", "unit", "full"),
                    ):
                        values = [policies[m]["carts"] for m in seq]
                        require(values == sorted(values))
                    require(policies["shared"]["carts"] <= prev["prep"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def report(data):
    ref = old.load()
    for scenario in SCENARIOS:
        for rate in RATES:
            c, _ = old.totals(ref, scenario, rate)
            for rule in RULES:
                changed, users, cells = totals(data, scenario, rate, rule)
                print(scenario, rate, rule, dict(changed), dict(users))
                print("carts", {m: r["carts"] for m, r in cells.items()})
                print(
                    "stale", {k: cells["stale"][k] for k in ("lost", "extra", "wrong")}
                )
                print("owner", costs(c, users, cells))
                print("prior", costs(c, users, cells, "prior"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electronics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.electronics:
        require(build(args.electronics) == data)
    report(data)


if __name__ == "__main__":
    main()
