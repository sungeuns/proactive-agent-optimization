"""One shared price range and a private replay. No network, scheduler or alerts."""

import argparse
import hashlib
import re
import sys
from pathlib import Path

from . import lantern_latch_pulse_gap_band as band

fit = band.fit
p, gap, need, journal = fit.p, fit.gap, fit.need, fit.journal
WEEK = fit.WEEK
MAX_SIGNALS = 150000
FLAGS = {"may_display": False, "scheduled": False, "sent": False}
FORMAT = "offerwatch.public-range.1"


def example():
    # All orders share the shipping terms. One short BOOK event ends before the
    # 60-minute batch is published. The later drop crosses the entire range.
    def sheet(day):
        return (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{s},96000 KRW,KR:::4000 KRW,in_stock,2025-01-{day:02}T00:00:00+09:00\n"
                for s in ("BOOK", "MUG", "TEA")
            )
        ).encode()

    changes = [
        (1, "08:00", "BOOK", 100000, 99000),
        (1, "08:15", "BOOK", 99000, 98000),
        (1, "09:00", "BOOK", 98000, 95000),
        (1, "09:35", "BOOK", 95000, 100000),
        (2, "06:00", "TEA", 100000, 97000),
        (2, "07:00", "TEA", 97000, 100000),
        (3, "08:00", "BOOK", 100000, 92000),
        (3, "08:05", "MUG", 100000, 96000),
        (3, "08:08", "TEA", 100000, 93000),
        (3, "10:00", "MUG", 96000, 100000),
        (3, "13:00", "TEA", 93000, 100000),
        (3, "15:00", "BOOK", 92000, 100000),
        (5, "11:00", "TEA", 100000, 99000),
        (7, "11:00", "TEA", 99000, 100000),
    ]
    raw = (
        journal.HEADER
        + b"\n"
        + "".join(
            f"{r},2025-01-{d:02}T{h}:00+09:00,{sku},{a} KRW,{b} KRW\n"
            for r, (d, h, sku, a, b) in enumerate(changes, 1)
        ).encode()
    )
    return len(changes), sheet(1), raw, sheet(8), {"BOOK": 95000}


def anchor(raw, shallow, deep):
    at, totals, _, _ = gap.local._read(raw)
    need(at % 1000 == 0 and (at // 1000 + 9 * 3600) % 86400 == 0)
    keys = sorted(totals)
    return at // 1000, keys, [band.range_pct(totals[k], shallow, deep) for k in keys]


def prepare(count, opening, raw, closing, shallow, deep):
    # Validate both vendor snapshots, full journal chain and original count
    # before keeping only seller-public downward crossings.
    doc, _ = gap._unpack(journal.build("public", 1, count, opening, raw, closing))
    start, keys, bounds = anchor(opening, shallow, deep)
    length = doc["last"][1] // 1000 - start
    need(length in (WEEK, 5 * WEEK))
    ids = {s: i for i, s in enumerate(keys)}
    edits = [[] for _ in range(length // WEEK)]
    for t, sku, b, a in fit.changes(raw, start):
        w, local = divmod(t - 1, WEEK)
        edits[w].append((local + 1, ids[sku], b, a))
    return edits, bounds


def publish(count, opening, raw, closing, shallow=4, deep=6):
    edits, bounds = prepare(count, opening, raw, closing, shallow, deep)
    rows = []
    for w, week in enumerate(edits):
        marked = band.publish(week, bounds)
        need(len(rows) + len(marked) <= MAX_SIGNALS)
        rows.extend([w * WEEK + t, i, b, a] for t, i, b, a in marked)
    doc = {
        "format": FORMAT,
        "opening": hashlib.sha256(opening).hexdigest(),
        "shallow": shallow,
        "deep": deep,
        "weeks": len(edits),
        "rows": rows,
    }
    out = p.encode({"doc": doc, "stamp": p.digest(doc)})
    need(len(out) < p.LIMIT)
    return out


def unpack(opening, raw):
    envelope = p.parse(raw)
    p.f.fields(envelope, "doc stamp")
    doc = envelope["doc"]
    p.f.fields(doc, "format opening shallow deep weeks rows")
    need(
        doc["format"] == FORMAT and type(doc["weeks"]) is int and doc["weeks"] in (1, 5)
    )
    need(doc["opening"] == hashlib.sha256(opening).hexdigest())
    need(type(doc["rows"]) is list and len(doc["rows"]) <= MAX_SIGNALS)
    need(envelope["stamp"] == p.digest(doc))
    start, keys, bounds = anchor(opening, doc["shallow"], doc["deep"])
    need((start + doc["weeks"] * WEEK) * 1000 <= p.f.now())
    weeks = [[] for _ in range(doc["weeks"])]
    seen = set()
    last = 0
    for r in doc["rows"]:
        need(type(r) is list and len(r) == 4 and all(type(x) is int for x in r))
        t, i, b, a = r
        p.f.positive(b)
        p.f.positive(a)
        need(last <= t <= doc["weeks"] * WEEK and t > 0 and 0 <= i < len(keys))
        if t != last:
            seen.clear()
            last = t
        need(i not in seen and band.intersects(b, a, *bounds[i]))
        seen.add(i)
        w, local = divmod(t - 1, WEEK)
        weeks[w].append((local + 1, i, b, a))
    return weeks, keys, bounds


def private(keys, bounds, caps):
    p.totals(caps)
    need(caps.keys() <= set(keys))
    amounts = [caps.get(k, 0) for k in keys]
    if any(
        v and not low <= v <= high
        for v, (low, high) in zip(amounts, bounds, strict=True)
    ):
        return None
    return amounts


def review(opening, feed, caps, wait=0, delay=600, limit=28, brief=False):
    """Estimate the rechecks, never claim that an old drop is still live."""
    need(type(wait) is int and wait in (0, 60, 170))
    need(type(delay) is int and 0 <= delay <= 86400)
    need(type(limit) is int and limit in (14, 28, 56))
    weeks, keys, bounds = unpack(opening, feed)
    amounts = private(keys, bounds, caps)
    if amounts is None:
        return {"status": "needs_full_feed", **FLAGS}
    sent = denied = 0
    checks = []
    for w, week in enumerate(weeks):
        visits, n, skipped = fit.schedule(band.pairs(week, amounts), wait, delay, limit)
        sent += n
        denied += skipped
        checks.extend(w * WEEK + t for t in visits)
    result = {
        "status": "review",
        "extra_checks": len(checks) - len(weeks),
        "skipped": denied,
        **FLAGS,
    }
    if not brief:
        result.update(
            publications=sent,
            weeks=len(weeks),
            requests=len(checks),
            operations=sent + len(checks),
            read_seconds=checks,
            wait_minutes=wait,
            delay_seconds=delay,
            limit=limit,
        )
    return result


def replay(count, opening, raw, closing, caps, shallow=4, deep=6):
    edits, bounds = prepare(count, opening, raw, closing, shallow, deep)
    amounts = private(anchor(opening, shallow, deep)[1], bounds, caps)
    if amounts is None:
        return {"status": "needs_full_feed", **FLAGS}
    results = []
    for week in edits:
        full = [x for x in week if x[2] > x[3]]
        count, arms = band.compare(
            week, amounts, {"full": full, "band": band.publish(full, bounds)}
        )
        results.append((count, arms))
    combined = {
        name: {k: sum(arms[name][k] for _, arms in results) for k in band.FIELDS}
        for name in results[0][1]
    }
    return {
        "status": "replay",
        "weeks": len(edits),
        "episodes": sum(x[0] for x in results),
        "arms": combined,
        **FLAGS,
    }


def load(path, limit):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    need(0 < len(raw) <= limit)
    return raw


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("Invalid options")


def number(token):
    need(re.fullmatch(r"0|[1-9][0-9]{0,5}", token))
    return int(token)


def run(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    cmds = parser.add_subparsers(dest="command", required=True)
    for name in ("demo", "publish", "review", "replay"):
        sub = cmds.add_parser(name, allow_abbrev=False)
        if name == "demo":
            continue
        if name in ("publish", "replay"):
            sub.add_argument("count", type=number)
            sub.add_argument("opening")
            sub.add_argument("changes")
            sub.add_argument("closing")
            sub.add_argument("--min-pct", default=4, type=number)
            sub.add_argument("--max-pct", default=6, type=number)
        else:
            sub.add_argument("opening")
            sub.add_argument("feed")
            sub.add_argument("--wait", default=0, type=number, choices=(0, 60, 170))
            sub.add_argument("--delay", default=600, type=number)
            sub.add_argument("--limit", default=28, type=number, choices=(14, 28, 56))
            sub.add_argument("--brief", action="store_true")
        if name != "publish":
            sub.add_argument("budgets")
    a = parser.parse_args(argv)
    if a.command == "demo":
        count, first, raw, last, caps = example()
        doc = publish(count, first, raw, last)
        return p.encode(
            {
                "status": "demo",
                "regular": review(first, doc, caps, brief=True),
                "deeper": review(first, doc, {"BOOK": 94000}, brief=True),
                "outside": review(first, doc, {"BOOK": 99000}, brief=True),
                **FLAGS,
            }
        )
    opening = load(a.opening, p.importer.LIMIT)
    if a.command == "review":
        return p.encode(
            review(
                opening,
                load(a.feed, p.LIMIT),
                p.parse(load(a.budgets, gap.MAX_JSON)),
                a.wait,
                a.delay,
                a.limit,
                a.brief,
            )
        )
    files = (
        a.count,
        opening,
        load(a.changes, journal.MAX_BYTES),
        load(a.closing, p.importer.LIMIT),
    )
    if a.command == "publish":
        return publish(*files, a.min_pct, a.max_pct)
    return p.encode(
        replay(*files, p.parse(load(a.budgets, gap.MAX_JSON)), a.min_pct, a.max_pct)
    )


def main():
    try:
        result = run(sys.argv[1:])
    except (ValueError, OSError, RecursionError, OverflowError):
        sys.stdout.buffer.write(p.encode({"status": "hold", **FLAGS}) + b"\n")
        raise SystemExit(2) from None
    sys.stdout.buffer.write(result + b"\n")


if __name__ == "__main__":
    main()
