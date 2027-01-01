"""Non-commercial research on aggregating scheduled inventory checks on one device."""

import argparse
import json
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch
from zlib import crc32

from . import catch_renew_rechecktime_data as base

ROOT = base.ROOT
PLAN = ROOT / "research/catch-renew-duewatch-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-duewatch-data.json"
PIN = "359f192f47472f7bfd5443b92d07c98a17b28571ed2f273efff3e6d16611a4ee"
MODES = (
    "silent",
    "exact",
    "slot2",
    "slot5",
    "slot30",
    "guard30",
    "slack4",
    "slack29",
    "known4",
    "known1",
    "ride4",
    "cancelOnly",
)
WIDTH = {"solo": 1, "four": 4, "sixtyFour": 64, "near64": 64, "pooled": None}
SLOTS = {
    "cancelOnly": 1,
    "silent": 1,
    "exact": 1,
    "slot2": 2,
    "slot5": 5,
    "slot30": 30,
    "guard30": 30,
}
SLACK = {"known1": 1, "ride4": 4, "slack4": 4, "slack29": 29, "known4": 4}
METRICS = ("wakes", "rounds", "checks", "hit", "quick", "delay", "signals", "withJoin")
DAY = base.DAY
PARAM = (
    "devices",
    "joined",
    "opportunities",
    "joinWakes",
    "quickFloor",
    "totalFloor",
    "anyFloor",
    "cancellations",
    "extensions",
    "overlapDevices",
)
digest = base.digest


class Watch(NamedTuple):
    start: int
    stop: int
    want: int
    rows: list
    signal: int | None
    scene: str
    first: int | None
    predicted: int


def check(condition):
    if not condition:
        raise ValueError(
            "Check overlapping reservations, wake times and the pinned study sources"
        )


def sources():
    raw = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(raw.count(tag) == 1)
    return {
        "script": digest(raw.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "reference": base.PIN,
        "inputs": base.sources(),
        "groupSize": WIDTH,
        "modes": list(MODES),
        "notice": "Aggregate non-commercial research only. Olist adaptation CC BY-NC-SA 4.0. Modeled groups, scheduling, stock and simulated interventions. No individual data distributed.",
    }


def first_hold(entries, ttl):
    """Stress control. The first accepted reservation after the warmup suffices."""
    holds = []
    for t, batch in groupby(entries, key=lambda x: x[0]):
        if t + ttl + base.EXTRA > DAY:
            return None
        holds = [r for r in holds if r[0] > t]
        accepted = base.admit(holds, t, (q for _, q in batch), ttl)
        if accepted and t >= ttl:
            return t, tuple(holds)
    return None


def prepare(start, holds, entries, ttl, want, scene):
    rows, notice, _, _ = base.trajectory(start, holds, entries, ttl, scene)
    stop = start + ttl + base.EXTRA
    spans = base.intervals(rows, want, stop)
    return Watch(
        start,
        stop,
        want,
        rows,
        notice[0] if notice else None,
        scene,
        spans[0][0] if spans else None,
        base.due(holds, want),
    )


def floor(watches, slack, required=()):
    """Minimum stabbing set of deliberately relaxed success intervals."""
    intervals = []
    for w in watches:
        if w.first is not None:
            end = w.stop - 1 if slack is None else min(w.stop - 1, w.first + slack)
            pos = bisect_right(required, end)
            if not pos or required[pos - 1] < w.first:
                intervals.append((end, w.first))
    chosen = -1
    count = 0
    for end, first in sorted(intervals):
        if first > chosen:
            chosen = end
            count += 1
    return count + len(required)


def put(pending, i, eta, stop, mode):
    if eta >= stop:
        return
    if mode in SLOTS:
        q = SLOTS[mode]
        when = (eta + q - 1) // q * q
        if mode == "guard30":
            when = min(when, stop - 1)
        if when < stop:
            pending[i] = (when, when)
    else:
        pending[i] = (eta, min(stop - 1, eta + SLACK[mode]))


def alarm(pending, mode):
    if not pending:
        return DAY
    limit = min(end for _, end in pending.values())
    if mode in ("known1", "known4"):
        return max(t for t, _ in pending.values() if t <= limit)
    return limit


def events_for(watches):
    events = defaultdict(lambda: [[], []])
    for i, w in enumerate(watches):
        events[w.start][0].append(i)
        if w.signal is not None:
            events[w.signal][1].append(i)
    return [(t, *events[t]) for t in sorted(events)]


def replay(watches, events, mode):
    """Only registrations and changes that have already arrived can alter an alarm."""
    pending = {}
    done = set()
    pos = 0
    wakes = rounds = checks = hit = quick = delay = signals = shared = 0
    previous = -1
    while pos < len(events) or pending:
        at = alarm(pending, mode)
        external = events[pos][0] if pos < len(events) else DAY
        now = min(at, external)
        check(previous < now < DAY)
        previous = now
        jobs = {i for i, (t, _) in pending.items() if t <= now} if now == at else set()
        starts = ()
        if now == external:
            _, starts, changes = events[pos]
            pos += 1
            if mode != "silent":
                for i in changes:
                    if i not in done and (
                        mode != "cancelOnly" or watches[i].scene == "cancel"
                    ):
                        jobs.add(i)
                        signals += 1
        # A live change can replace the very alarm that another SKU was
        # waiting to share. Read ready peers at this check instead.
        if now < at and (
            (mode in ("known1", "known4") and jobs)
            or (mode == "ride4" and (starts or jobs))
        ):
            jobs.update(i for i, (eta, _) in pending.items() if eta <= now)
        if starts or jobs:
            wakes += 1
        if starts and jobs:
            shared += 1
        if jobs:
            rounds += 1
            checks += len(jobs)
        for i in starts:
            w = watches[i]
            put(pending, i, w.predicted, w.stop, mode)
        for i in jobs:
            pending.pop(i, None)
            w = watches[i]
            check(w.start < now < w.stop and i not in done)
            p = bisect_right(w.rows, now, key=lambda r: r[0]) - 1
            holds = w.rows[p][1]
            if base.stock(holds) >= w.want:
                check(w.first is not None and w.first <= now)
                hit += 1
                quick += now - w.first < 5
                delay += now - w.first
                done.add(i)
            else:
                put(pending, i, base.due(holds, w.want), w.stop, mode)
    return (wakes, rounds, checks, hit, quick, delay, signals, shared)


def device(watches):
    events = events_for(watches)
    marks = {
        "devices": 1,
        "joined": len(watches),
        "opportunities": sum(w.first is not None for w in watches),
        "joinWakes": sum(bool(xs) for _, xs, _ in events),
        "quickFloor": floor(watches, 4),
        "totalFloor": floor(watches, 4, [t for t, xs, _ in events if xs]),
        "anyFloor": floor(watches, None),
        "cancellations": sum(w.scene == "cancel" for w in watches),
        "extensions": sum(w.scene == "extend" for w in watches),
    }
    # Overlap of planned observation windows, even if a watch could close early.
    spans = sorted((w.start, w.stop) for w in watches)
    marks["overlapDevices"] = int(
        any(a < prev for (a, _), (_, prev) in zip(spans[1:], spans[:-1], strict=True))
    )
    for mode in MODES:
        marks[mode] = dict(zip(METRICS, replay(watches, events, mode), strict=True))
    return marks


def aggregate(watches):
    result = {}
    nearby = sorted(watches, key=lambda w: w.start)
    for label, size in WIDTH.items():
        ordered = nearby if label == "near64" else watches
        width = size or len(ordered)
        totals = {}
        for i in range(0, len(ordered), width):
            base.add(totals, device(ordered[i : i + width]))
        result[label] = totals
    return result


def capture(groups, ttl, tag, output, broad):
    sources = []
    for sku, entries in groups.items():
        if not broad and len(entries) < 2:
            continue
        anchor = first_hold(entries, ttl) if broad else base.anchor(entries, ttl)
        if anchor:
            rank = crc32(f"rank:{tag}:{sku}".encode())
            action = crc32(f"change:{sku}:{tag}".encode()) % 4
            sources.append((rank, sku, anchor, entries, action))
    if not sources:
        return
    for label in ("broad",) if broad else ("natural", "mixed"):
        watches = []
        for _, _, (start, holds), entries, action in sorted(sources):
            scene = (
                ("cancel", "extend", "inflow", "inflow")[action]
                if label == "mixed"
                else "inflow"
            )
            watches.append(
                prepare(start, holds, entries, ttl, 4 if broad else 3, scene)
            )
        base.add(output.setdefault(label, {}), aggregate(watches))


def task(spec):
    store, name, path, days, broad = spec
    data = {}
    number = 0

    def daily(groups, ttl, _):
        nonlocal number
        if groups:
            number += 1
            capture(groups, ttl, f"{store}:{name}:{number}", data, broad)

    # Reuse exactly the previous archive readers and same-day deduplication.
    # Each worker is a separate spawned process, and only its daily consumer changes.
    with patch.object(base, "replay_day", daily):
        original = (
            base.olist(path)
            if store == "olist"
            else base.cart_file(path, store, name, days)
        )
    return {"stats": dict(original["stats"]), "groups": data}


def raw(archives, folder, validation=True):
    specs = [("olist", ("olist", base.BR["file"], archives, None, False))]
    for suffix, days in (("", base.DAYS), ("Next", base.NEXT)):
        if suffix and not validation:
            continue
        for k, files in base.carts.FILES.items():
            for name in files:
                specs.append((k + suffix, (k, name, folder, days, False)))
                if k == "cosmetics":
                    specs.append(
                        (
                            "broad" + suffix,
                            (k, name, folder, (7 if suffix else 6,), True),
                        )
                    )
    panels = {}
    with ProcessPoolExecutor(max_workers=5, mp_context=get_context("spawn")) as pool:
        for (store, _), data in zip(
            specs, pool.map(task, (pair for _, pair in specs)), strict=True
        ):
            base.add(panels.setdefault(store, {}), data)
    return {"sources": sources(), "panels": panels}


def verify_group(row, label):
    check(row.keys() == set(PARAM + MODES))
    n = row["joined"]
    p = row["opportunities"]
    starts = row["joinWakes"]
    check(n >= starts >= row["devices"] >= row["overlapDevices"])
    check(n >= p >= row["quickFloor"] >= row["anyFloor"])
    check(
        starts + row["quickFloor"]
        >= row["totalFloor"]
        >= max(starts, row["quickFloor"])
    )
    check(row["cancellations"] + row["extensions"] <= n)
    if WIDTH[label]:
        check(n <= WIDTH[label] * row["devices"])
    if label == "solo":
        check(n == row["devices"] == starts and not row["overlapDevices"])
        check(row["quickFloor"] == p == row["anyFloor"] and row["totalFloor"] == p + n)
        check(row["known4"] == row["known1"] == row["exact"])
    for mode in MODES:
        r = row[mode]
        check(r.keys() == set(METRICS))
        wakes, rounds, checks, hit, quick, lag, signals, shared = (
            r[k] for k in METRICS
        )
        check(wakes == rounds + starts - shared and shared <= min(rounds, starts))
        check(checks >= rounds and checks >= hit >= quick and hit <= p)
        check(signals <= min(checks, row["cancellations"] + row["extensions"]))
        check(lag >= 5 * (hit - quick))
        if mode in ("exact", "cancelOnly"):
            check(quick == p and lag == 0)
        if hit == p:
            check(rounds >= row["anyFloor"])
        if quick == p:
            check(rounds >= row["quickFloor"] and wakes >= row["totalFloor"])
        if mode == "silent":
            check(not signals)
        if label == "solo":
            check(checks == rounds and not shared)
    check(row["slot30"]["hit"] <= row["guard30"]["hit"])


def verify(doc):
    check(doc["sources"] == sources())
    previous = base.read()["panels"]
    panels = doc["panels"]
    check(panels.keys() == set(previous) | {"broad", "broadNext"})
    base.natural(panels)
    for market, panel in panels.items():
        stats = panel["stats"]
        scenes = panel["groups"]
        if market in previous:
            check(set(scenes) == {"natural", "mixed"})
            ref = previous[market]
            check(all(ref["stats"][k] == v for k, v in stats.items()))
            result = scenes["natural"]["solo"]
            check(result["joined"] == ref["stats"]["observed"])
            check(result["opportunities"] == ref["inflow"]["possible"])
            check(result["exact"]["checks"] == ref["inflow"]["due1"]["checks"])
            check(scenes["mixed"]["solo"]["joined"] == result["joined"])
        else:
            check(set(scenes) == {"broad"} and stats["days"] == 5)
            check(stats["sample"] == stats["events"] + stats["duplicate"])
        for name, groups in scenes.items():
            check(groups.keys() == WIDTH.keys())
            for label, g in groups.items():
                verify_group(g, label)
                check(
                    all(
                        g[key] == groups["solo"][key]
                        for key in (
                            "joined",
                            "opportunities",
                            "cancellations",
                            "extensions",
                        )
                    )
                )
                if name != "mixed":
                    check(not g["cancellations"] and not g["extensions"])
                    check(g["silent"] == g["exact"] == g["cancelOnly"])
                for mode in SLOTS:
                    expected = groups["solo"][mode]
                    check(
                        all(
                            g[mode][k] == expected[k]
                            for k in ("checks", "hit", "quick", "delay", "signals")
                        )
                    )


def read():
    payload = OUT.read_bytes()
    check(digest(payload) == PIN)
    doc = json.loads(payload)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Compare the complete replay against local source archives",
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--cart-folder", type=Path)
    args = parser.parse_args()
    doc = read()
    if args.raw:
        if args.cart_folder is None:
            parser.error("Provide the local --cart-folder for --raw")
        check(raw(args.archives, args.cart_folder) == doc)
    selected = {}
    for name, panel in doc["panels"].items():
        scenes = panel["groups"]
        row = scenes["broad" if name.startswith("broad") else "mixed"]["sixtyFour"]
        selected[name] = {
            k: row[k]
            for k in (
                "joined",
                "opportunities",
                "quickFloor",
                "exact",
                "known4",
                "cancelOnly",
            )
        }
    print(json.dumps(selected, sort_keys=True))


if __name__ == "__main__":
    main()
