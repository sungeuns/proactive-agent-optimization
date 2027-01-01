"""Trusted, ephemeral WooCommerce and Xvfb only. No live notification bus."""

import re
import sys
from itertools import pairwise
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_band as band

from . import lantern_latch_pulse_gap_live_run as live
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, p, rec = live.base, live.old, live.p, live.rec
SERIES, SKUS, CAPS = live.SERIES, live.SKUS, live.CAPS
ARMS = ("current_html", "event_html", "band_html", "band_json")
BOUNDS = [band.range_pct(102000, 1, 3) for _ in SKUS]
B = (98000, 102000)
CASES = (
    *base.CASES[:2],
    ("deeper", base.A, B, base.NORMAL, "none"),
    ("double_drop", base.H, B, base.NORMAL, "none"),
    *base.CASES[3:5],
    *base.CASES[6:],
    ("price", base.A, base.A, base.NORMAL, "price"),
)
STEM = "lantern-latch-pulse-gap-display-shop"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "c956a3e0dc4f2c3440f3fdd5971d47fe3f017b5d6eb20a1511f9c91ef28213a5"


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return live.sources() | {
        n: digest((ROOT / n).read_bytes())
        for n in (
            PLAN,
            "tools/lantern_latch_pulse_gap_band.py",
            "optional/lantern_latch_pulse_gap_display_shop_run.py",
        )
    }


def publish(tables):
    rows = [
        (at, i, before[k], prices[k])
        for (_, before), (at, prices) in pairwise(tables)
        for i, k in enumerate(SKUS)
        if before[k] != prices[k]
    ]
    drops = band.publish(rows, BOUNDS)
    prices = tables[-1][1]

    def html(events):
        return live.html(prices, [(t, SKUS[i], b, a) for t, i, b, a in events])

    return {
        "current_html": (live.html(prices), 0),
        "event_html": (html(rows), len(rows)),
        "band_html": (html(drops), len(drops)),
        "band_json": (p.encode([prices, drops]), len(drops)),
    }


def decode(arm, raw, count, start, end, opening, caps):
    if arm in ("event_html", "current_html"):
        if arm == "event_html":
            prices, high = live.read_events(raw, count, start, end, opening)
        else:
            prices, high = live.paths.decode("current_html", raw), opening
        return prices, {k for k, v in caps.items() if prices[k] <= v < high[k]}
    if arm == "band_html":
        table, heading, text = raw.partition(live.HEADING)
        need(heading)
        prices = live.paths.decode("current_html", table)
        cells = re.findall(
            r"<p>[0-9]+ ([0-9TZ:-]{20}) (SKU[0-9]{4}) ([0-9,]+)원 → ([0-9,]+)원</p>",
            text.decode(),
        )
        rows = [
            (
                p.importer.timestamp(t),
                SKUS.index(k),
                int(b.replace(",", "")),
                int(a.replace(",", "")),
            )
            for t, k, b, a in cells
        ]
        need(live.html(prices, [(t, SKUS[i], b, a) for t, i, b, a in rows]) == raw)
    else:
        need(arm == "band_json")
        prices, rows = p.parse(raw)
        need(p.encode([prices, rows]) == raw)
    p.totals(prices)
    need(prices.keys() == opening.keys() and len(rows) == count)
    need(
        all(low <= caps[k] <= high for k, (low, high) in zip(SKUS, BOUNDS, strict=True))
    )
    prior = (start, -1)
    candidates = set()
    for t, i, b, a in rows:
        need(all(type(x) is int for x in (t, i, b, a)))
        need(start < t <= end and 0 <= i < len(SKUS) and (t, i) > prior)
        need(a > 0 and band.intersects(b, a, *BOUNDS[i]))
        prior = (t, i)
        k = SKUS[i]
        if b > caps[k] >= a and prices[k] <= caps[k]:
            candidates.add(k)
    return prices, candidates


def receive(path, arm, seq, end, raw, count):
    with p.locked(path, "agent") as state:
        if state.get("closed"):
            return p.reply(state, "withdrawn")
        if state["head"][0] == seq:
            need(state["packet"] == digest(raw) and state["head"][1] == end)
            return p.reply(state, "duplicate")
        need(
            state["series"] == SERIES and state["head"][0] == 1 and not state["pending"]
        )
        prices, work = decode(
            arm, raw, count, state["head"][1], end, state["prices"], state["caps"]
        )
        state.update(
            head=p.checkpoint(SERIES, seq, end, prices),
            prices=prices,
            packet=digest(raw),
            pending={
                k: {"through": seq, "origin": seq, "total": prices[k]} for k in work
            },
        )
        return p.reply(state, "updated")


def trial(site, workers, screens, i, name, first, last, regular, fault):
    locations = {}
    for j, arm in enumerate(ARMS):
        idx = (i + j) % 4
        locations[arm] = site.dir / f"display-{i}-{arm}.db", screens[idx], idx
    row = {"case": name}
    tables = []

    def record(key, mode, prices):
        edit = row[key] = rec(base.call, site, "edit", mode, *prices, *regular)
        carts = row[key + "_carts"] = base.quotes(site, workers)
        tables.append(live.checked(edit[1], carts))
        need(not edit[1]["until"] or old.now() < edit[1]["until"])
        return edit[1]

    def next_second():
        old.until((old.now() // 1000 + 1) * 1000 + 10)

    next_second()
    initial = record("initial", "first", first)
    row["init"] = {
        arm: live.register(loc[0], arm, *tables[0]) for arm, loc in locations.items()
    }
    need(old.now() < initial["until"])
    if i < 4:
        old.until(initial["begin"] + 1010)
        if name == "double_drop":
            record("middle", "new", base.A)
            next_second()
    else:
        old.until(initial["until"] + 10)
        record("middle", "restore", first)
        next_second()
    final = record("final", "extend" if name == "extension" else "new", last)
    seq, end = len(tables), tables[-1][0]
    packets = publish(tables)
    row["sync"] = {}
    for arm, (path, _, _) in locations.items():
        raw, count = packets[arm]
        row["sync"][arm] = live.body(raw) | {
            "count": count,
            "first": rec(receive, path, arm, seq, end, raw, count),
            "repeat": rec(receive, path, arm, seq, end, raw, count),
        }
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
        row["withdraw"] = {
            arm: rec(p.withdraw, loc[0]) for arm, loc in locations.items()
        }
    row["carts"] = base.quotes(site, workers)
    if fault == "expired":
        old.until(final["until"] + 10)
    request = {
        "series": SERIES,
        "through": seq,
        "deadline": final["until"],
        "carts": {k: v[1] for k, v in row["carts"].items()},
    }
    row["screens"] = base.lab.monitor(workers, locations, ARMS, request, fault)
    row["finish"] = {
        arm: rec(receive, loc[0], arm, seq, end, *packets[arm])
        for arm, loc in locations.items()
    }
    need(fault == "expired" or old.now() < final["until"])
    print(name, [arm for arm, v in row["screens"].items() if v["notify"]], flush=True)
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
