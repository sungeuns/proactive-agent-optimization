"""Verify paired guest-price evidence, retries and calibrated private display samples."""

import json
from collections import Counter
from itertools import pairwise
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_display_shop_run as run
from . import lantern_latch_pulse_gap_screen as base
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

s, live = base.s, run.live
ARMS = ("current_html", "event_html", "band_html", "band_json")
SKUS = s.SKUS
FILE = run.FILE
PIN = "e0321977d7080a167da18c7131d7f23bdf9e86651d022c62ccc48c69eaf88638"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def answer(record, previous, status, seq, work):
    start, result, stop = record
    s.clock(previous, start, stop)
    exact(result, s.answer(status, seq, work))
    return stop


def observe(row, case, last):
    name, first, final, regular, _ = case
    exact(row["case"], name)
    tables = []

    def record(stage, earliest, pair, mode, prior=None):
        doc, at = base.edit(row[stage], earliest, pair, regular, mode, prior)
        prices, stop = base.carts(
            row[stage + "_carts"], doc, at, doc["until"] or row["final"][0]
        )
        tables.append((doc["at"] // 1000 * 1000, prices))
        return doc, stop

    initial, ready = record("initial", last, first, "first")
    opening = tables[0][1]
    for arm in ARMS:
        entry = row["init"][arm]
        start, stop = entry["start"], entry["end"]
        s.clock(ready, start, stop, initial["until"] - 1)
        exact(
            entry,
            live.body(live.html(opening))
            | {"start": start, "end": stop, "host": s.answer("enrolled", 1, {})},
        )
        ready = stop
    middle = name not in ("ordinary", "extension", "deeper")
    exact(["middle" in row, "middle_carts" in row], [middle, middle])
    if name == "double_drop":
        _, ready = record("middle", ready, run.base.A, "new")
        need(ready < initial["until"])
    elif middle:
        _, ready = record("middle", initial["until"] + 1, regular, "restore")
    end, ready = record(
        "final", ready, final, "extension" if name == "extension" else "new", initial
    )
    if not middle:
        need(ready < initial["until"])
    need(all(a[0] < b[0] for a, b in pairwise(tables)))
    return tables, end, ready


def packets(tables):
    """Independent scan over each product. Keep only drops crossing the public band."""
    rows = []
    for sku in SKUS:
        amount = tables[0][1][sku]
        for at, totals in tables[1:]:
            current = totals[sku]
            if current != amount:
                rows.append((at, sku, amount, current))
                amount = current
    rows.sort()
    drops = [(t, k, b, a) for t, k, b, a in rows if max(98940, a) <= min(100980, b - 1)]
    prices = tables[-1][1]
    body = [
        live.html(prices),
        live.html(prices, rows),
        live.html(prices, drops),
        run.p.encode([prices, [[t, SKUS.index(k), b, a] for t, k, b, a in drops]]),
    ]
    return dict(
        zip(
            ARMS,
            zip(body, [0, len(rows), len(drops), len(drops)], strict=True),
            strict=True,
        )
    )


def transfer(row, tables, end, ready, fault):
    n = len(tables)
    wire = packets(tables)
    prices = [prices for _, prices in tables]
    # Score product starts from guest carts, independent of what any decoder emitted.
    truth = s.pending(prices)
    works = {}
    deadline = end["until"]
    for arm in ARMS:
        raw, count = wire[arm]
        entry = row["sync"][arm]
        exact(
            entry,
            live.body(raw)
            | {"count": count, "first": entry["first"], "repeat": entry["repeat"]},
        )
        pending = s.pending(prices, arm == "current_html")
        work = works[arm] = {k: v | {"origin": n} for k, v in pending.items()}
        ready = answer(entry["first"], ready, "updated", n, work)
        ready = answer(entry["repeat"], ready, "duplicate", n, work)
    exact("override" in row, fault in ("stock", "price"))
    if "override" in row:
        values = run.base.A if fault == "stock" else run.base.H
        end, ready = base.edit(
            row["override"], ready, values, run.base.NORMAL, fault, end
        )
    exact("withdraw" in row, fault == "withdraw")
    if fault == "withdraw":
        for arm in ARMS:
            ready = answer(row["withdraw"][arm], ready, "withdrawn", n, {})
    cart, ready = base.carts(row["carts"], end, ready, deadline)
    return truth, works, cart, ready


def grade(doc):
    with patch.multiple(base, run=run, ARMS=ARMS):
        base.header(doc)
    exact(run.BOUNDS, [(98940, 100980)] * 2)
    arms = {arm: Counter() for arm in ARMS}
    cases = {}
    ids, visible = set(), []
    last = gap = carts = 0
    for index, (row, case) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        name, fault = case[0], case[-1]
        tables, end, ready = observe(row, case, last)
        deadline = end["until"]
        truth, works, cart, ready = transfer(row, tables, end, ready, fault)
        n = len(tables)
        carts += 2 * (n + 1)
        for group in ("init", "sync", "screens", "finish"):
            exact(sorted(row[group]), sorted(ARMS))
        panels = row["screens"]
        fresh = min(q[1]["at"] for q in row["carts"].values()) + 1600
        first = min(v["first"][0] for v in panels.values())
        retry = max(v["retry"][0] for v in panels.values())
        last = max(v["samples"][-1][2] for v in panels.values())
        cases[name] = {}
        for j, arm in enumerate(ARMS):
            work, panel = works[arm], panels[arm]
            exact(panel["screen"], (index + j) % 4)
            cards = s.submissions(
                panel, work, n, cart, fault, ready, fresh, deadline, ids
            )
            samples = panel["samples"]
            s.clock(ready, samples[0][0], samples[0][2], first)
            need(samples[-1][0] >= retry + 780)
            spans, interval, unknown = s.periods(
                samples, panel["first"][0], panel["retry"][0], cart
            )
            gap = max(gap, interval)
            closed = fault == "withdraw"
            remaining = (
                {} if closed else {k: v for k, v in work.items() if k not in cards}
            )
            last = answer(
                row["finish"][arm],
                last,
                "withdrawn" if closed else "duplicate",
                n,
                remaining,
            )
            need(fault == "expired" or last < deadline)
            readings = [row[k][arm] for k in ("init", "sync")]
            tally = Counter(
                frames=len(samples),
                unknown=unknown,
                notifications=len(panel["notify"]),
                candidates=len(work),
                rows=readings[1]["count"],
                raw=sum(v["raw"] for v in readings),
                body=sum(min(v["raw"], v["gzip"]) for v in readings),
            )
            for sku in SKUS:
                eligible = (
                    sku in truth
                    and fault == "none"
                    and cart[sku] == truth[sku]["total"]
                )
                tally.update(
                    s.score(spans[sku], deadline, eligible, sku in cards, unknown)
                )
                visible.extend(v["ms"] for v in spans[sku])
            cases[name][arm] = tally
            arms[arm].update(tally)
    return {
        "arms": arms,
        "cases": cases,
        "notifications": len(ids),
        "max_gap_ms": gap,
        "carts": carts,
        "visible_ms": [min(visible), max(visible)] if visible else [],
    }


if __name__ == "__main__":
    result = grade(read())
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}, sort_keys=True))
