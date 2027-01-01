"""One authorized extra read while the primary agent skips the first two slots."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import unique

from . import catch_finish_return as base
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-wake-history.json"
PLAN = ROOT / "research/catch-wake-history-plan.ko.md"
PLAN_SHA = "27789856c9abbf3a07397a8576bd180aed598f3b3b963b194cbb29512c4fcda9"
PIN = "5ff1d26b72adba5f16073ec6a269e91aea6919db78a66c7f9106b7bb51497b6f"
# (lose one public phase, delay request by one slot, lose one request phase, unavailable)
CONDITIONS = {
    "perfect": (False, 0, False, False),
    "signal_loss": (True, 0, False, False),
    "delayed": (False, 1, False, False),
    "signal_loss_delayed": (True, 1, False, False),
    "request_loss": (False, 0, True, False),
    "disconnected": (False, 0, False, True),
}
METHODS = ("fixed_1", "fixed_2", "first_decrease", "private_match")
LOST = ("above", "missing", "aged", "unobserved")
FIELDS = (
    "requested",
    "request_lost",
    "merged",
    "attempts",
    "unchecked",
    "missing_quote",
    "no_match",
    "early",
    "sooner",
    "rescued",
    "above",
    "missing",
    "aged",
    "unobserved",
    "first_by_end",
    "won_vs_fixed",
    "lost_vs_fixed",
)


def sources():
    need(base.AGE == 10800 and digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    prior = base.sources()
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "return_reader": digest(Path(base.__file__).read_bytes()),
        "hourly_reader": prior["hourly_reader"],
        "stream": prior["reader"],
        "archive": prior["archive"],
        "window": prior["window"],
        "age_seconds": base.AGE,
        "credit": prior["credit"]
        | {
            "changes": "First observed price episodes, products 25–987, one optional early check. Aggregate replay only."
        },
        "units": "Counts pooled over weight phases. One registration and ordinary return schedule shared across arms. No actual wakes.",
    }


def match(opening, previous, current, cap, day):
    # No future information or private device state is available to the seller.
    # A day-two packet covers slots 1 and 2; the helper already knows slot 0.
    return 0 < current <= cap and (
        previous > cap or (day == 2 and opening > cap >= previous > 0)
    )


def observe(times, pairs, pop, cells):
    prices = [sum(pair) if pair else 0 for pair in pairs]
    pop["registrations"] += 1
    pop["ordinary_visits"] += max(0, len(times) - 3)
    pop["returning"] += len(times) > 3
    observed = known = falls = 0
    for day in range(1, min(3, len(times))):
        bit = 1 << (day - 1)
        observed |= bit
        if prices[day]:
            known |= bit
        packet = [times[day - 1], pairs[day - 1], times[day], pairs[day]]
        size = len(json.dumps(packet, separators=(",", ":")))
        pop["signals"] += 1
        pop["signal_bytes"] += size
        if prices[day - 1] > prices[day] > 0:
            falls |= bit
            pop["decrease_signals"] += 1
            pop["decrease_bytes"] += size
    for pct in base.CAPS:
        cap = prices[0] * pct // 100
        first, _ = base.labels(prices, cap)
        reason = base.outcome(prices, times, cap, first, 3) if first else "none"
        # Independently test the actual observation history at each arrival.
        valid = 0
        for day in range(1, min(3, len(times))):
            trigger = match(prices[0], prices[day - 1], prices[day], cap, day)
            truth = bool(
                first
                and first <= day
                and base.outcome(prices, times, cap, first, day) == "live"
            )
            need(trigger == truth)
            if truth:
                valid |= 1 << (day - 1)
        # No timestamps, amounts or identifiers leave this function.
        cells[str(pct)][observed, known, falls, valid, reason] += 1


def arrivals(signals, phase):
    mask = signals & ~(1 << (phase - 1)) if phase in (1, 2) else signals
    return 1 if mask & 1 else 2 if mask & 2 else 0


def outcome(cell, method, settings, phase):
    observed, known, falls, valid, reason = cell
    lose, delay, request_loss, offline = settings
    # The decision depends only on a clock or a delivered match. The label
    # for ordinary recovery is consulted only when scoring an early read.
    if method == "fixed_1":
        day = 1
    elif method == "fixed_2":
        day = 2
    else:
        day = arrivals(
            falls if method == "first_decrease" else valid, phase if lose else -1
        )
    if not day:
        return "silent"
    if offline or (request_loss and day == phase):
        return "request_lost"
    at = day + delay
    if at == 3:
        return "merged"
    bit = 1 << (at - 1)
    if not observed & bit:
        return "unchecked"
    if not known & bit:
        return "missing_quote"
    if not valid & bit:
        return "no_match"
    return "sooner" if reason == "live" else reason


def panel(cells, pop):
    counts = Counter()
    for (observed, known, falls, valid, reason), n in cells.items():
        need(type(n) is int and n > 0 and observed in (0, 1, 3))
        need(
            0 <= valid <= 3
            and valid & known == valid
            and falls & known == falls
            and known & observed == known
        )
        need(reason in (*base.REASONS, "none"))
        need(valid or reason not in LOST)
        need(not valid or reason in (*LOST, "live"))
        counts[reason] += n
    need(sum(counts.values()) == pop["registrations"])
    available = counts["live"] + counts["future"]
    eligible = pop["registrations"] - counts["none"]
    scenarios = {}
    for name, settings in CONDITIONS.items():
        lose, _, request_loss, _ = settings
        weight = 4 if lose or request_loss else 1
        arms = {method: dict.fromkeys(FIELDS, 0) for method in METHODS}
        cases = []
        for cell, n in cells.items():
            for phase in range(weight):
                outcomes = {}
                for method, row in arms.items():
                    result = outcome(cell, method, settings, phase)
                    outcomes[method] = result
                    if result != "silent":
                        row[result] += n
                cases.append((outcomes, n))
        for method, row in arms.items():
            row["rescued"] = sum(row[k] for k in LOST)
            row["early"] = row["sooner"] + row["rescued"]
            row["attempts"] = (
                row["unchecked"] + row["missing_quote"] + row["no_match"] + row["early"]
            )
            row["requested"] = row["attempts"] + row["request_lost"] + row["merged"]
            row["first_by_end"] = available * weight + row["rescued"]
            need(row["requested"] <= pop["registrations"] * weight)
            need(row["first_by_end"] <= eligible * weight)
            need(row["sooner"] <= counts["live"] * weight)
            need(all(row[k] <= counts[k] * weight for k in LOST))
        # One shared clock per scenario, deliberately chosen in hindsight.
        best = max(METHODS[:2], key=lambda m: arms[m]["rescued"])
        for outcomes, n in cases:
            hit = outcomes[best] in LOST
            for method, row in arms.items():
                rescued = outcomes[method] in LOST
                if hit != rescued:
                    row["won_vs_fixed" if rescued else "lost_vs_fixed"] += n
        for row in arms.values():
            need(
                row["won_vs_fixed"] - row["lost_vs_fixed"]
                == row["rescued"] - arms[best]["rescued"]
            )
        scenarios[name] = {
            "weight": weight,
            "best_fixed": best,
            "arms": arms,
            "per_helper": {
                "issued": pop["signals"] * weight,
                "delivered": pop["signals"] * (weight - int(lose)),
                "issued_bytes": pop["signal_bytes"] * weight,
                "delivered_bytes": pop["signal_bytes"] * (weight - int(lose)),
            },
        }
    perfect = scenarios["perfect"]["arms"]["private_match"]
    need(
        perfect["attempts"] == perfect["early"] and perfect["first_by_end"] == eligible
    )
    for row in scenarios["disconnected"]["arms"].values():
        need(row["attempts"] == row["early"] == 0)
    return {
        "eligible": eligible,
        "ordinary_first": available,
        "missing_first": eligible - available,
        "scenarios": scenarios,
    }


def control():
    # Independent examples: a transient early return, a stale clock, a gap
    # at recheck and a recovered pair after the first signal was missed.
    pop = Counter()
    bins = {str(pct): Counter() for pct in base.CAPS}
    for prices in (
        [100, 120, 99, 130],
        [100, 90, 110, 90],
        [100, 90, 92, 95],
        [100, 90, 0, 100],
    ):
        observe(
            [1, 3601, 7201, 10802], [(p, 0) if p else None for p in prices], pop, bins
        )
    a = panel(bins["100"], pop)
    b = panel(bins["95"], pop)
    need(a["eligible"] == 2 and a["ordinary_first"] == 1)
    need(a["scenarios"]["perfect"]["arms"]["fixed_2"]["rescued"] == 1)
    need(a["scenarios"]["delayed"]["arms"]["private_match"]["merged"] == 1)
    need(b["eligible"] == 3 and b["ordinary_first"] == 0)
    need(b["scenarios"]["signal_loss"]["arms"]["private_match"]["rescued"] == 10)
    need(b["scenarios"]["delayed"]["arms"]["private_match"]["missing_quote"] == 1)
    need(b["scenarios"]["request_loss"]["arms"]["private_match"]["rescued"] == 9)


def check(doc):
    control()
    exact(doc["sources"], sources())
    pop = doc["population"]
    earlier = base.read()
    need(
        pop["products"] == earlier["products"]
        and pop["registrations"] == earlier["registrations"]
    )
    need(pop["returning"] == earlier["returns"]["3"])
    need(pop["returning"] <= pop["ordinary_visits"] <= 5 * pop["returning"])
    need(pop["decrease_signals"] <= pop["signals"] <= 2 * pop["registrations"])
    need(0 < pop["decrease_bytes"] <= pop["signal_bytes"])
    exact(sorted(doc["caps"]), ["100", "95"])
    for pct, item in doc["caps"].items():
        cells = {tuple(row[:-1]): row[-1] for row in item["counts"]}
        need(len(cells) == len(item["counts"]))
        need(
            sum(mask.bit_count() * n for (mask, *_), n in cells.items())
            == pop["signals"]
        )
        need(
            sum(mask.bit_count() * n for (_, _, mask, *_), n in cells.items())
            == pop["decrease_signals"]
        )
        result = panel(cells, pop)
        exact(item["report"], result)
        ref = earlier["caps"][pct]
        need(result["eligible"] == ref["eligible"])
        need(result["ordinary_first"] == ref["schedules"]["3"]["history_by_end"])
        for k in (*LOST, "future", "live"):
            need(
                sum(n for key, n in cells.items() if key[-1] == k)
                == ref["schedules"]["3"][k]
            )
    return doc


def measure():
    pop = Counter()
    cells = {str(pct): Counter() for pct in base.CAPS}
    for slots in base.previous.products():
        pop["products"] += 1
        for times, pairs, _ in base.previous.prior.watches(slots):
            observe(times, pairs, pop, cells)
    caps = {
        pct: {
            "counts": [[*key, n] for key, n in sorted(bins.items())],
            "report": panel(bins, pop),
        }
        for pct, bins in cells.items()
    }
    return check(
        {
            "sources": sources(),
            "population": pop,
            "caps": caps,
            "columns": [
                "observed_bits",
                "known_bits",
                "decrease_bits",
                "match_bits",
                "ordinary_outcome",
                "registrations",
            ],
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as out:
            out.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(measure(), doc)
    print(doc["population"])
    for pct, item in doc["caps"].items():
        print(pct, item["report"]["eligible"], item["report"]["ordinary_first"])
        for name, case in item["report"]["scenarios"].items():
            print(
                name,
                case["weight"],
                [
                    (m, case["arms"][m]["attempts"], case["arms"][m]["rescued"])
                    for m in METHODS
                ],
            )
