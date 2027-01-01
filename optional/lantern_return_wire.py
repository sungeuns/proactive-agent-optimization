"""Measure local JSON index responses for returning agents. Persist only counts."""

import argparse
import gzip
import json
import zlib
from collections import defaultdict
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_return_history as r

OUT = r.OUT.with_name("lantern-return-wire.json")
PLAN = r.PLAN.with_name("lantern-return-wire-plan.ko.md")
PIN = "365894857c7c943f72e5b4dc29fb737e059c8e66702a234e8528eef999b73fa8"
MODES = ("full", "notices", "links")
COSTS = (0, 300, 1000)
FIELDS = (
    "active_notices",
    "recent_change_notices",
    "tombstones",
    *(mode + "_" + codec for mode in MODES for codec in ("raw", "gzip")),
)


def sources():
    return {p.name: r.w.digest(p) for p in (r.OUT, Path(r.__file__), PLAN)}


def remap(calendar):
    """Separate stable per-branch dictionaries. No ordinal is written out."""
    ids = defaultdict(lambda: ({}, {}))
    result = {}
    for day, states in sorted(calendar.items()):
        result[day] = {}
        for branch, state in states.items():
            notices, codes = ids[branch]
            for pid in sorted(state.index.keys() - notices.keys()):
                notices[pid] = len(notices) + 1
            for code in sorted(set().union(*state.members.values()) - codes.keys()):
                codes[code] = len(codes) + 1
            result[day][branch] = {
                notices[k]: (header, {codes[c] for c in state.members[k]})
                for k, header in state.index.items()
            }
    return result


def packet(mode, old, now, changed):
    rows = []
    for key in sorted(now if mode == "full" else changed):
        if key not in now:
            rows.append([key])
            continue
        header, members = now[key]
        if mode == "links":
            prior = old[key][1] if key in old else set()
            rows.append([key, header, sorted(members - prior), sorted(prior - members)])
        else:
            rows.append([key, header, sorted(members)])
    return rows


def apply(mode, old, compressed):
    state = {} if mode == "full" else old.copy()
    for row in json.loads(gzip.decompress(compressed)):
        key = row[0]
        if len(row) == 1:
            state.pop(key, None)
        elif mode == "links":
            _, header, added, removed = row
            prior = state[key][1] if key in state else set()
            require(set(removed) <= prior and prior.isdisjoint(added))
            state[key] = header, (prior - set(removed)) | set(added)
        else:
            _, header, members = row
            state[key] = header, set(members)
    return state


def measure(states):
    old, now = states[0], states[-1]
    changed = set()
    for left, right in pairwise(states):
        changed.update(r.b.e.delta(left, right))
    row = [len(now), len(changed & now.keys()), len(changed - now.keys())]
    for mode in MODES:
        raw = r.b.e.compact(packet(mode, old, now, changed))
        compressed = gzip.compress(raw, compresslevel=6, mtime=0)
        require(apply(mode, old, compressed) == now)
        row.extend([len(raw), len(compressed)])
    return row


def windows(calendar, gap):
    first, last = min(calendar), max(calendar)
    result = {}
    for i in range(gap, (last - first).days + 1):
        end = first + timedelta(days=i)
        daily = [calendar.get(end - timedelta(days=j), {}) for j in range(gap, -1, -1)]
        complete = set(daily[0]).intersection(*daily[1:])
        result[str(end)] = sorted(measure([d[k] for d in daily]) for k in complete)
    return result


def summarize(rows):
    return {
        "windows": len(rows),
        "bytes": dict(
            zip(FIELDS[3:], map(sum, zip(*(x[3:] for x in rows))), strict=True)
        ),
        "tenfold_windows": {
            str(cost): {
                mode: sum(row[4] + cost >= 10 * (row[index] + cost) for row in rows)
                for mode, index in (("notices", 6), ("links", 8))
            }
            for cost in COSTS
        },
    }


def combined(sellers):
    return {
        str(d): summarize(
            [row for s in sellers.values() for day in s[str(d)].values() for row in day]
        )
        for d in r.DAYS
    }


def gather(calendars=None):
    manifest = r.w.h.verify(
        json.loads(r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    sellers = {}
    for seller in r.w.h.SELLERS:
        src = (
            r.archive(manifest[seller]["files"], seller)
            if calendars is None
            else calendars[seller]
        )
        calendar = remap(src)
        sellers[seller] = {str(d): windows(calendar, d) for d in r.DAYS}
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "fields": list(FIELDS),
        "sellers": sellers,
        "summary": combined(sellers),
    }


def check(data):
    base = r.load()
    require(data["sources"] == sources() and data["license"] == base["license"])
    require(data["fields"] == list(FIELDS))
    sellers = data["sellers"]
    require(sellers.keys() == base["sellers"].keys())
    for seller, groups in sellers.items():
        ref = base["sellers"][seller]
        require(groups.keys() == ref.keys())
        for day_count, days in groups.items():
            prior = ref[day_count]["windows"]
            require(days.keys() == prior.keys())
            for day, rows in days.items():
                require(rows == sorted(rows))
                for row in rows:
                    require(
                        len(row) == len(FIELDS)
                        and all(type(x) is int and x >= 0 for x in row)
                    )
                    require(all(row[3:]))
                expected = sorted(
                    [row[r.FIELDS.index(k)] for k in FIELDS[:3]]
                    for row in prior[day]["rows"]
                )
                require([row[:3] for row in rows] == expected)
    require(data["summary"] == combined(sellers))
    return data


def load():
    require(r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(
            zlib.ZLIB_RUNTIME_VERSION == data["zlib"],
            "Replay needs zlib " + data["zlib"],
        )
        require(check(gather()) == data)
    for gap, result in data["summary"].items():
        print(
            gap,
            "days,",
            result["windows"],
            "responses, gzip bytes",
            *(result["bytes"][mode + "_gzip"] for mode in MODES),
        )


if __name__ == "__main__":
    main()
