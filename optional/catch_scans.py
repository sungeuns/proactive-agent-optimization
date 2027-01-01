"""Price-page reconstruction on public SteamCozy scans. Export counts only."""

import argparse
import gzip
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from multiprocessing import get_context
from pathlib import Path

from tools import offerwatch_catch_pages as pages
from tools.lantern_latch_pulse_gap_window_overlap_run import decode

from . import store_prices as src
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-scans.json"
PLAN = "e7eb09858b492870fa06036cc0a438865dd5146c308b0b7bbf4a7c0d9da706a5"
MANIFEST = "847c94f35a360eb114d88e0c65274bae35cebc44b3cd06b8a8acfcaf3eb7dfd8"
PIN = "854317e45765c20cd75b7c65cf06f8c7dad49891a34fb448716facf5fd392472"
SIZE = 1000
EXTRA = 1024
PACKETS = {"opening": 1, "full": 9, "delta": 9, "full3": 18, "delta3": 6, "latest": 6}


def sources():
    need(digest((ROOT / "research/catch-scans-plan.ko.md").read_bytes()) == PLAN)
    raw = src.MANIFEST.read_bytes()
    need(digest(raw) == MANIFEST)
    meta = decode(raw)
    src.validate_files(meta)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "manifest": MANIFEST,
        "source": meta["source"] + "/tree/" + meta["revision"] + "/data",
        "credit": "SteamCozy public store observations. UTC scan ends, 8 separate markets, transformed to aggregate counts. No IDs or prices exported.",
        "parser": digest(Path(src.__file__).read_bytes()),
        "format": pages.VERSION,
        "replay": digest(code.replace(marker, b'PIN = ""')),
    }


def issue(series, tables):
    raw = pages.publish(series, tables)
    base, edits = pages.parse(raw, series, tables[-1][0])
    need(base == (tables[0][0] if len(tables) > 1 else 0))
    size = len(gzip.compress(raw, compresslevel=6, mtime=0))
    return (len(raw), size), edits


def charge(row, arm, sizes):
    raw, zipped = sizes
    row[arm + "_packets"] += 1
    row[arm + "_raw"] += raw
    row[arm + "_gzip"] += zipped
    row[arm + "_cost"] += zipped + EXTRA


def update(state, changes):
    after = state.copy()
    for sku, price in changes:
        if price is None:
            after.pop(sku, None)
        else:
            after[sku] = price
    return after


def restore(before, edits, expected):
    """Use the verifier's observation clock even for omitted unchanged frames."""
    by_time = dict(edits)
    states = []
    for t, truth in expected:
        before = update(before, by_time.pop(t, ()))
        need(before == truth)
        states.append(before)
    need(not by_time)
    return states


def score(row, caps, start, restored):
    """A visible final low suffix needs an observed high immediately before it."""
    a, b, end = restored
    for key, cap in caps.items():
        price = end.get(key, 0)
        if not 0 < price <= cap:
            continue
        original = start.get(key, 0)
        latest = original > cap
        high = next(
            (p for frame in (b, a, start) if not 0 < (p := frame.get(key, 0)) <= cap),
            0,
        )
        if high > cap:
            row["active"] += 1
            if latest:
                row["endpoint_hit"] += 1
            elif original:
                row["reentry"] += 1
            else:
                row["unknown_start"] += 1
        elif latest:
            row["unsupported"] += 1


def chunk(row, series, keys, stamps, scans):
    sku = {k: f"P{i:06d}" for i, k in enumerate(keys)}
    tables = [
        [at, {label: scan[k] for k, label in sku.items() if k in scan}]
        for at, scan in zip(stamps, scans, strict=True)
    ]
    row["groups"] += 1
    row["items"] += len(keys)
    row["opening_items"] += len(tables[0][1])
    full, steps = [], []
    state, seen = {}, set()
    for i, table in enumerate(tables):
        cost, edits = issue(series, [table])
        full.append(cost)
        charge(row, "full", cost)
        restore({}, edits, [table])
        row["observations"] += len(table[1])
        if not i:
            charge(row, "opening", cost)
        else:
            cost, edits = issue(series, tables[i - 1 : i + 1])
        charge(row, "delta", cost)
        changes = edits[0][1] if edits else []
        steps.append(changes)
        if i:
            row["changes"] += len(changes)
            for key, value in changes:
                if value is None:
                    row["removed"] += 1
                elif key in state:
                    row["repriced"] += 1
                elif key in seen:
                    row["returned"] += 1
                else:
                    row["introduced"] += 1
        state = restore(state, edits, [table])[0]
        seen.update(state)
        row["matched"] += 1
    need(seen == set(sku.values()))

    caps = {k: price * 95 // 100 for k, price in tables[0][1].items()}
    for stop in range(3, 9):
        window = tables[stop - 3 : stop + 1]
        prior = window[0][1]
        cost, edits = issue(series, window)
        charge(row, "delta3", cost)
        charge(row, "latest", full[stop])
        for size in full[stop - 2 : stop + 1]:
            charge(row, "full3", size)
        restored = restore(prior, edits, window[1:])
        row["matched3"] += len(restored)
        score(row, caps, prior, restored)
        # Deliberate wrong-base control, never accepted as a real update.
        stale = update(prior, steps[stop])
        row["wrong_base_errors"] += sum(
            stale.get(k) != restored[-1].get(k) for k in sku.values()
        )


def panel(arg):
    event, files = arg
    scans, stamps, stats = [], [], Counter()
    for f in files:
        scan, info = src.scan(ROOT / "artifacts/steam", f)
        scans.append(scan)
        stamps.append(int(datetime.fromisoformat(f["end"]).timestamp()))
        stats.update(info)
    keys = sorted(set().union(*scans))
    rows = {}
    for index, region in enumerate(src.MARKETS):
        items = [k for k in keys if k % 8 == index]
        row = Counter(
            active=0, endpoint_hit=0, reentry=0, unknown_start=0, unsupported=0
        )
        for j in range(0, len(items), SIZE):
            series = f"Shop{event[0].upper()}{region.upper()}{j // SIZE:03d}"
            chunk(row, series, items[j : j + SIZE], stamps, scans)
        rows[region] = dict(row)
    return event, {"markets": rows, "input": dict(stats)}


def run():
    info = sources()
    files = src.validate_files(decode(src.MANIFEST.read_bytes()))
    jobs = [(e, files[9 * i : 9 * (i + 1)]) for i, e in enumerate(src.EVENTS)]
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        panels = dict(pool.map(panel, jobs))
    return check({"sources": info, "panels": panels})


def total(panel):
    row = Counter()
    for market in panel["markets"].values():
        row.update(market)
    return row


def check(doc):
    exact(doc["sources"], sources())
    need(set(doc["panels"]) == set(src.EVENTS))
    stats = Counter()
    for p in doc["panels"].values():
        stats.update(p["input"])
        need(set(p["markets"]) == set(src.MARKETS))
        need(total(p)["observations"] == p["input"]["valid_pairs"])
        for data in p["markets"].values():
            r = Counter(data)
            need(all(type(v) is int and v >= 0 for v in r.values()))
            need(0 < r["opening_items"] <= r["items"] <= r["observations"])
            need(r["groups"] == (r["items"] + SIZE - 1) // SIZE)
            need(r["matched"] == 9 * r["groups"] and r["matched3"] == 2 * r["matched"])
            need(r["opening_items"] + r["introduced"] == r["items"])
            need(
                r["changes"]
                == r["removed"] + r["repriced"] + r["returned"] + r["introduced"]
            )
            need(r["active"] == r["endpoint_hit"] + r["reentry"] + r["unknown_start"])
            need(r["active"] + r["unsupported"] <= 6 * r["opening_items"])
            need(r["wrong_base_errors"] <= 6 * r["items"])
            for key, count in PACKETS.items():
                need(r[key + "_packets"] == count * r["groups"])
                need(min(r[key + "_raw"], r[key + "_gzip"]) > 0)
                need(r[key + "_cost"] == r[key + "_gzip"] + EXTRA * r[key + "_packets"])
    exact(stats, {"rows": 6300065, "unsupported": 31336, "valid_pairs": 6268729})
    return doc


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = decode(raw)
    need(canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    for event, p in doc["panels"].items():
        for region, r in [*p["markets"].items(), ("total", total(p))]:
            print(
                event,
                region,
                *(
                    round(r["full_" + k] / r["delta_" + k], 3)
                    for k in ("raw", "gzip", "cost")
                ),
                round(r["full3_cost"] / r["delta3_cost"], 3),
                round(r["latest_cost"] / r["delta3_cost"], 3),
                r["active"],
                r["reentry"],
                r["unknown_start"],
                r["unsupported"],
            )
