"""Offline replay of personal price caps on two published price histories."""

import argparse
import json
from calendar import monthrange
from collections import Counter
from dataclasses import dataclass, field

from . import directory_history as source

OUT = source.ROOT / "results/url-history.json"
PINS = {
    "2026-06": "d4a527e4016a96f6bd14beaf63295fecca564aad8b836a42f15236fabee2511c",
    "2026-07": "2904d24f5b113751cf2dc58995e52779f137f4d9f4a65639acd1ec98ddfc15f5",
    "2026-08": "98b66ef52a0d7833270e4ae4a83a8b61bf0a011fc940226c27cb6bc3733860d2",
}
DAYS = 77
CUTS = (5, 10, 20)
METHODS = (
    "every",
    "once",
    "last_amount_differs",
    "unique_amount",
    "global_low",
    "price_changed",
    "wait_3d",
    "wait_7d",
    "reset_on_gap",
    "two_above",
    "reentry",
    "reentry_and_lower",
)


def require(test):
    if not test:
        raise ValueError("Unexpected price history or inconsistent replay")


def daily():
    for month, digest in PINS.items():
        yield from source.daily(
            month, digest, monthrange(*map(int, month.split("-")))[1]
        )


def enroll(slots, first, per_day):
    """Choose every available seller/item separately, once, without looking ahead."""
    paths = {}
    total = 0
    end = first + DAYS * per_day
    for t, prices in enumerate(slots):
        total += sum(map(len, prices.values()))
        if t == first:
            sellers = len(prices)
            paths = {
                (shop, item): [price] + [0] * (end - first)
                for shop, items in prices.items()
                for item, price in items.items()
            }
        elif first < t <= end:
            for shop, items in prices.items():
                for item, price in items.items():
                    line = paths.get((shop, item))
                    if line is not None:
                        line[t - first] = price
    require(paths and t >= end)
    series = Counter(map(tuple, paths.values()))
    meta = {
        "positive_source_prices": total,
        "watches": len(paths),
        "sellers": sellers,
        "all_followups_known": sum(n for line, n in series.items() if all(line)),
        "no_followups_known": sum(n for line, n in series.items() if not any(line[1:])),
        "valid_followups": sum(
            n * (end - first - line.count(0)) for line, n in series.items()
        ),
        "slots_per_day": per_day,
    }
    return series, meta


@dataclass
class Replay:
    per_day: int
    cut: int
    history: Counter = field(default_factory=Counter)
    policies: dict = field(
        default_factory=lambda: {name: Counter() for name in METHODS}
    )
    phases: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.cut == 10:
            for days in (1, 3, 7):
                stride = days * self.per_day
                if stride > 1:
                    self.phases[stride] = [Counter() for _ in range(stride)]

    def add(self, line, n=1):
        """The dense observations define *observed* episodes, not true sales."""
        require(line[0] > 0 and len(line) == DAYS * self.per_day + 1 and n > 0)
        cap = line[0] * (100 - self.cut) // 100
        stats = self.history
        stats["watches"] += n
        stats["scheduled"] += (len(line) - 1) * n
        prev = low = line[0]
        last_tick = first = start = prior_start_amount = 0
        seen = set()
        most_recent_amount = 0
        last_3 = last_7 = -7 * self.per_day
        # The first notification in a given episode and later ones are scored separately.
        sent = [0] * len(METHODS)
        notified = [0] * len(METHODS)
        floor = 0
        over = 0
        reentered = False
        same_run_prices = set()
        reference = {}
        for t, price in enumerate(line[1:], 1):
            if price <= 0:
                continue
            if price <= cap:
                if not first:
                    first = t
                    stats["ever"] += n
                    stats["once_checks"] += t * n
                entering = prev > cap
                if entering:
                    stats["entries"] += n
                    if start:
                        if not reentered:
                            stats["reentered_watches"] += n
                            reentered = True
                        stats["reentries"] += n
                        if over == 1:
                            stats["single_above"] += n
                        if price == prior_start_amount:
                            stats["reenter_same_as_prior_entry"] += n
                            if over == 1:
                                stats["same_entry_after_single_above"] += n
                        if price in seen:
                            stats["reenter_at_known_amount"] += n
                    if t > last_tick + 1:
                        stats["entry_after_gap"] += n
                    start = t
                    prior_start_amount = price
                    same_run_prices.clear()
                else:
                    stats["inside_after_entry"] += n
                    if price in same_run_prices:
                        stats["inside_same_amount_seen"] += n
                    if price < floor:
                        stats["inside_lower_record"] += n
                    if t > last_tick + 1:
                        stats["inside_after_gap"] += n
                if self.phases:
                    reference[t] = start
                flags = (
                    True,
                    t == first,
                    price != most_recent_amount,
                    price not in seen,
                    price < low,
                    price != prev,
                    t - last_3 >= 3 * self.per_day,
                    t - last_7 >= 7 * self.per_day,
                    entering or t > last_tick + 1,
                    t == first or over >= 2,
                    entering,
                    entering or price < floor,
                )
                for j, flag in enumerate(flags):
                    if not flag:
                        continue
                    result = self.policies[METHODS[j]]
                    result["alerts"] += n
                    if sent[j] != start:
                        result["covered"] += n
                        if entering:
                            result["on_entry"] += n
                        sent[j] = start
                    elif notified[j] == price:
                        result["extra_same_as_last_alert"] += n
                    notified[j] = price
                if t - last_3 >= 3 * self.per_day:
                    last_3 = t
                if t - last_7 >= 7 * self.per_day:
                    last_7 = t
                seen.add(price)
                same_run_prices.add(price)
                most_recent_amount = price
                low = min(low, price)
                floor = price if entering else min(floor, price)
                over = 0
            else:
                over += 1
            prev, last_tick = price, t
        if not first:
            stats["once_checks"] += (len(line) - 1) * n
            return
        for stride, rows in self.phases.items():
            sparse(line, cap, n, reference, first, stride, rows)

    def result(self):
        h = self.history
        phases = {}
        for stride, rows in self.phases.items():
            for phase, row in enumerate(rows):
                # Includes missing slots and watches that never hit.
                row["checks"] = h["watches"] * len(
                    range(phase + 1, DAYS * self.per_day + 1, stride)
                )
            phases[str(24 * stride // self.per_day)] = rows
        return {"history": h, "policies": self.policies, "by_hours": phases}


def sparse(line, cap, n, reference, first, stride, rows):
    """One independent observer for each possible phase. Dense data only scores it."""
    for phase, row in enumerate(rows):
        armed = True
        encountered = 0
        found = False
        for t in range(phase + 1, len(line), stride):
            price = line[t]
            if price <= 0:
                continue
            if price > cap:
                armed = True
                continue
            start = reference[t]
            if encountered != start:
                row["visible"] += n
                encountered = start
            if not armed:
                continue
            armed = False
            row["alerts"] += n
            row["lag_slots"] += (t - start) * n
            if t == start:
                row["on_entry"] += n
            if not found:
                found = True
                row["ever"] += n
                if start == first:
                    row["initial_episode"] += n
                if t == first:
                    row["initial_on_entry"] += n


def run():
    data = {}
    for name, stream, base, resolution, pin in (
        ("online", source.appliances(), 0, 4, source.ONLINE),
        ("field", daily(), 7, 1, PINS),
    ):
        paths, meta = enroll(stream, base, resolution)
        trials = {}
        for cut in CUTS:
            replay = Replay(resolution, cut)
            for prices, multiplicity in paths.items():
                replay.add(prices, multiplicity)
            trials[str(cut)] = replay.result()
        data[name] = {"source": pin, "sample": meta, "cuts": trials}
    return {"days": DAYS, "panels": data}


def validate_trial(trial, count, per_day, cut):
    h = Counter(trial["history"])
    policies = {k: Counter(row) for k, row in trial["policies"].items()}
    require(set(policies) == set(METHODS))
    initial, entries = h["ever"], h["entries"]
    require(0 <= initial <= h["watches"] == count)
    require(count <= h["once_checks"] <= h["scheduled"] == count * DAYS * per_day)
    require(initial + h["reentries"] == entries)
    require(0 <= h["reentered_watches"] <= min(initial, h["reentries"]))
    require(
        0 <= h["same_entry_after_single_above"] <= h["single_above"] <= h["reentries"]
    )
    require(
        h["same_entry_after_single_above"]
        <= h["reenter_same_as_prior_entry"]
        <= h["reenter_at_known_amount"]
        <= h["reentries"]
    )
    require(
        h["inside_same_amount_seen"] + h["inside_lower_record"]
        <= h["inside_after_entry"]
    )
    for row in policies.values():
        require(initial <= row["on_entry"] <= row["covered"] <= entries)
        require(
            row["covered"] + row["extra_same_as_last_alert"]
            <= row["alerts"]
            <= policies["every"]["alerts"]
        )
    require(policies["every"]["alerts"] == entries + h["inside_after_entry"])
    require(policies["once"]["alerts"] == initial)
    require(policies["reentry"]["alerts"] == policies["reentry"]["on_entry"] == entries)
    require(policies["two_above"]["alerts"] == entries - h["single_above"])
    require(policies["reset_on_gap"]["alerts"] == entries + h["inside_after_gap"])
    require(
        policies["unique_amount"]["on_entry"] == entries - h["reenter_at_known_amount"]
    )
    require(
        policies["reentry_and_lower"]["alerts"] == entries + h["inside_lower_record"]
    )
    require(
        policies["price_changed"]["alerts"]
        == policies["every"]["alerts"] - policies["every"]["extra_same_as_last_alert"]
    )
    intervals = {
        str(hours) for hours in (24, 72, 168) if hours * per_day > 24 and cut == 10
    }
    require(set(trial["by_hours"]) == intervals)
    for hours, phases in trial["by_hours"].items():
        require(len(phases) == int(hours) * per_day // 24)
        # Together, all phases partition scheduled reads and first hits.
        require(sum(row["checks"] for row in phases) == h["scheduled"])
        require(sum(row.get("initial_on_entry", 0) for row in phases) == initial)
        for row in map(Counter, phases):
            require(
                0
                <= row["initial_on_entry"]
                <= row["initial_episode"]
                <= row["ever"]
                <= initial
            )
            require(
                row["initial_on_entry"]
                <= row["on_entry"]
                <= row["alerts"]
                <= row["visible"]
                <= entries
            )
            require(row["ever"] <= row["alerts"] <= row["checks"])
            require(row["lag_slots"] >= row["alerts"] - row["on_entry"])


def validate(report):
    require(report["days"] == DAYS and set(report["panels"]) == {"online", "field"})
    for name, pin, per_day in (("online", source.ONLINE, 4), ("field", PINS, 1)):
        panel = report["panels"][name]
        require(panel["source"] == pin and set(panel["cuts"]) == set(map(str, CUTS)))
        meta = panel["sample"]
        count = meta["watches"]
        require(meta["slots_per_day"] == per_day and count >= meta["sellers"] > 0)
        require(meta["all_followups_known"] + meta["no_followups_known"] <= count)
        max_hits = count - meta["no_followups_known"]
        for cut in CUTS:
            trial = panel["cuts"][str(cut)]
            validate_trial(trial, count, per_day, cut)
            require(trial["history"]["ever"] <= max_hits)
            max_hits = trial["history"]["ever"]
            require(trial["policies"]["every"]["alerts"] <= meta["valid_followups"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument(
        "--save", action="store_true", help="Rebuild from pinned local price files"
    )
    group.add_argument(
        "--replay",
        action="store_true",
        help="Compare a fresh replay with the saved results",
    )
    args = cli.parse_args()
    report = run() if args.save or args.replay else json.loads(OUT.read_bytes())
    validate(report)
    if args.save:
        OUT.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    if args.replay:
        require(json.loads(OUT.read_bytes()) == report)
    for name, panel in report["panels"].items():
        for cut in CUTS:
            trial = panel["cuts"][str(cut)]
            h = trial["history"]
            print(
                name,
                cut,
                "watches",
                h["watches"],
                "every",
                trial["policies"]["every"]["alerts"],
                "first",
                h["ever"],
                "entries",
                h["entries"],
            )


if __name__ == "__main__":
    main()
