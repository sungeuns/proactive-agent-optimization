"""Offline audit of seller disclosures, retrieval, cart decisions and displayed receipts."""

import argparse
import json
from collections import Counter
from email.utils import formatdate
from statistics import median

from .woo.prices import require
from .woo.reader import SKU, candidate, page, price_of
from .woo.screen import inspect
from .woo.sweep_wire import tag
from .woo.wake import CASES, HORIZON, LANES, OFFSET, PROGRESS, REPORT, decide, source


def cart(record, amount, low, high):
    doc, (start, end, total, shipping, discount) = record
    require(
        low <= start <= end < high
        and total == price_of(doc) == amount
        and doc["tax"] == 0
        and discount == doc["discount"] == 10000
        and shipping == doc["shipping"] == (15000 if amount == 105000 else 0),
        "Clock or quote mismatch",
    )
    return end


def trace(row, spec, bodies, delays):
    name, planned, actual = spec
    base = row["base"]
    change = row["shipping"]

    def edges(offset):
        return (
            [] if offset is None else [base // 1000 + offset, base // 1000 + offset + 3]
        )

    require(
        tuple(row["spec"]) == spec
        and base % 1000 == 0
        and row["before"] == edges(planned)
        and row["final"] == edges(actual),
        "Unexpected sale window",
    )
    require(
        price_of(row["initial"]) == price_of(row["reset"]) == 140000
        and row["initial"] == row["reset"],
        "Initial/final quote",
    )
    for field, needed in [("adjusted", planned != actual), ("revoked", name == "stop")]:
        t = row[field]
        require(
            type(t) is int and base + 900 <= t < base + 2000 if needed else t is None,
            "Change outside edit slot",
        )
    if name == "delivery":
        t = base + actual * 1000
        require(
            isinstance(change, list)
            and len(change) == 2
            and t + 875 <= change[0] <= change[1] < t + 1150,
            "Wrong shipping interval",
        )
    else:
        require(change is None, "Unexpected shipping change")
    start = change[1] - base if change else (actual or planned) * 1000
    end = (actual or planned) * 1000 + 3000
    eligible = name not in {"fee", "cancel", "stop"}
    require(set(row["receipts"]) == set(row["screens"]) == set(LANES), "Missing lane")
    schedule = dict.fromkeys(LANES, base + OFFSET)
    budgets = {k: 6 if k == "often" else 2 for k in LANES}
    stats = {k: Counter() for k in LANES}
    tags = {}
    inbox = {}
    for i, r in enumerate(row["rounds"]):
        due, began, issued = r["due"], r["began"], r["issued"]
        require(
            schedule
            and due == min(schedule.values())
            and due <= began <= issued
            and due // 1000 == issued // 1000,
            "Late, missing or unscheduled round",
        )
        wake = r["wake"]
        if i:
            require(
                wake["id"] == "lab-" + str(due)
                and wake["due"] == due
                and due <= wake["called"] <= began,
                "Invalid callback",
            )
            delays.append(wake["called"] - due)
        else:
            require(wake is None, "Warmup should not be scheduled")
        date = issued // 1000
        high = (date + 1) * 1000
        terms = row["final" if i else "before"]
        sale = bool(terms and terms[0] <= date < terms[1])
        price = 100000 if sale else 150000
        fee = name == "fee" or (change and began < change[0])
        total = (105000 if fee else 90000) if sale else 140000
        group = {k for k, v in schedule.items() if v == due}
        require(
            group == set(r["readings"]) == set(r["calls"])
            and set(r["carts"]) == (group if candidate(price) else set()),
            "Mismatched readers",
        )
        fragments = {k: bodies[key] for k, key in r["fragment"].items()}
        for k in ("html", "markup"):
            require(
                page(fragments[k], k == "markup") == price, "Source price disagrees"
            )
        low = max(h["received"] for h in r["readings"].values())
        quoted = cart(r["reference"], total, low, high)
        for k, record in r["carts"].items():
            quoted = max(quoted, cart(record, total, low, high))
            require(record[0] == r["reference"][0], "Independent checkout differs")
        if change:
            require(
                quoted < change[0] or began >= change[1],
                "Checkout overlapped a delivery edit",
            )
        for k in group:
            del schedule[k]
            view = r["readings"][k]
            body, control = source(k, fragments, date, terms)
            code = tag(body.encode())
            cached = tags.get(k) == code
            require(
                issued <= view["sent"] <= view["received"] < high
                and view["status"] == (304 if cached else 200)
                and view["tag"] == code
                and bodies[code] == body
                and view["bytes"] == (0 if cached else len(body.encode()))
                and view["age"] == "0"
                and view["control"] == control
                and view["date"] == formatdate(date, usegmt=True)
                and view["price"] == price == page(body, k.endswith("_data")),
                "Stale or incorrect HTTP response",
            )
            tags[k] = code
            action = r["calls"][k]
            stamp = action["stamp"]
            require(quoted <= stamp < high, "Decision outside quote")
            state = (
                "above"
                if not sale
                else ("recorded" if total == 90000 else "ineligible")
            )
            require(action["state"] == state, "Bad decision")
            if state == "recorded":
                require(eligible and k not in inbox, "Forbidden inbox entry")
                inbox[k] = (quoted - base, stamp - base)
            budgets[k] -= int(i > 0)
            nxt = decide(k, body, stamp, view, base + HORIZON, budgets[k], state)
            require(budgets[k] >= 0 and nxt == action["next"], "Recheck policy changed")
            if nxt:
                schedule[k] = nxt
            stats[k].update(
                reads=1, not_modified=int(cached), body=view["bytes"], carts=int(sale)
            )
        if name == "stop":
            schedule.clear()
    require(not schedule and set(tags) == set(LANES), "Trace incomplete")
    for k, view in row["screens"].items():
        sent = view["requested_ms"]
        if k in inbox:
            lo, hi = inbox[k]
            require(
                lo <= sent <= hi and row["receipts"][k] == [[SKU, 90000]],
                "Wrong receipt",
            )
        else:
            require(sent is None and row["receipts"][k] == [], "Extra receipt")
        samples = view["samples"]
        require(
            samples["ticks"][0] < 0 and samples["ticks"][-1] >= HORIZON, "Short trace"
        )
        score = inspect(samples, start=start, end=end, eligible=eligible)
        require(
            view["score"] == score
            and all(sent is not None and sent <= b["by"] for b in score["brackets"]),
            "Display mismatch",
        )
        stats[k].update(
            confirmed=int(score["confirmed"]),
            eligible=int(eligible),
            receipts=int(k in inbox),
            uncertain=int(not score["coverage"]),
            samples=score["counts"]["samples"],
            quiet=int(score["outcome"] == "quiet"),
            wrong=score["counts"]["wrong"],
        )
    return stats


def audit(data, *, partial=False):
    if not partial:
        require(
            len(data["trials"]) == len(CASES) and data["orders"] == 0,
            "Incomplete run or orders",
        )
    for key, value in data["bodies"].items():
        require(tag(value.encode()) == key, "Corrupt response")
    stats = {}
    delays = []
    last = 0
    for i, row in enumerate(data["trials"]):
        require(last < row["base"], "Overlapping sales")
        last = row["base"] + HORIZON
        spec = CASES[i]
        record = trace(row, spec, data["bodies"], delays)
        name = spec[0]
        category = (
            name
            if name in ("normal", "delivery")
            else "edited"
            if name in ("earlier", "later", "added")
            else "controls"
        )
        for group in ("all", category):
            for k, v in record.items():
                stats.setdefault(group, {}).setdefault(k, Counter()).update(v)
    return {
        "callbacks": len(delays),
        "lag_ms": [min(delays), median(delays), max(delays)],
        "paths": stats,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept-run", action="store_true")
    args = cli.parse_args()
    raw = (PROGRESS if args.accept_run else REPORT).read_bytes()
    summary = audit(json.loads(raw))
    if args.accept_run:
        with REPORT.open("xb") as f:
            f.write(raw)
    print(json.dumps(summary, indent=2))
