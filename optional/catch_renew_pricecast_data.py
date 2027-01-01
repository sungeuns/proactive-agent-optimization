"""Replay published prices locally. Store counts, never rows or interests."""

import argparse
import json
import zlib
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path
from random import Random
from typing import NamedTuple

from tools import offerwatch_renew_freshgroup as fg
from tools import offerwatch_renew_pricecast as cast

from . import catch_renew_changepass_data as data
from . import catch_renew_freshgroup_data as previous
from . import catch_renew_queueonce_data as gas

ROOT = data.ROOT
OUT = ROOT / "results/measured/catch-renew-pricecast-data.json"
PLAN = ROOT / "research/catch-renew-pricecast-data-plan.ko.md"
PIN = "09d742defd66181bdf5906ea263d4a0c838fbe1343faf370583ce5227558c82f"
ALL = tuple(range(64))
WATCH = (1, 4, 16, 64)
DEVICES = 8
SETUP = 384
GAP = 300
PERIOD = 21600
FEEDS = ("steam", "wool", "fuel")
PACES = {"fuel": (60, 300, 900, 3600, 600), "scan": (3600, 21600, 43200, 86400)}
HEARTBEATS = (30, 60, 120, 300, 600, 1800, 3600, 7200, 14400)
PROFILES = {"live": (0, 0), "broken": (PERIOD, GAP), "stress": (7200, 900)}


def profiles(fuel):
    return tuple(PROFILES) if fuel else ("live", "broken")


def check(ok):
    if not ok:
        raise ValueError("inconsistent price stream evidence")


class State(NamedTuple):
    at: int
    values: tuple
    since: tuple


def fall(a, b):
    return a is not None and b is not None and 100 * b <= 98 * a


def states(rows):
    """Every change closes the old opportunity, including a missing price."""
    out = []
    previous_time = 0
    for t, values in rows:
        check(
            type(t) is int
            and t > previous_time
            and type(values) is tuple
            and values
            and all(v is None or type(v) is int and v > 0 for v in values)
        )
        previous_time = t
        if not out:
            out.append(State(t, values, (0,) * len(values)))
            continue
        old = out[-1]
        check(t > old.at and len(old.values) == len(values))
        if values != old.values:
            marks = tuple(
                s if a == b else t if fall(a, b) else 0
                for a, b, s in zip(old.values, values, old.since)
            )
            out.append(State(t, values, marks))
    return out


def project(trace, slots):
    result = []
    for row in trace:
        amounts = tuple(row.values[i] for i in slots)
        if not result or result[-1].values != amounts:
            result.append(State(row.at, amounts, tuple(row.since[i] for i in slots)))
    return result


def score(samples, ttl):
    """Last seen price vs. reset on reconnect vs. an explicit last-drop witness."""
    result = Counter(
        dict.fromkeys(("hit", "safe", "late", "false", "proof", "delay", "under60"), 0)
    )
    old = samples[0][0]
    for now, restart in samples[1:]:
        for a, b, s in zip(old.values, now.values, now.since):
            active = old.at < s <= now.at < s + ttl
            result["proof"] += active
            if fall(a, b):
                if active:
                    result["hit"] += 1
                    result["safe"] += not restart
                    result["delay"] += now.at - s
                    result["under60"] += now.at - s < 60
                else:
                    result["late" if s else "false"] += 1
        old = now
    return result


def sessions(trace, end, period=0, gap=0):
    """Snapshots cover the current state even if the last report was hours ago."""
    start = trace[0].at
    check(start <= trace[-1].at < end and (period == gap == 0 or 0 < gap < period))
    times = [r.at for r in trace]
    cut = start + period if period else end
    while start < end:
        stop = min(end, cut)
        i = bisect_right(times, start)
        rows = [trace[i - 1]._replace(at=start)]
        while i < len(trace) and times[i] < stop:
            rows.append(trace[i])
            i += 1
        yield rows, stop
        start = stop + gap
        cut += period


def codes(slots):
    return tuple(f"p{i:02d}" for i in slots)


def selector(slots):
    return 0 if slots == ALL else 8


def wire(runs, end, slots, ttl):
    """Exact SSE lengths. Continuous gzip sensitivity uses event-by-event flushes."""
    market = fg.Market("public", "zone", "g1", codes(slots), end * 1000)
    out = Counter(
        dict.fromkeys(
            (
                "starts",
                "frames",
                "setup",
                "first",
                *(f"ping{p}" for p in HEARTBEATS),
                "extraProof",
                "compact",
                "json",
                "full",
                "gzipCompact",
                "gzipJson",
            ),
            0,
        )
    )
    rev = 0
    prior = None
    for rows, stop in runs:
        out["starts"] += 1
        out["setup"] += SETUP + selector(slots)
        last = None
        if prior is not None:
            row = rows[0]
            active = [
                [i, s] for i, s in enumerate(row.since) if prior < s <= row.at < s + ttl
            ]
            out["extraProof"] += len(b"data:" + fg.raw(active) + b"\n\n")
        prior = stop - 1
        gz = {m: zlib.compressobj(6, wbits=31) for m in ("json", "compact")}
        for j, row in enumerate(rows):
            rev += 1
            quote = fg.Quote(market, rev, row.at * 1000, row.values)
            frame = cast.event(quote, last)
            check(cast.receive(market, frame, last, now=quote.at) == quote)
            if last is None:
                out["first"] += len(frame)
            out["frames"] += 1
            for mode in ("compact", "json", "full"):
                chunk = (
                    frame
                    if mode == "compact" or last is None
                    else cast.event(quote, last, mode=mode)
                )
                out[mode] += len(chunk)
                if mode in gz:
                    out["gzip" + mode.title()] += len(
                        gz[mode].compress(chunk) + gz[mode].flush(zlib.Z_SYNC_FLUSH)
                    )
            idle = (rows[j + 1].at if j + 1 < len(rows) else stop) - row.at - 1
            for pace in HEARTBEATS:
                out[f"ping{pace}"] += idle // pace * len(cast.PING)
            last = quote
    return out


def poll_grid(trace, end, step, phase):
    """Count unchanged polls arithmetically, collapse unobserved changes."""
    check(0 < phase <= step)
    first = trace[0].at + phase
    calls = max(0, 1 + (end - 1 - first) // step)
    obs = [(trace[0], False)]
    for row in trace[1:]:
        at = first + max(0, (row.at - first + step - 1) // step) * step
        if at >= end:
            break
        if at == obs[-1][0].at:
            obs.pop()
        obs.append((row._replace(at=at), False))
    return calls, obs


def small(obj):
    body = fg.raw(obj)
    return min(len(body), len(zlib.compress(body, 6)))


def change(old, values):
    if old == values:
        return 0
    pairs = [[i, v] for i, v in enumerate(values) if old[i] != v]
    return 1 + min(small(values), small(pairs))


def polling(calls, samples, slots, ttl):
    counts = score(samples, ttl)
    del counts["safe"]
    first = samples[0][0]
    counts.update(
        {
            "calls": calls,
            "setup": SETUP + selector(slots) + small([codes(slots), first.values]),
            "body": 0,
            "proofBody": 0,
        }
    )
    old = first
    for row, _ in samples[1:]:
        counts["body"] += change(old.values, row.values)
        counts["proofBody"] += change(
            tuple(zip(old.values, old.since)), tuple(zip(row.values, row.since))
        )
        old = row
    return counts


def adaptive(times, end, trace, slots, ttl):
    """Use only the current publication timestamp observed at each actual poll."""
    observed = [(trace[0], False)]
    latest = now = times[0]
    shortest = None
    while True:
        now = max(now + ttl, latest + (shortest or 0))
        if now >= end:
            break
        row = trace[bisect_right(trace, now, key=lambda r: r.at) - 1]
        observed.append((row._replace(at=now), False))
        stamp = times[bisect_right(times, now) - 1]
        if stamp > latest:
            interval = stamp - latest
            shortest = min(interval, shortest or interval)
            latest = stamp
    cost = polling(len(observed) - 1, observed, slots, ttl)
    cost["stampBytes"] = 4 * len(observed)
    return cost


def paths(trace, end, slots, ttl, conditions):
    out = {}
    for name in conditions:
        runs = list(sessions(trace, end, *PROFILES[name]))
        samples = [(row, i == 0) for rows, _ in runs for i, row in enumerate(rows)]
        out[name] = (wire(runs, end, slots, ttl), score(samples, ttl))
    return out


def measure(group, index, rows, end, summary):
    fuel = group.startswith("gas")
    ttl = 600 if fuel else 21600
    paces = PACES["fuel" if fuel else "scan"]
    trace = states(rows)
    check(trace and len(trace[0].values) == 64 and all(trace[0].values))
    summary["blocks"] += 1
    summary["seconds"] += end - trace[0].at
    summary["changes"] += len(trace) - 1
    cache = {}
    for device in range(DEVICES):
        rng = Random(f"pricecast/{group}/{index}/{device}")
        permutation = rng.sample(ALL, 64)
        phase = {p: rng.randint(1, p) for p in paces}
        for width in WATCH:
            slots = tuple(sorted(permutation[:width]))
            if slots not in cache:
                view = project(trace, slots)
                cache[slots] = (view, paths(view, end, slots, ttl, profiles(fuel)))
            view, methods = cache[slots]
            cell = summary["sizes"][str(width)]
            cell["devices"] += 1
            cell["events"] += sum(t == row.at for row in view for t in row.since)
            for name, (cost, accuracy) in methods.items():
                cell[name]["wire"].update(cost)
                cell[name]["score"].update(accuracy)
            for p in paces:
                cell["poll"][str(p)].update(
                    polling(*poll_grid(view, end, p, phase[p]), slots, ttl)
                )
            if not fuel:
                cell["poll"]["adaptive"].update(
                    adaptive([r[0] for r in rows], end, view, slots, ttl)
                )
                cell["poll"]["schedule"].update(
                    polling(len(rows) - 1, [(row, False) for row in view], slots, ttl)
                )
    for width in WATCH:
        sets = [c for slots, (_, c) in cache.items() if len(slots) == width]
        for name in profiles(fuel):
            for method in sets:
                summary["sizes"][str(width)][name]["origin"].update(method[name][0])


def empty(fuel):
    return {
        "blocks": 0,
        "seconds": 0,
        "changes": 0,
        "sizes": {
            str(w): {
                "devices": 0,
                "events": 0,
                "poll": {
                    str(p): Counter()
                    for p in (
                        PACES["fuel"]
                        if fuel
                        else (*PACES["scan"], "schedule", "adaptive")
                    )
                },
                **{
                    mode: {"wire": Counter(), "score": Counter(), "origin": Counter()}
                    for mode in profiles(fuel)
                },
            }
            for w in WATCH
        },
    }


def rank(name, key):
    return data.digest(f"{name}/{key}".encode())


def scans(folder, name, audit):
    wool = name == "wool"
    read = data.wool_panel if wool else data.digital_panel
    rows = []
    for meta in data.entries(name):
        panel, discount, at = read(folder, meta, audit)
        if not rows:
            candidates = [
                key
                for key, value in panel.items()
                if key not in discount and previous.amount(value, wool)
            ]
            audit["candidates"] = len(candidates)
            keys = sorted(candidates, key=lambda k: rank(name, k))[:256]
            check(len(keys) == 256)
        amounts = tuple(previous.amount(panel.get(k, data.UNKNOWN), wool) for k in keys)
        audit["missing"] += amounts.count(None)
        rows.append((at // 1000, amounts))
    audit["panels"] = len(rows)
    summary = empty(False)
    for i in range(4):
        block = [(t, values[i * 64 : (i + 1) * 64]) for t, values in rows[:-1]]
        measure(name, i, block, rows[-1][0], summary)
    return {name: summary}


def fuel(folder, audit):
    audit["raw"], raw = gas.fuel_rows(folder)
    series = {k: gas.timeline(events, audit) for k, events in raw["Unleaded"].items()}
    results = {name: empty(True) for name in ("gasRandom", "gasBusy")}
    for month in range(1, 13):
        start = (date(2025, month, 10) - date(2025, 1, 1)).days * 1440 - 600
        first = {}
        busy = {}
        for k, seq in series.items():
            i = bisect_right(seq, start, key=lambda x: x[0])
            j = bisect_right(seq, start - 10080, key=lambda x: x[0])
            if i > j and seq[i - 1][1]:
                first[k] = i
                busy[k] = sum(seq[a][1] != seq[a - 1][1] for a in range(j + 1, i))
        audit["candidates"] += len(first)
        order = sorted(first, key=lambda k: rank(f"gas/{month}", k))
        groups = {
            "gasRandom": order[:64],
            "gasBusy": sorted(order, key=lambda k: -busy[k])[:64],
        }
        audit["overlap"] += len(set(groups["gasRandom"]) & set(groups["gasBusy"]))
        for name, keys in groups.items():
            initial = []
            updates = defaultdict(dict)
            for pos, k in enumerate(keys):
                i = first[k]
                initial.append(series[k][i - 1][1])
                for t, v in series[k][i:]:
                    if t >= start + 2880:
                        break
                    updates[t][pos] = v or None
            t0 = 1735689600 + start * 60
            rows = [(t0, tuple(initial))]
            for t, values in sorted(updates.items()):
                for pos, v in values.items():
                    initial[pos] = v
                rows.append((1735689600 + t * 60, tuple(initial)))
            measure(name, month, rows, t0 + 172800, results[name])
    return results


def market(folder, name):
    audit = Counter()
    groups = fuel(folder, audit) if name == "fuel" else scans(folder, name, audit)
    return {"audit": audit, "groups": groups}


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    src = data.sources()
    desc = "Simulated public streams and conditional polling of observed prices. No actual alerts."
    return {
        "script": data.digest(text.replace(tag, b"PIN = " + b'""')),
        "plan": data.digest(PLAN.read_bytes()),
        "extension": data.digest(
            PLAN.with_name("catch-renew-pricecast-data-extension.ko.md").read_bytes()
        ),
        "inputs": {
            **{n: src[n] | {"changes": desc} for n in ("steam", "wool")},
            "fuel": gas.cross.qld.sources() | {"changes": desc},
        },
        "readers": {
            m.__name__: data.digest(Path(m.__file__).read_bytes())
            for m in (
                data,
                previous,
                gas,
                gas.cross,
                gas.cross.qld,
                data.wool,
                data.steam,
                data.steam.earlier,
                data.steam.earlier.source,
            )
        },
        "assumptions": {
            "devices": DEVICES,
            "widths": list(WATCH),
            "setup": SETUP,
            "heartbeat": len(cast.PING),
            "profiles": {k: list(v) for k, v in PROFILES.items()},
            "intervals": list(HEARTBEATS),
        },
    }


def raw(folder):
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        jobs = {name: pool.submit(market, folder, name) for name in FEEDS}
        return {
            "sources": sources(),
            "markets": {k: v.result() for k, v in jobs.items()},
        }


def stream_bytes(cost, pace=0, mode="compact", proof=False):
    """Setup and snapshots are included. Continuous gzip is a no-ping bound."""
    check(
        pace in (0, *HEARTBEATS)
        and mode in ("compact", "json", "full", "gzipCompact", "gzipJson")
    )
    check(not mode.startswith("gzip") or not (pace or proof))
    return (
        cost["setup"]
        + cost[mode]
        + (cost[f"ping{pace}"] if pace else 0)
        + (cost["extraProof"] if proof else 0)
    )


def poll_bytes(cost, header=24, proof=False):
    check(header in (24, 96))
    return (
        cost["setup"]
        + cost.get("stampBytes", 0)
        + header * cost["calls"]
        + cost["proofBody" if proof else "body"]
    )


def natural(counts):
    check(all(type(v) is int and v >= 0 for v in counts.values()))


def verify_stream(cost, width):
    natural(cost)
    check(0 < cost["starts"] <= cost["frames"])
    check(cost["setup"] == cost["starts"] * (SETUP + (width < 64) * 8))
    check(0 < cost["first"] <= cost["compact"] <= cost["json"] <= cost["full"])
    check(cost["gzipCompact"] > 0 and cost["gzipJson"] > 0)
    pings = [cost[f"ping{p}"] for p in HEARTBEATS]
    check(
        pings == sorted(pings, reverse=True)
        and all(b % len(cast.PING) == 0 for b in pings)
    )


def verify_score(accuracy, events, ttl):
    natural(accuracy)
    check(accuracy["under60"] <= accuracy["hit"] <= accuracy["proof"] <= events)
    slow = accuracy["hit"] - accuracy["under60"]
    check(slow * 60 <= accuracy["delay"] <= slow * (ttl - 1) + accuracy["under60"] * 59)


def verify_block(g, fuel, panels):
    check(g["blocks"] == (12 if fuel else 4) and g["changes"] > 0 and g["seconds"] > 0)
    if fuel:
        check(g["seconds"] == g["blocks"] * 172800)
    ttl = 600 if fuel else 21600
    devices = g["blocks"] * DEVICES
    reference = g["sizes"]["64"]
    check(reference["events"] % DEVICES == 0)
    check(reference["live"]["wire"]["frames"] == (g["blocks"] + g["changes"]) * DEVICES)
    previous_events = 0
    check(set(g["sizes"]) == set(map(str, WATCH)))
    for width in WATCH:
        cell = g["sizes"][str(width)]
        n = cell["events"]
        check(type(n) is int and n >= previous_events and cell["devices"] == devices)
        previous_events = n
        for profile in profiles(fuel):
            stream = cell[profile]
            cost, origin, accuracy = stream["wire"], stream["origin"], stream["score"]
            verify_score(accuracy, n, ttl)
            verify_stream(cost, width)
            verify_stream(origin, width)
            check(origin.keys() == cost.keys())
            check(
                all(
                    origin[k] <= v and (width != 64 or origin[k] * DEVICES == v)
                    for k, v in cost.items()
                )
            )
            check(cost["starts"] == reference[profile]["wire"]["starts"])
            check(cost["frames"] <= reference[profile]["wire"]["frames"])
            check(accuracy["safe"] <= accuracy["hit"])
            if profile == "live":
                check(cost["starts"] == devices and cost["extraProof"] == 0)
                check(accuracy["safe"] == accuracy["under60"] == n)
                check(accuracy["false"] == accuracy["late"] == accuracy["delay"] == 0)
            else:
                check(cost["starts"] > devices)
                check(cost["extraProof"] >= 9 * (cost["starts"] - devices))
        check(cell["poll"].keys() == empty(fuel)["sizes"][str(width)]["poll"].keys())
        for step, cost in cell["poll"].items():
            verify_score(cost, n, ttl)
            check(cost["calls"] == reference["poll"][step]["calls"])
            check(cost["setup"] >= SETUP * devices)
            if step == "adaptive":
                check(cost["stampBytes"] == 4 * (cost["calls"] + devices))
                check(cost["calls"] * ttl <= g["seconds"] * DEVICES)
            elif step == "schedule":
                check(cost["calls"] == (panels - 2) * devices)
                check(
                    cost["under60"] == n
                    and cost["delay"] == cost["false"] == cost["late"] == 0
                )
            else:
                p = int(step)
                check(abs(cost["calls"] * p - g["seconds"] * DEVICES) <= devices * p)


def verify(doc):
    check(doc["sources"] == sources() and set(doc["markets"]) == set(FEEDS))
    for feed, market_doc in doc["markets"].items():
        fuel = feed == "fuel"
        a = market_doc["audit"]
        natural(a)
        check(a["raw"] > a["candidates"] >= 256)
        check(
            set(market_doc["groups"]) == ({"gasRandom", "gasBusy"} if fuel else {feed})
        )
        if fuel:
            check(
                a["input"]
                == sum(
                    a[k]
                    for k in (
                        "valid",
                        "outside",
                        "conflictRows",
                        "duplicates",
                        "unavailable",
                    )
                )
            )
        else:
            check(a["panels"] == len(doc["sources"]["inputs"][feed]["files"]))
        for group in market_doc["groups"].values():
            verify_block(group, fuel, a.get("panels"))


def read():
    payload = OUT.read_bytes()
    check(data.digest(payload) == PIN)
    doc = json.loads(payload)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="replay 100 local inputs using Python 3.14"
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for item in doc["markets"].values():
        for name, group in item["groups"].items():
            cell = group["sizes"]["64"]
            poll = cell["poll"]["600" if name.startswith("gas") else "schedule"]
            print(
                name,
                "watched drops",
                cell["events"],
                "SSE 120s bytes",
                stream_bytes(cell["live"]["wire"], 120),
                "conditional bytes",
                poll_bytes(poll),
                "poll hits",
                poll["hit"],
            )


if __name__ == "__main__":
    main()
