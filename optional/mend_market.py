"""Replay two scheduled checks against consecutive dated promotion notices."""

import argparse
import json
from collections import Counter
from datetime import date, timedelta
from itertools import combinations, pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import shift_history_detail as old
from . import when_notice as source

OUT = source.OUT.with_name("mend-market.json")
PLAN = source.PLAN.with_name("mend-market-plan.ko.md")
PIN = "25f2bda58f1df22867572e76fca6d94e2d758f5f439ee8d538f16791be748098"
DAYS = (1, 2, 3, 4)
FIXED = {"".join(map(str, v)): v for v in combinations(DAYS, 2)}
FIXED["daily"] = DAYS
METHODS = (
    "initial",
    "embedded",
    "instant",
    "tomorrow",
    "first",
    "retry2",
    "retry3",
    *FIXED,
)
GAPS = ("branch", "offer", "changed")


def same(a, b):
    return b is not None and b.start == a.start and b.terms == a.terms


def inventory(series):
    """Adjacent pairs need not be consecutive days. Never impute a missing row."""
    out = Counter()
    margins = {"shorter": Counter(), "longer": Counter()}
    for i, (first, second) in enumerate(pairwise(series)):
        for key, before in first.offers.items():
            after = second.offers.get(key)
            if after is not None:
                out["linked"] += 1
                if before.start != after.start:
                    out["start_edit"] += 1
                    out["both_future"] += int(
                        min(before.start, after.start) > second.day
                    )
            if not before.start <= first.day < before.end:
                continue
            out["active"] += 1
            if second.day >= before.end:
                out["past_original"] += 1
            elif after is None:
                gap = "offer" if key[:2] in second.branches else "branch"
                out[gap] += 1
                out[gap + "_returned"] += int(
                    any(
                        p.day < before.end and p.offers.get(key) == before
                        for p in series[i + 2 :]
                    )
                )
            elif not same(before, after):
                out["changed"] += 1
            elif before.end == after.end:
                out["stable"] += 1
            else:
                direction = "shorter" if before.end > after.end else "longer"
                out[direction] += 1
                margins[direction][str((after.end - second.day).days)] += 1
    return {"counts": dict(out), "days_left": margins}


def extract(pages):
    """Store end offsets and missingness only, aggregated within enrollment date."""
    first = pages[0]
    counts = Counter()
    for key, offer in first.offers.items():
        if offer.start > first.day or (offer.end - first.day).days <= 3:
            continue
        values = []
        for p in pages:
            current = p.offers.get(key)
            if current is None:
                values.append("offer" if key[:2] in p.branches else "branch")
            elif not same(offer, current):
                values.append("changed")
            else:
                values.append((current.end - first.day).days)
        counts[tuple(values)] += 1
    return [[list(k), n] for k, n in counts.items()]


def windows(series):
    return {
        str(first.day): extract(series[i : i + 5])
        for i, first in enumerate(series[:-4])
        if series[i + 4].day == first.day + timedelta(days=4)
    }


def changes(ends):
    previous = ends[0]
    revisions = {}
    for day, current in enumerate(ends[1:], 1):
        if type(current) is int and previous != current:
            revisions[day] = previous = current
    return revisions


def valid(ends, day):
    return type(ends[day]) is int and ends[day] > day


def schedule(method, ends):
    if method in FIXED:
        return FIXED[method]
    require(method in METHODS)
    if method in ("first", "retry2", "retry3"):
        second = min(4, ends[0] - 1)
        if method != "first" and not valid(ends, 1):
            second = int(method[-1])
        return (1, second)
    booked = (2, min(4, ends[0] - 1))
    if method == "initial":
        return booked
    signals = changes(ends) if method in ("instant", "tomorrow") else {}
    for day in DAYS:
        notice = signals.get(day - int(method == "tomorrow"))
        # A scheduled read sees the current page even if yesterday's signal is late.
        if day == 2 and valid(ends, day):
            notice = ends[day]
        if notice is None:
            continue
        aim = min(4, notice - 1)
        if day == aim == 1:
            return (1, 2)
        if day <= aim and aim > 2 and booked[-1] >= day:
            booked = (2, aim)
    return booked


def score(groups):
    results = {name: Counter() for name in METHODS}
    count = Counter()
    for rows in groups.values():
        shared = {name: set() for name in METHODS}
        for ends, n in rows:
            require(type(n) is int and n > 0)
            require(len(ends) == 5 and type(ends[0]) is int and ends[0] >= 4)
            require(all(type(k) is int or k in GAPS for k in ends))
            count["registered"] += n
            live = {d for d in DAYS if valid(ends, d)}
            target = next(
                (d for d in DAYS if d in live and (d == 4 or ends[d] == d + 1)),
                None,
            )
            count[f"target_{target or 'unknown'}"] += n
            count["ever_live"] += n * bool(live)
            for gap in GAPS:
                count[gap] += n * (gap in ends)
            updates = changes(ends)
            count["emitted"] += n * len(updates)
            count["next_day_in_window"] += n * (len(updates) - (4 in updates))
            count["second_or_later"] += n * (len(updates) >= 2)
            early = next((d for d, end in updates.items() if end < ends[0]), None)
            if early is not None:
                count[f"first_shorter_{early}"] += n
                count["already_ended"] += n * (ends[early] <= early)
            base = schedule("initial", ends)
            for name, row in results.items():
                booked = schedule(name, ends)
                shared[name].update(booked)
                row["reads"] += n * len(booked)
                row["any"] += n * bool(live.intersection(booked))
                row["hit"] += n * (target in booked)
                row["gain"] += n * (target in booked and target not in base)
                row["loss"] += n * (target in base and target not in booked)
                row["moved"] += n * (booked != base)
        for name, files in shared.items():
            results[name]["shared"] += len(files)
    return {"population": dict(count), "policies": results}


def extra(folder, names):
    pages = []
    for name in names:
        day, offers, audit = source.shift.read(folder / name)
        require(audit["sha256"] == source.shift.a.SHA[name])
        if pages and pages[-1].day == day:
            pages.pop()
        pages.append(source.page(day, offers, {}))
    return pages


def attainable(series):
    """Test whether the old and revised deadline reads are present in the archive."""
    calendar = {p.day: p for p in series}
    require(list(calendar) == sorted(calendar) and len(calendar) == len(series))
    report = {"longer": Counter(), "shorter": Counter()}
    for prior, revised in pairwise(series):
        for key, before in prior.offers.items():
            after = revised.offers.get(key)
            if not (
                before.start <= prior.day < revised.day < before.end
                and same(before, after)
                and before.end != after.end
            ):
                continue
            longer = after.end > before.end
            summary = report["longer" if longer else "shorter"]
            summary["edits"] += 1
            old_day = before.end - timedelta(days=1)
            new_day = after.end - timedelta(days=1)
            summary["old_page"] += old_day in calendar
            old_seen = (
                old_day in calendar and calendar[old_day].offers.get(key) == after
            )
            summary["old_seen"] += old_seen
            if new_day < revised.day:
                summary["late"] += 1
                continue
            summary["one_day_left"] += new_day == revised.day
            summary["new_page"] += new_day in calendar
            confirmed = (
                new_day in calendar and calendar[new_day].offers.get(key) == after
            )
            summary["signal"] += confirmed
            summary["delayed"] += confirmed and new_day > revised.day
            if longer:
                summary["embedded"] += old_seen and confirmed
                extra_day = any(
                    before.end <= p.day < after.end and p.offers.get(key) == after
                    for p in series
                )
                summary["extension"] += extra_day
                summary["embedded_extension"] += old_seen and extra_day
    return {"dates": [str(p.day) for p in series], "counts": report}


def build(recent, autumn, older):
    by_shop = {}
    longer = {}
    for name, pages in source.load(recent, autumn):
        groups = windows(pages)
        archive = pages
        if name == "bareket":
            archive = extra(older, [f"{v}.csv" for v in old.HISTORICAL[name]]) + pages
        longer[name] = attainable(archive)
        by_shop[name] = {
            "inventory": inventory(pages),
            "windows": groups,
            "score": score(groups),
        }
    for name in ("citymarketkiryatgat", "kingstore", "meshnatyosef2"):
        longer[name] = attainable(
            extra(autumn, [f"{name}-{v}.csv" for v in (675, 681, 682, 689, 695)])
        )
    return {
        "extended": longer,
        "plan": source.digest(PLAN),
        "source": source.digest(source.OUT),
        "shops": by_shop,
    }


def verify(data):
    require(data["plan"] == source.digest(PLAN))
    require(data["source"] == source.PIN == source.digest(source.OUT))
    prior = source.verify(json.loads(source.OUT.read_bytes()))["campaigns"]
    require(set(data["shops"]) == set(prior))
    for name, shop in data["shops"].items():
        dates = list(map(date.fromisoformat, prior[name]["dates"]))
        require(
            set(shop["windows"])
            == {
                str(d)
                for d in dates
                if all(d + timedelta(days=i) in dates for i in DAYS)
            }
        )
        audit = shop["inventory"]
        c = Counter(audit["counts"])
        require(0 <= c["both_future"] <= c["start_edit"] <= c["linked"])
        require(
            c["active"]
            == sum(
                c[k] for k in ("past_original", *GAPS, "stable", "shorter", "longer")
            )
        )
        for direction, margins in audit["days_left"].items():
            require(c[direction] == sum(margins.values()))
        require(score(shop["windows"]) == shop["score"])
    for group in data["extended"].values():
        require(group["dates"] == sorted(set(group["dates"])))
        for direction, totals in group["counts"].items():
            row = Counter(totals)
            require(
                0
                <= row["delayed"]
                <= row["signal"]
                <= row["new_page"]
                <= row["edits"] - row["late"]
            )
            require(
                0
                <= row["embedded"]
                <= row["embedded_extension"]
                <= row["extension"]
                <= row["edits"]
            )
            require(
                row["embedded"] <= row["signal"]
                and row["embedded_extension"]
                <= row["old_seen"]
                <= row["old_page"]
                <= row["edits"]
            )
            if direction == "shorter":
                require(not row["extension"])
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("replay", "record"):
        modes.add_argument(
            "--" + mode,
            type=Path,
            nargs=3,
            metavar=("DECEMBER", "AUTUMN", "OLDER_BAREKET"),
        )
    args = parser.parse_args()
    if args.record:
        OUT.write_text(
            json.dumps(verify(build(*args.record)), sort_keys=True, indent=2) + "\n"
        )
    else:
        require(source.digest(OUT) == PIN)
    result = verify(json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    if args.replay:
        require(result == build(*args.replay))
    print("Mend market", source.digest(OUT))
    for name, shop in result["shops"].items():
        print(name, shop["score"]["population"])


if __name__ == "__main__":
    main()
