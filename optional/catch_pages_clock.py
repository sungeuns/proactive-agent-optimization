"""Same public clocks, complete 5-minute checkpoints and an interrupted reader."""

import argparse
import gzip
import re
import subprocess
import zlib
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict, deque
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from tools import offerwatch_catch_pages as pages
from tools.lantern_latch_pulse_gap_window_overlap_run import render

from . import catch_november as later
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

spot = later.h.spot
FILE = ROOT / "results/measured/catch-pages-clock.json"
PLAN = "b1294544f0a5f470f1c04af35cd73f806d4c5a62d95a08a169731bb61dd172dd"
PIN = "786d03997f3fdf8e3e0aaecb356475e7520e0f4ed0f12ff7fc66564a5583825c"
MONTHS = ("2024-09", later.MONTH)
DAY = spot.DAY
CHECKS = (*range(0, DAY, 300), DAY - 1)
WIDTH = 1000
DELAYS = (1, 60, 300)
ARMS = ("html", "json", "run", "endpoints", "pages")


def sources():
    need(digest((ROOT / "research/catch-pages-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parents": [later.PIN, later.h.PIN],
        "replay": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "input": digest(Path(spot.__file__).read_bytes()),
        "notice": "Eric Pauley, AWS Spot Price History, CC BY 4.0, https://zenodo.org/records/18249626. Filtered to three regions and replayed with modelled checkpoints.",
    }


def reference(month):
    if month == later.MONTH:
        doc = later.read()
        return doc["meta"], {p: r["300"]["entries"] for p, r in doc["rows"].items()}
    doc = later.h.read()["cloud"][month]
    return doc["meta"], {p: r["300"]["entries"] for p, r in doc["panels"].items()}


def inputs(month, meta):
    # Retain the actual opening amounts of quiet items for compression.
    path = spot.ARCHIVE / (month + ".tsv.zst")
    exact(digest(path.read_bytes()), meta["sha256"])
    rows = defaultdict(dict)
    selected = 0
    with subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE) as proc:
        for n, line in enumerate(proc.stdout, 1):
            if (
                line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                and b"\tLinux/UNIX\t" in line
            ):
                key, t, value = later.point(line, month)
                if re.fullmatch("(apne2|euc1|use1)-az[0-9]+", key[0]):
                    need(rows[key].setdefault(t, value) == value)
                    selected += 1
        need(proc.wait() == 0)
    exact(
        [n, selected, len(rows), meta["conflict"]],
        [meta["rows"], meta["selected"], meta["products"], 0],
    )
    active = [sorted(r.items()) for _, r in sorted(rows.items()) if 0 in r]
    exact(len(active), meta["enrolled_products"])
    for i in range(0, len(active), WIDTH):
        yield month, i, active[i : i + WIDTH]


def add_cost(cost, arm, body):
    cost[arm + "_raw"] += len(body)
    cost[arm + "_gzip"] += len(gzip.compress(body, compresslevel=6, mtime=0))


def recovery(times, values, cap, counts):
    """Every actual crossing initiates its own 15-minute blackout."""
    for i, start in enumerate(times):
        if i == 0 or values[i - 1] <= cap or values[i] > cap:
            continue
        counts["entries"] += 1
        prior = bisect_left(CHECKS, start) - 1
        resume = bisect_left(CHECKS, start + 900)
        if resume == len(CHECKS):
            counts["no_return"] += 1
            continue
        end = CHECKS[resume]
        old = CHECKS[prior]
        counts["read_" + str(resume - prior)] += 1
        j = i + 1
        while j < len(values) and values[j] <= cap:
            j += 1
        until = times[j] if j < len(values) else DAY
        if end >= until:
            counts["over"] += 1
            continue
        previous = values[bisect_right(times, old) - 1]
        current = values[bisect_right(times, end) - 1]
        high = max(old, times[i - 1])
        counts["live"] += 1
        if previous <= cap:
            counts["hidden"] += 1
        for dt in DELAYS:
            quote = end + dt
            if (
                quote >= until
                or quote - high > 10800
                or values[bisect_right(times, quote) - 1] != current
            ):
                continue
            counts["pages_" + str(dt)] += 1
            if previous > cap and quote - old <= 10800:
                counts["now_" + str(dt)] += 1
                if resume - prior < 4:
                    counts["overlap_" + str(dt)] += 1
            if resume == prior + 1:
                counts["latest_" + str(dt)] += 1


def workload(group):
    month, offset, items = group
    errors = {p: Counter() for p in ("1", "5")}
    cost = Counter()
    epoch = int(
        datetime.fromisoformat(month + "-01").replace(tzinfo=timezone.utc).timestamp()
    )
    codes = [f"S{offset + i:06d}" for i in range(len(items))]
    positions = [0] * len(items)
    for day in range(30):
        lo = day * DAY
        base = lo + epoch
        changes = defaultdict(list)
        current = {}
        for k, row in enumerate(items):
            code = codes[k]
            i = positions[k]
            while i + 1 < len(row) and row[i + 1][0] <= lo:
                i += 1
            before = row[i][1]
            current[code] = before
            t, p = [0], [before]
            while i + 1 < len(row) and row[i + 1][0] < lo + DAY:
                i += 1
                stamp, v = row[i]
                if v != p[-1]:
                    t.append(stamp - lo)
                    p.append(v)
                    changes[stamp - lo].append([code, v])
            positions[k] = i
            for limit, out in errors.items():
                recovery(t, p, before * (100 - int(limit)) // 100, out)
        ordered = deque(sorted(changes))
        prior = None
        history = deque(maxlen=4)
        rebuilt = {}
        for idx, s in enumerate(CHECKS):
            at = base + s
            edits = []
            prior_prices = {}
            while ordered and ordered[0] <= s:
                timestamp = ordered.popleft()
                rows = changes[timestamp]
                edits.append([base + timestamp, rows])
                for code, value in rows:
                    prior_prices.setdefault(code, current[code])
                    current[code] = value
            cost["published"] += 1
            cost["edits"] += sum(len(row) for _, row in edits)
            cost["busy"] += bool(edits)
            if idx == 0:
                body = endpoint = pages.publish("Shop", [[at, current]])
                rebuilt = current.copy()
            else:
                body = pages.envelope("Shop", prior, at, edits)
                prev, delta = pages.parse(body, "Shop", at)
                need(prev == prior)
                for _, rows in delta:
                    rebuilt.update(rows)
                need(rebuilt == current)
                tail = [
                    [k, current[k]]
                    for k, v in sorted(prior_prices.items())
                    if current[k] != v
                ]
                cost["tail"] += len(tail)
                endpoint = pages.envelope(
                    "Shop", prior, at, [[at, tail]] if tail else []
                )
            add_cost(cost, "pages", body)
            add_cost(cost, "endpoints", endpoint)
            history.append((at, current.copy()))
            whole = tuple(current.items())
            add_cost(cost, "html", render("html", "Shop", [at], whole))
            add_cost(cost, "json", render("json", "Shop", [at], whole))
            stamps = [t for t, _ in history]
            entire = [
                (key, prices)
                for key, prices in zip(
                    codes,
                    zip(*(v.values() for _, v in history), strict=True),
                    strict=True,
                )
            ]
            add_cost(cost, "run", render("run", "Shop", stamps, entire))
            prior = at
        need(not ordered)
    return cost, errors


def run():
    months = {}
    with ProcessPoolExecutor(max_workers=4) as pool:
        for month in MONTHS:
            meta, _ = reference(month)
            cost = Counter()
            out = {p: Counter() for p in ("1", "5")}
            for i, (data, counts) in enumerate(
                pool.map(workload, inputs(month, meta)), 1
            ):
                cost.update(data)
                for p, c in counts.items():
                    out[p].update(c)
                print(month, i, "groups", flush=True)
            months[month] = {
                "meta": meta,
                "cost": dict(cost),
                "trials": {p: dict(v) for p, v in out.items()},
            }
    return check(
        {"sources": sources(), "months": months, "zlib": zlib.ZLIB_RUNTIME_VERSION}
    )


def check(doc):
    exact(doc["sources"], sources())
    exact(sorted(doc["months"]), list(MONTHS))
    for month, results in doc["months"].items():
        meta, entries = reference(month)
        exact(meta, results["meta"])
        c = results["cost"]
        exact(
            c["published"],
            len(CHECKS)
            * meta["days"]
            * ((meta["enrolled_products"] + WIDTH - 1) // WIDTH),
        )
        need(0 < c["busy"] <= c["tail"] + c["edits"] and 0 < c["tail"] <= c["edits"])
        for k in ARMS:
            need(c[k + "_raw"] >= c[k + "_gzip"] > 0)
        for p, expected in entries.items():
            r = Counter(results["trials"][p])
            exact(r["entries"], expected)
            exact(r["no_return"] + r["over"] + r["live"], expected)
            exact(r["read_4"] + r["no_return"], expected)
            need(0 <= r["hidden"] <= r["live"])
            for delay in DELAYS:
                need(
                    0 <= r["now_" + str(delay)] <= r["pages_" + str(delay)] <= r["live"]
                )
                exact(r["overlap_" + str(delay)], 0)
                exact(r["latest_" + str(delay)], 0)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = pages.decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(run(), doc)
    for month, r in doc["months"].items():
        print(month, r["cost"]["published"], r["trials"]["1"]["pages_1"])
