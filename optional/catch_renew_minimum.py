"""Endpoint equivalence, counter aliasing, and the cost of skipping episodes."""

import argparse
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal

from . import catch_renew_notice as n

e = n.ext
sha, check, encode = n.sha, n.check, n.encode
OUT = n.OUT.with_name("catch-renew-minimum.json")
PLAN = e.PLAN.with_name("catch-renew-minimum-plan.ko.md")
PIN = "75f3e9d8e999c32dd4b11f52282270ae80e5d8e6f32a40bfe28c926de556b836"
RESULT = "5e89a76ef60b1c6c10fb6235f12a79a273a08ce53e843e7c3d2f710605c8cd98"
GAPS = (4, 7, 10, 14)
SAMPLES = ("coles34", "coles22", "wool6", "wool22")
TARGETS = ("same", "different", "first", "multiple")
CLASSES = TARGETS + ("ongoing_same", "ongoing_changed", "weak", "normal")
ARMS = (
    "all",
    "drop",
    "change",
    "updated",
    "previous",
    "low",
    "changed_at",
    "amount",
    "date",
    "full",
    "age4",
    "trained",
    "raw1",
    "raw2",
    "raw3",
    "safe1",
    "safe2",
    "safe3",
)
VALID = re.compile(rb'"priceValidUntil"\s*:')


def inputs():
    n.verify()
    early = json.loads(n.OUT.read_bytes())["groups"]["supplement"]["files"]
    archive, _ = e.read()
    files = archive["files"]
    return {
        "coles34": (n.ARCHIVE, early, 0),
        "coles22": (e.DATA, files[28:], 0),
        "wool6": (e.DATA, files[:6], 0),
        "wool22": (e.DATA, files[6:28], 1002),
    }


def panel(directory, record, store, coles):
    from compression import zstd

    raw = (directory / record["file"]).read_bytes()
    check(sha(raw) == record["sha256"])
    bound = 48 * 1024 * 1024
    text = zstd.ZstdDecompressor().decompress(raw, max_length=bound)
    check(len(text) < bound)
    lines = text.split(b"\n")[:-1]
    seen = set()
    data = {}
    for line in lines:
        row = json.loads(line, parse_float=Decimal) if coles else json.loads(line)
        if row["store"] != store:
            continue
        if coles:
            item, size = row.get("id"), row.get("size")
            if (
                type(item) is not int
                or item <= 0
                or not isinstance(size, str)
                or not size.strip()
            ):
                continue
            key = (item, size)
            tag, value = e.classify_coles(row)
            stamp = row.get("lastUpdated")
        else:
            key = row["productId"]
            tag = e.classify(row)
            value = (
                row["price"]
                if tag == "discount"
                else -row["price"]
                if tag == "normal"
                else 0
            )
            stamp = row.get("timestamp")
        if key in seen:
            data.pop(key, None)
            continue
        seen.add(key)
        if value and tag in ("discount", "normal"):
            data[key] = (value, stamp)
    check(len(data) == record["used"])
    return data, len(lines), len(VALID.findall(b"\n".join(lines)))


def stream(path):
    # The count increments at the observed return to a discount, not per day.
    # Initializing at zero is WLOG for differences of the two public residues.
    regular = -1
    transitions = opportunities = 0
    first = None
    for i, v in enumerate(path):
        if v < 0:
            regular = i
            first = None
        elif i and path[i - 1] < 0:
            transitions += 1
        if v > 0 and regular >= 0 and v < -path[regular] and first is None:
            first = i
            opportunities += 1
    now = path[-1]
    good = now > 0 and regular >= 0 and now < -path[regular]
    if now < 0:
        label = "normal"
    elif regular < 0:
        label = "ongoing_same" if now == path[0] else "ongoing_changed"
    elif not good:
        label = "weak"
    elif path[0] < 0:
        label = "first" if transitions == 1 else "multiple"
    else:
        label = "same" if now == path[0] else "different"
    return (
        label,
        transitions,
        regular,
        opportunities,
        int(good and first >= len(path) - 2),
    )


def equivalent(path, prior):
    # Encode only order, equality and sign to coalesce many common histories.
    distinct = sorted(set(map(abs, path)) | {prior})
    ranks = {x: i + 1 for i, x in enumerate(distinct)}
    return tuple(ranks[v] if v > 0 else -ranks[-v] for v in path), ranks[
        prior
    ] if prior else 0


def windows(panels, weekdays, gap):
    counts = Counter(dict.fromkeys(("enrolled", "unknown", "complete", "censored"), 0))
    paths = Counter()
    collisions = Counter()
    recurrent = set()
    extended = set()
    for key in set().union(*(x.keys() for x in panels)):
        values = []
        stamps = []
        for panel in panels:
            price, stamp = panel.get(key, (0, None))
            values.append(price)
            stamps.append(stamp)
        prior = 0
        prior_at = -1
        cells = {}
        for i, v in enumerate(values):
            if not v:
                prior = 0
                prior_at = -1
                continue
            end = i + gap
            if end >= len(values):
                counts["censored"] += 1
                continue
            counts["enrolled"] += 1
            part = values[i : end + 1]
            if not all(part):
                counts["unknown"] += 1
            else:
                counts["complete"] += 1
                updated = (
                    stamps[i] is not None
                    and stamps[end] is not None
                    and stamps[i] != stamps[end]
                )
                if part[-1] < 0:
                    # Preserve inner opportunities even when nothing remains for sale.
                    updated = False
                path, amount = equivalent(part, prior)
                paths[
                    weekdays[i],
                    path,
                    (amount, min(15, end - prior_at) if prior_at >= 0 else 0),
                    updated,
                ] += 1
                if v > 0 and part[-1] == v:
                    normals = [-x for x in part if x < 0]
                    if not normals or v < normals[-1]:
                        group = cells.setdefault((weekdays[i], v), [0, 0])
                        group[bool(normals)] += 1
                        (recurrent if normals else extended).add(key)
            if v < 0:
                prior = -v
                prior_at = i
        for pair in cells.values():
            if min(pair):
                collisions["cells"] += 1
                collisions["errors"] += min(pair)
    counts.update(
        {
            "same_items": len(recurrent),
            "continuous_items": len(extended),
            "both_items": len(recurrent & extended),
            "collision_cells": collisions["cells"],
            "collision_errors": collisions["errors"],
        }
    )
    return dict(counts), paths


def local(path, visits):
    regular = max(-path[0], 0)
    for t in visits:
        if path[t] < 0:
            regular = -path[t]
    return 0 < path[-1] < regular


def fit(paths, gap):
    scores = [[0] * (gap - 1) for _ in range(7)]
    for (wd, path, _, _), qty in paths.items():
        if path[-1] < 0:
            continue
        sign = 1 if stream(path)[0] in TARGETS else -1
        for t in range(1, gap):
            if local(path, (t,)):
                scores[wd][t - 1] += sign * qty
    return [row.index(max(row)) + 1 for row in scores]


def decisions(path, prior, updated, slot, detail):
    _, count, regular, _, _ = detail
    value, before_age = prior
    d = len(path) - 1
    v = path[-1]
    if v < 0:
        return set()
    previous = -path[regular] if regular >= 0 else value
    gate = v < previous
    age = (min(15, d - regular) if regular >= 0 else before_age) if gate else 0
    flags = {
        "all": True,
        "drop": v < abs(path[0]),
        "change": path[0] < 0 or v != path[0],
        "updated": updated,
        "previous": v < abs(path[-2]),
        "low": v < min(map(abs, path[:-1])),
        "changed_at": any(abs(x) != v for x in path[:-1]),
        "amount": gate,
        "date": regular >= 0,
        "full": regular >= 0 and gate,
        "age4": 0 < age <= d,
        "trained": local(path, (slot,)),
    }
    for bits in (1, 2, 3):
        moved = path[0] < 0 or count % (1 << bits) != 0
        flags["raw" + str(bits)] = moved
        flags["safe" + str(bits)] = moved and gate
    return {k for k, v in flags.items() if v}


def score(paths, gap, slots, counts):
    calendars = {
        str(k): tuple(j * gap // k for j in range(1, k)) for k in range(1, gap + 1)
    }
    cases = dict.fromkeys(CLASSES, 0)
    columns = {k: dict.fromkeys(CLASSES, 0) for k in (*ARMS, *calendars)}
    events = timely = 0
    for (wd, path, prior, updated), qty in paths.items():
        info = stream(path)
        label = info[0]
        cases[label] += qty
        events += info[3] * qty
        timely += info[4] * qty
        if path[-1] < 0:
            continue
        for arm in decisions(path, prior, updated, slots[wd], info):
            columns[arm][label] += qty
        for arm, schedule in calendars.items():
            if local(path, schedule):
                columns[arm][label] += qty
    for row in columns.values():
        row["hit"] = sum(row[name] for name in TARGETS)
        row["outside"] = sum(row[name] for name in CLASSES if name not in TARGETS)
    target = sum(cases[name] for name in TARGETS)
    return {
        "counts": counts,
        "cases": cases,
        "events": events,
        "target": target,
        "timely": timely,
        "arms": columns,
    }


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "training": n.DATA["supplement"][2],
        "external": e.INPUT_SHA,
        "notice": n.RESULT,
    }


def replay():
    check(sources()["plan"] == PIN)
    groups = {}
    slots = {}
    for name, (directory, files, store) in inputs().items():
        entries = [panel(directory, f, store, name.startswith("coles")) for f in files]
        days = [date.fromisoformat(f["day"]) for f in files]
        panels = [v[0] for v in entries]
        audit = {
            "lines": sum(v[1] for v in entries),
            "priceValidUntil": sum(v[2] for v in entries),
            "plates": len(days),
            "used": sum(map(len, panels)),
            "dated": sum(
                stamp is not None for panel_ in panels for _, stamp in panel_.values()
            ),
        }
        checks = {}
        for gap in GAPS:
            if gap >= len(days):
                continue
            counts, paths = windows(panels, [d.weekday() for d in days], gap)
            if name == "coles34":
                slots[str(gap)] = fit(paths, gap)
            checks[str(gap)] = score(paths, gap, slots[str(gap)], counts)
        groups[name] = {"source": audit, "gaps": checks}
    return validate({"sources": sources(), "slots": slots, "samples": groups})


def publish_age(streamed):
    """SKU stream as signed units. A missing plate resets continuity."""
    price = 0
    age = 0
    for unit in streamed:
        check(type(unit) is int)
        if unit <= 0:
            price, age = -unit, 0
        elif price:
            age = min(15, age + 1)
    return age if age and unit < price else 0


def confirms_age(age, elapsed):
    check(type(age) is int and 0 <= age <= 15)
    check(type(elapsed) is int and 1 <= elapsed <= 14)
    return 0 < age <= elapsed


def cheapest(trial, gap, exact=True):
    """An ex-post descriptive frontier, never used to schedule paid visits."""
    for k in range(1, gap + 1):
        row = trial["arms"][str(k)]
        if exact:
            if row["hit"] == trial["target"] and not row["outside"]:
                return k
        elif (
            row["hit"] * 100 >= 99 * trial["target"]
            and row["hit"] >= 99 * row["outside"]
        ):
            return k
    return None


def validate(doc):
    check(doc["sources"] == sources() and doc["sources"]["plan"] == PIN)
    check(set(doc["samples"]) == set(SAMPLES))
    check(set(doc["slots"]) == set(map(str, GAPS)))
    for gap, offsets in doc["slots"].items():
        check(
            len(offsets) == 7
            and all(type(t) is int and 1 <= t < int(gap) for t in offsets)
        )
    for name, (_, files, _) in inputs().items():
        section = doc["samples"][name]
        audit = section["source"]
        check(audit["used"] == sum(f["used"] for f in files))
        check(audit["lines"] >= audit["used"] >= audit["dated"] >= 0)
        check(audit["plates"] == len(files) and audit["priceValidUntil"] == 0)
        check(set(section["gaps"]) == {str(g) for g in GAPS if g < len(files)})
        for key, trial in section["gaps"].items():
            gap = int(key)
            counts, cases, arms = trial["counts"], trial["cases"], trial["arms"]
            check(set(cases) == set(CLASSES))
            check(
                all(
                    type(n) is int and n >= 0
                    for n in (*counts.values(), *cases.values())
                )
            )
            check(counts["censored"] == sum(f["used"] for f in files[-gap:]))
            check(counts["enrolled"] + counts["censored"] == audit["used"])
            check(counts["unknown"] + counts["complete"] == counts["enrolled"])
            check(counts["complete"] == sum(cases.values()))
            check(counts["both_items"] <= counts["same_items"] <= cases["same"])
            check(
                counts["both_items"]
                <= counts["continuous_items"]
                <= cases["ongoing_same"]
            )
            check(
                counts["collision_cells"]
                <= counts["collision_errors"]
                <= min(cases["same"], cases["ongoing_same"])
            )
            target = trial["target"]
            check(target == sum(cases[k] for k in TARGETS))
            check(
                0
                <= trial["timely"]
                <= target
                <= trial["events"]
                <= ((gap + 1) // 2) * counts["complete"]
            )
            check(set(arms) == set(ARMS) | {str(i) for i in range(1, gap + 1)})
            for row in arms.values():
                check(set(row) == set(CLASSES) | {"hit", "outside"})
                check(
                    all(
                        type(row[k]) is int and 0 <= row[k] <= cases[k] for k in CLASSES
                    )
                )
                check(row["normal"] == 0)
                check(row["hit"] == sum(row[k] for k in TARGETS))
                check(
                    row["outside"] == sum(row[k] for k in CLASSES if k not in TARGETS)
                )
            perfect = arms["full"]
            check(perfect["hit"] == target and perfect["outside"] == 0)
            check(perfect == arms["age4"] == arms[str(gap)] == arms["safe3"])
            check(
                arms["all"]["hit"] == target
                and arms["all"]["outside"]
                == counts["complete"] - target - cases["normal"]
            )
            check(arms["date"]["outside"] == cases["weak"])
            check(
                arms["drop"]["same"]
                == arms["change"]["same"]
                == arms["low"]["same"]
                == 0
            )
            check(arms["safe1"]["hit"] <= arms["safe2"]["hit"] <= arms["safe3"]["hit"])
            for i in (1, 2, 3):
                safe, raw = arms[f"safe{i}"], arms[f"raw{i}"]
                check(safe["outside"] == 0 and raw["outside"] == raw["weak"])
                check(safe["hit"] == raw["hit"] and safe["first"] == cases["first"])
    return doc


def verify():
    data = OUT.read_bytes()
    check(sha(data) == RESULT)
    doc = json.loads(data)
    check(encode(doc) == data)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for name, sample in doc["samples"].items():
        print(name, {g: r["target"] for g, r in sample["gaps"].items()})
