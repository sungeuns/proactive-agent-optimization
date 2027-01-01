"""Replay post-registration promotion discovery with and without public dates."""

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path

from tools import offerwatch_catch_seen_start as starts

from . import catch_seen_history as history

need, encode = history.need, history.encode
FILE = history.FILE.with_name("catch-seen-start.json")
PLAN = history.PLAN.with_name("catch-seen-start-plan.ko.md")
DAY = 86400000
METHODS = ("rotate", "change", "expiration", "combined", "dated", "html")


def calendar():
    epoch = date(1970, 1, 1)
    return {
        k: [(date.fromisoformat(m["day"]) - epoch).days for _, m in files]
        for k, files in history.sources().items()
    }


def as_item(row, zero):
    i, cost, start, end = row
    return {
        "sku": f"S{i:02}",
        "unit": cost + 1,
        "fee": 0,
        "status": "timed",
        "start_ms": (zero + start) * DAY,
        "end_ms": (zero + end) * DAY,
    }


def select_dated(page, days, t, size, confirmed, limit, markup):
    items = {f"S{row[0]:02}": as_item(row, days[0]) for row in page}
    if markup and items:
        fare = starts.echo.fare
        items = fare.read_visible(fare.visible(items), sorted(items))
    dates = {f"S{i:02}": days[0] * DAY for i in range(size)}
    choice = starts.classify(items, dates, confirmed, 10**6, limit, days[t] * DAY)
    rows = {f"S{r[0]:02}": r for r in page}
    return [rows[n] for n in choice["check"]]


def replay(pages, days, method, limit):
    need(method in METHODS and len(pages) == len(days) and 1 <= limit <= 20)
    base = {r[0]: r[1] for r in pages[0]}
    size = len(base)
    observed = base.copy()
    checked = {r[0]: r for r in pages[0]}
    end_of_last = {r[0]: r[3] for r in pages[0]}
    shown = set()
    targets = set()
    due = set()
    confirmed = []
    cursor = 0
    score = Counter(reads=len(days) - 1)
    for t, page in enumerate(pages[1:], 1):
        day = days[t] - days[0]
        need(all(r[2] <= day < r[3] for r in page))
        if method in ("dated", "html"):
            selected = select_dated(
                page, days, t, size, confirmed, limit, method == "html"
            )
            need(selected == [r for r in page if r[2] > 0 and r not in shown][:limit])
        else:
            # Policy only sees SKU, unit, current presence and prior detail checks.
            for i, cost, _, _ in page:
                if (
                    method == "rotate"
                    or (method in ("change", "combined") and observed.get(i) != cost)
                    or (
                        method in ("expiration", "combined")
                        and (checked[i][1] != cost or end_of_last[i] <= day)
                    )
                ):
                    due.add(i)
            selected = sorted(
                [r for r in page if r[0] in due], key=lambda r: (r[0] - cursor) % size
            )[:limit]
            if selected:
                cursor = (selected[-1][0] + 1) % size
        observed = {r[0]: r[1] for r in page}
        score["checks"] += len(selected)
        for row in selected:
            i, cost, start, end = row
            due.discard(i)
            checked[i] = row
            end_of_last[i] = end
            if start > 0 and row not in shown:
                score["on_first_page"] += row not in targets
                score["equal_price"] += cost == base[i]
                shown.add(row)
                item = as_item(row, days[0])
                item.pop("status")
                confirmed.append(item | {"shown_ms": days[t] * DAY})
        targets.update(r for r in page if r[2] > 0)
    need(shown <= targets)
    score.update(
        targets=len(targets),
        available_equal=sum(r[1] == base[r[0]] for r in targets),
        unique=len(shown),
        missed=len(targets - shown),
        operations=score["reads"] + score["checks"],
    )
    return score


def report():
    doc = json.loads(history.FILE.read_bytes())
    history.validate(doc)
    need(hashlib.sha256(encode(doc)).hexdigest() == history.PIN)
    dates = calendar()
    results = {}
    for limit in (1, 3, 20):
        parts = {}
        total = {m: Counter() for m in METHODS}
        for group, block in doc["blocks"].items():
            table = {m: Counter() for m in METHODS}
            for data in block["groups"]:
                pages = history.ready(data)
                for m in METHODS:
                    table[m].update(replay(pages, dates[group], m, limit))
            need(table["html"] == table["dated"])
            for m in METHODS:
                total[m].update(table[m])
            parts[group] = table
        results[str(limit)] = {"total": total, "blocks": parts}
    return {
        "input": history.PIN,
        "days": dates,
        "limits": results,
        "license": history.CREDIT,
        "sources": [
            hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for p in (
                PLAN,
                __file__,
                history.__file__,
                starts.__file__,
                starts.echo.fare.__file__,
            )
        ],
    }


def verify():
    result = report()
    need(FILE.read_bytes() == encode(result) + b"\n")
    for k, value in result["limits"].items():
        print(k, encode(value["total"]).decode())


if __name__ == "__main__":
    verify()
