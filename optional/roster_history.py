"""Compare fixed product rosters on archived promotion notices, with no network I/O."""

import argparse
import json
import re
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

from . import nativehistory as native
from . import shift_history as h
from . import shift_history_detail as detail
from .fold import digest

OUT = h.OUT.with_name("roster-history.json")
PLAN = h.PLAN.with_name("roster-history-plan.ko.md")
PIN = "a1158675201770e5ea8132e652df675ea3910703a1b53140cf7a4d8c0bf900c0"
LAGS = (1, 3, 7)
OVERHEAD = (0, 32, 128)
DAY = timedelta(days=1)
STATUS = (
    "ended",
    "after_panel",
    "missing_day",
    "missing_branch",
    "not_observed",
    "not_live",
    "new_start",
    "same_start",
)
BINS = ("unchanged", "added_only", "removed_only", "both")
COUNTS = (
    *BINS,
    "same_size_replaced",
    "disjoint",
    "removed",
    "added",
    "old",
    "new",
    "readable",
    "price_changed",
    "price_comparable_notices",
    "price_changed_notices",
    "terms_changed",
    "same_window",
    "same_list_window",
    "term_only",
    "price_only_notices",
    "first_bytes",
    "repeat_bytes",
    "terms_bytes",
    "list_bytes",
    "multi",
    "multi_changed",
    "at_least_twelve",
    "twelve_changed",
    "delta_bytes",
    "patch_used",
    "large_full",
    "large_cached",
    "large_delta",
    *(f"adaptive_{v}" for v in OVERHEAD),
    *(f"adaptive_full_{v}" for v in OVERHEAD),
)


class Listing(NamedTuple):
    codes: frozenset
    units: dict
    size: int


class Capture(detail.Capture):
    @staticmethod
    def decode(raw):
        codes = frozenset(re.findall(r'"itemcode": "([0-9]+)"', raw))
        if not codes or len(re.findall(r'"itemcode":', raw)) != len(
            re.findall(r'"itemcode": "[0-9]+"', raw)
        ):
            return None
        prices = native.Capture.decode(raw)
        require(prices.keys() <= codes)
        size = len(json.dumps(sorted(codes), separators=(",", ":")).encode())
        return Listing(codes, prices, size)


class Panel(NamedTuple):
    branches: set
    offers: dict


def read(path, expected):
    capture = Capture()
    day, offers, audit = h.read(path, capture)
    require(
        audit["sha256"] == expected["sha256"] and day.isoformat() == expected["day"]
    )
    valid = {k: (v, capture[k]) for k, v in offers.items() if capture[k] is not None}
    panel = Panel({k[:2] for k in offers}, valid)
    return day, panel, len(offers) - len(valid)


def empty():
    return {
        "registered": 0,
        "status": Counter(dict.fromkeys(STATUS, 0)),
        **{s: Counter(dict.fromkeys(COUNTS, 0)) for s in ("same_start", "new_start")},
    }


def pair(c, before, after):
    a, x = before
    b, y = after
    old, new = x.codes, y.codes
    extra, removed = new - old, old - new
    common = x.units.keys() & y.units.keys()
    changes = sum(x.units[i] != y.units[i] for i in common)
    dates = (a.start, a.end) == (b.start, b.end)
    equal = new == old
    exact = dates and a.terms == b.terms and equal
    c[BINS[bool(extra) + 2 * bool(removed)]] += 1
    c["same_size_replaced"] += not equal and len(old) == len(new)
    c["disjoint"] += old.isdisjoint(new)
    c["old"] += len(old)
    c["new"] += len(new)
    c["removed"] += len(removed)
    c["added"] += len(extra)
    c["readable"] += len(common)
    c["price_changed"] += changes
    c["price_comparable_notices"] += bool(common)
    c["price_changed_notices"] += bool(changes)
    c["terms_changed"] += not exact
    c["same_window"] += dates
    c["same_list_window"] += dates and equal
    c["term_only"] += dates and equal and not exact
    c["price_only_notices"] += dates and equal and bool(changes)
    c["multi"] += len(old) > 1
    c["multi_changed"] += len(old) > 1 and not equal
    c["at_least_twelve"] += len(old) >= 12
    c["twelve_changed"] += len(old) >= 12 and not equal
    c["first_bytes"] += x.size
    c["repeat_bytes"] += y.size
    c["terms_bytes"] += 0 if exact else y.size
    c["list_bytes"] += 0 if equal else y.size
    # Exploratory follow-up. Charge one byte to distinguish a patch from a
    # full replacement, even when replacement wins. Never predict change.
    delta = 0
    if not equal:
        patch = json.dumps(
            [sorted(removed), sorted(extra)], separators=(",", ":")
        ).encode()
        drop, add = json.loads(patch)
        require((old - set(drop)) | set(add) == new)
        delta = min(y.size, len(patch)) + 1
        c["patch_used"] += len(patch) < y.size
    c["delta_bytes"] += delta
    if len(old) >= 12:
        c["large_full"] += y.size
        c["large_cached"] += 0 if equal else y.size
        c["large_delta"] += delta
    for overhead in OVERHEAD:
        prior_cheap = x.size <= overhead
        c[f"adaptive_full_{overhead}"] += (
            y.size if prior_cheap else overhead + (0 if equal else y.size)
        )
        c[f"adaptive_{overhead}"] += y.size if prior_cheap else overhead + delta


def register(c, key, initial, target, last, panel):
    first = initial[0]
    c["registered"] += 1
    if first.end <= target:
        state = "ended"
    elif target > last:
        state = "after_panel"
    elif panel is None:
        state = "missing_day"
    elif key[:2] not in panel.branches:
        state = "missing_branch"
    elif key not in panel.offers:
        state = "not_observed"
    else:
        current = panel.offers[key]
        next_offer = current[0]
        if not next_offer.start <= target < next_offer.end:
            state = "not_live"
        else:
            state = "same_start" if first.start == next_offer.start else "new_start"
            pair(c[state], initial, current)
    c["status"][state] += 1


def replay(panels):
    data = {k: {str(lag): empty() for lag in LAGS} for k in ("first", "daily")}
    seen = set()
    last = max(panels)
    for day, panel in sorted(panels.items()):
        for key, initial in panel.offers.items():
            if not initial[0].start <= day < initial[0].end:
                continue
            for lag in LAGS:
                target = day + DAY * lag
                for group in ("daily",) if key in seen else ("daily", "first"):
                    register(
                        data[group][str(lag)],
                        key,
                        initial,
                        target,
                        last,
                        panels.get(target),
                    )
            seen.add(key)
    return data


def analyze(seller, files):
    panels = {}
    undecoded = 0
    duplicate = empty()
    repeated_dates = []
    for v in h.VERSIONS:
        name = f"{seller}-{v}.csv"
        day, panel, dropped = read(h.FOLDER / name, files[name])
        undecoded += dropped
        if day in panels:
            repeated_dates.append(day.isoformat())
            for key, initial in panels[day].offers.items():
                if initial[0].start <= day < initial[0].end:
                    register(duplicate, key, initial, day, day, panel)
        panels[day] = panel
    return {
        "files": len(files),
        "dates": sorted(d.isoformat() for d in panels),
        "repeated_dates": repeated_dates,
        "bad_codes": undecoded,
        "same_day": duplicate,
        **replay(panels),
    }


def sources():
    return {
        p.name: digest(p)
        for p in [
            h.OUT,
            PLAN,
            *(Path(m.__file__) for m in (h, native, detail, h.a, h.a.h, h.a.c)),
        ]
    }


def gather():
    ref = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))["sellers"]
    return {
        "sources": sources(),
        "sellers": {s: analyze(s, ref[s]["files"]) for s in h.SELLERS},
    }


def combine(data, scope="first", lag=1):
    out = empty()
    for row in data["sellers"].values():
        group = row["same_day"] if scope == "same_day" else row[scope][str(lag)]
        out["registered"] += group["registered"]
        for k in ("status", "same_start", "new_start"):
            out[k].update(group[k])
    return out


def costs(result):
    c = result["same_start"]
    n = result["status"]["same_start"]
    return {
        str(b): {
            field: c[field + "_bytes"] + (0 if field == "repeat" else n * b)
            for field in ("repeat", "terms", "list", "delta")
        }
        | {"adaptive": c[f"adaptive_{b}"], "adaptive_full": c[f"adaptive_full_{b}"]}
        for b in OVERHEAD
    }


def validate_pair(c, n):
    require(set(c) == set(COUNTS))
    require(all(type(v) is int and v >= 0 for v in c.values()))
    require(sum(c[k] for k in BINS) == n)
    changed = n - c["unchanged"]
    require(
        c["new"] - c["added"]
        == c["old"] - c["removed"]
        >= c["readable"]
        >= c["price_changed"]
    )
    require(c["old"] >= n and c["new"] >= n)
    require(c["removed"] >= c["removed_only"] + c["both"])
    require(c["added"] >= c["added_only"] + c["both"])
    require(max(c["same_size_replaced"], c["disjoint"]) <= c["both"])
    require(changed <= c["terms_changed"] <= n)
    require(
        c["price_only_notices"]
        <= c["price_changed_notices"]
        <= min(c["price_changed"], c["price_comparable_notices"], n)
    )
    require(
        c["price_only_notices"]
        <= c["term_only"]
        <= c["same_list_window"]
        <= min(c["same_window"], c["unchanged"])
    )
    require(n - c["terms_changed"] == c["same_list_window"] - c["term_only"])
    require(c["twelve_changed"] <= c["multi_changed"] <= changed)
    require(c["twelve_changed"] <= c["at_least_twelve"] <= c["multi"] <= n)
    require(c["multi_changed"] <= c["multi"])
    require(c["patch_used"] <= changed)
    require(
        c["large_cached"] <= c["list_bytes"] <= c["terms_bytes"] <= c["repeat_bytes"]
    )
    require(c["large_delta"] <= c["delta_bytes"] <= c["list_bytes"] + changed)
    require(c["large_cached"] <= c["large_full"] <= c["repeat_bytes"])
    require(
        c["adaptive_0"] == c["delta_bytes"] and c["adaptive_full_0"] == c["list_bytes"]
    )


def validate_row(r):
    require(set(r) == {"registered", "status", "same_start", "new_start"})
    status = r["status"]
    require(
        set(status) == set(STATUS)
        and all(type(n) is int and n >= 0 for n in status.values())
    )
    require(type(r["registered"]) is int and sum(status.values()) == r["registered"])
    for k in ("new_start", "same_start"):
        validate_pair(r[k], status[k])


def check(data):
    require(data["sources"] == sources())
    require(data["sellers"].keys() == h.SELLERS.keys())
    base = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))["sellers"]
    for seller, table in data["sellers"].items():
        dates = Counter(x["day"] for x in base[seller]["files"].values())
        require(
            table["dates"] == sorted(dates) and table["files"] == sum(dates.values())
        )
        require(table["repeated_dates"] == sorted(k for k, v in dates.items() if v > 1))
        validate_row(table["same_day"])
        for k in ("first", "daily"):
            require(set(table[k]) == set(map(str, LAGS)))
            require(len({r["registered"] for r in table[k].values()}) == 1)
            for row in table[k].values():
                validate_row(row)
        for lag in map(str, LAGS):
            require(
                table["first"][lag]["registered"] <= table["daily"][lag]["registered"]
            )
    return data


def load():
    require(digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--replay", action="store_true", help="reproduce from all 28 local source files"
    )
    args = p.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    for scope in ("first", "daily"):
        r = combine(data, scope)
        n = r["status"]["same_start"]
        print(
            scope, n - r["same_start"]["unchanged"], "/", n, "rosters changed", costs(r)
        )


if __name__ == "__main__":
    main()
