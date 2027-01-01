"""Offline study of date revisions, source clocks and subsequent announcements."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

from . import activation_history as src
from .agenda_history import unit_prices

OUT = src.OUT.with_name("retime-history.json")
OCT5 = date(2026, 10, 5)
LAGS = (0, 1, 3, 6, 8, 10, 12)
POLLS = (12, 18, 23)
POLICIES = (
    "original",
    "latest",
    "shorter",
    "longer",
    "peer",
    "update_day",
    "lag1",
    "lag3",
    "lag7",
)
SLICES = ("all", "changed", "extended", "shortened", "outside_nov27", "before", "after")


def require(ok):
    if not ok:
        raise ValueError("Unexpected revision or summary")


def zeros(*fields):
    return Counter(dict.fromkeys(fields, 0))


def clean(s, key):
    return s.offers.get(key) if s is not None and key not in s.blocked else None


def comparable(old, current):
    return current is not None and (current.terms, current.start) == (
        old.terms,
        old.start,
    )


def starts(snaps):
    """Adjacent observed rows only. Never use an update stamp as a receipt clock."""
    stats = zeros(
        "pairs",
        "changed",
        "same_body",
        "same_body_and_end",
        "new_nonoverlap",
        "old_future",
        "new_future",
        "before_old",
        "before_both",
        "on_new",
        "after_new",
        "old_future_backdated",
        "old_future_update_before",
        "old_future_on_or_after",
        "old_future_repeated",
        "old_future_next_same",
        "new_future_before_old_end",
    )
    changed = Counter()
    for i, (a, b) in enumerate(pairwise(snaps)):
        for k, x in a.offers.items():
            y = clean(b, k)
            if k in a.blocked or y is None:
                continue
            stats["pairs"] += 1
            if x.start == y.start:
                continue
            changed[k] += 1
            stats["changed"] += 1
            stats["same_body"] += x.terms == y.terms
            stats["same_body_and_end"] += (x.terms, x.end) == (y.terms, y.end)
            stats["new_nonoverlap"] += y.start >= x.end
            stats["new_future"] += b.day < y.start
            stats["new_future_before_old_end"] += b.day < y.start < x.end
            stats["before_old"] += b.day < x.start
            stats["before_both"] += b.day < min(x.start, y.start)
            stats["on_new"] += b.day == y.start
            stats["after_new"] += b.day > y.start
            if a.day < x.start:
                stats["old_future"] += 1
                stats["old_future_backdated"] += y.start <= a.day
                stats["old_future_update_before"] += (
                    b.updated.get(k, date.max) < x.start
                )
                stats["old_future_on_or_after"] += b.day >= x.start
                prior = clean(snaps[i - 1], k) if i else None
                later = clean(snaps[i + 2], k) if i + 2 < len(snaps) else None
                stats["old_future_repeated"] += (
                    prior is not None and prior.start == x.start
                )
                stats["old_future_next_same"] += (
                    later is not None and later.start == y.start
                )
    stats["distinct_ids"] = len(changed)
    stats["multiple_changes"] = sum(n > 1 for n in changed.values())
    return stats


class Clock(NamedTuple):
    file: datetime
    updated: datetime | None


def clocks(path, snap, keys, direct):
    """Recover raw labels for the focused sample after src.read checks the archive."""
    out = {}
    old = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf8", newline="") as f:
            for row in src.c.restore(csv.DictReader(f)):
                k = row["chainid"], row["storeid"], row["promotionid"]
                if k not in keys:
                    continue
                name = row["file_name"]
                match = src.h.PATTERN.fullmatch(name)
                if (
                    match.group(1, 2) != k[:2]
                    or date.fromisoformat(match[3]) != snap.day
                ):
                    continue
                tail = name[match.end(3) :].lstrip("-").split(".")[0]
                require(len(tail) in (4, 6))
                stamp = datetime.combine(snap.day, time.fromisoformat(tail))
                updated = [
                    datetime.fromisoformat(row[x])
                    for x in ("promotionupdatetime", "promotionupdatedate")
                    if row.get(x, "").startswith("20")
                ]
                clock = Clock(stamp, max(updated, default=None))
                require(out.setdefault(k, clock) == clock)
                direct[k] = {
                    sku: amount
                    for sku, (amount, source) in unit_prices(row).items()
                    if source == "item"
                }
    finally:
        csv.field_size_limit(old)
    return out


def item_matches(b, c, d, panels):
    initial, revised, final = panels
    counts = zeros(
        "campaigns_with_quote",
        "quoted",
        "same_sku",
        "same_amount",
        "same_sku_third",
        "same_amount_third",
        "same_amount_and_date_all",
    )
    for k, items in initial.items():
        if not items or k not in revised or b.offers[k].start == c.offers[k].start:
            continue
        counts["campaigns_with_quote"] += 1
        for sku, value in items.items():
            counts["quoted"] += 1
            if sku not in revised[k]:
                continue
            counts["same_sku"] += 1
            counts["same_amount"] += revised[k][sku] == value
            if sku not in final.get(k, {}):
                continue
            counts["same_sku_third"] += 1
            equal = value == revised[k][sku] == final[k][sku]
            counts["same_amount_third"] += equal
            counts["same_amount_and_date_all"] += (
                equal and c.offers[k].start == d.offers[k].start
            )
    return counts


def hypothetical(old, first, second):
    """Only under instantaneous availability of the internal timestamp."""
    t = second.updated
    boundary = datetime.combine(old.start, time())
    known = first.updated is not None and t is not None
    in_between = known and max(first.file, first.updated) < t < min(
        second.file, boundary
    )
    choices = {"ignore": False, "all_new": True, "archived": second.file < boundary}
    for lag in LAGS:
        choices["event_" + str(lag)] = (
            in_between and t + timedelta(hours=lag) < boundary
        )
    for hour in POLLS:
        tick = datetime.combine(first.file.date(), time(hour))
        choices["poll_" + str(hour)] = in_between and t <= tick < boundary
    return choices


def forecast(b, c, d, old_clocks, new_clocks):
    keys = {k for k, x in b.offers.items() if k not in b.blocked and x.start == OCT5}
    count = zeros(
        "scheduled",
        "no_second",
        "no_third",
        "matched",
        "revised",
        "third_kept",
        "third_reverted",
        "third_other",
        "body_and_end_only",
        "same_next_terms",
        "strict_three",
        "strict_three_kept",
        "updated_prior_midnight",
        "new_start_already_past",
        "dated_before_first_file",
        "similar_clock_unchanged",
    )
    leads = []
    ages = []
    stamp_times = []
    old_times = []
    branches = set()
    campaigns = set()
    scores = defaultdict(
        lambda: zeros(
            "signals", "changed_checks", "correct", "rescued", "lost", "unverified"
        )
    )
    for k in keys:
        count["scheduled"] += 1
        x, y, z = clean(b, k), clean(c, k), clean(d, k)
        if not y:
            count["no_second"] += 1
            continue
        if not z:
            count["no_third"] += 1
        else:
            count["matched"] += 1
        a, h = old_clocks[k], new_clocks[k]
        choices = hypothetical(x, a, h)
        changed = x.start != y.start
        if changed:
            branches.add(k[:2])
            campaigns.add((k[0], k[2]))
            count["revised"] += 1
            count["body_and_end_only"] += (x.terms, x.end) == (y.terms, y.end)
            if z:
                count[
                    "third_kept"
                    if z.start == y.start
                    else "third_reverted"
                    if z.start == x.start
                    else "third_other"
                ] += 1
                count["same_next_terms"] += z == y
                if (x.terms, x.end) == (y.terms, y.end) == (z.terms, z.end):
                    count["strict_three"] += 1
                    count["strict_three_kept"] += z.start == y.start
            if h.updated:
                count["new_start_already_past"] += y.start < h.updated.date()
                count["dated_before_first_file"] += h.updated <= a.file
            if choices["event_0"]:
                count["updated_prior_midnight"] += 1
                leads.append(
                    int((datetime.combine(x.start, time()) - h.updated).total_seconds())
                )
                ages.append((h.updated.date() - y.start).days)
                stamp_times.append(h.updated.isoformat())
                old_times.append(a.file.isoformat())
        else:
            count["similar_clock_unchanged"] += choices["event_0"]
        choices["strict"] = choices["event_0"] and (x.terms, x.end) == (y.terms, y.end)
        choices["future_only"] = (
            choices["event_0"] and datetime.combine(y.start, time()) > h.updated
        )
        choices["within_two_seconds"] = choices["event_0"] and datetime.combine(
            y.start, time()
        ) >= h.updated - timedelta(seconds=2)
        for arm, act in choices.items():
            s = scores[arm]
            s["signals"] += act
            s["changed_checks"] += act and changed
            if not z:
                s["unverified"] += act and changed
                continue
            prior = x.start == z.start
            now = (y if act else x).start == z.start
            s["correct"] += now
            s["rescued"] += now and not prior
            s["lost"] += prior and not now
    count["branches"] = len(branches)
    count["campaigns"] = len(campaigns)

    def bounds(values):
        return [min(values), max(values)] if values else []

    return {
        "counts": count,
        "lead_seconds_range": bounds(leads),
        "backdated_day_range": bounds(ages),
        "old_clock_range": bounds(old_times),
        "updated_clock_range": bounds(stamp_times),
        "strategies": dict(scores),
    }


def peers(rows):
    votes = defaultdict(Counter)
    for k, x, y in rows:
        votes[(k[0], k[2], x.start, x.end)][y.end] += 1
    return votes


def decision(k, x, y, a, b, c, votes):
    panel = votes[(k[0], k[2], x.start, x.end)]
    n = panel.total() - 1
    guess = next(
        (d for d, count in panel.items() if 2 * (count - int(d == y.end)) > n), x.end
    )
    d0, d1 = a.updated.get(k), b.updated.get(k)
    fresh = d0 is not None and d1 is not None and d0 < d1 <= b.day
    return {
        "original": x.end,
        "latest": y.end,
        "shorter": min(x.end, y.end),
        "longer": max(x.end, y.end),
        "peer": guess,
        "update_day": y.end if fresh else x.end,
        **{
            f"lag{n}": y.end
            if b.day + timedelta(days=n) < min(c.day, x.end, y.end)
            else x.end
            for n in (1, 3, 7)
        },
    }


def cohort():
    return {
        "counts": zeros(
            "pairs",
            "unobserved",
            "blocked",
            "other_terms",
            "verified",
            "old",
            "new",
            "neither",
        ),
        "strategies": {
            name: zeros("moved", "correct", "early", "late", "week_mistake")
            for name in POLICIES
        },
    }


def grade(table, k, x, y, b, c, z, choices):
    count = table["counts"]
    count["pairs"] += 1
    for name, d in choices.items():
        table["strategies"][name]["moved"] += d != x.end
    if not comparable(x, z):
        count[
            "blocked" if k in c.blocked else "unobserved" if not z else "other_terms"
        ] += 1
        return
    count["verified"] += 1
    count["old"] += x.end == z.end
    count["new"] += y.end == z.end
    count["neither"] += z.end not in (x.end, y.end)
    for name, d in choices.items():
        score = table["strategies"][name]
        score["correct"] += d == z.end
        score["early"] += d < z.end
        score["late"] += d > z.end
        point = b.day + timedelta(days=7)
        score["week_mistake"] += (d > point) != (z.end > point)


def ends(snaps):
    counts = zeros(
        "eligible",
        "extended",
        "shortened",
        "no_followup",
        "changes",
        "repeated_ids",
        "distinct_branch_campaigns",
        "distinct_campaigns",
    )
    lead = Counter()
    repeated = defaultdict(list)
    paths = zeros(
        "repeated",
        "series_with_gap_or_new_terms",
        "continuous",
        "extend_then_shorten",
        "shorten_then_extend",
        "same_direction",
        "reverted",
        "before_first_boundary",
        "first_restored_next_file",
        "first_restored_next_no_gap",
    )
    fourth = zeros(
        "revised",
        "no_fourth",
        "third_missing_or_changed",
        "third_late",
        "fourth_missing_or_changed",
        "known",
        "first",
        "original",
        "confirmed",
        "second",
        "twice",
        "matched_two",
        "different_two",
    )
    tables = {k: cohort() for k in SLICES}
    for i, (a, b) in enumerate(pairwise(snaps)):
        rows = []
        for k, x in a.offers.items():
            y = clean(b, k)
            if (
                k in a.blocked
                or x.start > a.day
                or not comparable(x, y)
                or b.day >= min(x.end, y.end)
            ):
                continue
            rows.append((k, x, y))
        votes = peers(rows)
        for k, x, y in rows:
            counts["eligible"] += 1
            changed = x.end != y.end
            if changed:
                counts["changes"] += 1
                counts["extended" if y.end > x.end else "shortened"] += 1
                lead[str((min(x.end, y.end) - b.day).days)] += 1
                repeated[(k, x.start)].append((i, x, y))
            if i + 2 >= len(snaps):
                counts["no_followup"] += changed
                continue
            c = snaps[i + 2]
            z = clean(c, k)
            choices = decision(k, x, y, a, b, c, votes)
            grade(tables["all"], k, x, y, b, c, z, choices)
            if changed and z == x:
                paths["first_restored_next_file"] += 1
                paths["first_restored_next_no_gap"] += c.day < min(x.end, y.end)
            if not changed:
                continue
            names = [
                "changed",
                "extended" if y.end > x.end else "shortened",
                "before" if c.day < min(x.end, y.end) else "after",
            ]
            if x.end != date(2026, 11, 27):
                names.append("outside_nov27")
            for name in names:
                grade(tables[name], k, x, y, b, c, z, choices)
            fourth["revised"] += 1
            if i + 3 >= len(snaps):
                fourth["no_fourth"] += 1
                continue
            if not comparable(x, z):
                fourth["third_missing_or_changed"] += 1
                continue
            if c.day >= min(x.end, y.end, z.end):
                fourth["third_late"] += 1
                continue
            w = clean(snaps[i + 3], k)
            if not comparable(x, w):
                fourth["fourth_missing_or_changed"] += 1
                continue
            fourth["known"] += 1
            fourth["matched_two" if y.end == z.end else "different_two"] += 1
            for arm, d in (
                ("original", x.end),
                ("first", y.end),
                ("second", z.end),
                ("twice", y.end if y.end == z.end else x.end),
            ):
                fourth[arm] += w.end == d
            fourth["confirmed"] += y.end == z.end == w.end
    for (k, _), events in repeated.items():
        if len(events) < 2:
            continue
        paths["repeated"] += 1
        (i, x, y), (j, p, q) = events[:2]
        if any(clean(s, k) != y for s in snaps[i + 1 : j + 1]) or p != y:
            paths["series_with_gap_or_new_terms"] += 1
            continue
        paths["continuous"] += 1
        paths[
            "extend_then_shorten"
            if x.end < y.end > q.end
            else "shorten_then_extend"
            if x.end > y.end < q.end
            else "same_direction"
        ] += 1
        paths["reverted"] += q.end == x.end
        paths["before_first_boundary"] += snaps[j + 1].day < min(x.end, y.end)
    counts["repeated_ids"] = paths["repeated"]
    counts["distinct_branch_campaigns"] = len(repeated)
    counts["distinct_campaigns"] = len({(k[0], k[2], s) for k, s in repeated})
    return {
        "counts": counts,
        "lead_days": lead,
        "next": tables,
        "fourth": fourth,
        "repeat_paths": paths,
    }


def merge(old, extra):
    if isinstance(old, Counter):
        old.update(extra)
    else:
        require(old.keys() == extra.keys())
        for key, value in extra.items():
            merge(old[key], value)


def build(bareket, others):
    folders = defaultdict(list)
    for f in sorted(src.SHA):
        seller = f.split("-")[0] if "-" in f else "bareket"
        folders[seller].append((others if "-" in f else bareket) / f)
    sellers = {}
    overall = ends([])
    summary = starts([])
    embedded = ends([])
    focus = {}
    for seller, files in folders.items():
        snaps = []
        days = {}
        for file in files:
            daily, _ = src.read(file)
            snaps.append(daily[max(daily)])
            for day, snap in daily.items():
                if day in days:
                    require(
                        days[day].offers == snap.offers
                        and days[day].blocked == snap.blocked
                    )
                days[day] = snap
        require([s.day for s in snaps] == sorted({s.day for s in snaps}))
        merge(embedded, ends([days[d] for d in sorted(days)]))
        raw = starts(snaps)
        detail = ends(snaps)
        merge(overall, detail)
        summary.update(raw)
        sellers[seller] = {
            "dates": list(map(str, [s.day for s in snaps])),
            "starts": raw,
            "embedded_days_starts": starts([days[d] for d in sorted(days)]),
            "dates_changed": detail["counts"],
            "followup": detail["next"]["changed"]["counts"],
            "fourth": detail["fourth"],
            "repeat_paths": detail["repeat_paths"],
        }
        if seller == "citymarketshops":
            b, c, d = snaps[2:5]
            require(
                [s.day for s in (b, c, d)] == [date(2026, 10, n) for n in (4, 10, 16)]
            )
            keys = {
                k
                for k, x in b.offers.items()
                if k not in b.blocked and x.start == OCT5 and clean(c, k)
            }
            items = [{}, {}, {}]
            old = clocks(files[2], b, keys, items[0])
            revised = clocks(files[3], c, keys, items[1])
            clocks(files[4], d, {k for k in keys if clean(d, k)}, items[2])
            focus = forecast(b, c, d, old, revised)
            focus["direct_item_prices"] = item_matches(b, c, d, items)
    return {
        "source": src.c.SOURCE,
        "files": src.SHA,
        "sellers": sellers,
        "starts": summary,
        "city_oct5": focus,
        "ends": overall,
        "embedded_days_ends": {
            "counts": embedded["counts"],
            "changes": embedded["next"]["changed"]["counts"],
            "paths": embedded["repeat_paths"],
        },
    }


def verify(report):
    require(report["source"] == src.c.SOURCE and report["files"] == src.SHA)
    require(
        set(report["sellers"])
        == {
            "citymarketshops",
            "citymarketkiryatgat",
            "meshnatyosef2",
            "kingstore",
            "bareket",
        }
    )
    starts_total = Counter()
    ends_total = Counter()
    matched = Counter()
    repeated = Counter()
    fourth = Counter()
    for entry in report["sellers"].values():
        require(entry["dates"] == sorted(set(entry["dates"])))
        starts_total.update(entry["starts"])
        for field in ("starts", "embedded_days_starts"):
            s = entry[field]
            require(0 <= s["before_both"] <= min(s["before_old"], s["new_future"]))
            require(
                s["new_future"] + s["on_new"] + s["after_new"]
                == s["changed"]
                <= s["pairs"]
            )
            require(s["old_future_repeated"] <= s["old_future"] <= s["changed"])
            require(s["same_body_and_end"] <= s["same_body"] <= s["changed"])
        ends_total.update(entry["dates_changed"])
        matched.update(entry["followup"])
        repeated.update(entry["repeat_paths"])
        fourth.update(entry["fourth"])
    require(starts_total == report["starts"])
    f = report["city_oct5"]
    z = f["counts"]
    r = f["direct_item_prices"]
    require(
        r["same_amount_and_date_all"]
        <= r["same_amount_third"]
        <= r["same_amount"]
        <= r["same_sku"]
        <= r["quoted"]
    )
    require(r["same_amount_third"] <= r["same_sku_third"] <= r["same_sku"])
    require(z["matched"] + z["no_second"] + z["no_third"] == z["scheduled"])
    require(
        z["strict_three_kept"]
        <= z["strict_three"]
        <= z["body_and_end_only"]
        <= z["revised"]
    )
    require(z["third_kept"] + z["third_reverted"] + z["third_other"] <= z["revised"])
    base = f["strategies"]["ignore"]["correct"]
    for s in f["strategies"].values():
        require(0 <= s["correct"] == base + s["rescued"] - s["lost"] <= z["matched"])
        require(
            s["rescued"] + s["lost"] + s["unverified"]
            <= s["changed_checks"]
            <= s["signals"]
            <= z["scheduled"]
        )
    for left, right in pairwise(LAGS):
        require(
            f["strategies"][f"event_{left}"]["signals"]
            >= f["strategies"][f"event_{right}"]["signals"]
        )
    require(z["updated_prior_midnight"] == f["strategies"]["event_0"]["changed_checks"])
    require(f["lead_seconds_range"] == sorted(f["lead_seconds_range"]))
    e = report["ends"]
    require(
        ends_total == e["counts"]
        and fourth == e["fourth"]
        and repeated == e["repeat_paths"]
    )
    require(
        ends_total["extended"] + ends_total["shortened"]
        == ends_total["changes"]
        == sum(e["lead_days"].values())
    )
    require(matched == e["next"]["changed"]["counts"])
    require(matched["pairs"] + ends_total["no_followup"] == ends_total["changes"])
    require(
        fourth["known"]
        + sum(
            fourth[k]
            for k in (
                "no_fourth",
                "third_missing_or_changed",
                "third_late",
                "fourth_missing_or_changed",
            )
        )
        == fourth["revised"]
        == matched["pairs"]
    )
    require(
        fourth["confirmed"]
        <= fourth["matched_two"]
        == fourth["known"] - fourth["different_two"]
    )
    require(
        repeated["continuous"] + repeated["series_with_gap_or_new_terms"]
        == repeated["repeated"]
        == ends_total["repeated_ids"]
    )
    require(
        repeated["continuous"]
        == repeated["extend_then_shorten"]
        + repeated["shorten_then_extend"]
        + repeated["same_direction"]
    )
    require(set(e["next"]) == set(SLICES))
    for name, table in e["next"].items():
        c = table["counts"]
        require(
            c["verified"] + c["blocked"] + c["other_terms"] + c["unobserved"]
            == c["pairs"]
        )
        require(set(table["strategies"]) == set(POLICIES))
        require(table["strategies"]["latest"]["correct"] == c["new"])
        require(table["strategies"]["original"]["correct"] == c["old"])
        if name != "all":
            require(c["new"] + c["old"] + c["neither"] == c["verified"])
        for s in table["strategies"].values():
            require(all(type(v) is int and v >= 0 for v in s.values()))
            require(s["correct"] + s["early"] + s["late"] == c["verified"])
            require(
                s["moved"] <= c["pairs"] and s["week_mistake"] <= s["early"] + s["late"]
            )
    for left, right in (("shortened", "extended"), ("before", "after")):
        total = cohort()
        for k in (left, right):
            merge(total, e["next"][k])
        require(total == e["next"]["changed"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs=2, type=Path, metavar=("BAREKET", "OTHERS"))
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write and not args.replay:
        parser.error("--write requires both archives")
    r = build(*args.replay) if args.replay else json.loads(OUT.read_bytes())
    verify(r)
    if args.write:
        OUT.write_text(json.dumps(r, sort_keys=True, indent=2) + "\n")
    elif args.replay:
        require(r == json.loads(OUT.read_bytes()))
    print("Verified", r["starts"]["pairs"], "matched promotion pairs")


if __name__ == "__main__":
    main()
