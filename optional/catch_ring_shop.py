"""Offline reconstruction of the one-read budget, hint costs and WooCommerce outcomes."""

import json
import sys
from collections import Counter
from itertools import product
from unittest.mock import patch

from tools.sale_times import unique

from . import catch_follow_shop as earlier
from . import catch_ring_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

ARMS = ("first", "last", "change", "down", "cross", "every")
EVENTS = ("change", "down", "cross")
SKU, CAP = earlier.SKU, earlier.CAP
FILE = run.FILE
PIN = "8612593fd341625945aacc412d3780f4cb73cd3663935e9a2fdfc28e67c65759"
shop_ledger = earlier.audit.ledger


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def settings(at):
    return {
        arm: {"sku": SKU, "cap": CAP, "series": "Coast", "stop": at + 120}
        for arm in ARMS
    }


def publication(name, tables):
    """Independently rebuild the append-only bytes from the guest cart observations."""
    visible = []
    lines = []
    last, old = 0, {}
    for i, (at, board) in enumerate(tables):
        row = dict(board)
        if (i == 0 and name == "waiting") or (i == 1 and name.startswith("gap_")):
            row.pop(SKU)
        if i == 1 and name == "peer":
            row.pop(earlier.prior.PEER)
        edits = [
            [k, row.get(k)]
            for k in sorted(set(old) | set(row))
            if row.get(k) != old.get(k)
        ]
        page = ["OfferWatch-Pages-1", "Coast", last, at, [[at, edits]] if edits else []]
        lines.append(json.dumps(page, separators=(",", ":")))
        visible.append((at, row))
        last, old = at, row
    return visible, lines


def signals(name, lines):
    if len(lines) == 1 or (len(lines) == 2 and name in ("drop", "delay")):
        return []
    if len(lines) == 2 and name == "duplicate":
        return [lines[-1], lines[-1]]
    if len(lines) == 3 and name == "delay":
        return lines[1:]
    return lines[-1:]


def choices(name, tables):
    """Use the raw adjacent totals and prescribed outages, independent of the receiver."""
    tick = len(tables) - 1
    if not tick:
        return dict.fromkeys(ARMS, "open")
    chosen = {"first" if tick == 1 else "last": "fixed", "every": "fixed"}
    spent = set()
    if name not in ("drop", "delay"):
        for i in range(1, tick + 1):
            before = tables[i - 1][1].get(SKU)
            after = tables[i][1].get(SKU)
            if before is None or after is None:
                continue
            matches = set()
            if after != before:
                matches.add("change")
            if after < before:
                matches.add("down")
            if before > CAP >= after:
                matches.add("cross")
            if i == tick:
                chosen.update(dict.fromkeys(matches - spent, "event"))
            spent.update(matches)
    if tick == 2:
        chosen.update(dict.fromkeys(set(EVENTS) - spent, "fallback"))
    return chosen


def evidence(view, name, order, tables, t, seen, methods):
    tick = len(tables) - 1
    expected = {"public", "signals", "chosen", "crash", "readers"}
    if tick:
        expected.update(("carts", "consent", "firm", "decisions"))
        if tick == 2 and name == "shipping":
            expected.add("change")
    exact(sorted(view), sorted(expected))
    start, line, end = view["public"]
    earlier.prior.s.clock(t, start, end)
    t = end
    visible, lines = publication(name, tables)
    exact(line, lines[-1])
    incoming = signals(name, lines)
    exact(view["signals"], incoming)
    chosen = choices(name, visible)
    exact(view["chosen"], chosen)
    for arm in EVENTS:
        stats = methods[arm]
        stats["hints"] += len(incoming)
        stats["hint_bytes"] += sum(len(s.encode("ascii")) for s in incoming)
        stats["unused_hints"] += len(incoming) - (chosen.get(arm) == "event")
    lost = name == "lost" and tick == 2
    exact(sorted(view["readers"]), [] if lost else sorted(chosen))
    if lost:
        exact(view["crash"], None)
    else:
        start, code, end = view["crash"]
        earlier.prior.s.clock(t, start, end)
        exact(code, 71)
        t = end
    size = sum(len(s.encode("ascii")) + 1 for s in lines)
    for arm in order:
        if arm not in chosen:
            continue
        stats = methods[arm]
        if tick:
            stats["attempts"] += 1
            stats[chosen[arm]] += 1
            stats["early" if tick == 1 else "final"] += 1
        if lost:
            stats["lost"] += 1
            continue
        stats["reopened"] += 1
        stats["reads" if tick else "opens"] += 1
        stats["fetch_bytes" if tick else "open_bytes"] += size
        start, answer, end = view["readers"][arm]
        earlier.prior.s.clock(t, start, end)
        t = end
        need(t // 1000 < tables[0][0] + 120)
        last = seen.get(arm)
        # No registered price means the first successful read starts the watch.
        # It cannot backdate the watch to a high observed during that same read.
        ticket = None
        if last is not None and SKU in visible[last][1]:
            ticket = earlier.review(visible, "follow", last)
        seen[arm] = tick
        exact(
            answer,
            {
                "replay": earlier.prior.study.result("replay"),
                "ticket": ticket,
                "again": earlier.prior.study.result("empty"),
            },
        )
    return t


def ledger(row, earliest, amounts, ids, methods):
    normal = (129000, 124000) if row["case"] == "stair" else (124000, 124000)
    with patch.object(earlier.prior.audit.run.base, "NORMAL", normal):
        return shop_ledger(row, earliest, amounts, ids, methods)


def grade(doc):
    # Keep the prior deadlines, second cart, consent, frame matching, rotation
    # and ledger checks. Only the message and visit policies have changed.
    with (
        patch.multiple(
            earlier, run=run, ARMS=ARMS, settings=settings, evidence=evidence
        ),
        patch.object(earlier.audit, "ledger", ledger),
    ):
        result = earlier.grade(doc)
    for row in doc["cases"]:
        for arm, event in result["cases"][row["case"]].items():
            events = [
                [i, step["visit"]["chosen"][arm]]
                for i, step in enumerate(row["steps"][1:], 1)
                if arm in step["visit"]["chosen"]
            ]
            exact(len(events), 2 if arm == "every" else 1)
            event["visits"] = events
            # A correct review can still arrive too late. Keep these failures
            # in the denominator, separate from planned negative controls.
            if (
                event["crossing"] is not None
                and row["case"] not in earlier.prior.study.HOLD
            ):
                stats = result["methods"][arm]
                reviews = [status for status in event["status"] if status != "empty"]
                need(len(reviews) <= 1)
                stats["eligible_ticket"] += bool(reviews)
                stats["eligible_late"] += "late" in reviews
                stats["eligible_stale"] += "stale" in reviews
    for arm, stats in result["methods"].items():
        exact(stats["opens"], len(run.CASES))
        exact(stats["attempts"], len(run.CASES) * (2 if arm == "every" else 1))
        exact(stats["attempts"], stats["reads"] + stats["lost"])
        stats["post_bytes"] = stats["hint_bytes"] + stats["fetch_bytes"]
        stats["bytes"] = stats["open_bytes"] + stats["post_bytes"]
        if stats["timely"]:
            stats["bytes_per_timely"] = round(stats["bytes"] / stats["timely"], 2)
    return result


def check_selector():
    """Separate synthetic check of the lab selector. Not used to grade measured data."""
    at = 1700000000
    users = settings(at)
    paths = budget_checks = publications = 0
    prices = [None, 98000, 99000, 100000, 101000, 110000, 125000]
    for totals in product(prices, repeat=3):
        for name in ("normal", "duplicate", "drop", "delay"):
            watches = {k: {"at": 0, "price": None, "spent": False} for k in EVENTS}
            queue, tables, attempts = {}, [], Counter()
            for i, total in enumerate(totals):
                stamp = at + 6 * i
                row = {earlier.prior.PEER: 99000 + i}
                if total is not None:
                    row[SKU] = total
                tables.append((stamp, row))
                line = run.pages.publish("Coast", tables[-2:]).decode()
                visible, lines = publication(name, tables)
                exact(line, lines[-1])
                publications += 1
                incoming = run.arrivals(i, name, line, queue)
                exact(incoming, signals(name, lines))
                if not i:
                    for key, watch in watches.items():
                        exact(run.advance(users[key], watch, stamp, line), None)
                    continue
                chosen = run.select(ARMS, i, stamp, incoming, users, watches)
                exact(chosen, choices(name, visible))
                attempts.update(chosen.keys())
            for arm in ARMS:
                exact(attempts[arm], 2 if arm == "every" else 1)
                budget_checks += 1
            paths += 1
    return {"paths": paths, "publications": publications, "budgets": budget_checks}


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-selector"]:
        print(check_selector())
        sys.exit(0)
    need(len(sys.argv) == 1)
    result = grade(read())
    for arm, stats in result["methods"].items():
        print(arm, dict(stats))
    print({k: v for k, v in result.items() if k not in ("methods", "cases")})
