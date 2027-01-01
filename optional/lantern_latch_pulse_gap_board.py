"""Check the real cumulative file, SQLite cursor and restart against 2021 observations."""

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from itertools import islice, pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_board as board
from tools import lantern_latch_pulse_gap_events as journal
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_holdout as data

gap, base, poll = board.gap, data.base, data.poll
STEM = data.field.STEM + "-board"
PLAN = data.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = data.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "d27c47acf5819c1102c5c7843db0956bc784f52fa32e39008720a6e4eec6657d"
PIN = "cc5783a8176884b8d40225e7d0fa02e97363043b170ecb94c4ffae75f4615513"
CREDIT = data.CREDIT | {
    "changes": "First 100 selected French diesel histories in 2021. Local seller file, two polling schedules and simulated watches. No real alerts."
}
CASES = ("normal", "outage")
FIELDS = (
    "requests",
    "failed",
    "updates",
    "current",
    "history",
    "acks",
    "retries",
    "suffix_bytes",
    "full_bytes",
    "resumed",
)
START = datetime(2021, 4, 14, tzinfo=timezone(timedelta(hours=2)))


def sheet(prices, at):
    return (
        "id,price,shipping,availability,observed_at\n"
        + "".join(
            f"{sku},{value} KRW,KR:::0 KRW,in_stock,{at.isoformat()}\n"
            for sku, value in prices.items()
        )
    ).encode()


def publish(when, edits, prices, opening, first, tick):
    rows = [journal.HEADER.decode() + "\n"]
    for t, sku, old, new in edits:
        stamp = (when + timedelta(seconds=t)).isoformat()
        rows.append(f"{len(rows)},{stamp},{sku},{old} KRW,{new} KRW\n")
    closing = sheet(prices, when + timedelta(seconds=tick))
    line = journal.build(
        "shop", first, len(edits), opening, "".join(rows).encode(), closing
    )
    return closing, line + b"\n"


def visit(row, device, token, raw, new, current):
    checkpoint = board.cursor(device)
    if checkpoint["token"] == token:
        require(not new and not current)
        return
    start = checkpoint["offset"]
    tail = raw[start:]
    reply = board.sync(device, token, tail, start or None)
    row["updates"] += 1
    row["resumed"] += tail.count(b"\n") > 1
    row["full_bytes"] += len(raw)
    row["suffix_bytes"] += len(tail)
    require(reply["status"] == "updated" and reply["new"] == sorted(new))
    require(not reply["may_display"] and not reply["sent"])
    require(board.cursor(device)["offset"] == len(raw))
    expect = {k: {"seen_at": reply["through"], "total": v} for k, v in new.items()}
    require(reply["pending"] == expect)
    retry = board.sync(device, token, b"", len(raw))
    require(retry == reply | {"status": "duplicate", "new": []})
    row["retries"] += 1
    row["history"] += len(new)
    row["current"] += current
    if new:
        ack = gap.ack(device, reply["through"], reply["receipt"])
        require(not ack["pending"])
        row["acks"] += 1


def replay_week(result, stations, week, folder):
    when = START + timedelta(weeks=week)
    paths = {
        f"P{i:02d}": poll.years.events.week(
            times, prices, base.START + week * poll.WEEK
        )
        for i, (times, prices) in enumerate(stations)
    }
    caps = {
        key: prices[0] - 20 for key, (_, prices) in zip(paths, stations, strict=True)
    }
    prices = {key: path[0][1] for key, path in paths.items()}
    opening = sheet(prices, when)
    events = sorted(
        (t, k, old, new)
        for k, path in paths.items()
        for (_, old), (t, new) in pairwise(path)
    )
    result["edits"] += len(events)
    active = {}
    previous, seen = {}, {}
    for case in CASES:
        previous[case], seen[case] = prices.copy(), set()
        gap.enroll(folder / case, "shop", 1, caps, opening)
    pos, first, raw, token = 0, 1, b"", None
    for tick in range(3600, poll.WEEK + 1, 3600):
        start = pos
        while pos < len(events) and events[pos][0] <= tick:
            t, k, old, new = events[pos]
            require(prices[k] == old)
            if old > caps[k] >= new:
                active[k] = t
                result["episodes"] += 1
            elif new > caps[k]:
                active.pop(k, None)
            prices[k] = new
            pos += 1
        if pos > start:
            edits = events[start:pos]
            opening, line = publish(when, edits, prices, opening, first, tick)
            raw += line
            token = board.seal(raw)
            first = board.parse(token).through
            result["lines"] += 1
        for case in CASES:
            row = result[case]
            row["requests"] += 1
            if (
                case == "outage"
                and tick < poll.WEEK
                and (week * 7 + tick // 86400) % 5 == 2
            ):
                row["failed"] += 1
                continue
            new = {k: prices[k] for k, t in active.items() if (k, t) not in seen[case]}
            current = sum(
                previous[case][k] > cap >= prices[k] for k, cap in caps.items()
            )
            require(current <= len(new))
            if token is not None:
                visit(row, folder / case, token, raw, new, current)
            else:
                require(not new and current == 0)
            previous[case] = prices.copy()
            seen[case].update(active.items())
    result["max_bytes"] = max(result["max_bytes"], len(raw))
    for case in CASES:
        require(len(seen[case]) <= len(events))


def check(doc):
    require(
        set(doc)
        == {
            "plan",
            "source",
            "credit",
            "episodes",
            "edits",
            "lines",
            "max_bytes",
            *CASES,
        }
    )
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["source"] == data.PIN and doc["credit"] == CREDIT)
    prior = data.read()
    for k in ("episodes", "edits", "lines", "max_bytes"):
        require(type(doc[k]) is int and doc[k] > 0)
    require(doc["max_bytes"] <= board.MAX_BYTES)
    for case in CASES:
        ref = data.totals(prior, outage=case == "outage", sample=True)
        row = doc[case]
        base.counts(row, FIELDS)
        require(doc["episodes"] == ref["episodes"] and doc["edits"] == ref["edits"])
        require(row["requests"] == ref["requests"] and row["failed"] == ref["failed"])
        require(row["updates"] == row["retries"] == ref["updated"])
        require(0 < row["acks"] <= row["history"] <= row["updates"] * 20)
        require(
            row["resumed"] <= row["updates"]
            and 0 < row["suffix_bytes"] <= row["full_bytes"]
        )
        for arm in ("current", "history"):
            require(row[arm] == ref["arms"][arm]["found"])
    require(doc["lines"] == doc["normal"]["updates"] and doc["normal"]["resumed"] == 0)
    require(doc["normal"]["suffix_bytes"] == doc["outage"]["suffix_bytes"])
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    doc = {
        "plan": PLAN_SHA,
        "credit": CREDIT,
        "source": data.PIN,
        "episodes": 0,
        "edits": 0,
        "lines": 0,
        "max_bytes": 0,
    }
    for case in CASES:
        doc[case] = dict.fromkeys(FIELDS, 0)
    stations = list(islice(data.histories(dict.fromkeys(data.field.SUPPORT, 0)), 100))
    require(len(stations) == 100)
    for i in range(0, 100, 20):
        for week in range(24):
            with TemporaryDirectory() as folder:
                replay_week(doc, stations[i : i + 20], week, Path(folder).resolve())
    return check(doc)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    print({k: v for k, v in doc.items() if k not in ("plan", "source", "credit")})
