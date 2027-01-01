"""Offline decision replay. An optional, explicit fetch only reads pinned public CSVs."""

import argparse
import csv
import hashlib
import io
import json
import subprocess
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from datetime import time as walltime
from pathlib import Path

from . import activation_history as src
from .retime_history import clean, comparable

OUT = src.OUT.with_name("evening-history.json")
NEW = {
    "maayan2000": "maayan_2000",
    "polizer": "polizer",
}
FILES = {
    "maayan2000-741.csv": "b6c2a3681f2db985dabd07e995dc4ca42c4cc8c9b99d8c78b9e3bfd2fccb2c46",
    "maayan2000-748.csv": "20d42187c6c3cc84f7b17c09c25bc63653866a14886da86238dfa78a115d440d",
    "maayan2000-749.csv": "caa619fdd9390d0b0fa3bdcdcf9caea9f2e6bf058418207b4bec455790fab6ba",
    "maayan2000-755.csv": "e836d148392edf122a2a6886249b4ee35e7ec6ca8dfaf35a51531f2c4941a614",
    "maayan2000-762.csv": "5e891757123739fb862571d9bc26e6ff54f7b7404845f4643d30dce6ebae71ca",
    "polizer-741.csv": "5f4757a5d0414377074824b6fee28c689d28e2e8ff43034ece0a8f5f79772336",
    "polizer-748.csv": "6e2dca14519d570bd929d852487fce268f745b3ba150fb7f0701b592eb9949b8",
    "polizer-749.csv": "e57022e80b55433de6d05018b300c38193558224128bb20d87fddf9274c5e3e3",
    "polizer-755.csv": "86644da9f36a293108377b4c5bbe48576a3295d1b45e7fe92a165daf3b9078ec",
    "polizer-762.csv": "2b5ba270815f963aeb5719550cb28b75c1a4f52adfd947094ca7d8a4bc56360c",
}
URL = "https://www.kaggle.com/api/v1/datasets/download/erlichsefi/israeli-supermarkets-2024/"
PRIMARY = "saturday2"
SCENARIOS = (PRIMARY, "saturday1", "week", "fortnight", "inclusive")
MODES = (
    "preferred",
    "original",
    "shorter",
    "longer",
    "peer",
    "updated",
    "lag1",
    "lag3",
    "immediate",
)
OUTCOMES = ("preferred", "needed_early", "unneeded_early", "miss")
MOVES = (
    "advanced",
    "deferred",
    "rescued",
    "restored",
    "added_miss",
    "added_early",
    "same_quality",
    "blocked_by_time",
)


def require(ok):
    if not ok:
        raise ValueError("Unexpected evening replay")


def zeros(*fields):
    return Counter(dict.fromkeys(fields, 0))


def project(row):
    """Represent availability at 19:00 using date intervals. Retain explicit clock terms."""
    for edge in ("start", "end"):
        field = "promotion" + edge + "datetime"
        if not row[field].startswith("20"):
            continue
        label = datetime.fromisoformat(row[field])
        require(label.tzinfo is None)
        separate = row["promotion" + edge + "hour"]
        require(separate == "''" or walltime.fromisoformat(separate) == label.time())
        if label.time() != walltime():
            row["source_" + edge] = str(label.time())
            if edge == "start":
                row["promotionstarthour"] = "00:00:00"
        day = label.date() + timedelta(days=int(label.time() > walltime(19)))
        row[field] = str(day) + "T00:00:00.000"


def parse_extra(raw, filename):
    require(hashlib.sha256(raw).hexdigest() == FILES[filename])
    days = {}
    old = csv.field_size_limit(32_000_000)
    try:
        with io.StringIO(raw.decode("utf8"), newline="") as source:
            for row in src.c.restore(csv.DictReader(source)):
                match = src.h.PATTERN.fullmatch(row.pop("file_name"))
                require(match)
                day = date.fromisoformat(match[3])
                if day not in days:
                    days[day] = src.Snapshot(day)
                snap = days[day]
                try:
                    project(row)
                except ValueError:
                    snap.blocked.add(
                        (row["chainid"], row["storeid"], row["promotionid"])
                    )
                    snap.counts["ambiguous_clock"] += 1
                    continue
                snap.counts["clock_after"] += row.get("source_end", "") > "19:00:00"
                snap.counts["clock_before"] += (
                    "source_end" in row and row["source_end"] <= "19:00:00"
                )
                snap.add(row, match)
    finally:
        csv.field_size_limit(old)
    s = days[max(days)]
    require(s.offers)
    return s


def extra(filename, folder):
    require(filename in FILES)
    if folder is None:
        seller, version = filename[:-4].split("-")
        request = (
            URL
            + f"{seller}%2Fpromo_full_file_{NEW[seller]}.csv?datasetVersionNumber={version}"
        )
        raw = subprocess.check_output(
            [
                "curl",
                "--disable",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--proto",
                "=https",
                "--compressed",
                "--max-filesize",
                "33000000",
                "--max-time",
                "40",
                request,
            ],
            timeout=45,
        )
        time.sleep(1)
    else:
        raw = (folder / filename).read_bytes()
    return parse_extra(raw, filename)


def targets(day):
    sat = (5 - day.weekday()) % 7 or 7
    return {
        PRIMARY: sat + 7,
        "saturday1": sat,
        "week": 7,
        "fortnight": 14,
        "inclusive": sat + 7,
    }


def schedule(preferred, first, second, received, peer):
    """Offsets in local calendar days after enrollment. No outcome input."""
    prior = min(first - 1, preferred)

    def update(end, delay=0):
        due = min(end - 1, preferred)
        return due if received + delay <= min(prior, due) else prior

    return {
        "preferred": preferred,
        "original": prior,
        "immediate": 0,
        "shorter": update(min(first, second)),
        "longer": update(max(first, second)),
        "peer": update(peer),
        "updated": update(second),
        "lag1": update(second, 1),
        "lag3": update(second, 3),
    }


def verdict(check, preferred, end):
    if check >= end:
        return "miss"
    if check == preferred:
        return "preferred"
    return "unneeded_early" if preferred < end else "needed_early"


def comparisons():
    return {
        "events": zeros(
            "known",
            "revisions",
            "preferred_open",
            "arrived_after_original",
            "arrived_on_original",
            "followup_by_preference",
            "followup_on_preference",
        ),
        "moves": zeros(*MOVES),
        "exact": zeros(*MODES),
        "limited": zeros(
            "possible",
            "original_correct",
            "original_skipped",
            "updated_correct",
            "updated_skipped",
            "second_cart",
        ),
        "strategies": {m: zeros(*OUTCOMES) for m in MODES},
    }


def grade(result, prefer, first, second, received, third, followup, peer):
    decisions = schedule(prefer, first, second, received, peer)
    before, after = decisions["original"], decisions["updated"]
    marks = result["events"]
    marks["known"] += 1
    marks["revisions"] += first != second
    marks["preferred_open"] += prefer < third
    marks["arrived_after_original"] += received > before
    marks["arrived_on_original"] += received == before
    marks["followup_by_preference"] += followup <= prefer
    marks["followup_on_preference"] += followup == prefer
    outcomes = {}
    target = min(third - 1, prefer)
    earliest = max(0, prefer - 3)
    result["limited"]["possible"] += target >= earliest
    result["limited"]["second_cart"] += decisions["longer"] > before
    for m, t in decisions.items():
        v = verdict(t, prefer, third)
        result["strategies"][m][v] += 1
        outcomes[m] = v
        result["exact"][m] += t == target
        if m in ("original", "updated"):
            result["limited"][m + "_correct"] += t == target and t >= earliest
            result["limited"][m + "_skipped"] += t < earliest
    moved = result["moves"]
    if before == after:
        moved["blocked_by_time"] += min(prefer, second - 1) != before
        return
    moved["advanced" if after < before else "deferred"] += 1
    old, new = outcomes["original"], outcomes["updated"]
    if old == new:
        kind = "same_quality"
    elif new == "miss":
        kind = "added_miss"
    elif old == "miss":
        kind = "rescued"
    elif new == "unneeded_early":
        kind = "added_early"
    else:
        kind = "restored"
    moved[kind] += 1


def voters(rows):
    votes = defaultdict(Counter)
    for k, x, y in rows:
        votes[k[0], k[2], x.start, x.end][y.end] += 1
    return votes


def other_end(votes, k, x, y):
    peers = votes[k[0], k[2], x.start, x.end]
    n = peers.total() - 1
    return next(
        (end for end, count in peers.items() if 2 * (count - int(end == y.end)) > n),
        x.end,
    )


def region():
    return {
        "counts": zeros(
            "active",
            "old_over",
            "unknown_b",
            "other_b",
            "expired_b",
            "comparable",
            "missing_c",
            "other_c",
            "verified",
            "changed",
            "changes_unknown",
            "strict_new",
            "prior_ran_out",
        ),
        "main": comparisons(),
    }


def panel():
    return {
        "market": region(),
        "preference": {s: comparisons() for s in SCENARIOS if s != PRIMARY},
        "subsets": {
            s: comparisons()
            for s in (
                "changed",
                "unchanged",
                "new",
                "new_first_saturday",
                "other_deadlines",
                "on_or_before",
                "same_day",
                "first_observation",
                "before_both",
            )
        },
        "unresolved": zeros("moved", "earlier", "later", "changed", "unavailable"),
        "gaps": zeros("b_unavailable", "c_returned", "still_current", "a_would_cover"),
    }


def merge(target, extra_data):
    if isinstance(target, Counter):
        target.update(extra_data)
    else:
        require(set(target) == set(extra_data))
        for key, value in extra_data.items():
            merge(target[key], value)


def measure(snaps, explicit=False):
    require([s.day for s in snaps] == sorted({s.day for s in snaps}))
    result = panel()
    n = result["market"]["counts"]
    prior = set()
    for i, a in enumerate(snaps[:-2]):
        b, c = snaps[i + 1 : i + 3]
        gap = (b.day - a.day).days
        followup = (c.day - a.day).days
        choices = targets(a.day)
        preferred = choices[PRIMARY]
        rows = []
        previous = snaps[i - 1] if i else None
        branches = (
            {k[:2] for k in previous.offers if k not in previous.blocked}
            if previous
            else set()
        )
        for k, x in a.offers.items():
            if k in a.blocked or not x.start <= a.day < x.end:
                continue
            n["active"] += 1
            if x.end <= b.day:
                n["old_over"] += 1
                continue
            y = clean(b, k)
            if not y:
                n["unknown_b"] += 1
                g = result["gaps"]
                g["b_unavailable"] += 1
                z = clean(c, k)
                if comparable(x, z):
                    g["c_returned"] += 1
                    g["still_current"] += z.end > c.day
                    g["a_would_cover"] += (
                        min(preferred, (x.end - a.day).days - 1) < (z.end - a.day).days
                    )
                continue
            if not comparable(x, y):
                n["other_b"] += 1
                continue
            if y.end <= b.day:
                n["expired_b"] += 1
                continue
            n["comparable"] += 1
            n["changed"] += x.end != y.end
            rows.append((k, x, y))
        votes = voters(rows)
        for k, x, y in rows:
            first = (x.end - a.day).days
            second = (y.end - a.day).days
            peer = (other_end(votes, k, x, y) - a.day).days
            z = clean(c, k)
            if not comparable(x, z):
                n["missing_c" if z is None else "other_c"] += 1
                n["changes_unknown"] += x.end != y.end
                u = result["unresolved"]
                plans = schedule(preferred, first, second, gap, peer)
                u["unavailable"] += 1
                u["changed"] += x.end != y.end
                if plans["updated"] != plans["original"]:
                    u["moved"] += 1
                    u[
                        "earlier" if plans["updated"] < plans["original"] else "later"
                    ] += 1
                continue
            n["verified"] += 1
            third = (z.end - a.day).days
            n["prior_ran_out"] += third <= gap

            def score(
                table,
                p=preferred,
                offset=0,
                params=(first, second, gap, third, followup, peer),
            ):
                e1, e2, when, e3, validation, neighbor = params
                grade(
                    table,
                    p,
                    e1 + offset,
                    e2 + offset,
                    when,
                    e3 + offset,
                    validation,
                    neighbor + offset,
                )

            score(result["market"]["main"])
            for name, r in result["preference"].items():
                score(r, choices[name], int(name == "inclusive" and not explicit))
            subsets = result["subsets"]
            score(subsets["changed" if x.end != y.end else "unchanged"])
            if x.end != date(2026, 11, 27):
                score(subsets["other_deadlines"])
            if followup <= preferred:
                score(subsets["on_or_before"])
            if followup == preferred:
                score(subsets["same_day"])
            if followup < min(first, second):
                score(subsets["before_both"])
            if (k, x.start) not in prior:
                score(subsets["first_observation"])
                if k[:2] in branches and x.start > previous.day:
                    n["strict_new"] += 1
                    score(subsets["new"])
                    score(subsets["new_first_saturday"], choices["saturday1"])
        prior.update((k, x.start) for k, x in a.offers.items() if k not in a.blocked)
    return result


def delayed(snaps):
    """For newly opened grants only, observe a later B, skip an intervening file, and hold out the next C."""
    counts = zeros("starts", "already_due", "unknown_b", "unknown_c")
    score = comparisons()
    prior = set()
    for i, a in enumerate(snaps[:-3]):
        if i:
            b, c = snaps[i + 2 : i + 4]
            previous = snaps[i - 1]
            branches = {k[:2] for k in previous.offers if k not in previous.blocked}
            for k, x in a.offers.items():
                if (
                    k in a.blocked
                    or not previous.day < x.start <= a.day < x.end
                    or k[:2] not in branches
                    or (k, x.start) in prior
                ):
                    continue
                counts["starts"] += 1
                y, z = clean(b, k), clean(c, k)
                if b.day >= x.end:
                    counts["already_due"] += 1
                elif not comparable(x, y) or b.day >= y.end:
                    counts["unknown_b"] += 1
                elif not comparable(x, z):
                    counts["unknown_c"] += 1
                else:
                    preferred = targets(a.day)[PRIMARY]
                    first = (x.end - a.day).days
                    grade(
                        score,
                        preferred,
                        first,
                        (y.end - a.day).days,
                        (b.day - a.day).days,
                        (z.end - a.day).days,
                        (c.day - a.day).days,
                        first,
                    )
        prior.update((k, x.start) for k, x in a.offers.items() if k not in a.blocked)
    return {"counts": counts, "score": score}


def sequence(snaps):
    """Post-hoc, same newly opened sales, two update opportunities and one later evaluation."""
    counts = zeros(
        "new",
        "absent",
        "past",
        "known",
        "first_changed",
        "second_changed",
        "moved",
        "late_notice",
        "validation_after",
    )
    scores = {
        m: zeros(*OUTCOMES, "exact")
        for m in ("initial", "first", "both", "lag1", "lag3")
    }
    earlier_ids = set()
    seen = set()
    for i, a in enumerate(snaps[:-3]):
        if i:
            b, d, c = snaps[i + 1 : i + 4]
            previous = snaps[i - 1]
            branches = {k[:2] for k in previous.offers if k not in previous.blocked}
            for k, x in a.offers.items():
                if (
                    k in a.blocked
                    or not previous.day < x.start <= a.day < x.end
                    or k[:2] not in branches
                    or (k, x.start) in seen
                ):
                    continue
                counts["new"] += 1
                y, w, z = (clean(r, k) for r in (b, d, c))
                if not all(comparable(x, r) for r in (y, w, z)):
                    counts["absent"] += 1
                    continue
                if b.day >= min(x.end, y.end) or d.day >= min(w.end, y.end):
                    counts["past"] += 1
                    continue
                counts["known"] += 1
                pref = targets(a.day)[PRIMARY]
                counts["first_changed"] += x.end != y.end
                counts["second_changed"] += y.end != w.end
                counts["validation_after"] += (c.day - a.day).days > pref
                orig, yday, wday, reference = (
                    (r.end - a.day).days for r in (x, y, w, z)
                )
                t1, t2 = ((s.day - a.day).days for s in (b, d))
                initial = min(pref, orig - 1)
                first = schedule(pref, orig, yday, t1, orig)["updated"]
                attempts = {"initial": initial, "first": first}
                for name, lag in (("both", 0), ("lag1", 1), ("lag3", 3)):
                    due = schedule(pref, orig, yday, t1 + lag, orig)["updated"]
                    if t2 + lag <= min(due, wday - 1):
                        due = min(pref, wday - 1)
                    attempts[name] = due
                counts["moved"] += first != attempts["both"]
                if first != attempts["both"]:
                    earlier_ids.add((k[0], k[2], x.start))
                    counts["late_notice"] += t2 == attempts["both"]
                for m, due in attempts.items():
                    scores[m][verdict(due, pref, reference)] += 1
                    scores[m]["exact"] += due == min(pref, reference - 1)
        seen.update((k, x.start) for k, x in a.offers.items() if k not in a.blocked)
    counts["campaigns_moved"] = len(earlier_ids)
    return {"counts": counts, "scores": scores}


def run(group, paths):
    combined = panel()
    markets = {}
    for seller, snaps in paths:
        trial = measure(snaps, explicit=seller == "polizer")
        merge(combined, trial)
        markets[seller] = {
            "dates": [str(s.day) for s in snaps],
            **trial["market"],
            "new": trial["subsets"]["new"],
            "unknown": trial["unresolved"],
            "raw_clocks": {
                k: sum(s.counts[k] for s in snaps)
                for k in ("clock_before", "clock_after", "ambiguous_clock")
            },
            "later_revision": delayed(snaps),
        }
        if seller == "bareket":
            markets[seller]["sequence"] = sequence(snaps)
    return {"group": group, "markets": markets, "combined": combined}


def additions(folder):
    for seller in NEW:
        yield seller, [extra(f, folder) for f in FILES if f.startswith(seller + "-")]


def existing(bareket, others):
    names = defaultdict(list)
    for name in sorted(src.SHA):
        seller = name.split("-")[0] if "-" in name else "bareket"
        names[seller].append((bareket if seller == "bareket" else others) / name)
    for seller, files in names.items():
        snaps = []
        for path in files:
            days, _ = src.read(path)
            snaps.append(days[max(days)])
        yield seller, snaps


def verify_score(score):
    e = score["events"]
    n = e["known"]
    require(0 <= e["followup_on_preference"] <= e["followup_by_preference"] <= n)
    require(e["arrived_after_original"] + e["arrived_on_original"] <= n)
    strategies = score["strategies"]
    require(set(strategies) == set(score["exact"]) == set(MODES))
    for name, states in strategies.items():
        require(set(states) == set(OUTCOMES) and sum(states.values()) == n)
        require(all(type(k) is int and k >= 0 for k in states.values()))
        require(
            states["preferred"]
            <= score["exact"][name]
            <= states["needed_early"] + states["preferred"]
        )
    require(
        strategies["preferred"]["preferred"]
        == e["preferred_open"]
        == score["exact"]["preferred"]
    )
    moves = score["moves"]
    changed = moves["advanced"] + moves["deferred"]
    require(changed + moves["blocked_by_time"] <= e["revisions"] <= n)
    require(
        changed
        == sum(
            moves[k]
            for k in (
                "rescued",
                "restored",
                "added_miss",
                "added_early",
                "same_quality",
            )
        )
    )
    require(
        strategies["original"]["miss"] - strategies["updated"]["miss"]
        == moves["rescued"] - moves["added_miss"]
    )
    for name in ("original", "updated"):
        limit = score["limited"]
        require(
            limit[name + "_correct"]
            <= min(
                score["exact"][name], limit["possible"], n - limit[name + "_skipped"]
            )
        )


def verify(group):
    expected = (
        set(NEW)
        if group["group"] == "new"
        else {
            "bareket",
            "citymarketkiryatgat",
            "citymarketshops",
            "kingstore",
            "meshnatyosef2",
        }
    )
    require(set(group["markets"]) == expected)
    if group["group"] == "prior":
        detail = group["markets"]["bareket"]["sequence"]
        totals = detail["counts"]
        require(totals["known"] + totals["absent"] + totals["past"] == totals["new"])
        for s in detail["scores"].values():
            require(s["exact"] <= sum(s[k] for k in OUTCOMES) == totals["known"])
    check = panel()
    data = group["combined"]
    for record in group["markets"].values():
        require(record["dates"] == sorted(set(record["dates"])))
        count = record["counts"]
        require(
            sum(
                count[k]
                for k in ("unknown_b", "old_over", "other_b", "expired_b", "comparable")
            )
            == count["active"]
        )
        require(
            count["missing_c"] + count["other_c"] + count["verified"]
            == count["comparable"]
        )
        require(count["verified"] == record["main"]["events"]["known"])
        require(count["strict_new"] == record["new"]["events"]["known"])
        require(
            count["changed"]
            == count["changes_unknown"] + record["main"]["events"]["revisions"]
        )
        later = record["later_revision"]
        require(
            later["counts"]["starts"]
            == later["score"]["events"]["known"]
            + sum(later["counts"][x] for x in ("already_due", "unknown_b", "unknown_c"))
        )
        for s in (record["main"], record["new"], later["score"]):
            verify_score(s)
        merge(check["market"], {k: record[k] for k in ("counts", "main")})
        merge(check["subsets"]["new"], record["new"])
        merge(check["unresolved"], record["unknown"])
    require(
        check["market"] == data["market"]
        and check["subsets"]["new"] == data["subsets"]["new"]
        and check["unresolved"] == data["unresolved"]
    )
    for s in (
        data["market"]["main"],
        *data["preference"].values(),
        *data["subsets"].values(),
    ):
        verify_score(s)
    joined = comparisons()
    for k in ("changed", "unchanged"):
        merge(joined, data["subsets"][k])
    require(joined == data["market"]["main"])


def combine(groups):
    total = panel()
    later = delayed([])
    for name, group in groups.items():
        require(name == group["group"])
        verify(group)
        merge(total, group["combined"])
        for record in group["markets"].values():
            merge(later, record["later_revision"])
    return {
        "files": {**src.SHA, **FILES},
        "source": src.c.SOURCE,
        "pooled": total,
        "later_revision": later,
        "bareket_sequence": groups["prior"]["markets"]["bareket"]["sequence"],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--prior", nargs=2, type=Path, metavar=("BAREKET", "OTHERS"))
    inputs = cli.add_mutually_exclusive_group()
    inputs.add_argument("--new", type=Path)
    inputs.add_argument(
        "--fetch-new",
        action="store_true",
        help="Read ten pinned public CSVs into memory via curl",
    )
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    groups = {}
    for name in ("prior", "new"):
        path = OUT.with_name(f"evening-history-{name}.json")
        if name == "prior" and args.prior:
            group = run(name, existing(*args.prior))
        elif name == "new" and (args.new or args.fetch_new):
            group = run(name, additions(args.new))
        else:
            group = json.loads(path.read_bytes())
        verify(group)
        if args.write:
            path.write_text(
                json.dumps(group, sort_keys=True, separators=(",", ":")) + "\n"
            )
        else:
            require(group == json.loads(path.read_bytes()))
        groups[name] = group
    report = combine(groups)
    if args.write:
        OUT.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    else:
        require(report == json.loads(OUT.read_bytes()))
    print(
        "Verified", report["pooled"]["market"]["counts"]["verified"], "matched windows"
    )


if __name__ == "__main__":
    main()
