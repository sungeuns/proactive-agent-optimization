"""Bound public request sharing on the two fixed grocery campaign dates."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from optional import coupons
from optional.mobile_retail import PRIMARY, hit, panels

PLAN = coupons.ROOT / "research/mobile-retail-share-plan.ko.md"
OUTPUT = coupons.ROOT / "results/mobile-retail-share.json"
DATES = (0, 7)
PERCENT = (0, 5, 10, 50, 100)


def limit(room, unit_cost):
    """The first failing nonnegative count and last passing count, if any."""
    first = max(0, room // unit_cost + 1)
    return {"last": first - 1 if first else None, "fails_at": first}


def ratio(before, after, common=0, extra=0):
    return round((before + common) / (after + common + extra), 6)


def costs(assignments, campaigns, people, store_days, launch_days):
    """Count only external requests, with identical local checks in each arm."""
    before, after = 2 * assignments, 2 * campaigns
    room = before - 10 * after
    private = {str(p): (before * p + 99) // 100 for p in PERCENT}
    corrections = {}
    for k in range(3):
        extra = 2 * campaigns * k
        corrections[str(k)] = {
            "callback_plus_refresh": extra,
            "common_private_limit_if_extra": limit(room - 10 * extra, 9),
            "common_private_limit_if_both_pay": limit(room - 9 * extra, 9),
            "common_private_limit_if_extra_and_recheck_all": limit(
                room - 10 * (extra + k * assignments), 9
            ),
            "ratio_if_extra_and_recheck_all": ratio(
                before, after, extra=extra + k * assignments
            ),
            "ratio_by_private_pct_if_extra": {
                p: ratio(before, after, count, extra) for p, count in private.items()
            },
            "ratio_by_private_pct_if_both_pay": {
                p: ratio(before, after, count + extra) for p, count in private.items()
            },
        }
    return {
        "assignments": assignments,
        "households": people,
        "local_checks": before,
        "public_requests": {
            "individual": before,
            "campaign_date": after,
            "store_date": store_days,
            "individual_reuse": assignments,
            "campaign_reuse": campaigns,
            "store_launch_reuse": launch_days,
            "perfect_preload": 1,
        },
        "common_private": private,
        "extra_only_limit": limit(room, 10),
        "extra_only_limit_after_10pct_private": limit(room - 9 * private["10"], 10),
        "extra_correction_limit_after_10pct_private": limit(
            room - 9 * private["10"], 20
        ),
        "individual_reuse_vs_campaign_reuse_private_limit": limit(
            assignments - 10 * campaigns, 9
        ),
        "ratio_one_private_per_household": ratio(before, after, people),
        "ratio_one_private_per_assignment": ratio(before, after, assignments),
        "ratio_store_cache_vs_campaign": ratio(store_days, after),
        "corrections_per_campaign": corrections,
    }


def replay(slots, hits, people, starts, *, scope, reuse=False):
    """Build public retrievals, then expand locally using each campaign's grants."""
    groups = defaultdict(set)
    for campaign, start in starts.items():
        for day in (0,) if reuse else DATES:
            for user in people[campaign] if scope == "individual" else (None,):
                key = {
                    "individual": (campaign, day, user),
                    "campaign": (campaign, day),
                    "store": start + day,
                    "preload": None,
                }[scope]
                # Only the individual route has a separate retrieval per household.
                for household in (user,) if scope == "individual" else people[campaign]:
                    for offset in DATES if reuse else (day,):
                        groups[key].add((campaign, household, offset))
    restored = set().union(*groups.values())
    if (
        restored != slots
        or restored & hits != hits
        or sum(map(len, groups.values())) != len(slots)
    ):
        raise ValueError("Lost a local check or opportunity")
    return {
        "requests": len(groups),
        "restored_checks": len(restored),
        "restored_hits": len(restored & hits),
        "max_checks_lost_one_failure": max(map(len, groups.values())),
        "max_hits_lost_one_failure": max(len(g & hits) for g in groups.values()),
    }


def analyze(data):
    windows = data["windows"]
    _, test, _ = panels(windows)
    people, codes = defaultdict(set), defaultdict(set)
    for c, h in data["membership"]:
        people[c].add(h)
    for c, u, _ in data["mapping"]:
        codes[c].add(u)
    labels, _ = coupons.labels(windows, people, codes, data["uses"])
    first = {}
    for (c, h, _), day in labels.items():
        if c in test:
            first[c, h] = min(day, first.get((c, h), day))
    starts = {c: windows[c][1] for c in test}
    slots = {(c, h, d) for c in test for h in people[c] for d in DATES}
    hits = {
        (c, h, d)
        for c, h, d in slots
        if (c, h) in first and hit(first[c, h] - starts[c], (d,), PRIMARY)
    }
    if len(hits) != len({(c, h) for c, h, _ in hits}):
        raise ValueError("Analysis assumes non-overlapping relevance windows")
    designs = {
        "individual": ("individual", False),
        "campaign_date": ("campaign", False),
        "store_date": ("store", False),
        "individual_reuse": ("individual", True),
        "campaign_reuse": ("campaign", True),
        "store_launch_reuse": ("store", True),
        "perfect_preload": ("preload", True),
    }
    routes = {
        name: replay(slots, hits, people, starts, scope=scope, reuse=reuse)
        for name, (scope, reuse) in designs.items()
    }
    summary = costs(
        len(slots) // len(DATES),
        len(test),
        len({h for _, h, _ in slots}),
        len({starts[c] + d for c, _, d in slots}),
        len(set(starts.values())),
    )
    if summary["public_requests"] != {k: v["requests"] for k, v in routes.items()}:
        raise ValueError("Public request counts disagree")
    campaigns = {}
    for c in sorted(test):
        n = len(people[c])
        campaigns[c] = {
            "first_uses": sum(key == c for key, _ in first),
            "hits_at_launch": sum(key == c and d == 0 for key, _, d in hits),
            "hits_only_at_second_check": sum(key == c and d == 7 for key, _, d in hits),
            "invalid_hits_if_revoked_at_day_seven": sum(
                key == c and first[key, h] >= starts[c] + 7 for key, h, _ in hits
            ),
            "costs": costs(n, 1, n, 2, 1),
        }
    return {
        "plan_sha256": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "source_sha256": coupons.HASHES,
        "first_uses": len(first),
        "hits": len(hits),
        "campaigns": campaigns,
        "summary": summary,
        "routes": routes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=coupons.FOLDER)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = analyze(coupons.load(args.source))
    report = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.save:
        OUTPUT.write_text(report, encoding="utf8")
    elif args.check:
        if report != OUTPUT.read_text(encoding="utf8"):
            raise SystemExit("Retail sharing replay differs")
        print("Retail sharing replay matches.")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
