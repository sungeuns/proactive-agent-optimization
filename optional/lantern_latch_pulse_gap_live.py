"""Replay observed Woo carts, independent truth, committed reviews and screen pixels."""

import json
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_live_run as run
from . import lantern_latch_pulse_gap_screen as base
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

s = base.s
SKUS = s.SKUS
ARMS = ("current_html", "event_html", "full", "events")
PRIVATE = ("full", "events")
FILE = run.FILE
PIN = "bcfd1f0e05881ef1d8dc6b52b37e8c8bd1f90a56e11d50e34305ed24d317b067"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def private(status, t, work):
    return {
        "status": status,
        "through": t,
        "new": sorted(work) if status == "updated" else [],
        "pending": {k: {"total": v["total"], "seen_at": t} for k, v in work.items()},
        "receipt": bool(work),
        "sent": False,
        "may_display": False,
    }


def timing(record, earliest, deadline):
    s.clock(earliest, record["start"], record["end"], deadline - 1)
    return {k: record[k] for k in ("start", "end")}


def observations(row, i, case, earliest):
    name, first, last, regular, _ = case
    exact(row["case"], name)
    initial, earliest = base.edit(row["initial"], earliest, first, regular, "first")
    opening, earliest = base.carts(
        row["initial_carts"], initial, earliest, initial["until"]
    )
    tables = [(initial["at"] // 1000 * 1000, opening)]
    exact(sorted(row["init"]), sorted(ARMS))
    for arm in ARMS:
        item = row["init"][arm]
        expected = timing(item, earliest, initial["until"])
        raw = run.html(opening)
        if arm in PRIVATE:
            raw = run.sheet(*tables[0])
            expected["private"] = private("enrolled", 1, {})
        exact(item, expected | run.body(raw) | {"host": s.answer("enrolled", 1, {})})
        earliest = item["end"]
    middle = {}
    begin = row["final"][1]["begin"]
    end = initial["until"]
    exact("restore" in row, i >= 3 and name != "untouched")
    if i >= 3:
        need(end < begin)
        middle_edit = initial
        earliest = end + 1
        if name != "untouched":
            middle_edit, earliest = base.edit(
                row["restore"], earliest, regular, regular, "restore"
            )
        middle, earliest = base.carts(
            row["middle"], middle_edit, earliest, begin, name == "untouched"
        )
        observed = max(v[1]["end"] for v in row["middle"].values())
        if name == "untouched":
            need(observed < end + 1000)
        if middle != opening:
            tables.append((observed // 1000 * 1000, middle))
    else:
        exact(row["middle"], {})
        if name == "extension":
            exact(begin, initial["begin"])
        else:
            need(initial["begin"] < begin < end)
    mode = "extension" if name == "extension" else "new"
    final, earliest = base.edit(row["final"], earliest, last, regular, mode, initial)
    if i < 3:
        need(final["at"] < end)
    closing, earliest = base.carts(
        row["closing_carts"], final, earliest, final["until"]
    )
    tables.append((final["at"] // 1000 * 1000, closing))
    t = len(tables)

    # Scan observed cart totals only. An entry label is a review revision.
    def work(included):
        return {
            k: {"through": t, "origin": t, "total": v}
            for k, v in closing.items()
            if v <= s.CAP
            and (opening[k] > s.CAP or (k in included and middle.get(k, 0) > s.CAP))
        }

    truth = work(SKUS)
    event_work = (
        {} if name == "truncated" else work(SKUS[1:] if name == "omitted" else SKUS)
    )
    return (
        tables,
        dict(zip(ARMS, (work(()), event_work, truth, event_work), strict=True)),
        earliest,
    )


def packets(row, tables):
    """Rebuild the changes from measured totals without the driver's publisher."""
    name = row["case"]
    files = [run.sheet(*item) for item in tables]
    changes = []
    for k in SKUS:
        last = tables[0][1][k]
        for at, prices in tables[1:]:
            if prices[k] != last:
                changes.append((at, k, last, prices[k]))
                last = prices[k]
    changes.sort()
    if name == "omitted":
        changes = [item for item in changes if item[1] != SKUS[0]]
    count = len(changes)
    if name == "truncated":
        changes.pop()
    journal = run.log(changes)
    exact(
        row["publisher"],
        {
            "sheets": list(map(run.body, files)),
            "journal": run.body(journal),
            "count": count,
            "rows": len(changes),
        },
    )
    full = run.g.build(run.SERIES, 1, files)
    try:
        sparse = run.events.build(run.SERIES, 1, count, files[0], journal, files[-1])
    except ValueError:
        need(name == "truncated")
        sparse = b""
    need(bool(sparse) == (name != "truncated"))
    need((sparse == full) == (name not in ("truncated", "omitted")))
    event_html = run.html(tables[-1][1], changes)
    try:
        now, high = run.read_events(
            event_html, count, tables[0][0], tables[-1][0], tables[0][1]
        )
    except ValueError:
        need(name == "truncated")
    else:
        need(name != "truncated")
        doc = run.p.parse(sparse)["doc"]
        exact([now, high], [doc["prices"], doc["high"]])
    return {
        "current_html": run.html(tables[-1][1]),
        "event_html": event_html,
        "full": full,
        "events": sparse,
    }


def transfer(row, tables, works, fault, earliest):
    t = len(tables)
    final = row["final"][1]
    deadline = final["until"]
    wire = packets(row, tables)
    exact(sorted(row["sync"]), sorted(ARMS))
    for arm in ARMS:
        entry, work = row["sync"][arm], works[arm]
        blocked = row["case"] == "truncated" and arm in ("event_html", "events")
        expected = (
            timing(entry, earliest, deadline)
            | run.body(wire[arm])
            | {"blocked": blocked}
        )
        if arm in PRIVATE:
            if not blocked:
                expected.update(
                    review=private("updated", t, work),
                    duplicate=private("duplicate", t, work),
                )
            expected["saved"] = private("saved", 1 if blocked else t, work)
        if not blocked:
            expected["host"] = s.answer("updated", t, work)
        exact(entry, expected)
        earliest = entry["end"]
    exact("override" in row, fault in ("stock", "price"))
    regular = run.base.NORMAL
    if fault in ("stock", "price"):
        new = run.base.H if fault == "price" else run.base.A
        final, earliest = base.edit(
            row["override"], earliest, new, regular, fault, final
        )
    for key, arms in (("withdraw", ARMS), ("closed", PRIVATE)):
        exact(key in row, fault == "withdraw")
        if fault == "withdraw":
            exact(sorted(row[key]), sorted(arms))
            for arm in arms:
                start, reply, stop = row[key][arm]
                s.clock(earliest, start, stop)
                exact(
                    reply,
                    (s.answer if key == "withdraw" else private)("withdrawn", t, {}),
                )
                earliest = stop
    return base.carts(row["carts"], final, earliest, deadline)


def completed(record, work, arm, blocked, t, cards, fault, earliest, deadline):
    start, actual, stop = record
    s.clock(earliest, start, stop)
    if fault != "expired":
        need(stop < deadline)
    closed = fault == "withdraw"
    seq = 1 if blocked else t
    remaining = {} if closed else {k: v for k, v in work.items() if k not in cards}
    status = "withdrawn" if closed else "saved"
    expected = {
        "host": s.answer(status, seq, remaining),
        "claims": {k: [t, work[k]["total"], t, "accepted"] for k in cards},
    }
    if arm in PRIVATE:
        if cards:
            exact(sorted(cards), sorted(work))
            expected["ack"] = private("acknowledged", t, {})
        if not blocked:
            expected["replay"] = private(
                "withdrawn" if closed else "duplicate", t, remaining
            )
        expected["saved"] = private(status, seq, remaining)
    exact(actual, expected)
    return stop


def grade(doc):
    with patch.multiple(base, run=run, ARMS=ARMS):
        base.header(doc)
    arms = {k: Counter() for k in ARMS}
    diagnostics = {k: Counter() for k in ARMS}
    cases = {}
    ids, visible = set(), []
    last = gap = 0
    for i, (row, case) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        name, _, _, _, fault = case
        matched = i < 13
        tables, works, ready = observations(row, i, case, last)
        t = len(tables)
        live, ready = transfer(row, tables, works, fault, ready)
        deadline = row["final"][1]["until"]
        fresh = min(v[1]["at"] for v in row["carts"].values()) + 1600
        truth = works["full"]
        panels = row["screens"]
        exact(sorted(panels), sorted(ARMS))
        exact(sorted(row["finish"]), sorted(ARMS))
        first = min(v["first"][0] for v in panels.values() if "first" in v)
        retry = max(v["retry"][0] for v in panels.values() if "retry" in v)
        last = max(v["samples"][-1][2] for v in panels.values())
        cases[name] = {}
        for j, arm in enumerate(ARMS):
            panel = panels[arm]
            exact(panel["screen"], (i + j) % 4)
            work = works[arm]
            blocked = row["sync"][arm]["blocked"]
            if blocked:
                exact(sorted(panel), ["notify", "samples", "screen"])
                exact(panel["notify"], [])
                cards = {}
                at, again = first, retry
            else:
                cards = s.submissions(
                    panel, work, t, live, fault, ready, fresh, deadline, ids
                )
                at, again = panel["first"][0], panel["retry"][0]
            samples = panel["samples"]
            s.clock(ready, samples[0][0], samples[0][2], first)
            need(samples[-1][0] >= retry + 780)
            spans, interval, unknown = s.periods(samples, at, again, live)
            gap = max(gap, interval)
            last = completed(
                row["finish"][arm], work, arm, blocked, t, cards, fault, last, deadline
            )
            readings = [row[k][arm] for k in ("init", "sync")]
            tally = Counter(
                candidates=len(work),
                cards=len(cards),
                notifications=len(panel["notify"]),
                frames=len(samples),
                unknown=unknown,
                requests=0 if blocked else 2,
                blocked=int(blocked),
                acks=int("ack" in row["finish"][arm][1]),
                duplicates_checked=int("duplicate" in readings[1]),
                raw=sum(r["raw"] for r in readings),
                body=sum(min(r["raw"], r["gzip"]) for r in readings),
            )
            if arm in PRIVATE:
                source = row["publisher"]["sheets"]
                if arm == "events":
                    source = [source[0], row["publisher"]["journal"], source[-1]]
                tally["source_bytes"] = sum(v["raw"] for v in source)
            for k in SKUS:
                eligible = (
                    k in truth and fault == "none" and live[k] == truth[k]["total"]
                )
                tally.update(s.score(spans[k], deadline, eligible, k in cards, unknown))
                visible.extend(v["ms"] for v in spans[k])
            (arms if matched else diagnostics)[arm].update(tally)
            cases[name][arm] = tally
    return {
        "arms": arms,
        "diagnostics": diagnostics,
        "cases": cases,
        "max_gap_ms": gap,
        "visible_ms": [min(visible), max(visible)] if visible else [],
        "matched_carts": sum(6 + len(r["middle"]) for r in doc["cases"][:13]),
        "diagnostic_carts": sum(6 + len(r["middle"]) for r in doc["cases"][13:]),
        "notifications": len(ids),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
