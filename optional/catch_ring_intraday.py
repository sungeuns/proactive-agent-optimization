"""Verify actual Ring claims on a preselected subset of hourly Amazon observations."""

import argparse
import json
import subprocess
from collections import Counter
from datetime import date
from itertools import groupby, islice
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_run as run
from tools import offerwatch_catch_ring as ring
from tools.sale_times import unique

from . import patrol_history as source
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-ring-intraday.json"
PLAN = ROOT / "research/catch-ring-intraday-plan.ko.md"
PLAN_SHA = "160c422d887568b9277d7af19aa6adaaf7c35c727ed50d3ab65f9b544ecbd9b6"
PIN = "dcd20acb6c6cc48045d5d0234b637dbc881993de769c1c097da6dfb714833a58"
PRODUCTS = 24
DELAYS = ("immediate", "one_slot", "two_slots")
HOURS = range(1, 8)
CONTROLS = ("change", "decrease", "last", *(str(i) for i in HOURS))


def sources():
    need(run.AGE == 10800 and digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    modules = (
        ring,
        ring.pages,
        ring.follow,
        ring.pages.carry,
        ring.pages.wire,
        ring.pages.inbox,
        run,
        source,
    )
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "modules": {m.__name__: digest(Path(m.__file__).read_bytes()) for m in modules},
        "archive": source.ZIP_SHA,
        "credit": {
            "source": source.CREDIT["source"],
            "url": source.CREDIT["url"],
            "changes": "First hourly offers, cents including shipping. Aggregate simulated Ring checks only.",
        },
        "window": list(source.WINDOWS[2]),
        "age_seconds": run.AGE,
        "unit": "First 24 products in crawl2.txt. Eight hourly slots, one claim. No display or notification.",
    }


def hourly(lines):
    """Use the product's earliest real UTC timestamp in each hour before price filters."""
    slots = {}
    for row in lines:
        need(len(row) == 16 and row[2])
        stamp = int(row[1])
        hour = stamp // 3600
        if hour not in slots or stamp < slots[hour][0]:
            slots[hour] = (stamp, {})
        at, sellers = slots[hour]
        if at == stamp:
            quote = source.decode((row[3], row[7], row[12], row[13]))
            if sellers.setdefault(row[2], quote) != quote:
                sellers[row[2]] = "conflict"
    return slots


def products():
    """Read the pinned archive locally without extracting any offers to disk."""
    need(source.digest(source.SOURCE) == source.ZIP_SHA)
    command = [
        "tar",
        "--use-compress-program=pigz",
        "-xOf",
        source.SOURCE,
        "crawl2.txt",
    ]
    samples = []
    with subprocess.Popen(command, stdout=subprocess.PIPE) as archive:
        stream = archive.stdout
        rows = (line.rstrip(b"\r\n").split(b"\t") for line in stream)
        seen = set()
        for key, lines in islice(groupby(rows, key=lambda x: x[0]), PRODUCTS):
            need(key and key not in seen)
            seen.add(key)
            samples.append(hourly(lines))
        while stream.read(1024 * 1024):
            pass
        need(archive.wait() == 0 and len(samples) == PRODUCTS)
    return samples


def watches(slots):
    start, end = ((date.fromisoformat(d) - source.DAY0).days for d in source.WINDOWS[2])
    for first in range(start * 24, (end + 1) * 24, 8):
        hours = []
        for hour in range(first, first + 8):
            if hour not in slots:
                break
            hours.append(slots[hour])
        if not hours:
            continue
        times = [at for at, _ in hours]
        for key, base in hours[0][1].items():
            if not isinstance(base, tuple):
                continue
            pairs = []
            for _, board in hours:
                quote = board.get(key)
                pairs.append(
                    quote[:2]
                    if isinstance(quote, tuple) and quote[2:] == base[2:]
                    else None
                )
            yield times, pairs, (first + 8) * 3600


def status(times, totals, first, d):
    """Independent oracle for the original claim. No later entry replaces it."""
    if d >= len(times):
        return "unobserved"
    for total in totals[first : d + 1]:
        if total == 0:
            return "missing"
        if total > totals[0]:
            return "above"
    if times[d] - times[first - 1] > run.AGE:
        return "aged"
    return "review"


def baseline(report, times, totals):
    change = decrease = first = 0
    for d in range(1, len(times)):
        old, now = totals[d - 1 : d + 1]
        if not (old and now):
            continue
        if old != now:
            change = change or d
        if old > now:
            decrease = decrease or d
        if old > totals[0] >= now:
            first = first or d
    for key, day in zip(CONTROLS, (change, decrease, 7, *HOURS), strict=True):
        if not day or day >= len(times):
            continue
        out = report[key]
        out["reads"] += 1
        if first and day >= first and status(times, totals, first, day) == "review":
            out["first"] += 1
    return first


def branches(report, state, watch, lines, times, totals, first):
    at = times[first]
    claimed, reply = ring.step(state, watch, ["claim", at, at])
    exact(reply, run.view("fetch"))
    frozen = ring.pack(claimed)
    for delay, key in enumerate(DELAYS):
        d = first + delay
        row = report[key]
        outcome = status(times, totals, first, d)
        row[outcome] += 1
        if outcome == "unobserved":
            continue
        journal = "".join(s + "\n" for s in lines[: d + 1])
        now = times[d]
        event = ["check", now, now, journal]
        closed, received = ring.step(run.decode(frozen), watch, event)
        expected = run.view("empty")
        if outcome == "review":
            expected = run.view(
                "review", over_at=times[first - 1], observed=now, total=totals[d]
            )
            row["updated_total"] += totals[first] != totals[d]
        exact(received, expected)
        exact(closed, {"closed": "spent"})
        exact(ring.step(closed, watch, event)[1], run.view("spent"))
        row["reads"] += 1
        row["bytes"] += len(journal)


def exercise(data, times, pairs, stop):
    totals = [sum(pair) if pair else 0 for pair in pairs]
    first = baseline(data["controls"], times, totals)
    stats = data["population"]
    stats["registrations"] += 1
    stats["full_product_scans"] += len(times) == 8
    stats["observations"] += len(times)
    stats["missing_seller"] += totals.count(0)
    tables = [
        [t, {"ITEM": amount} if amount else {}]
        for t, amount in zip(times, totals, strict=True)
    ]
    watch = {"series": "Shop", "sku": "ITEM", "cap": totals[0], "stop": stop}
    lines = [
        ring.pages.publish("Shop", tables[max(0, i - 1) : i + 1]).decode("ascii")
        for i in range(len(times))
    ]
    stats["published_bytes"] += sum(map(len, lines))
    state = None
    for i, stamp in enumerate(times):
        state, response = ring.step(state, watch, ["hint", stamp, stamp, lines[i]])
        stats["processed_hints"] += 1
        stats["hint_bytes"] += len(lines[i])
        if not first or i < first:
            need(response == run.view("waiting"))
            continue
        need(i == first and 0 < stamp - times[i - 1] <= run.AGE)
        exact(response, run.view("ready"))
        stats["claims"] += 1
        p, fee = pairs[i - 1]
        q, delivery = pairs[i]
        stats[
            "fee_only" if p == q else "price_only" if fee == delivery else "both"
        ] += 1
        stats["next_observed_above"] += i + 1 < len(times) and totals[i + 1] > totals[0]
        branches(data["recheck"], state, watch, lines, times, totals, first)
        break


def capture(slots):
    data = {
        "population": Counter(),
        "controls": {k: Counter(reads=0, first=0) for k in CONTROLS},
        "recheck": {
            k: Counter(
                reads=0,
                bytes=0,
                review=0,
                unobserved=0,
                missing=0,
                above=0,
                aged=0,
                updated_total=0,
            )
            for k in DELAYS
        },
    }
    for times, pairs, stop in watches(slots):
        exercise(data, times, pairs, stop)
    return data


def measure():
    data = {
        "sources": sources(),
        "population": Counter(),
        "controls": {k: Counter() for k in CONTROLS},
        "recheck": {k: Counter() for k in DELAYS},
    }
    stats = data["population"]
    for subset in products():
        result = capture(subset)
        claims = result["population"]["claims"]
        stats["products"] += 1
        stats["products_with_claims"] += claims > 0
        stats["maximum_one_product"] = max(stats["maximum_one_product"], claims)
        stats.update(result["population"])
        for field in ("controls", "recheck"):
            for name, row in result[field].items():
                data[field][name].update(row)
    for key in ("fee_only", "price_only", "both", "next_observed_above"):
        stats.setdefault(key, 0)
    return check(data)


def check(doc):
    exact(doc["sources"], sources())
    stats = doc["population"]
    n, claims = stats["registrations"], stats["claims"]
    need(all(type(x) is int and x >= 0 for x in stats.values()))
    need(stats["products"] == PRODUCTS and n >= claims > 0)
    need(0 < stats["products_with_claims"] <= PRODUCTS)
    need(
        stats["maximum_one_product"]
        <= claims
        <= stats["maximum_one_product"] * stats["products_with_claims"]
    )
    need(stats["price_only"] + stats["fee_only"] + stats["both"] == claims)
    need(stats["full_product_scans"] <= n)
    need(n <= stats["processed_hints"] <= stats["observations"] <= n * 8)
    need(stats["missing_seller"] <= stats["observations"] - n)
    need(0 < stats["hint_bytes"] <= stats["published_bytes"])
    controls = doc["controls"]
    exact(sorted(controls), sorted(CONTROLS))
    for row in controls.values():
        need(0 <= row["first"] <= min(claims, row["reads"]) <= n and row["reads"] <= n)
    exact(controls["7"], controls["last"])
    need(controls["last"]["reads"] == stats["full_product_scans"])
    need(sum(controls[str(d)]["reads"] for d in HOURS) == stats["observations"] - n)
    need(sum(controls[str(d)]["first"] for d in HOURS) >= claims)
    rows = doc["recheck"]
    exact(sorted(rows), sorted(DELAYS))
    previous = claims
    for name in DELAYS:
        row = rows[name]
        need(all(type(x) is int and x >= 0 for x in row.values()))
        need(row["reads"] + row["unobserved"] == claims)
        need(
            row["reads"] == row["review"] + row["missing"] + row["above"] + row["aged"]
        )
        need(row["updated_total"] <= row["review"] <= previous)
        need(row["bytes"] >= row["reads"])
        previous = row["review"]
    need(
        rows["immediate"]["review"] == claims
        and rows["immediate"]["updated_total"] == 0
    )
    need(rows["one_slot"]["above"] == stats["next_observed_above"])
    need(rows["one_slot"]["aged"] == 0)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as output:
            output.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(measure(), doc)
    print(canonical(doc["population"]).decode().strip())
    print(canonical(doc["controls"]).decode().strip())
    print(canonical(doc["recheck"]).decode().strip())
