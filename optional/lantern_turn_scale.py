"""Replay private Turn grants against the measured Duet line amounts offline."""

import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from itertools import product

from examples.lantern import duet as demo
from examples.lantern.board import NOW, PAGE, SALE, snapshot
from tests.test_lantern_duet_cart import cart
from tools import lantern_duet as duet
from tools import lantern_turn as turn
from tools.lantern_duet_cart import inspect_cart

from . import lantern_duet as evidence
from .lantern_flock import require

S2, S0, P2 = ("same", 2), ("same", 0), ("pool", 2)
PATHS = {
    "quiet": (S2,) * 8 + (P2,),
    "toggle": (S2, S0) * 4 + (P2,),
}
ABB, BBB = (1, 2), (0, 3)
EVENTS = ("first", "better")
LEVELS = (0, 1, 8, 10, 80, 100)
LOW, HIGH = 300000, 303000


def ledger(doc):
    """Restore only Store API structure. Preserve all retained monetary fields."""
    evidence.check(doc)
    book = {}
    for row in doc["grid"]:
        offer = row["offer"]
        rule = offer["scope"], offer["limit"]
        for bill in row["bills"]:
            lines = tuple(tuple(x[:3]) for x in bill["before"]["lines"])
            counts = tuple(
                sum(n for _, sku, n in lines if sku == w.sku) for w in demo.OPTIONS
            )
            w = replace(demo.OPTIONS[0], item=lines[0][0], sku=lines[0][1]).watch(
                SALE.code, demo.END
            )
            bodies = []
            for phase in ("before", "after"):
                summary = bill[phase]
                body = None
                if summary:
                    cuts = tuple(x[-2] - x[-1] for x in summary["lines"])
                    body = cart(w, lines, cuts)
                    actual = inspect_cart(w, lines, body, applied=phase == "after")
                    evidence.exact(actual, summary)
                bodies.append(body)
            book[rule, counts] = (bill, lines, tuple(bodies))
    require(len(book) == 56, "Missing measured bills")
    return book


def approved(book, rule, counts, ceiling):
    after = book[rule, counts][0]["after"]
    return after is not None and after["totals"][-1] <= ceiling


def trial(book, event, path, ceiling):
    """Run one private grant. The independent reference sees the archived bills."""
    rules = PATHS[path]
    watches = tuple(
        replace(w, item=line[0])
        for w, line in zip(demo.OPTIONS, book[S2, ABB][1], strict=True)
    )
    choices = (duet.Basket(ABB, ceiling),)
    if event == "better":
        choices += (duet.Basket(BBB, HIGH),)
    req = demo.request("html", choices)
    req = replace(req, plan=replace(req.plan, watches=watches))
    grant = turn.Grant(req, event, len(rules) - 1)
    require(not approved(book, S2, ABB, ceiling), "Unexpected initial match")
    if event == "better":
        require(approved(book, S2, BBB, HIGH), "Missing initial alternative")
    counts = Counter()
    cache = {S2: False}
    last = False

    def fetch(route):
        require(route == PAGE.path(), "Wrong page")
        counts["reads"] += 1
        source = demo.audit(*rule, True)
        for i, w in enumerate(watches, 1):
            source["items"][i][0] = source["members"][i] = w.item
        return snapshot(duet.render(duet.terms(source, "html"), "html", public=True))

    def quote(lines, code):
        bill, expected, pair = book[rule, ABB]
        require(
            lines == expected and code == SALE.code.lower() and not counts["turn"],
            "Wrong or repeated quote",
        )
        counts["turn"] += 1
        counts["batch_steps"] += len(bill["http"])
        return PAGE.merchant, True, *pair

    now = NOW
    cfg = {"clock": lambda: now, "permitted": lambda g: g == grant, "fetch": fetch}
    rule = rules[0]
    with closing(sqlite3.connect(":memory:")) as db:
        turn.enroll(db, grant, **cfg)
        for i, rule in enumerate(rules[1:], 1):
            now += 1000
            # Give all controls the initial ranking and a single challenger.
            # Equal-price or rejected fallback checks are never charged.
            bill = book[rule, ABB][0]
            require(len(bill["http"]) == 4, "Wrong two-line batch size")

            def probe(name, current=rule):
                counts[name] += 1
                return approved(book, current, ABB, ceiling)

            every = probe("every")
            if rule != rules[i - 1]:
                last = probe("delta")
            if rule not in cache:
                cache[rule] = probe("memo")
            possible = rule[0] == "pool" and 3 * (104200 - 5000) <= ceiling
            mix = possible and probe("mix")
            # A comparator that also applies the cap knows the exact total here.
            predicted = 3 * 104200 - 5000 * (rule[1] or 3)
            full = possible and predicted <= ceiling and probe("full")
            if event == "better":
                require(approved(book, rule, BBB, HIGH), "Changed fallback")
            wanted = approved(book, rule, ABB, ceiling)
            require(
                every == last == cache[rule] == mix == full == wanted, "Missed control"
            )
            require(not wanted or i == len(rules) - 1, "Unexpected early match")
            expected = ("unchanged", None)
            if wanted:
                counts["hits"] += 1
                expected = (
                    "ready",
                    {
                        "sku": "TEA-51×1 + TEA-52×2",
                        "coupon": SALE.code,
                        "krw": bill["after"]["totals"][-1],
                        "without": bill["before"]["totals"][-1],
                        "until": demo.END * 1000,
                    },
                )
            require(
                turn.wake(db, grant, read_cart=quote, **cfg) == expected,
                "Wrong handoff",
            )
        saved = counts.copy()
        terminal = "spent" if counts["hits"] else "closed"
        require(
            turn.wake(db, grant, read_cart=quote, **cfg) == (terminal, None)
            and counts == saved
            and counts["turn"] == counts["hits"]
            and counts["reads"] == len(rules) + counts["hits"]
            and counts["batch_steps"] == 4 * counts["turn"],
            "Bad repeat or quote budget",
        )
    return counts


def costs(counts):
    """Page reads, private carts and HTTP equivalents, with enrollment included."""
    hits = counts["hits"]
    # All page-based controls get the same enrollment, returns and final checks.
    # The blind cart poller pays for no public GETs, even on a match.
    out = {}
    for name in ("every", "delta", "memo", "mix", "full", "shared", "turn"):
        reads = 0 if name == "every" else counts["reads"]
        # Ideal shared screening handles all ABB requests from the same receipt.
        # Allow it to quote a winner first, then require one fresh cart per winner.
        carts = max(1, hits) if name == "shared" else counts[name]
        # lantern_duet_shop.batch sends one cart GET and one batch POST.
        # The four statuses on a two-line bill are internal batch steps.
        requests = 2 * carts
        out[name] = (reads, carts, reads + requests)
    return out


def replay():
    book = ledger(evidence.load())
    result = {}
    for event, path in product(EVENTS, PATHS):
        # Actually execute one high and 99 low grants. Only the sensitivity
        # sweep below changes their weights without re-running the reader.
        high = trial(book, event, path, HIGH)
        observed = high.copy()
        low = trial(book, event, path, LOW)
        observed.update(low)
        for _ in range(98):
            other = trial(book, event, path, LOW)
            require(other == low, "Unstable replay")
            observed.update(other)
        bands = {}
        for n in LEVELS:
            weighted = Counter(
                {k: n * high[k] + (100 - n) * low[k] for k in high.keys() | low.keys()}
            )
            require(weighted["hits"] == n, "Wrong eligibility")
            if n == 1:
                require(weighted == observed, "Reweighting drift")
            bands[n] = costs(weighted)
        result[event, path] = bands
    return result


def main():
    result = replay()
    for path in PATHS:
        first = result["first", path]
        require(first == result["better", path], "Event costs diverged")
        print(path, "first / better, 1 of 100 (page reads, carts, HTTP equivalent)")
        for method, row in first[1].items():
            print(method, *row)
        print(
            "eligible / every / changed / new state / mix only / cap included / ideal shared / Turn carts"
        )
        for n, rows in first.items():
            print(n, *(row[1] for row in rows.values()))
    print("56 measured summaries, 400 simulated grants. No network or delivery.")


if __name__ == "__main__":
    main()
