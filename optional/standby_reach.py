"""Measure launch-to-send headroom and replay one-use standby on REES46 times."""

import argparse
import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

from tools.sale_times import require, unique

from . import closed_messages as demo

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/standby-reach-plan.ko.md"
PLAN_SHA = "f25f9889ddaed27186815ab855a3ccb4c00b221aee4850ae14c8e9a816aeb442"
RESULT = ROOT / "results/standby-reach.json"
CAMPAIGNS = "https://data.rees46.com/datasets/direct-messaging/campaigns.csv"
CAMPAIGNS_SHA = "7dcae705b5ea6d71fc92c6a32ef0735e9a708d25c0a1a0084537cdd48da3cfa2"
ORIGIN = datetime.fromisoformat("2021-05-01")  # Source has no UTC offsets.
DAY = 86400
SPLIT = 20 * DAY
END = 40 * DAY
WIDTHS = (5, 30, 300, 900)
DELAYS = (0, 1, 5, 30)
THRESHOLDS_MS = (100, 250, 500, 1000, 2000)
BUCKETS = (DAY, 3600, 900, 60)
CAPS = (1, 4, 16)


def second(stamp):
    dt = datetime.fromisoformat(stamp) - ORIGIN
    return dt.days * DAY + dt.seconds


def launches(rows):
    out = {}
    for row in rows:
        if row["campaign_type"] == "bulk" and row["channel"] == "mobile_push":
            key = row["id"]
            require(key and key not in out, "Ambiguous campaign")
            stamp = row["started_at"]
            out[key] = (
                (second(stamp), datetime.fromisoformat(stamp).microsecond)
                if stamp
                else None
            )
    return out


def project(raw):
    """Never write or retain source rows or join on any customer identifier."""
    with gzip.open(raw, "rt", encoding="utf-8", newline="") as source:
        rows = csv.reader(source, strict=True)
        header = next(rows)
        require(len(header) == len(set(header)), "Duplicate field")
        kind, channel, campaign, sent, flag, click = map(
            header.index,
            (
                "message_type",
                "channel",
                "campaign_id",
                "sent_at",
                "is_clicked",
                "clicked_first_time_at",
            ),
        )
        for row in rows:
            require(len(row) == len(header), "Unexpected row width")
            if row[kind] == "bulk" and row[channel] == "mobile_push":
                yield row[campaign], row[sent], row[flag], row[click]


def collect(rows):
    first = {}
    sends = Counter()
    clicks = []
    later = []
    lags = []
    sent_total = clicked_total = 0
    for key, sent, flag, stamp in rows:
        require(key and sent and flag == ("t" if stamp else "f"), "Missing timing")
        t = second(sent)
        first[key] = min(t, first.get(key, t))
        if not 0 <= t < END:
            continue
        sent_total += 1
        if SPLIT <= t:
            sends[t] += 1
        if stamp:
            at = second(stamp)
            require(at >= t, "Click before send")
            if at - t < 900:
                clicked_total += 1
                if SPLIT <= t and at < END:
                    clicks.append(at)
                    lags.append(at - t)
            elif at - t < DAY and SPLIT <= t and at < END:
                later.append(at)
    return first, sends, clicks, lags, sent_total, clicked_total, later


def cost(boots, waits, width):
    hits = len(waits)
    return {
        "starts": boots,
        "used": hits,
        "unused": boots - hits,
        "idle_seconds": (boots - hits) * width + sum(waits),
    }


def shared(ready, demand, width):
    """One empty, single-use worker per ready time. Earliest expiry first."""
    workers = deque(sorted(ready))
    count = len(workers)
    waits = []
    for stamp in sorted(demand):
        while workers and workers[0] + width <= stamp:
            workers.popleft()
        if workers and workers[0] <= stamp:
            waits.append(stamp - workers.popleft())
    return cost(count, waits, width)


def dedicated(boots, lags, offset, width):
    return cost(
        boots, [s - offset for s in lags if offset <= s < offset + width], width
    )


def learn_offset(lags, width):
    return max(range(2, 901), key=lambda t: sum(t <= s < t + width for s in lags))


def clock(training, budget, width):
    """Same total budget in hindsight. Rank clock slots solely on earlier days."""
    dates = (END - SPLIT) // DAY
    counts = Counter(t % DAY // width for t in training)
    slots = sorted(range(DAY // width), key=lambda i: (-counts[i], i))
    return [
        SPLIT + (i % dates) * DAY + slots[i // dates] * width for i in range(budget)
    ]


def bounds(lead_us, threshold_ms):
    """Only if a send stamp truncates the true time on the launch clock."""
    threshold = threshold_ms * 1000
    return {
        "lower": sum(lo >= threshold for lo in lead_us),
        "upper": sum(lo + 1_000_000 > threshold for lo in lead_us),
    }


def appointments(prior, train, starts, test, width):
    """Post hoc. Assume an advance notice of the time bucket of started_at."""
    result = {}
    for grid in BUCKETS:
        lags = [train[k] - prior[k] // grid * grid for k in train.keys() & prior.keys()]
        # The count only increases when the right edge first includes a time.
        choices = sorted({0, *(s - width + 1 for s in lags if s >= width)})
        offset = max(choices, key=lambda t: sum(t <= s < t + width for s in lags))
        held = [test[k] - starts[k] // grid * grid for k in test.keys() & starts.keys()]
        result[str(grid)] = {
            "offset": offset,
            **dedicated(len(starts), held, offset, width),
        }
    return result


def refill(clicks, seeds, width, cap, background=None):
    """Post hoc. Count booting and idle workers against the same host cap."""
    arrivals = Counter(clicks)
    other = Counter(background or ())
    low = high = 0
    workers = deque()
    waits = []
    boots = 0
    for t in sorted(arrivals.keys() | other.keys() | set(seeds)):
        while workers and workers[0] + width <= t:
            workers.popleft()
        before = len(waits)
        for _ in range(arrivals[t] + other[t]):
            if not workers or workers[0] > t:
                break
            waits.append(t - workers.popleft())
        served = len(waits) - before
        # Labels within a second have unknown order.
        low += max(0, served - other[t])
        high += min(arrivals[t], served)
        # React only after the whole observed second. No reuse on this tick.
        boots += cap - len(workers)
        workers.extend([t + 2] * (cap - len(workers)))
    result = cost(boots, waits, width)
    if background is not None:
        result.update(early_low=low, early_high=high)
    return result


def summarize(events, data):
    first, sends, clicks, lags, sent_total, clicked_total, later = data
    train = {k: t for k, t in first.items() if 0 <= t < SPLIT}
    test = {k: t for k, t in first.items() if SPLIT <= t < END}
    dated = {k: value[0] for k, value in events.items() if value is not None}
    prior = {k: t for k, t in dated.items() if 0 <= t < SPLIT}
    starts = {k: t for k, t in dated.items() if SPLIT <= t < END}
    learn = [train[k] - prior[k] for k in train.keys() & prior.keys()]
    linked = test.keys() & starts.keys()
    lead = [test[k] - starts[k] for k in linked]
    lead_us = [(test[k] - starts[k]) * 1_000_000 - events[k][1] for k in linked]
    activity = sorted(sends)
    bursts = [t for i, t in enumerate(activity) if not i or t - activity[i - 1] > 60]
    triggers = {
        "launch": starts.values(),
        "first_send": test.values(),
        "after_quiet": bursts,
        "active_second": activity,
        "click": clicks,
    }
    windows = {}
    for width in WIDTHS:
        offset = learn_offset(learn, width)
        launch = {
            f"lag_{delay}": dedicated(len(starts), lead, 2 + delay, width)
            for delay in DELAYS
        }
        launch["trained"] = dedicated(len(starts), lead, offset, width)
        launch["clock"] = shared(
            clock(train.values(), len(starts), width), test.values(), width
        )
        pooled = {
            name: shared((t + 2 for t in stamps), clicks, width)
            for name, stamps in triggers.items()
        }
        pooled["per_message"] = dedicated(sends.total(), lags, 2, width)
        windows[str(width)] = {
            "trained_offset": offset,
            "first_send": launch,
            "click": pooled,
            "exploratory_advance_notice": appointments(
                prior, train, starts, test, width
            ),
            "exploratory_refill": {
                str(cap): {
                    "click_only": refill(clicks, (), width, cap),
                    "with_launch": refill(clicks, starts.values(), width, cap),
                    "with_burst": refill(clicks, bursts, width, cap),
                }
                for cap in CAPS
            },
            "exploratory_refill_24h": {
                str(cap): refill(clicks, bursts, width, cap, later) for cap in CAPS
            },
        }

    return {
        "plan_sha256": PLAN_SHA,
        "sources": {demo.URL: demo.SHA, CAMPAIGNS: CAMPAIGNS_SHA},
        "all_mobile_bulk_campaigns": len(events),
        "missing_start_in_all_campaigns": len(events) - len(dated),
        "both_periods": {"sent": sent_total, "click_15m": clicked_total},
        "training": {
            "launches": len(prior),
            "first_sends": len(train),
            "linked": len(learn),
            "lead_seconds": sorted(learn),
        },
        "evaluation": {
            "launches": len(starts),
            "first_sends": len(test),
            "linked": len(linked),
            "lead_seconds": sorted(lead),
            "launch_only": len(starts) - len(linked),
            "first_send_only": len(test) - len(linked),
            "sent": sends.total(),
            "active_seconds": len(activity),
            "bursts": len(bursts),
            "click_15m_in_period": len(clicks),
            "click_24h_in_period": len(clicks) + len(later),
            "days_with_first_send": len({t // DAY for t in test.values()}),
            "days_with_click": len({t // DAY for t in clicks}),
        },
        "exploratory_floor_bounds_ms": {
            str(t): bounds(lead_us, t) for t in THRESHOLDS_MS
        },
        "windows": windows,
    }


def replay(campaigns, source):
    require(
        hashlib.sha256(campaigns.read_bytes()).hexdigest() == CAMPAIGNS_SHA,
        "Campaign archive changed",
    )
    with campaigns.open(encoding="utf-8", newline="") as f:
        events = launches(csv.DictReader(f, strict=True))
    raw = demo.Stream(source)
    data = collect(project(raw))
    require(raw.sha.hexdigest() == demo.SHA, "Demo archive changed")
    return summarize(events, data)


def check(report):
    require(
        report["plan_sha256"]
        == PLAN_SHA
        == hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "Plan changed",
    )
    require(report["sources"] == {demo.URL: demo.SHA, CAMPAIGNS: CAMPAIGNS_SHA})
    previous = json.loads(demo.RESULT.read_text(), object_pairs_hook=unique)
    bulk = previous["channels"]["mobile_push"]["by_type"]["bulk"]
    require(report["both_periods"] == {k: bulk[k] for k in ("sent", "click_15m")})
    train, test = report["training"], report["evaluation"]
    for period in (train, test):
        require(
            len(period["lead_seconds"])
            == period["linked"]
            <= min(period["launches"], period["first_sends"])
        )
    require(test["launches"] == test["linked"] + test["launch_only"])
    require(test["first_sends"] == test["linked"] + test["first_send_only"])
    require(set(report["windows"]) == set(map(str, WIDTHS)))
    for width in WIDTHS:
        window = report["windows"][str(width)]
        launch = window["first_send"]
        offset = learn_offset(train["lead_seconds"], width)
        require(window["trained_offset"] == offset)
        for name, shift in [("trained", offset)] + [
            (f"lag_{d}", 2 + d) for d in DELAYS
        ]:
            require(
                launch[name]
                == dedicated(test["launches"], test["lead_seconds"], shift, width)
            )
        for name, expected in (
            ("launch", "launches"),
            ("first_send", "first_sends"),
            ("after_quiet", "bursts"),
            ("active_second", "active_seconds"),
            ("click", "click_15m_in_period"),
            ("per_message", "sent"),
        ):
            require(window["click"][name]["starts"] == test[expected])
        require(launch["clock"]["starts"] == test["launches"])
        for row in window["exploratory_refill_24h"].values():
            require(
                0
                <= row["early_low"]
                <= row["early_high"]
                <= min(row["used"], test["click_15m_in_period"])
            )
        for group, target in (
            (launch, "first_sends"),
            (window["exploratory_advance_notice"], "first_sends"),
            (window["click"], "click_15m_in_period"),
            (window["exploratory_refill_24h"], "click_24h_in_period"),
            *(
                (pool, "click_15m_in_period")
                for pool in window["exploratory_refill"].values()
            ),
        ):
            for row in group.values():
                require(all(type(v) is int and v >= 0 for v in row.values()))
                require(row["used"] <= test[target])
                require(row["starts"] == row["used"] + row["unused"])
                require(
                    row["unused"] * width
                    <= row["idle_seconds"]
                    <= row["starts"] * width - row["used"]
                )
    low = high = test["linked"]
    for ms in THRESHOLDS_MS:
        pair = report["exploratory_floor_bounds_ms"][str(ms)]
        require(0 <= pair["lower"] <= pair["upper"] <= high and pair["lower"] <= low)
        low, high = pair["lower"], pair["upper"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stdin",
        type=Path,
        metavar="CAMPAIGNS_CSV",
        help="Replay messages-demo.csv.gz on stdin and compare",
    )
    args = parser.parse_args()
    saved = json.loads(RESULT.read_text(), object_pairs_hook=unique)
    check(saved)
    if args.stdin:
        require(replay(args.stdin, sys.stdin.buffer) == saved, "Replay differs")
    print("Launch timing and standby budgets verified.")


if __name__ == "__main__":
    main()
