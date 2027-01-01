"""Local replay of overlapping promotion calendars. No network or customer data."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path

from . import agenda_history as agenda
from . import shift_history as archive

OUT = archive.OUT.with_name("lantern-chime-history.json")
PLAN = archive.PLAN.with_name("lantern-chime-history-plan.ko.md")
VERSIONS = (*range(675, 690), 695, 696)
EARLIER = (675, 681, 682, 689, 695, 696)
EPOCH = date(1900, 1, 1)
PIN = "44f60ac43d35f3fb402ff364255f0fda58c4549c4e564995b4473fd514ce8336"


def require(condition):
    if not condition:
        raise ValueError("Invalid retail revision evidence")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Capture(dict):
    def add(self, row):
        key = (row["chainid"], row["storeid"], row["promotionid"])
        if key not in self:
            try:
                self[key] = {
                    k: v
                    for k, (v, src) in agenda.unit_prices(row).items()
                    if src == "item"
                }
            except json.JSONDecodeError:
                self[key] = {}


def page(path):
    require(0 < path.stat().st_size <= 96_000_000)
    units = Capture()
    day, offers, record = archive.read(path, units)
    if path.name in agenda.promos.SHA:
        require(record["sha256"] == agenda.promos.SHA[path.name])
    return record, day, offers, units


def num(d):
    return (d - EPOCH).days


def reconstruct(folder):
    manifest = []
    pages = []
    for v in VERSIONS:
        f = folder / f"citymarketshops-{v}.csv"
        rec, d, offers, units = page(f)
        day = num(d)
        stores = {k[:2] for k in offers}
        manifest.append(
            [
                v,
                rec["day"],
                rec["sha256"],
                rec["bytes"],
                sum(rec["days"].values()),
                len(offers),
                len(stores),
            ]
        )
        pages.append((day, stores, offers, units))
    # Compare the same set of eligible offers with older calendars as well.
    groups = {}
    for name, versions in (("dense", VERSIONS), ("sparse", EARLIER)):
        indices = [VERSIONS.index(v) for v in versions]
        events = {}
        watches = {}
        for i in indices:
            day, _, offers, units = pages[i]
            for k, o in offers.items():
                if day >= num(o.start):
                    continue
                events.setdefault(k, (i, o))
                for sku, price in units[k].items():
                    watches.setdefault((k, sku), (i, o, price))
        edits = Counter()
        byday = Counter()
        for k, (i, initial) in events.items():
            prev = initial
            a = b = back = body = missing = 0
            for n in indices:
                if n <= i:
                    continue
                day, _, offers, _ = pages[n]
                x = offers.get(k)
                if not x:
                    missing += 1
                    continue
                if prev.start != x.start:
                    a += 1
                    if min(num(prev.start), num(x.start)) > day:
                        b += 1
                    if num(x.start) < day:
                        back += 1
                    body += int(prev.terms == x.terms)
                prev = x
                if num(x.start) <= day:
                    break
            edits[a, b, back, body, missing] += 1
            byday[str(initial.start)] += 1
        patterns = Counter()
        for (k, sku), (i, orig, price) in watches.items():
            trace = []
            for day, stores, offers, units in pages[i:]:
                if k[:2] not in stores:
                    trace.append((-1, 0, 0))
                elif k not in offers:
                    trace.append((0, 0, 0))
                elif units[k].get(sku) != price:
                    trace.append((-2, 0, 0))
                else:
                    x = offers[k]
                    trace.append((num(x.start), num(x.end), int(x.terms == orig.terms)))
            patterns[(i, tuple(trace))] += 1
        groups[name] = {
            "events": len(events),
            "starts": byday,
            "unique_products": len({sku for _, sku in watches}),
            "edits": [[*m, n] for m, n in sorted(edits.items())],
            "patterns": [
                [i, list(map(list, r)), n] for (i, r), n in sorted(patterns.items())
            ],
        }
    return {"files": manifest, "groups": groups, "plan": digest(PLAN)}


MODES = (
    "initial",
    "latest",
    "eager",
    "discard",
    "pause",
    "pause_lag",
    "pause_half",
    "paused_at_source",
    "sparse",
    "delay1",
    "delay2",
    "delay4",
    "defer4",
    "branch",
    "id",
    "delay2branch",
    "delay2id",
    "id_lag",
    "id_half",
)


def active(day, view):
    start, end, _ = view
    return 0 < start <= day < end


def play(days, views, versions, mode):
    """The initial forecasts are known before a read. No start trigger."""
    require(mode in MODES)
    due = views[0][0]
    checks = []
    prior = due
    held = False
    anchor = None
    pause = mode in ("pause", "pause_lag", "pause_half", "paused_at_source")
    for i, day in enumerate(days[1:], 1):
        if mode == "sparse" and versions[i] not in EARLIER:
            continue
        if mode == "paused_at_source" and versions[i] not in EARLIER:
            continue
        value = views[i]
        if mode in ("pause_lag", "id_lag"):
            if days[i] == days[i - 1]:
                continue
            value = views[i - 1]
        if mode in ("pause_half", "id_half") and i % 2:
            value = None
        if value is not None and mode in ("latest", "eager", "discard"):
            when = value[0]
            if when > 0 and when != prior:
                due = day if mode == "eager" else when
                prior = when
            if when <= 0 and mode == "discard":
                break
        if pause and value is not None:
            if value[0] > 0:
                held = False
                due = value[0]
            else:
                held = True
        if mode in ("branch", "delay2branch"):
            held = value[0] == -1
        if mode in ("id", "id_half", "id_lag", "delay2id") and value is not None:
            held = value[0] in (-1, 0)
        if day < due:
            continue
        if anchor is None:
            anchor = day
        if mode.startswith("delay") and day < anchor + int(mode[5]):
            continue
        if mode == "defer4" and checks and day < anchor + 4:
            continue
        if held:
            continue
        checks.append(i)
        if active(day, views[i]):
            return checks, i
        if len(checks) == 2:
            break
    return checks, None


def analyze(days, rows):
    result = Counter()
    totals = {m: Counter() for m in MODES}
    for index, trace, n in rows:
        require(len(days) == len(trace) + index and type(n) is int and n > 0)
        span = days[index:]
        ver = VERSIONS[index:]
        require(trace[0][0] > span[0])
        for start, end, exact in trace:
            require(
                start in (-2, -1, 0)
                and end == exact == 0
                or 0 < start < end
                and exact in (0, 1)
            )
        due = trace[0][0]
        result["enrolled"] += n
        on = next(i for i, d in enumerate(span) if d >= due)
        pre = trace[on - 1][0] <= 0
        result["missing_before"] += pre * n
        seen = [
            i for i, (d, r) in enumerate(zip(span, trace, strict=True)) if active(d, r)
        ]
        if seen:
            result["available"] += n
            result["returned"] += pre * n
            result["before_due"] += int(span[seen[0]] < due) * n
            result["first_after"] += int(span[seen[0]] > due) * n
        if active(span[on], trace[on]):
            result["on_due"] += n
            result["on_due_after_gap"] += pre * n
            result["on_due_original_start"] += n * (trace[on][0] == due)
            result["on_due_all_terms"] += n * (trace[on] == trace[0])
        else:
            result[
                "on_due_missing_"
                + str(trace[on][0] if trace[on][0] <= 0 else "inactive")
            ] += n
        result["future_edits"] += n * sum(
            1 for i, r in enumerate(trace[1:], 1) if r[0] > span[i] and r[0] != due
        )
        result["retroactive"] += n * any(0 < r[0] < due for r in trace[1:])
        orig = play(span, trace, ver, "initial")[1]
        for mode, score in totals.items():
            checks, hit = play(span, trace, ver, mode)
            score["reads"] += len(checks) * n
            score["found"] += n * (hit is not None)
            score["first"] += n * int(bool(seen) and hit == seen[0])
            score["day"] += n * int(hit is not None and span[hit] == due)
            score["lost"] += n * int(orig is not None and hit is None)
            score["gained"] += n * int(orig is None and hit is not None)
            score["terms"] += n * int(hit is not None and trace[hit] == trace[0])
    return {"counts": result, "policies": totals}


def evaluate(data):
    require(data["plan"] == digest(PLAN))
    require([r[0] for r in data["files"]] == list(VERSIONS))
    days = [num(date.fromisoformat(x[1])) for x in data["files"]]
    require(days == sorted(days))
    results = {}
    for name, g in data["groups"].items():
        require(
            sum(v[-1] for v in g["edits"]) == g["events"] == sum(g["starts"].values())
        )
        results[name] = analyze(days, g["patterns"])
    return results


def package(raw):
    return raw | {"metrics": evaluate(raw)}


def canonical(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify(path=OUT):
    require(digest(path) == PIN)
    data = json.loads(path.read_bytes())
    require(canonical(data) == path.read_bytes())
    expected = data.pop("metrics")
    require(expected == evaluate(data))
    return data | {"metrics": expected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    verified = verify()
    if args.replay:
        require(canonical(package(reconstruct(args.replay))) == canonical(verified))
    print(
        "Chime merchant archive verified",
        verified["metrics"]["dense"]["counts"]["enrolled"],
    )
