"""Offline timing comparison. A wake can see full history but only active episodes count."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_events as prior

h, field, base, source = prior.h, prior.field, prior.base, prior.source
DAY, WEEK = source.DAY, source.WEEK
STEM = field.STEM + "-early"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "d4300e77b598971a3ef04fa80a9b74f98e2810e216db699db44f2b5b7b349198"
PIN = "30b3fa20dac9ed252aef7260f5196e9743f7aa90b062c9083a87b2a36b2bbc1a"
CREDIT = h.CREDIT | {
    "changes": "French diesel archives. Simulated private thresholds and extra item checks inside calendar weeks. No real promotion, delivery or display data."
}
BUDGETS = (1, 2, 4)
MODES = {
    "now": (0, False),
    "m10": (600, False),
    "h6": (21600, False),
    "lost": (0, True),
    "h6_lost": (21600, True),
}
ARMS = ("fixed", "public", "private", "public_matched", "private_matched")
COUNTS = ("wakes", "recovered", "earlier")
SIGNAL_BYTES = 16
TIMES = {n: tuple(i * WEEK // (n + 1) for i in range(1, n + 1)) for n in range(5)}


def blank():
    return {
        "visits": 0,
        "episodes": 0,
        "close": 0,
        "sent": 0,
        "modes": {
            mode: {
                "received": 0,
                "late": 0,
                "budgets": {
                    str(b): {
                        "extra": 0,
                        "possible": 0,
                        "arms": {arm: dict.fromkeys(COUNTS, 0) for arm in ARMS},
                    }
                    for b in BUDGETS
                },
            }
            for mode in MODES
        },
    }


def intervals(path, cap):
    """A carry-in has already been observed. WEEK+1 marks survival through close."""
    active = None
    spans = []
    for (_, old), (t, new) in pairwise(path):
        if old > cap >= new:
            active = t
        elif new > cap and active is not None:
            spans.append((active, t))
            active = None
    if active is not None:
        spans.append((active, WEEK + 1))
    return spans


def delivery(drops, week, mode):
    """Receive every nonlost signal, even after exhausting the query quota."""
    delay, outages = MODES[mode]
    early = []
    late = 0
    for t, a, b in drops:
        arrival = t + delay
        if outages and (week * 7 + arrival // DAY) % 5 == 2:
            continue
        if arrival >= WEEK:
            late += 1
        else:
            early.append((arrival, a, b))
    return early, late


def observed(spans, times):
    """Count each disjoint episode just once, however many observations hit it."""
    recovered = earlier = 0
    for start, stop in spans:
        if any(start <= t < stop for t in times):
            if stop <= WEEK:
                recovered += 1
            else:
                earlier += 1
    return recovered, earlier


def score(row, path, cap, week):
    row["visits"] += 1
    # Fixed schedules spend their entire quota even on quiet weeks.
    for channel in row["modes"].values():
        for key, plan in channel["budgets"].items():
            plan["arms"]["fixed"]["wakes"] += int(key)
    drops = [(t, a, b) for (_, a), (t, b) in pairwise(path) if a > b]
    if not drops:
        return
    spans = intervals(path, cap)
    close = int(bool(spans) and spans[-1][1] > WEEK)
    ended = len(spans) - close
    row["sent"] += len(drops)
    row["episodes"] += len(spans)
    row["close"] += close
    uniform = {n: observed(spans, ts) for n, ts in TIMES.items()} if spans else {}
    for mode, channel in row["modes"].items():
        arrivals, late = delivery(drops, week, mode)
        channel["received"] += len(arrivals) + late
        channel["late"] += late
        public = [t for t, _, _ in arrivals]
        private = [t for t, a, b in arrivals if a > cap >= b]
        available = observed(spans, public)[0]
        for key, plan in channel["budgets"].items():
            b = int(key)
            plan["extra"] += min(b, ended)
            plan["possible"] += min(b, available)
            arms = plan["arms"]
            if spans:
                recovered, earlier = uniform[b]
                arms["fixed"]["recovered"] += recovered
                arms["fixed"]["earlier"] += earlier
            for name, signals in (("public", public), ("private", private)):
                num = min(b, len(signals))
                if not num:
                    continue
                arm, matched = arms[name], arms[name + "_matched"]
                arm["wakes"] += num
                matched["wakes"] += num
                if spans:
                    # A stale trigger still costs one wake. Its full read can
                    # legitimately discover a later, currently active episode.
                    got, sooner = observed(spans, signals[:num])
                    arm["recovered"] += got
                    arm["earlier"] += sooner
                    got, sooner = uniform[num]
                    matched["recovered"] += got
                    matched["earlier"] += sooner


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    rows = {str(c): blank() for c in h.OFFSETS}
    for times, prices in field.histories(year, h.YEARS[year], support):
        require(prices[0] > max(h.OFFSETS))
        for week in range(24):
            path = prior.week(times, prices, base.START + week * WEEK)
            for offset in h.OFFSETS:
                score(rows[str(offset)], path, prices[0] - offset, week)
    return {"stations": support["selected"], "rows": rows}


def totals(doc, budget=4, mode="now", offset=20, years=tuple(h.YEARS)):
    result = dict.fromkeys(
        (
            "stations",
            "visits",
            "episodes",
            "close",
            "sent",
            "received",
            "late",
            "ceiling",
            "signal_ceiling",
        ),
        0,
    )
    arms = {k: dict.fromkeys(COUNTS, 0) for k in ARMS}
    for year in years:
        panel = doc["panels"][year]
        result["stations"] += panel["stations"]
        row = panel["rows"][str(offset)]
        channel = row["modes"][mode]
        plan = channel["budgets"][str(budget)]
        for key in ("visits", "episodes", "close", "sent"):
            result[key] += row[key]
        for key in ("received", "late"):
            result[key] += channel[key]
        result["ceiling"] += row["close"] + plan["extra"]
        result["signal_ceiling"] += row["close"] + plan["possible"]
        for arm, values in arms.items():
            for key in COUNTS:
                values[key] += plan["arms"][arm][key]
    result["ended"] = result["episodes"] - result["close"]
    result["lost"] = result["sent"] - result["received"]
    for key in ("sent", "received"):
        result[key + "_bytes"] = result[key] * SIGNAL_BYTES
    for arm in arms.values():
        arm["found"] = result["close"] + arm["recovered"]
    return result | {"arms": arms}


def validate_row(row, ref, original, offset):
    require(set(row) == set(blank()))
    base.counts(
        {k: v for k, v in row.items() if k != "modes"},
        ("visits", "episodes", "close", "sent"),
    )
    require(row["visits"] == ref["visits"] and row["close"] == ref["found"])
    require(row["close"] <= row["episodes"] <= row["sent"] <= original["edits"])
    if offset == 20:
        require(
            row["episodes"] == original["episodes"]
            and row["close"] == original["found"]
        )
    ended = row["episodes"] - row["close"]
    channels = row["modes"]
    require(channels.keys() == MODES.keys())
    for mode, channel in channels.items():
        require(set(channel) == {"received", "late", "budgets"})
        base.counts({k: channel[k] for k in ("received", "late")}, ("received", "late"))
        require(channel["late"] <= channel["received"] <= row["sent"])
        if not MODES[mode][1]:
            require(channel["received"] == row["sent"])
        budgets = channel["budgets"]
        require(set(budgets) == set(map(str, BUDGETS)))
        last = None
        for b in BUDGETS:
            plan = budgets[str(b)]
            require(set(plan) == {"extra", "possible", "arms"})
            base.counts(
                {k: plan[k] for k in ("extra", "possible")}, ("extra", "possible")
            )
            reference = channels["now"]["budgets"][str(b)]
            require(plan["possible"] <= plan["extra"] == reference["extra"] <= ended)
            arms = plan["arms"]
            require(set(arms) == set(ARMS))
            require(arms["fixed"] == reference["arms"]["fixed"])
            require(arms["fixed"]["wakes"] == b * row["visits"])
            require(
                arms["private"]["wakes"]
                <= arms["public"]["wakes"]
                <= channel["received"] - channel["late"]
            )
            for name, arm in arms.items():
                base.counts(arm, COUNTS)
                require(
                    arm["earlier"] <= row["close"] and arm["recovered"] <= plan["extra"]
                )
                require(
                    arm["recovered"] + arm["earlier"]
                    <= arm["wakes"]
                    <= b * row["visits"]
                )
                if name in ("public", "private"):
                    require(arm["recovered"] <= plan["possible"])
                    require(arm["wakes"] == arms[name + "_matched"]["wakes"])
                    if last:
                        require(all(arm[k] >= last["arms"][name][k] for k in COUNTS))
            if mode == "now":
                require(
                    arms["private"]["recovered"] == plan["extra"] == plan["possible"]
                )
                require(
                    arms["private"]["wakes"]
                    == arms["private"]["recovered"] + arms["private"]["earlier"]
                )
            if last:
                require(
                    last["extra"] <= plan["extra"]
                    and last["possible"] <= plan["possible"]
                )
            last = plan


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(doc["reference"] == prior.PIN and doc["credit"] == CREDIT)
    require(doc["panels"].keys() == h.YEARS.keys())
    previous, hints = prior.read(), h.read()
    for year, p in doc["panels"].items():
        require(set(p) == {"stations", "rows"})
        original = previous["panels"][year]
        require(type(p["stations"]) is int and p["stations"] == original["stations"])
        require(set(p["rows"]) == set(map(str, h.OFFSETS)))
        for offset in h.OFFSETS:
            ref = h.totals(hints, offset=offset, years=(year,))
            row = p["rows"][str(offset)]
            validate_row(row, ref, original, offset)
            require(row["sent"] == p["rows"]["20"]["sent"])
            for mode, channel in row["modes"].items():
                common = p["rows"]["20"]["modes"][mode]
                # Neither the channel nor public wake timing can depend on cap.
                for key in ("received", "late"):
                    require(channel[key] == common[key])
                for key, plan in channel["budgets"].items():
                    public = common["budgets"][key]["arms"]["public"]
                    require(plan["arms"]["public"]["wakes"] == public["wakes"])
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as workers:
        panels = dict(zip(h.YEARS, workers.map(panel, h.YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "reference": prior.PIN, "credit": CREDIT, "panels": panels}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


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
    print(totals(data))
