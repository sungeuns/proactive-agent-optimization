"""Replay late published retail campaigns with real date cutoffs. Non-commercial research only."""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations

from . import catch_batch_history as prior

panel = prior.panel
ROOT = prior.ROOT
FILE = ROOT / "results/measured/catch-echo-history.json"
PLAN = ROOT / "research/catch-echo-history-plan.ko.md"
PLAN_HASH = "b989cb39f42f647b1545d3c4a0af34cb9cf44149b32ee3fbb2adbf73253fa930"
PIN = "60c9ca7521fddc589325f701dde3231d5434fa86cd45c7a1d3f1d9002572b419"
CREDIT = {
    "source": "OpenIsraeliSupermarkets and erlichsefi. Israeli supermarkets, PromoFull.",
    "links": [
        "https://github.com/OpenIsraeliSupermarkets/daily-publish-supermarket-data",
        "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024",
    ],
    "license": "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/",
    "changes": "Aggregate local ranks and price bands for hypothetical watch lists. Non-commercial research only.",
}


def need(test):
    if not test:
        raise ValueError("Inconsistent promotion cache evidence")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sources():
    need(prior.digest(PLAN) == PLAN_HASH and prior.digest(panel.OUT) == panel.PIN)
    return json.loads(panel.OUT.read_bytes())["source"]


def trace(key, pages, base):
    origin = pages[0].day
    campaigns, prices, recs = {}, {}, []
    for page in pages:
        if key[0] not in page.stores:
            recs.append((-1,))
        elif key not in page.rates:
            recs.append((-2,))
        elif (item := prior.unique(page.rates[key])) is None:
            recs.append((-3,))
        else:
            price, number, offer = item
            recs.append(
                (
                    campaigns.setdefault((number, offer.start), len(campaigns)),
                    int(offer.start > origin),
                    prices.setdefault(price, len(prices)),
                    0 if price * 100 <= base * 95 else 1 if price <= base else 2,
                    (offer.end - origin).days,
                )
            )
    return tuple(recs)


def extract_block(label):
    name, lo, hi = prior.BLOCKS[label]
    meta = sources()[name]
    selected = {r["day"]: r for r in meta["files"]}
    pages = []
    for day in meta["days"][lo:hi]:
        record = selected[day["date"]]
        path = panel.path_for(ROOT / "artifacts", name, record["version"])
        info, state = panel.parse(path)
        need({"version": record["version"], **info} == record)
        need(str(state.day) == day["date"] and len(state.stores) == day["branches"])
        need(sum(len(v) == 1 for v in state.rates.values()) == day["valid"])
        pages.append(state)
    branches = defaultdict(Counter)
    for key, options in pages[0].rates.items():
        if item := prior.unique(options):
            branches[key[0]][trace(key, pages, item[0])] += 1
    print("Replayed", label, file=sys.stderr, flush=True)
    return {
        "days": [(s.day - pages[0].day).days for s in pages],
        "branches": sorted(
            [[[path, n] for path, n in sorted(b.items())] for b in branches.values()]
        ),
    }


def extract():
    labels = sorted(prior.BLOCKS)
    return json.loads(
        encode(
            {
                "credit": CREDIT,
                "source": panel.PIN,
                "plan": PLAN_HASH,
                "blocks": {k: extract_block(k) for k in labels},
            }
        )
    )


def indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def eligible(state, tier):
    return len(state) == 5 and state[1] == 1 and state[3] <= tier


def events(days, path, tier):
    """The deadline is fixed at first eligible observation, not revised in hindsight."""
    active = {}
    for t, state in enumerate(path):
        if eligible(state, tier):
            deadline, mask = active.setdefault(state[0], (state[4], 0))
            if days[t] < deadline:
                active[state[0]] = deadline, mask | (1 << t)
    return active


def signal(days, path, tier, lag):
    """One stale first mention per qualifying campaign. No lookahead."""
    seen = set()
    mask = 0
    for t in range(lag, len(days)):
        state = path[t - lag]
        if eligible(state, tier) and state[0] not in seen:
            mask |= 1 << t
            seen.add(state[0])
    return mask


def stale(days, path, hints, lag, active, counts, n):
    # Evaluate proposed first displays independently of the rechecking strategies.
    for i in indices(hints):
        old, new = path[i - lag], path[i]
        if old[4] <= days[i]:
            verdict = "expired"
        elif new[0] < 0:
            verdict = {-1: "no_store", -2: "no_item", -3: "conflict"}[new[0]]
        elif old[0] != new[0]:
            verdict = "replaced"
        elif old[2] != new[2]:
            verdict = "price"
        else:
            need(active[old[0]][1] & (1 << i))
            verdict = "correct"
        counts[verdict] += n
        counts["proposed"] += n
        counts["age_days"] += n * (days[i] - days[i - lag])


def schedule(days, branch, budget, mode, hints=0, outcomes=None):
    indices_all = list(range(1, len(days)))
    need(0 < budget <= len(indices_all))
    if mode == "signal":
        selected = list(indices(hints))[:budget]
    elif mode == "fill":
        selected = []
        for i in indices_all:
            if len(selected) == budget:
                break
            if (hints & (1 << i)) or len(days) - i == budget - len(selected):
                selected.append(i)
    elif mode == "edges":
        selected = [
            1 + i * (len(indices_all) - 1) // max(1, budget - 1) for i in range(budget)
        ]
    elif mode == "early":
        selected = indices_all[:budget]
    elif mode == "late":
        selected = indices_all[-budget:]
    elif mode in ("spread", "expiry"):
        spacing = [
            1 + ((2 * i + 1) * len(indices_all) - 1) // (2 * budget)
            for i in range(budget)
        ]
        if mode == "spread":
            selected = spacing
        else:
            weights = Counter()
            for path, n in branch:
                edge = next((i for i in indices_all if days[i] >= path[0][4]), None)
                if edge is not None:
                    weights[edge] += n
            priority = sorted(weights, key=lambda i: (-weights[i], i))
            selected = list(dict.fromkeys(priority + spacing))[:budget]
    elif mode == "oracle":

        def objective(picks):
            mask = sum(1 << i for i in picks)
            return (
                sum(n for m, n in outcomes.items() if m & mask),
                sum(n for m, n in outcomes.items() if (m & -m) & mask),
            )

        selected = max(combinations(indices_all, budget), key=objective)
    else:
        raise ValueError("Unknown schedule")
    return sum(1 << i for i in selected)


def bucket():
    return Counter(
        dict.fromkeys(
            (
                "events",
                "first",
                "caught",
                "missed",
                "delay_days",
                "closed",
                "closed_caught",
                "closed_first",
                "list",
                "item",
                "slots",
                "cache",
                "initial",
            ),
            0,
        )
    )


def score_events(out, days, active, sampled, n):
    for deadline, mask in active.values():
        closed = deadline <= days[-1]
        out["events"] += n
        out["closed"] += n * closed
        if not mask & sampled:
            out["missed"] += n
            continue
        true = next(indices(mask))
        hit = next(indices(mask & sampled))
        delay = days[hit] - days[true]
        out["caught"] += n
        out["first"] += n * (delay == 0)
        out["delay_days"] += n * delay
        out["closed_caught"] += n * closed
        out["closed_first"] += n * (closed and delay == 0)


def branch_score(days, branch, tier, lag, budgets):
    horizon = len(days) - 1
    all_days = (1 << len(days)) - 2
    known = live = repeats = 0
    rows = []
    watches = sum(n for _, n in branch)
    states = Counter()
    stale_counts = Counter(
        dict.fromkeys(
            (
                "proposed",
                "correct",
                "expired",
                "replaced",
                "price",
                "no_store",
                "no_item",
                "conflict",
                "age_days",
            ),
            0,
        )
    )
    outcomes = Counter()
    for path, n in branch:
        for state in path[1:]:
            states[
                {-1: "no_store", -2: "no_item", -3: "conflict"}.get(state[0], "unique")
            ] += n
        active = events(days, path, tier)
        hints = signal(days, path, tier, lag)
        known |= hints
        stale(days, path, hints, lag, active, stale_counts, n)
        if active:
            open_hints = sum(
                1 << t for t in indices(hints) if days[t] < path[t - lag][4]
            )
            all_hints = sum(
                1 << t for t in range(lag, len(days)) if eligible(path[t - lag], tier)
            )
            live |= open_hints
            repeats |= all_hints
            rows.append((active, hints, open_hints, all_hints, n))
            for _, mask in active.values():
                outcomes[mask] += n
    policies = {
        "origin": (all_days, False, False),
        "candidate": (known, True, True),
        "catalog": (known, False, True),
        "candidate_live": (live, True, True),
        "catalog_live": (live, False, True),
        "candidate_repeat": (repeats, True, True),
        "catalog_repeat": (repeats, False, True),
    }
    for budget in budgets:
        same = schedule(days, branch, budget, "signal", known)
        policies[f"candidate_{budget}"] = same, True, True
        policies[f"catalog_{budget}"] = same, False, True
        policies[f"fill_{budget}"] = (
            schedule(days, branch, budget, "fill", known),
            False,
            True,
        )
        for mode in ("early", "late", "spread", "expiry", "edges", "oracle"):
            picks = schedule(days, branch, budget, mode, outcomes=outcomes)
            policies[f"{mode}_{budget}"] = picks, False, False
    scores = {}
    for mode, (picks, individual, cache) in policies.items():
        s = bucket()
        s["initial"] = 1
        s["cache"] = horizon * int(cache)
        if not individual:
            s["list"] = picks.bit_count()
            s["slots"] = s["list"] * watches
        for active, hints, open_hints, all_hints, n in rows:
            if mode == "candidate_live":
                hints = open_hints
            if mode == "candidate_repeat":
                hints = all_hints
            checks = picks & hints if individual else picks
            if individual:
                s["item"] += checks.bit_count() * n
                s["slots"] += checks.bit_count() * n
            score_events(s, days, active, checks, n)
        scores[mode] = s
    return {
        "audit": states + Counter(branches=1, watches=watches, days=horizon),
        "stale": stale_counts,
        **scores,
    }


def combine(results):
    total = defaultdict(Counter)
    for row in results:
        for key, counts in row.items():
            total[key].update(counts)
    return dict(total)


def compute(doc, tier=1, lag=1, budgets=(1, 2, 3)):
    need(tier in (0, 1, 2) and lag in (1, 2, 3))
    by_block = {
        label: combine(
            branch_score(block["days"], branch, tier, lag, budgets)
            for branch in block["branches"]
        )
        for label, block in doc["blocks"].items()
    }
    return combine(by_block.values()), by_block


def validate(doc):
    meta = sources()
    need(set(doc) == {"credit", "source", "plan", "blocks"})
    need(
        doc["credit"] == CREDIT
        and doc["plan"] == PLAN_HASH
        and doc["source"] == panel.PIN
    )
    need(set(doc["blocks"]) == set(prior.BLOCKS))
    for label, block in doc["blocks"].items():
        need(set(block) == {"days", "branches"})
        name, lo, hi = prior.BLOCKS[label]
        days = block["days"]
        dates = [date.fromisoformat(x["date"]) for x in meta[name]["days"][lo:hi]]
        need(days == [(d - dates[0]).days for d in dates])
        need(0 < len(block["branches"]) <= meta[name]["days"][lo]["branches"])
        for branch in block["branches"]:
            need(branch and branch == sorted(branch))
            for path, n in branch:
                need(type(n) is int and n > 0 and len(path) == len(days))
                need(path[0][:4] == [0, 0, 0, 1])
                ids, prices = {}, {}
                for day, state in zip(days, path, strict=True):
                    need(all(type(x) is int for x in state))
                    if len(state) == 1:
                        need(state[0] in (-1, -2, -3))
                        continue
                    need(len(state) == 5)
                    key, new, price, tier, end = state
                    need(0 <= key <= len(ids) and 0 <= price <= len(prices))
                    need(new in (0, 1) and tier in (0, 1, 2) and end > day)
                    need(
                        ids.setdefault(key, new) == new
                        and prices.setdefault(price, tier) == tier
                    )


def verify(doc):
    validate(doc)
    need(hashlib.sha256(encode(doc)).hexdigest() == PIN)
    results, blocks = compute(doc)
    for scores in [results, *blocks.values()]:
        origin = scores["origin"]
        hints = scores["stale"]
        need(
            sum(
                hints[k]
                for k in (
                    "correct",
                    "expired",
                    "replaced",
                    "price",
                    "conflict",
                    "no_store",
                    "no_item",
                )
            )
            == hints["proposed"]
        )
        need(hints["proposed"] == scores["candidate"]["item"])
        need(origin["events"] == origin["first"] == origin["caught"])
        for policy, counts in scores.items():
            if policy in ("audit", "stale"):
                continue
            need(
                counts["events"]
                == origin["events"]
                == counts["caught"] + counts["missed"]
            )
            need(
                counts["closed_first"]
                <= counts["closed_caught"]
                <= counts["closed"]
                <= counts["events"]
            )
            need(
                counts["first"] <= counts["caught"]
                and counts["closed_caught"] <= counts["caught"]
            )
        for b in (1, 2, 3):
            for mode in (
                "candidate",
                "catalog",
                "spread",
                "early",
                "late",
                "expiry",
                "edges",
                "fill",
            ):
                need(scores[f"{mode}_{b}"]["caught"] <= scores[f"oracle_{b}"]["caught"])
            need(scores[f"candidate_{b}"]["caught"] <= scores[f"catalog_{b}"]["caught"])
    return results, blocks


def sensitivity(doc):
    return {
        f"{tier}-{lag}": compute(doc, tier, lag, ())[0]
        for tier in (0, 1, 2)
        for lag in (1, 2, 3)
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--replay"], ["--report"]))
    doc = json.loads(FILE.read_bytes())
    totals, parts = verify(doc)
    if sys.argv[1:] == ["--replay"]:
        need(encode(extract()) == encode(doc))
    if sys.argv[1:] == ["--report"]:
        print(
            encode(
                {"total": totals, "blocks": parts, "sensitivity": sensitivity(doc)}
            ).decode()
        )
    else:
        print(
            encode(
                {
                    k: totals[k]
                    for k in (
                        "audit",
                        "stale",
                        "candidate",
                        "catalog",
                        "origin",
                        "spread_3",
                    )
                }
            ).decode()
        )
