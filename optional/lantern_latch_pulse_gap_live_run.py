"""Real Gap state drives a separate private display host under synthetic controls."""

import gzip
import re
import sys
from datetime import UTC, datetime
from itertools import pairwise
from unittest.mock import patch

from tools import lantern_latch_pulse_gap as g
from tools import lantern_latch_pulse_gap_events as events

from . import lantern_latch_pulse_gap_run as base
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

old, p, rec, paths = base.old, base.p, base.rec, base.paths
SKUS, CAPS, SERIES = base.SKUS, base.CAPS, base.SERIES
ARMS = ("current_html", "event_html", "full", "events")
CASES = base.CASES + tuple(
    (k, base.A, base.A, base.NORMAL, "price" if k == "price" else "none")
    for k in ("price", "truncated", "omitted")
)
STEM = "lantern-latch-pulse-gap-live"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "47fe1876844777901b2cc19d2503f8f1a9d7941d06eb8c0d3979372b9020f2f0"
BASE_SOURCES = base.sources
HEADING = "<h2>배송 포함 총액 변경 이력</h2>".encode()


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return BASE_SOURCES() | {
        path: digest((ROOT / path).read_bytes())
        for path in (
            PLAN,
            "tools/lantern_latch_pulse_gap.py",
            "tools/lantern_latch_pulse_gap_events.py",
            "tools/lantern_latch_pulse_local.py",
            "optional/lantern_latch_pulse_gap_live_run.py",
        )
    }


def stamp(ms):
    return datetime.fromtimestamp(ms // 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sheet(at, prices):
    header = "id,price,shipping,availability,observed_at\n"
    return (
        header
        + "".join(
            f"{k},{prices[k] - 4000} KRW,KR:::4000 KRW,in_stock,{stamp(at)}\n"
            for k in SKUS
        )
    ).encode()


def log(changes):
    header = "row,observed_at,id,before_total,after_total\n"
    return (
        header
        + "".join(
            f"{i},{stamp(at)},{k},{x} KRW,{y} KRW\n"
            for i, (at, k, x, y) in enumerate(changes, 1)
        )
    ).encode()


def html(prices, changes=None):
    body = paths.encode("current_html", prices)
    if changes is None:
        return body
    return (
        body
        + HEADING
        + (
            "".join(
                f"<p>{i} {stamp(at)} {k} {x:,}원 → {y:,}원</p>"
                for i, (at, k, x, y) in enumerate(changes, 1)
            )
        ).encode()
    )


def read_events(raw, count, start, end, opening):
    """The matched HTML reader consumes a single known Korean text template."""
    table, heading, history = raw.partition(HEADING)
    need(heading and type(count) is int and count >= 0)
    prices = paths.decode("current_html", table)
    rows = re.findall(
        r"<p>([0-9]+) ([0-9TZ:-]{20}) (SKU[0-9]{4}) ([0-9,]+)원 → ([0-9,]+)원</p>",
        history.decode(),
    )
    need(len(rows) == count)
    latest = opening.copy()
    high = opening.copy()
    changes = []
    last = start
    seen = set()
    for i, (idx, when, k, x, y) in enumerate(rows, 1):
        at = p.importer.timestamp(when)
        x, y = int(x.replace(",", "")), int(y.replace(",", ""))
        need(start < at <= end and at >= last and (at, k) not in seen)
        need(k in SKUS and int(idx) == i and x == latest[k] and x != y and y > 0)
        high[k] = max(high[k], x)
        seen.add((at, k))
        changes.append((at, k, x, y))
        last, latest[k] = at, y
    need(latest == prices and html(prices, changes) == raw)
    return prices, high


def body(raw):
    return {
        "sha256": digest(raw),
        "raw": len(raw),
        "gzip": len(gzip.compress(raw, compresslevel=6, mtime=0)) if raw else 0,
    }


def report(reply):
    need(reply["sent"] is False and reply["may_display"] is False)
    need(bool(reply["receipt"]) == bool(reply["pending"]))
    return reply | {"receipt": bool(reply["receipt"])}


def private(path):
    return path.with_suffix(".gap")


def register(path, arm, at, opening):
    entry = {"start": old.now()}
    if arm in ("full", "events"):
        raw = sheet(at, opening)
        entry["private"] = report(g.enroll(private(path), SERIES, 1, CAPS, raw))
        board = g.local._read(raw)[1]
    else:
        raw = html(opening)
        board = paths.decode("current_html", raw)
    entry["host"] = paths.apply("current_html", path, board, SERIES, CAPS, 1, at, 0)
    return entry | body(raw) | {"end": old.now()}


def publish(name, tables):
    files = [sheet(*item) for item in tables]
    rows = [
        (at, k, before[k], now[k])
        for (_, before), (at, now) in pairwise(tables)
        for k in SKUS
        if before[k] != now[k]
    ]
    total = len(rows)
    if name == "truncated":
        rows = rows[:-1]
    if name == "omitted":
        rows = [v for v in rows if v[1] != SKUS[0]]
        total = len(rows)
    journal = log(rows)
    full = g.build(SERIES, 1, files)
    try:
        sparse = events.build(SERIES, 1, total, files[0], journal, files[-1])
    except ValueError:
        need(name == "truncated")
        sparse = b""
    need((not sparse) == (name == "truncated"))
    need((full == sparse) == (name not in ("omitted", "truncated")))
    closing = tables[-1][1]
    packets = {
        "full": full,
        "events": sparse,
        "current_html": html(closing),
        "event_html": html(closing, rows),
    }
    return {
        "sheets": [body(v) for v in files],
        "journal": body(journal),
        "count": total,
        "rows": len(rows),
    }, packets


def receive(path, arm, t, at, raw, count):
    entry = body(raw) | {"start": old.now()}
    with p.locked(path, "agent") as state:
        need(
            state["series"] == SERIES and state["head"][0] == 1 and not state["pending"]
        )
        opening, start = state["prices"], state["head"][1]
    if arm in ("full", "events"):
        db = private(path)
        if not raw:
            entry.update(blocked=True, saved=report(g.status(db)))
            return entry | {"end": old.now()}
        reply = g.review(db, t, raw)
        retry = g.review(db, t, raw)
        saved = g.status(db)
        need(reply["receipt"] == retry["receipt"] == saved["receipt"])
        need(reply["pending"] == retry["pending"] == saved["pending"])
        entry.update(review=report(reply), duplicate=report(retry), saved=report(saved))
        # Use the persisted candidate list only. The public summary supplies
        # the closing board, not permission to prepare any extra cards.
        prices = p.parse(raw)["doc"]["prices"]
        work = {k: v["total"] for k, v in saved["pending"].items()}
    else:
        if arm == "event_html":
            try:
                prices, high = read_events(raw, count, start, at, opening)
            except ValueError:
                return entry | {"blocked": True, "end": old.now()}
        else:
            prices, high = paths.decode("current_html", raw), opening
        work = {k: prices[k] for k, cap in CAPS.items() if prices[k] <= cap < high[k]}
    with p.locked(path, "agent") as state:
        need(state["head"][0] == 1 and at > start)
        # Origin labels this review. The time of an unseen crossing is unknown.
        state.update(
            head=p.checkpoint(SERIES, t, at, prices),
            prices=prices,
            pending={
                k: {"total": v, "origin": t, "through": t} for k, v in work.items()
            },
        )
        entry["host"] = p.reply(state, "updated")
    return entry | {"end": old.now(), "blocked": False}


def finish(path, arm, t, raw):
    with p.locked(path, "agent") as state:
        entry = {
            "host": p.reply(state, "withdrawn" if state.get("closed") else "saved"),
            "claims": state.get("handoffs", {}),
        }
    if arm in ("full", "events"):
        db = private(path)
        saved = g.status(db)
        if entry["claims"]:
            need(set(entry["claims"]) == set(saved["pending"]))
            need(all(v[-1] == "accepted" for v in entry["claims"].values()))
            entry["ack"] = report(g.ack(db, t, saved["receipt"]))
        if raw:
            entry["replay"] = report(g.review(db, t, raw))
        entry["saved"] = report(g.status(db))
    return entry


def checked(edit, carts):
    board = {k: carts[k][1]["total"] for k in SKUS}
    need(all(board[k] == sum(edit["items"][k][:2]) for k in SKUS))
    return edit["at"] // 1000 * 1000, board


def trial(site, workers, screens, i, name, first, last, regular, fault):
    locations = {}
    for j, arm in enumerate(ARMS):
        idx = (i + j) % 4
        locations[arm] = (site.dir / f"live-{i}-{arm}.db", screens[idx], idx)
    row = {"case": name, "middle": {}}
    old.until((old.now() // 1000 + 1) * 1000 + 10)
    row["initial"] = rec(base.call, site, "edit", "first", *first, *regular)
    initial = row["initial"][1]
    row["initial_carts"] = base.quotes(site, workers)
    opening = checked(initial, row["initial_carts"])
    row["init"] = {k: register(loc[0], k, *opening) for k, loc in locations.items()}
    need(old.now() < initial["until"])
    if i < 3:
        old.until(initial["begin"] + 1010)
    else:
        old.until(initial["until"] + 10)
        if name != "untouched":
            row["restore"] = rec(base.call, site, "edit", "restore", *first, *regular)
        row["middle"] = base.quotes(site, workers)
        old.until((old.now() // 1000 + 1) * 1000 + 10)
    mode = "extend" if name == "extension" else "new"
    row["final"] = rec(base.call, site, "edit", mode, *last, *regular)
    final = row["final"][1]
    need((final["begin"] > initial["until"]) == (i >= 3))
    witness = base.proof(row["middle"], initial["until"], final["begin"])
    tables = [opening]
    if witness:
        mid = {k: v[1] for k, v in witness.items()}
        if mid != opening[1]:
            tables.append((max(v[0] for v in witness.values()) // 1000 * 1000, mid))
    row["closing_carts"] = base.quotes(site, workers)
    tables.append(checked(final, row["closing_carts"]))
    t = len(tables)
    row["publisher"], packets = publish(name, tables)
    row["sync"] = {
        k: receive(loc[0], k, t, tables[-1][0], packets[k], row["publisher"]["count"])
        for k, loc in locations.items()
    }
    chosen = [k for k, entry in row["sync"].items() if not entry["blocked"]]
    need(chosen == (["current_html", "full"] if name == "truncated" else list(ARMS)))
    if fault in ("stock", "price"):
        row["override"] = rec(
            base.call,
            site,
            "edit",
            "stock" if fault == "stock" else "new",
            *(last if fault == "stock" else base.H),
            *regular,
        )
    if fault == "withdraw":
        row["withdraw"] = {k: rec(p.withdraw, loc[0]) for k, loc in locations.items()}
        row["closed"] = {
            k: rec(lambda path: report(g.withdraw(path)), private(locations[k][0]))
            for k in ("full", "events")
        }
    row["carts"] = base.quotes(site, workers)
    if fault == "expired":
        old.until(final["until"] + 10)
    request = {
        "series": SERIES,
        "through": t,
        "deadline": final["until"],
        "carts": {k: v[1] for k, v in row["carts"].items()},
    }
    row["screens"] = base.lab.monitor(workers, locations, chosen, request, fault)
    row["finish"] = {
        k: rec(finish, loc[0], k, t, packets[k]) for k, loc in locations.items()
    }
    need(fault == "expired" or old.now() < final["until"])
    print(name, t, [k for k, v in row["screens"].items() if v["notify"]], flush=True)
    return row


def measure():
    with patch.multiple(base, ARMS=ARMS, CASES=CASES, run_case=trial, sources=sources):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
