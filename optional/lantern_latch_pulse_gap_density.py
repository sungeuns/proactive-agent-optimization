"""Watch-list density and public packet costs on grouped French price histories.

A store serves one simulated receiver. Selection is by fixed position before
looking at prices. A timer is anchored to the first public drop in each scope,
including changes of products that are not watched. No real network activity.
"""

import argparse
import hashlib
import json
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_packet as packet

ref, base, rhythm = packet.ref, packet.base, packet.rhythm
MAIN, EXTRA, YEARS = ref.MAIN, ref.EXTRA, ref.YEARS
WEEK = ref.WEEK
STEM = ref.field.STEM + "-density"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "4333421f747a9002bfa7d8512dfdb4ac2e08626ca78d5438c5b7599268505df6"
PIN = "8b25188422b2a99d1774c2a78b116abd2ca0d03684c8a8957e825ce90dd53cdd"
CREDIT = packet.CREDIT | {
    "changes": "Simulated 60-minute drop packets for one receiver per catalog, varying catalog and watch-list sizes. No observed usage, costs or alerts."
}
SIZES = (1, 5, 20, 100, 500)
WATCH = ("one", "tenth", "all")
SOURCES = ("public", "matched", "pages", "paged_store")
CLOCKS = {
    "hourly": packet.PERIODIC["hours_1"],
    "three_hour": packet.PERIODIC["hours_3"],
}
ARMS = (*CLOCKS, *(s + suffix for s in SOURCES for suffix in ("", "_uncapped")))
COUNTS = (
    "stations",
    "catalogs",
    "watched",
    "pages",
    "subscribed",
    "weeks",
    "episodes",
    "ended",
    "close",
    "all_frames",
    "watched_frames",
)
FIELDS = (
    "found",
    "within3h",
    "both_within3h",
    "requests",
    "sent",
    "frames",
    "bytes",
    "skipped",
    "overflow_weeks",
    "peak",
)


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {name: dict.fromkeys(FIELDS, 0) for name in ARMS},
    }


def prefixes(size):
    return {"one": 1, "tenth": (size + 9) // 10, "all": size}


def add(target, source):
    for k, v in source["counts"].items():
        target["counts"][k] += v
    for name, arm in source["arms"].items():
        dest = target["arms"][name]
        for k, v in arm.items():
            if k == "peak":
                dest[k] = max(dest[k], v)
            else:
                dest[k] += v


def bundles(frames, caps):
    """Run the existing public timer, then read all 16-byte drops privately."""
    sent = size = 0
    tickets = []
    for at, n, valid in packet.read_bundles(frames, 60, caps):
        sent += 1
        size += n
        if valid and at < WEEK:
            tickets.append(at)
    return sent, size, tickets


def plans(frames, caps, watched):
    """Zero is an impossible positive price limit and disables unwatched items."""
    page_count = (watched + 19) // 20
    watched_caps = caps[:watched] + [0] * (len(caps) - watched)
    sent, size, times = bundles(frames, watched_caps)
    require(size == 16 * len(frames))
    result = {"public": (sent, size, [(t, 0) for t in times], 1)}
    if watched < len(caps):
        subset = [f for f in frames if int.from_bytes(f[:2]) < watched]
        sent, size, times = bundles(subset, watched_caps)
        result["matched"] = (sent, size, [(t, 0) for t in times], 1)
        watched_frames = len(subset)
    else:
        watched_frames = len(frames)
    if len(caps) > 20:
        by_page = [[] for _ in range(page_count)]
        for f in frames:
            page = int.from_bytes(f[:2]) // 20
            if page < page_count:
                by_page[page].append(f)
        sent = size = 0
        tickets = []
        for page, records in enumerate(by_page):
            num, n, ready = bundles(records, watched_caps)
            sent += num
            size += n
            tickets.extend((t, page) for t in ready)
        tickets.sort()
        result["pages"] = (sent, size, tickets, page_count)
        result["paged_store"] = (
            sent,
            size,
            [(t, 0) for t in sorted({t for t, _ in tickets})],
            1,
        )
    return watched_frames, result


def outcomes(episodes, tickets, closes, hourly):
    """Visit just the triggering page or the whole catalog, depending on scope."""
    visits = [[] for _ in range(closes)]
    for t, page in tickets:
        visits[page].append(t)
    for seq in visits:
        seq.append(WEEK)
    found = timely = both = 0
    for i, (start, end, sku) in enumerate(episodes):
        seq = visits[sku // 20 if closes > 1 else 0]
        tick = seq[bisect_left(seq, start)]
        if tick < end:
            found += 1
            if tick - start <= 10800:
                timely += 1
                both += i in hourly
    return found, timely, both


def charge(arm, requests, outcome, sent=0, size=0, skipped=0):
    arm["requests"] += requests
    arm["peak"] = max(arm["peak"], requests)
    arm["found"] += outcome[0]
    arm["within3h"] += outcome[1]
    arm["both_within3h"] += outcome[2]
    arm["sent"] += sent
    arm["frames"] += size // 16
    arm["bytes"] += size
    arm["skipped"] += skipped
    arm["overflow_weeks"] += skipped > 0


def score(row, frames, caps, watched, episodes):
    counts, arms = row["counts"], row["arms"]
    counts["weeks"] += 1
    counts["all_frames"] += len(frames)
    counts["episodes"] += len(episodes)
    end_count = sum(b <= WEEK for _, b, _ in episodes)
    counts["ended"] += end_count
    counts["close"] += len(episodes) - end_count
    found, hourly = ref.seen(episodes, CLOCKS["hourly"])
    charge(arms["hourly"], 169, (found, len(hourly), len(hourly)))
    found, three = ref.seen(episodes, CLOCKS["three_hour"])
    require(three <= hourly)
    charge(arms["three_hour"], 57, (found, len(three), len(three)))
    monitored, options = plans(frames, caps, watched)
    counts["watched_frames"] += monitored
    for name, (sent, size, tickets, closes) in options.items():
        # The 14 extra reads are shared by all pages, even if some remain unread.
        limited = outcomes(episodes, tickets[:14], closes, hourly)
        n = len(tickets)
        charge(arms[name], closes + min(n, 14), limited, sent, size, max(0, n - 14))
        full = outcomes(episodes, tickets, closes, hourly) if n > 14 else limited
        charge(arms[name + "_uncapped"], closes + n, full, sent, size)


def store(rows, stations):
    n = len(stations)
    require(1 <= n <= 500)
    caps = [prices[0] - 20 for _, prices in stations]
    # Small catalogs can have identical one-item and 10% subsets.
    choices = prefixes(n)
    shared = {count: blank() for count in set(choices.values())}
    for watched, row in shared.items():
        row["counts"].update(
            stations=n,
            catalogs=1,
            watched=watched,
            pages=(n + 19) // 20,
            subscribed=(watched + 19) // 20,
        )
    for week in range(4, 24):
        frames = list(ref.trigger.messages(stations, week))
        episodes = []
        for sku, (times, prices) in enumerate(stations):
            path = rhythm.poll.years.events.week(
                times, prices, base.START + week * WEEK
            )
            episodes.extend(
                (a, b, sku) for a, b in rhythm.poll.early.intervals(path, caps[sku])
            )
        for watched, row in shared.items():
            subset = (
                episodes if watched == n else [e for e in episodes if e[2] < watched]
            )
            score(row, frames, caps, watched, subset)
    # Equivalent arms share a calculation only when their timer and read scope coincide.
    for watched, row in shared.items():
        arms = row["arms"]
        for suffix in ("", "_uncapped"):
            if watched == n:
                arms["matched" + suffix] = arms["public" + suffix]
            if n <= 20:
                for name in ("pages", "paged_store"):
                    arms[name + suffix] = arms["public" + suffix]
    for label, watched in choices.items():
        add(rows[label], shared[watched])


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    stations = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        prices = rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        stations.append((times, prices))
    require(len(stations) == support["selected"])
    result = {}
    for n in SIZES:
        rows = {name: blank() for name in WATCH}
        for start in range(0, len(stations), n):
            store(rows, stations[start : start + n])
        result[str(n)] = rows
    return result


def totals(doc, size=20, watch="all", selected=MAIN):
    combined = blank()
    for year in selected:
        add(combined, doc["panels"][year][str(size)][watch])
    r = combined["counts"].copy()
    arms = combined["arms"]
    hourly = arms["hourly"]
    page_requests = 169 * 20 * r["subscribed"]
    r["page_hourly_requests"] = page_requests
    for name, a in arms.items():
        a["actions"] = a["sent"] + a["requests"]
        a["missed"] = r["episodes"] - a["found"]
        a["late"] = a["found"] - a["within3h"]
        a["hourly_only"] = hourly["within3h"] - a["both_within3h"]
        a["policy_only"] = a["within3h"] - a["both_within3h"]
        a["unwatched"] = a["frames"] - r["watched_frames"] if name not in CLOCKS else 0
        a["irrelevant_watched"] = (
            r["watched_frames"] - r["episodes"] if name not in CLOCKS else 0
        )
        timely = (
            hourly["within3h"] > 0
            and 100 * a["both_within3h"] >= 95 * hourly["within3h"]
        )
        a["paired_target"] = timely and 10 * a["actions"] <= hourly["requests"]
        if name in ("pages", "pages_uncapped"):
            a["page_target"] = timely and 10 * a["actions"] <= page_requests
    return r | {"arms": arms}


def validate(row, size, watch, original):
    require(set(row) == {"counts", "arms"} and set(row["arms"]) == set(ARMS))
    c, arms = row["counts"], row["arms"]
    base.counts(c, COUNTS)
    groups, tail = divmod(c["stations"], size)
    target = prefixes(size)[watch]
    last = prefixes(tail)[watch] if tail else 0
    require(c["catalogs"] == groups + bool(tail))
    require(c["watched"] == groups * target + last)
    require(c["pages"] == groups * ((size + 19) // 20) + (tail + 19) // 20)
    require(c["subscribed"] == groups * ((target + 19) // 20) + (last + 19) // 20)
    require(c["weeks"] == 20 * c["catalogs"])
    require(
        c["episodes"]
        == c["close"] + c["ended"]
        <= c["watched_frames"]
        <= c["all_frames"]
        == original["frames"]
    )
    hourly = arms["hourly"]
    for name, arm in arms.items():
        base.counts(arm, FIELDS)
        require(c["close"] <= arm["found"] <= c["episodes"])
        require(arm["both_within3h"] <= min(arm["within3h"], hourly["within3h"]))
        require(arm["within3h"] <= arm["found"])
        require(
            arm["within3h"] + hourly["within3h"] - arm["both_within3h"] <= c["episodes"]
        )
        require(arm["peak"] <= arm["requests"] <= arm["peak"] * c["weeks"])
        if name in CLOCKS:
            require(arm["requests"] == len(CLOCKS[name]) * c["weeks"])
            require(
                arm["peak"] == len(CLOCKS[name])
                and arm["both_within3h"] == arm["within3h"]
            )
            require(
                not any(
                    arm[k]
                    for k in ("frames", "bytes", "sent", "skipped", "overflow_weeks")
                )
            )
            continue
        source = name.removesuffix("_uncapped")
        closes = 20 * c["subscribed"] if source == "pages" else c["weeks"]
        require(closes <= arm["requests"] <= closes + c["episodes"])
        require(c["watched_frames"] <= arm["frames"] <= c["all_frames"])
        require(arm["bytes"] == 16 * arm["frames"] and arm["sent"] <= arm["frames"])
        require(arm["overflow_weeks"] <= min(arm["skipped"], c["weeks"]))
        if source in ("public", "matched"):
            require(
                arm["frames"]
                == c["all_frames" if source == "public" else "watched_frames"]
            )
        if name == source:
            other = arms[name + "_uncapped"]
            require(all(arm[k] == other[k] for k in ("frames", "bytes", "sent")))
            require(
                all(
                    arm[k] <= other[k]
                    for k in ("found", "within3h", "both_within3h", "peak")
                )
            )
            require(arm["requests"] <= closes + 14 * c["weeks"])
            require(arm["requests"] + arm["skipped"] == other["requests"])
            if not arm["skipped"]:
                require(arm == other)
        else:
            require(arm["skipped"] == 0)
    for suffix in ("", "_uncapped"):
        public = arms["public" + suffix]
        pages = arms["pages" + suffix]
        merged = arms["paged_store" + suffix]
        require(all(pages[k] == merged[k] for k in ("frames", "bytes", "sent")))
        if size <= 20:
            require(pages == merged == public)
        if c["stations"] == c["watched"]:
            require(public == arms["matched" + suffix])


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == packet.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    prior = packet.read()
    cohort = ref.read()
    for year, by_size in doc["panels"].items():
        require(set(by_size) == set(map(str, SIZES)))
        reference = prior["panels"][year]
        old = reference["w60_d0"]
        canonical = cohort["panels"][year]["counts"]
        for size in SIZES:
            rows = by_size[str(size)]
            require(set(rows) == set(WATCH))
            previous = None
            for label in WATCH:
                row = rows[label]
                validate(row, size, label, old)
                counts, arms = row["counts"], row["arms"]
                require(counts["stations"] == canonical["stations"])
                if previous is not None:
                    require(
                        all(
                            counts[k] >= previous["counts"][k]
                            for k in (
                                "watched",
                                "episodes",
                                "ended",
                                "close",
                                "watched_frames",
                                "subscribed",
                            )
                        )
                    )
                    require(
                        arms["public"]["sent"] == previous["arms"]["public"]["sent"]
                    )
                    if counts["watched"] == previous["counts"]["watched"]:
                        require(row == previous)
                previous = row
            complete = rows["all"]
            for k in ("episodes", "ended", "close"):
                require(complete["counts"][k] == canonical[k])
            for clock, label in (("hourly", "hours_1"), ("three_hour", "hours_3")):
                for k in ("found", "within3h", "both_within3h"):
                    require(complete["arms"][clock][k] == reference[label][k])
            if size == 20:
                public = complete["arms"]["public"]
                require(all(public[k] == old[k] for k in old if k != "received"))
                require(old["received"] == public["sent"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": packet.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for years in (MAIN, EXTRA):
        for n in SIZES:
            for tag in WATCH:
                result = totals(data, n, tag, years)
                print(
                    len(years),
                    n,
                    tag,
                    result["watched"],
                    result["episodes"],
                    [arm["actions"] for arm in result["arms"].values()],
                )
