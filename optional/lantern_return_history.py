"""Replay the daily PromoFull archive for agents returning after missed observations."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

from . import lantern_board_history as b

w = b.w
OUT = b.OUT.with_name("lantern-return-history.json")
PLAN = b.PLAN.with_name("lantern-return-history-plan.ko.md")
READ_PLAN = PLAN.with_name("lantern-return-history-read-plan.ko.md")
PIN = "fbdc1ace43e323e6ef84e2cb2cccf3e518b9c532562c2544bce78eb0089ee48b"
DAYS = (1, 2, 3, 7)
FIELDS = (
    "gross",
    "baseline_repeat",
    "new_repeat",
    "new",
    "new_on_prior_pid",
    "elapsed",
    "missing",
    "removed",
    "gone_after_one_observation",
    "live",
    "live_skus",
    "live_on_prior_pid",
    "live_on_baseline_pid",
    "latest_links",
    "latest_notices",
    "earlier_continuous",
    "live_restarted",
    "restarted_on_return",
    "uniform_max_100",
    "eligible",
    "eligible_on_baseline_pid",
    "eligible_latest_links",
    "eligible_latest_notices",
    "active_notices",
    "active_links",
    "recent_add_notices",
    "recent_add_links",
    "recent_change_notices",
    "recent_change_links",
    "tombstones",
)


def sources():
    return {
        p.name: w.digest(p)
        for p in (PLAN, READ_PLAN, b.OUT, Path(b.__file__), Path(b.e.__file__))
    }


class State(NamedTuple):
    day: date
    members: dict
    index: dict
    uniform: set
    multiple: set


def reduce_state(day, state):
    index, members, bodies = state
    uniform, seen, multiple = set(), set(), set()
    for pid, codes in members.items():
        if len(codes) <= 100:
            _, items, same = b.own(bodies[pid])
            require(items.keys() == codes)
            if same:
                uniform.add(pid)
        multiple.update(seen & codes)
        seen.update(codes)
    return State(day, members, index, uniform, multiple)


def additions(left, right):
    return {
        (pid, code)
        for pid, items in right.members.items()
        for code in items.difference(left.members.get(pid, ()))
    }


def present(state, key):
    pid, code = key
    return code in state.members.get(pid, ())


def reread(start, end, gained, changed, live):
    """Rebuild complete current state from distinct touched keys, then test a narrower feed."""
    index, members = start.index.copy(), start.members.copy()
    for pid in changed:
        if pid in end.index:
            index[pid] = end.index[pid]
            members[pid] = end.members[pid]
        else:
            index.pop(pid, None)
            members.pop(pid, None)
    require(index == end.index and members == end.members)
    added = gained & end.index.keys()
    updated = changed & end.index.keys()
    require(added <= updated)
    found = {
        (pid, code)
        for pid in added
        for code in end.members[pid].difference(start.members.get(pid, ()))
    }
    require(found == live)
    return {
        "active_notices": len(end.index),
        "active_links": sum(map(len, end.members.values())),
        "recent_add_notices": len(added),
        "recent_add_links": sum(len(end.members[k]) for k in added),
        "recent_change_notices": len(updated),
        "recent_change_links": sum(len(end.members[k]) for k in updated),
        "tombstones": len(changed - updated),
    }


def compare(history):
    """Track distinct entries inside a complete window. No claim of a first-ever sale."""
    start, end = history[0], history[-1]
    require(len(history) >= 2)
    counts = Counter()
    gained, changed = set(), set()
    first, revisited, edited = {}, set(), set()
    for i, (old, now) in enumerate(pairwise(history), 1):
        require((now.day - old.day).days == 1)
        latest = additions(old, now)
        gained.update(pid for pid, _ in latest)
        changed.update(b.e.delta(old.index, now.index))
        counts["gross"] += len(latest)
        for key in latest:
            if present(start, key):
                counts["baseline_repeat"] += 1
            elif key in first:
                counts["new_repeat"] += 1
                revisited.add(key)
            else:
                first[key] = i
                if key[0] in old.members:
                    edited.add(key)
    live = {key for key in first if present(end, key)}
    require(live == additions(start, end))
    for key in first.keys() - live:
        pid, _ = key
        sightings = [
            j for j in range(first[key], len(history) - 1) if present(history[j], key)
        ]
        counts["gone_after_one_observation"] += int(len(sightings) == 1)
        last = sightings[-1]
        prev, gone = history[last], history[last + 1]
        if prev.index[pid][1] <= gone.day.isoformat():
            counts["elapsed"] += 1
        elif pid not in gone.members:
            counts["missing"] += 1
        else:
            counts["removed"] += 1
    latest_pids = {pid for pid, _ in latest}
    notices = {key for key in live if key[0] in latest_pids}
    existing = {key for key in live if key[0] in start.members}
    compact = {key for key in live if key[0] in end.uniform}
    eligible = {key for key in compact if key[1] not in end.multiple}
    counts.update(
        new=len(first),
        new_on_prior_pid=len(edited),
        live=len(live),
        live_skus=len({code for _, code in live}),
        live_on_prior_pid=len(live & edited),
        live_on_baseline_pid=len(existing),
        latest_links=len(live & latest),
        latest_notices=len(notices),
        earlier_continuous=len(live - latest - revisited),
        live_restarted=len(live & revisited),
        restarted_on_return=len(live & latest & revisited),
        uniform_max_100=len(compact),
        eligible=len(eligible),
        eligible_on_baseline_pid=len(eligible & existing),
        eligible_latest_links=len(eligible & latest),
        eligible_latest_notices=len(eligible & notices),
    )
    counts.update(reread(start, end, gained, changed, live))
    return [counts[name] for name in FIELDS]


def intervals(calendar, gap):
    """Keep days with no branch data distinct from days with an empty campaign."""
    first, last = min(calendar), max(calendar)
    by_end, branches = {}, defaultdict(list)
    for t in range(gap, (last - first).days + 1):
        dates = [first + timedelta(days=i) for i in range(t - gap, t + 1)]
        sets = [calendar.get(day, {}) for day in dates]
        endpoints = sets[0].keys() & sets[-1].keys()
        complete = endpoints.intersection(*(s.keys() for s in sets[1:-1]))
        rows = []
        for branch in complete:
            row = compare([s[branch] for s in sets])
            rows.append(row)
            branches[branch].append(row)
        by_end[str(dates[-1])] = {
            "start_only": len(sets[0].keys() - sets[-1].keys()),
            "end_only": len(sets[-1].keys() - sets[0].keys()),
            "interrupted": len(endpoints - complete),
            "rows": sorted(rows),
        }
    return by_end, sorted(branch_signature(rows) for rows in branches.values())


def branch_signature(rows):
    live, latest = (
        sum(r[FIELDS.index(k)] for r in rows) for k in ("live", "latest_links")
    )
    return [len(rows), live, live - latest]


def archive(files, seller):
    chosen = {}
    for v in w.h.VERSIONS:
        name = f"{seller}-{v}.csv"
        require(w.digest(w.h.FOLDER / name) == files[name]["sha256"])
        chosen[files[name]["day"]] = name
    calendar = {}
    for stamp, name in sorted(chosen.items()):
        day, states = b.e.snapshot(w.h.FOLDER / name, files[name])
        require(stamp == str(day))
        calendar[day] = {k: reduce_state(day, s) for k, s in states.items()}
        del states
    return calendar


def gather():
    manifest = w.h.verify(json.loads(w.h.OUT.read_bytes(), object_pairs_hook=unique))[
        "sellers"
    ]
    sellers = {}
    for seller in w.h.SELLERS:
        calendar = archive(manifest[seller]["files"], seller)
        sellers[seller] = {}
        for gap in DAYS:
            windows, branches = intervals(calendar, gap)
            sellers[seller][str(gap)] = {"windows": windows, "branches": branches}
        del calendar
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "row": list(FIELDS),
        "branch": ["windows", "live", "missed_latest_links"],
        "sellers": sellers,
        "summary": summaries(sellers),
    }


def verify_row(row, gap):
    require(len(row) == len(FIELDS) and all(type(x) is int and x >= 0 for x in row))
    r = dict(zip(FIELDS, row, strict=True))
    gone = r["elapsed"] + r["missing"] + r["removed"]
    live = r["live"]
    require(r["gross"] == r["baseline_repeat"] + r["new_repeat"] + r["new"])
    require(r["new"] == gone + live and r["gone_after_one_observation"] <= gone)
    require(
        r["live_on_prior_pid"] <= r["new_on_prior_pid"] <= r["live_on_prior_pid"] + gone
    )
    require(
        r["live_on_baseline_pid"] <= live and r["eligible"] <= r["live_skus"] <= live
    )
    require(r["latest_links"] <= r["latest_notices"] <= live)
    require(r["restarted_on_return"] <= r["live_restarted"] <= r["new_repeat"])
    require(r["restarted_on_return"] <= r["latest_links"])
    require(
        live
        == r["earlier_continuous"]
        + r["latest_links"]
        + r["live_restarted"]
        - r["restarted_on_return"]
    )
    require(
        r["eligible_latest_links"]
        <= r["eligible_latest_notices"]
        <= r["eligible"]
        <= r["uniform_max_100"]
        <= live
    )
    for k in ("latest_links", "latest_notices", "on_baseline_pid"):
        subset = r["eligible_" + k]
        total = r["live_on_baseline_pid"] if k == "on_baseline_pid" else r[k]
        require(0 <= total - subset <= live - r["eligible"])
    require(
        live <= r["recent_add_links"] <= r["recent_change_links"] <= r["active_links"]
    )
    require(
        r["recent_add_notices"] <= r["recent_change_notices"] <= r["active_notices"]
    )
    for key in ("active", "recent_add", "recent_change"):
        require(r[key + "_notices"] <= r[key + "_links"])
    if gap < 3:
        require(r["new_repeat"] == 0 and gone == r["gone_after_one_observation"])
    if gap == 1:
        require(r["latest_links"] == r["gross"] == live)
        require(r["live_on_prior_pid"] == r["live_on_baseline_pid"])
    return r


def totals(rows):
    total = Counter(dict.fromkeys(FIELDS, 0))
    for row in rows:
        total.update(dict(zip(FIELDS, row, strict=True)))
    return {
        "windows": len(rows),
        "missed_windows": sum(
            row[FIELDS.index("live")] > row[FIELDS.index("latest_links")]
            for row in rows
        ),
        **total,
    }


def summarize(groups, gap):
    days = defaultdict(list)
    for group in groups:
        for stamp, record in group["windows"].items():
            days[stamp].extend(record["rows"])
    ordered = [days[k] for k in sorted(days)]
    return {
        "all": totals([r for rows in ordered for r in rows]),
        "nonoverlapping": totals([r for rows in ordered[::gap] for r in rows]),
        "final_day": totals(ordered[-1]),
    }


def summaries(sellers):
    return {
        str(gap): summarize([s[str(gap)] for s in sellers.values()], gap)
        for gap in DAYS
    }


def daily_signature(stats):
    return [
        stats[k]
        for k in (
            "new",
            "new_on_prior_pid",
            "live_skus",
            "uniform_max_100",
            "eligible",
            "eligible_on_baseline_pid",
            "recent_change_notices",
            "tombstones",
        )
    ]


def board_signature(row):
    stats = b.summarize([row])
    actions = stats["actions"]
    limited = stats["limited"]["100"]
    return [
        actions["first"]["added"] + actions["revise"]["added"],
        actions["revise"]["added"],
        row[1],
        limited["uniform_added"],
        limited["uniform_single_active_added"],
        sum(
            single * n
            for action, _, size, _, _, same, single, n in row[-1]
            if action == "revise" and same and size <= 100
        ),
        actions["first"]["notices"] + actions["revise"]["notices"],
        actions["elapsed"]["notices"] + actions["missing"]["notices"],
    ]


def check(data):
    prior = b.load()
    require(data["sources"] == sources() and data["license"] == prior["license"])
    require(
        data["row"] == list(FIELDS)
        and data["branch"] == ["windows", "live", "missed_latest_links"]
    )
    sellers = data["sellers"]
    require(sellers.keys() == prior["sellers"].keys())
    for seller, groups in sellers.items():
        require(groups.keys() == set(map(str, DAYS)))
        previous = prior["sellers"][seller]["windows"]
        for d, group in groups.items():
            gap = int(d)
            windows, branches = group["windows"], group["branches"]
            if gap == 1:
                require(
                    {day for day, window in windows.items() if window["rows"]}
                    == set(previous)
                )
            rows = []
            for day, record in windows.items():
                values = record["rows"]
                require(values == sorted(values))
                for key in ("start_only", "end_only", "interrupted"):
                    require(type(record[key]) is int and record[key] >= 0)
                stats = [verify_row(r, gap) for r in values]
                if gap == 1:
                    require(record["interrupted"] == 0)
                    require(
                        sorted(map(daily_signature, stats))
                        == sorted(map(board_signature, previous.get(day, [])))
                    )
                rows.extend(values)
            require(branches == sorted(branches))
            require(
                all(
                    0 < n <= len(windows) and 0 <= missed <= live
                    for n, live, missed in branches
                )
            )
            require(list(map(sum, zip(*branches))) == branch_signature(rows))
    require(data["summary"] == summaries(sellers))
    return data


def load():
    require(w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    for d, group in data["summary"].items():
        row = group["all"]
        print(
            d,
            "day gap,",
            row["windows"],
            "complete windows,",
            row["new"],
            "new,",
            row["live"],
            "live,",
            row["latest_links"],
            "from latest additions",
        )


if __name__ == "__main__":
    main()
