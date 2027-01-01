"""Offline public signal replay. Signals can schedule a read, never a handoff."""

import sqlite3
from collections import Counter
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from itertools import product

from examples.lantern import duet as demo
from examples.lantern.board import NOW, PAGE, SALE, snapshot
from tools import lantern_duet as duet
from tools import lantern_turn as turn

from . import lantern_turn_scale as scale
from .lantern_flock import require

NORMAL = ("poll", "hint", "detail", "loss", "repair", "backup")
FAULTS = ("copies", "optimistic", "pessimistic", "race")
EXPLORATORY = ("topic",)
FIELDS = (
    "published",
    "received",
    "ignored",
    "wakes",
    "reads",
    "carts",
    "http",
    "total",
    "hits",
    "missed",
)


def broadcast(path, case):
    """One public topic. No subscriber preferences or device identities."""
    rules = scale.PATHS[path]
    require(
        case in NORMAL + EXPLORATORY or (path == "toggle" and case in FAULTS),
        "Bad path",
    )
    sent = 0
    steps = []
    for i, rule in enumerate(rules[1:], 1):
        packets = []
        # Post-plan exploration for a public "mixing just opened" topic.
        opened = rules[i - 1][0] == "same" and rule[0] == "pool"
        publish = opened if case == "topic" else case != "poll" and rules[i - 1] != rule
        if publish:
            sent += 1
            advertised = None if case == "hint" else rule
            if i == 8:
                if case == "optimistic":
                    advertised = ("pool", 0)
                if case == "pessimistic":
                    advertised = scale.S2
            if not (i == 8 and case in ("loss", "repair")):
                packets.append((i, advertised))
            if i == 8 and case == "copies":
                packets.extend([packets[0], (7, rules[7])])
        steps.append(tuple(packets))
    return sent, tuple(steps)


def rank(obj, req):
    for i, choice in enumerate(req.choices):
        offers = duet.estimates(obj, choice.lines(req.plan))
        if any(total <= choice.ceiling for _, total in offers):
            return i
    return None


def device(book, event, path, case, steps, ceiling):
    """New private enrollment, observations and guest response for every grant."""
    rules = scale.PATHS[path]
    watches = tuple(
        replace(w, item=line[0])
        for w, line in zip(demo.OPTIONS, book[scale.S2, scale.ABB][1], strict=True)
    )
    choices = (duet.Basket(scale.ABB, ceiling),)
    if event == "better":
        choices += (duet.Basket(scale.BBB, scale.HIGH),)
    req = demo.request("html", choices)
    req = replace(req, plan=replace(req.plan, watches=watches))
    grant = turn.Grant(req, event, 8)
    counts = Counter()
    now = NOW
    registration = None
    actual = rules[0]

    def fetch(route):
        nonlocal registration
        require(route == PAGE.path(), "Wrong page")
        counts["reads"] += 1
        source = demo.audit(*actual, True)
        for pos, w in enumerate(watches, 1):
            source["items"][pos][0] = source["members"][pos] = w.item
        body = duet.render(duet.terms(source, "html"), "html", public=True)
        if registration is None:
            registration = duet.parse(body, "html")
        return snapshot(body)

    def quote(lines, code):
        nonlocal actual
        _, expected, pair = book[actual, scale.ABB]
        require(
            not counts["carts"] and lines == expected and code == SALE.code.lower(),
            "Repeated or unexpected guest",
        )
        counts["carts"] += 1
        if case == "race":
            actual = scale.S2
        return PAGE.merchant, True, *deepcopy(pair)

    cfg = {"clock": lambda: now, "permitted": lambda g: g == grant, "fetch": fetch}

    def wake():
        counts["wakes"] += 1
        state, candidate = turn.wake(db, grant, read_cart=quote, **cfg)
        require(state in ("ready", "unchanged", "changed"), "Unexpected stop")
        if state == "changed":
            require(case == "race", "Unexpected race")
        if state == "ready":
            require(
                not counts["hits"]
                and actual == scale.P2
                and scale.approved(book, actual, scale.ABB, ceiling),
                "False or duplicate handoff",
            )
            bill = book[actual, scale.ABB][0]
            require(
                candidate
                == {
                    "sku": "TEA-51×1 + TEA-52×2",
                    "coupon": SALE.code,
                    "krw": bill["after"]["totals"][-1],
                    "without": bill["before"]["totals"][-1],
                    "until": demo.END * 1000,
                },
                "Wrong amount or composition",
            )
            counts["hits"] += 1
        else:
            require(candidate is None, "Unexpected candidate")

    with closing(sqlite3.connect(":memory:")) as db:
        turn.enroll(db, grant, **cfg)
        initial = rank(registration, req)
        require(initial == (1 if event == "better" else None), "Wrong initial rank")
        latest = 0
        for actual, packets in zip(rules[1:], steps, strict=True):
            now += 1000
            if case == "poll":
                wake()
            for version, suggestion in packets:
                counts["received"] += 1
                if version <= latest:
                    counts["ignored"] += 1
                    continue
                latest = version
                if suggestion is None:
                    wake()
                    continue
                scope, limit = suggestion
                predicted = rank(registration | {"scope": scope, "limit": limit}, req)
                if predicted is not None and (initial is None or predicted < initial):
                    wake()
        if case in ("repair", "backup") and not counts["hits"]:
            now += 1000
            wake()
        if counts["hits"]:
            saved = counts.copy()
            require(
                turn.wake(db, grant, read_cart=quote, **cfg) == ("spent", None)
                and counts == saved,
                "Spent grant was reused",
            )
        used, state = db.execute("SELECT used,state FROM ranked").fetchone()
        require(
            used == counts["wakes"] <= 8
            and counts["reads"] == 1 + used + counts["carts"]
            and (state == "spent") == bool(counts["hits"]),
            "Grant budget drift",
        )
    if event == "better":
        require(
            all(scale.approved(book, r, scale.BBB, scale.HIGH) for r in rules),
            "Lost fallback",
        )
    eligible = scale.approved(book, actual, scale.ABB, ceiling)
    counts["missed"] = int(eligible) - counts["hits"]
    require(
        counts["missed"] == int(eligible and case in ("loss", "pessimistic")),
        "Missed opportunity",
    )
    return counts


def cohort(book, event, path, case):
    published, steps = broadcast(path, case)
    counts = Counter(published=published)
    for i in range(100):
        ceiling = scale.LOW if i else scale.HIGH
        counts.update(device(book, event, path, case, steps, ceiling))
    require(counts["received"] == 100 * sum(map(len, steps)), "Fanout drift")
    counts["http"] = counts["reads"] + 2 * counts["carts"]
    counts["total"] = counts["http"] + published + counts["received"]
    return {name: counts[name] for name in FIELDS}


def replay():
    book = scale.ledger(scale.evidence.load())
    results = {}
    for path, event in product(scale.PATHS, scale.EVENTS):
        cases = NORMAL + (FAULTS if path == "toggle" else ()) + EXPLORATORY
        results[path, event] = {case: cohort(book, event, path, case) for case in cases}
    return results


def main():
    results = replay()
    for path in scale.PATHS:
        rows = results[path, "first"]
        require(rows == results[path, "better"], "Choice drift")
        print(path, "first / better, each 100 independent grants")
        print("case", *FIELDS)
        for name, row in rows.items():
            print(name, *row.values())
    print("Simulated signals and HTTP equivalents only. No network or delivery.")


if __name__ == "__main__":
    main()
