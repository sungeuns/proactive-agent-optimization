"""Replay historical retail drop arrivals with four weekly read caps."""

import argparse
import json
import subprocess
from bisect import bisect_left
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_market as market

source = market.source
STEM = market.STEM + "-limit"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "9ebca85dcad87ae00101fed39910393f41d4f781f544df62f4da40a9f81730c3"
PIN = "198078f84c0922b495a3d8ee8740dca12adebd1f10052553bfcfd49fe74de104"
WEEK, YEARS = market.WEEK, market.YEARS
WINDOWS = (0, 15)
DELAYS = (0, 10, 60)
LIMITS = (14, 28, 56, None)
CREDIT = market.CREDIT | {
    "changes": "Simulated read limits and delayed public batches on observed hourly Marketplace quotes, including censored and missing observations. No individual data or actual alerts."
}
PRIMARY = "w0_d10_c28"
FIELDS = (
    *market.FIELDS,
    "both_3h",
    "both_3h_bracketed",
    "denied",
    "exhausted",
    "cap_missed",
    "cap_timely",
    "cap_bracketed",
    "censored_min",
    "censored_max",
)


def name(window, delay, limit):
    return market.name(window, delay) + "_c" + ("all" if limit is None else str(limit))


SETTINGS = {name(w, d, k): (w, d, k) for w in WINDOWS for d in DELAYS for k in LIMITS}
ARMS = (*market.PERIODIC, *SETTINGS)


def schedule(arrivals, delay, limit):
    """Use the public arrival clock. Qualification never depends on expiry."""
    reads = []
    denied = 0
    for sent, crossed in arrivals:
        at = sent + delay * 60
        if at >= WEEK:
            break
        if not crossed:
            continue
        if limit is None or len(reads) < limit:
            reads.append(at)
        else:
            denied += 1
    return (*reads, WEEK), denied


def bounds(items, missed):
    """Sharp bounds for ambiguous hour boundaries, separately for each watch."""
    low = high = offset = 0
    for _, spans, _, _, censored, _, _ in items:
        possible = {
            offset + i
            for i, (_, _, last, end) in enumerate(spans)
            if end == (last // 3600 + 1) * 3600
        }
        require(0 <= censored <= len(possible))
        n = len(possible & missed)
        low += max(0, censored - (len(possible) - n))
        high += min(censored, n)
        offset += len(spans)
    return low, high


def score(spans, ticks):
    """Preserve coincident but distinct entries and identify misses by origin."""
    seen = set()
    quick = set()
    bracket = set()
    for i, (prev, start, last, end) in enumerate(spans):
        t = ticks[bisect_left(ticks, start)]
        if t < end:
            seen.add(i)
            if t - start <= 10800:
                quick.add(i)
            if t - prev <= 10800 and t <= last:
                bracket.add(i)
    return seen, quick, bracket


def blank():
    return {
        "counts": dict.fromkeys(market.COUNTS, 0),
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS},
    }


def batch(output, group):
    prior = market.blank()
    market.batch(prior, group)
    counts = prior["counts"]
    for field, n in counts.items():
        output["counts"][field] += n
    spans = [span for row in group for span in row[1]]
    caps = [row[5] for row in group]
    drops = sorted((t, i, a, b) for i, row in enumerate(group) for t, a, b in row[6])
    baseline = {k: score(spans, ticks) for k, ticks in market.PERIODIC.items()}
    _, hourly, h_strict = baseline["hours_1"]
    _, three, t_strict = baseline["hours_3"]
    all_entries = set(range(len(spans)))

    def add(key, ticks, seen, quick, bracket):
        row = output["arms"][key]
        row["requests"] += len(ticks)
        row["found"] += len(seen)
        row["within3h"] += len(quick)
        row["bracketed3h"] += len(bracket)
        row["both_within3h"] += len(quick & hourly)
        row["both_bracketed3h"] += len(bracket & h_strict)
        row["both_3h"] += len(quick & three)
        row["both_3h_bracketed"] += len(bracket & t_strict)
        return row

    for key, ticks in market.PERIODIC.items():
        add(key, ticks, *baseline[key])
    for window in WINDOWS:
        packets = list(market.publish(drops, window))
        arrivals = list(market.unpack(packets, caps))
        for delay in DELAYS:
            unlimited, _ = schedule(arrivals, delay, None)
            full, fast, strict = score(spans, unlimited)
            low, high = bounds(group, all_entries - full)
            for limit in LIMITS:
                ticks, denied = schedule(arrivals, delay, limit)
                seen, quick, bracket = score(spans, ticks)
                require(seen <= full and quick <= fast and bracket <= strict)
                r = add(name(window, delay, limit), ticks, seen, quick, bracket)
                r["sent"] += len(packets)
                r["frames"] += len(drops)
                r["bytes"] += 16 * len(drops)
                r["denied"] += denied
                r["exhausted"] += denied > 0
                r["cap_missed"] += len(full - seen)
                r["cap_timely"] += len(fast - quick)
                r["cap_bracketed"] += len(strict - bracket)
                r["censored_min"] += low
                r["censored_max"] += high


def panel(text, year, reference):
    # Verify all earlier size bands and clocks before changing the read cap.
    require(market.panel(text, year) == reference["panels"][year])
    _, groups = market.parse(text)
    parts = {k: blank() for k in ("quiet", "active")}
    for group in groups:
        batch(parts["active" if any(row[6] for row in group) else "quiet"], group)
    return parts


def totals(doc, year="2014", active=False):
    """active=True restricts reporting to observed drops, never scheduling."""
    require(year in YEARS and type(active) is bool)
    p = doc["panels"][year]
    parts = [p["active"]] if active else list(p.values())
    counts = {k: sum(x["counts"][k] for x in parts) for k in market.COUNTS}
    arms = {}
    for key in ARMS:
        r = {k: sum(x["arms"][key][k] for x in parts) for k in FIELDS}
        r["operations"] = r["requests"] + r["sent"]
        r["late"] = r["found"] - r["within3h"]
        r["missed"] = counts["episodes"] - r["found"]
        if key in SETTINGS:
            other = r["missed"] - r["cap_missed"]
            r["expired_min"] = other - r["censored_max"]
            r["expired_max"] = other - r["censored_min"]
        arms[key] = r
    return counts | {"arms": arms}


def check(doc):
    require(set(doc) == {"panels", "credit", "plan", "reference"})
    require(doc["plan"] == PLAN_SHA == source.digest(PLAN))
    require(doc["credit"] == CREDIT and doc["reference"] == market.PIN)
    require(set(doc["panels"]) == set(YEARS))
    ref = market.read()
    for year in YEARS:
        old = market.totals(ref, year)
        parts = doc["panels"][year]
        require(set(parts) == {"quiet", "active"})
        for block in parts.values():
            require(
                set(block["counts"]) == set(market.COUNTS)
                and set(block["arms"]) == set(ARMS)
            )
            require(all(type(n) is int and n >= 0 for n in block["counts"].values()))
            for row in block["arms"].values():
                require(
                    set(row) == set(FIELDS)
                    and all(type(n) is int and n >= 0 for n in row.values())
                )
        for active in (False, True):
            t = totals(doc, year, active)
            n = t["catalogs"]
            require(n == old["catalogs"] - (old["silent"] if active else 0))
            require(t["episodes"] == old["episodes"] and t["frames"] == old["frames"])
            if not active:
                require(all(t[k] == old[k] for k in market.COUNTS))
            arms = t["arms"]
            for key, row in arms.items():
                require(t["close"] <= row["found"] <= t["episodes"])
                require(row["bracketed3h"] <= row["within3h"] <= row["found"])
                require(row["both_3h"] <= row["both_within3h"] <= row["within3h"])
                require(
                    row["both_3h_bracketed"]
                    <= row["both_bracketed3h"]
                    <= row["bracketed3h"]
                )
                for grid, shared, strict in (
                    ("hours_1", "both_within3h", "both_bracketed3h"),
                    ("hours_3", "both_3h", "both_3h_bracketed"),
                ):
                    require(row[strict] <= row[shared])
                    for f, overlap in (("within3h", shared), ("bracketed3h", strict)):
                        require(row[overlap] <= arms[grid][f])
                        require(row[f] + arms[grid][f] - row[overlap] <= t["episodes"])
                if key in market.PERIODIC:
                    require(row["requests"] == len(market.PERIODIC[key]) * n)
                    require(
                        all(
                            row[k] == old["arms"][key][k]
                            for k in market.FIELDS
                            if k != "requests"
                        )
                    )
                    continue
                w, d, limit = SETTINGS[key]
                baseline = old["arms"][market.name(w, d)]
                full = arms[name(w, d, None)]
                if limit == 14:
                    require(
                        all(
                            row[k] == baseline[k]
                            for k in market.FIELDS
                            if k != "requests"
                        )
                    )
                    require(
                        row["requests"]
                        == baseline["requests"] - (old["silent"] if active else 0)
                    )
                require(
                    row["sent"] == baseline["sent"]
                    and row["frames"] == t["frames"]
                    and row["bytes"] == 16 * t["frames"]
                )
                require(
                    n <= row["requests"] <= n + t["episodes"]
                    and row["requests"] + row["denied"] == full["requests"]
                )
                require(row["exhausted"] <= min(n, row["denied"]))
                if limit is not None:
                    require(row["requests"] <= (limit + 1) * n)
                    require(row["exhausted"] * limit <= row["requests"] - n)
                for cause, metric in (
                    ("cap_missed", "found"),
                    ("cap_timely", "within3h"),
                    ("cap_bracketed", "bracketed3h"),
                ):
                    require(row[cause] == full[metric] - row[metric])
                require(
                    row["censored_min"]
                    <= row["censored_max"]
                    <= min(t["censored"], full["missed"])
                )
                require(
                    all(row[k] == full[k] for k in ("censored_min", "censored_max"))
                )
    return doc


def measure():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(source.ZIP) == source.SHA)
    prior = market.read()
    with TemporaryDirectory() as tmp:
        binary = market.compile_reducer(tmp)
        with subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz",
                "-xOf",
                source.ZIP,
                *market.CREDIT["members"],
            ],
            stdout=subprocess.PIPE,
        ) as data:
            out = subprocess.run(
                [binary], stdin=data.stdout, stdout=subprocess.PIPE, check=True
            )
            require(data.wait() == 0)
    parts = out.stdout.decode("ascii").split("NEXT\n")
    panels = {
        year: panel(text, year, prior) for year, text in zip(YEARS, parts, strict=True)
    }
    return check(
        {"panels": panels, "credit": CREDIT, "reference": market.PIN, "plan": PLAN_SHA}
    )


def read():
    require(source.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes(), object_pairs_hook=unique)
    require(market.retail.canonical(doc) == FILE.read_bytes())
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    for flag in ("measure", "replay", "verify"):
        actions.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.measure:
        result = measure()
        with FILE.open("xb") as sink:
            sink.write(market.retail.canonical(result))
        print(source.digest(FILE))
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    for year in YEARS:
        print(year, totals(result, year)["arms"][PRIMARY])
