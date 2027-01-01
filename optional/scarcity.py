"""Compare independent and coordinated sale alerts. No network or real buyers."""

import argparse
import json
import random
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from tools.scarcity import initialize, run

DEST = Path(__file__).resolve().parents[1] / "results/scarcity.json"
METHODS = ("all", "local", "fixed", "after", "one", "two", "four")
WIDTH = {"one": 1, "two": 2, "four": 4}
REPEATS = 100


def message(cap, rounds, parallel, mode):
    # Fixed fixture grammars, not arbitrary page scrapers. Same merchant authority.
    end = 2 * rounds + 1
    doc = f"<p>할인 DEMO-1 · 97500원 · 1판 · {cap}건 · {parallel}배 · {end}초 종료</p>"
    keys = ("sale", "price", "rev", "limit", "parallel", "end")
    obj = dict(zip(keys, ("DEMO-1", 97500, 1, cap, parallel, end), strict=True))
    if mode == "json":
        return json.loads(json.dumps(obj))
    if mode == "html":
        match = re.fullmatch(
            r"<p>할인 ([A-Z0-9-]+) · (\d+)원 · (\d+)판 · (\d+)건 · (\d+)배 · (\d+)초 종료</p>",
            doc,
        )
        return dict(zip(keys, (match[1], *map(int, match.groups()[1:])), strict=True))
    raise ValueError(mode)


def record(limit, eligible, issued, carts, exchanges):
    require = min(limit, eligible)
    assert 0 <= issued <= eligible <= 100 and issued <= carts <= 100
    return Counter(
        target=require,
        issued=issued,
        within=min(issued, limit),
        missed=max(0, require - issued),
        excess=max(0, issued - limit),
        silent=eligible - issued,
        carts=carts,
        exchange=exchanges,
    )


def compare(groups, limit, rounds, method, mode="html"):
    n = len(groups)
    eligible = sum(map(sum, groups))
    if method == "all":
        return record(limit, eligible, eligible, 100, 0)
    if method in WIDTH:
        return pooled(groups, limit, rounds, method, mode, eligible)
    if method not in METHODS:
        raise ValueError(method)
    # Each service knows its allowance before checking carts. Only "after" learns
    # of a global stop, assumed instantaneous, with at most one reply per service.
    targets = [
        limit if method != "fixed" else limit // n + int(i < limit % n)
        for i in range(n)
    ]
    pos = [0] * n
    carts = exchanges = issued = 0
    for _ in range(rounds):
        for i, group in enumerate(groups):
            checks = group[pos[i] : pos[i] + targets[i]]
            pos[i] += len(checks)
            carts += len(checks)
            passed = sum(checks)
            targets[i] -= passed
            issued += passed
            if method == "after":
                exchanges += int(passed > 0)
        if method == "after" and issued >= limit:
            issued = limit
            break
    return record(limit, eligible, issued, carts, exchanges)


def pooled(groups, limit, rounds, method, mode, eligible):
    notice = message(limit, rounds, WIDTH[method], mode)
    if notice.pop("price") != 97500:
        raise ValueError("Unexpected price")
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        initialize(db)
        code, version = notice.pop("sale"), notice.pop("rev")

        def act(action, at, **args):
            return run(db, dict(op=action, sale=code, rev=version, at=at, **args))

        act("publish", 0, **notice)
        used = [0] * len(groups)
        exchanges = issued = 0
        for t in range(rounds):
            ready = [
                [i + 1, len(g) - used[i]]
                for i, g in enumerate(groups)
                if len(g) > used[i]
            ]
            if not ready or issued == limit:
                break
            tickets = act("offer", 2 * t + 1, ready=ready, turn=t + 1)["checks"]
            exchanges += len(ready) + len({o for o, _ in tickets})
            for operator, ticket in tickets:
                i = operator - 1
                ok = groups[i][used[i]]
                used[i] += 1
                issued += act(
                    "finish", 2 * t + 2, operator=operator, ticket=ticket, ok=ok
                )["issue"]
        assert issued == act("status", 2 * rounds)["states"].get("issued", 0) <= limit
        return record(limit, eligible, issued, sum(used), exchanges)


def scenario(n, rate, cap, rounds):
    sums = {m: Counter() for m in METHODS}
    slower = {m: Counter() for m in ("after", *WIDTH)}
    for trial in range(REPEATS):
        if rate == "last":
            groups = [[i == n - 1] * 10 for i in range(n)]
        else:
            all_watches = [True] * rate + [False] * (100 - rate)
            random.Random(87241 + trial).shuffle(all_watches)
            size = 100 // n
            groups = [all_watches[i : i + size] for i in range(0, 100, size)]
            groups = groups[trial % n :] + groups[: trial % n]
        for m in METHODS:
            outcome = compare(groups, cap, rounds, m)
            sums[m].update(outcome)
            if m in WIDTH:
                assert outcome == compare(groups, cap, rounds, m, "json")
            if m in slower:
                if rounds == 1:
                    # With no spare time for the extra exchange, do not start.
                    slow = record(cap, sum(map(sum, groups)), 0, 0, 0)
                else:
                    slow = compare(groups, cap, rounds - 1, m)
                slower[m].update(slow)
    return {
        "operators": n,
        "eligibility": rate,
        "limit": cap,
        "waves": rounds,
        "totals": sums,
        "lost_wave": slower,
    }


def evaluate():
    cases = [
        scenario(n, r, k, t)
        for n in (1, 10, 100)
        for r in (100, 50, 10, "last")
        if r != "last" or n == 10
        for k in (1, 5)
        for t in (1, 3)
    ]
    return {"trials_per_case": REPEATS, "watches": 100, "cases": cases}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    data = evaluate()
    if args.write:
        DEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    elif json.loads(DEST.read_text()) != data:
        raise SystemExit("Regenerate and investigate")
    print("Verified", len(data["cases"]), "paired scenarios")
