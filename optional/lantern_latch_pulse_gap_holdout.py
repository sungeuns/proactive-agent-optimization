"""Unchanged catalog polling on the additional 2021 French diesel archive."""

import argparse
import hashlib
import json
import re
from bisect import bisect_right
from copy import deepcopy
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_poll as poll

field, base, source = poll.field, poll.base, poll.source
YEAR = "2021"
SHA = "68667acb8cd08642e318683248401d909b894ce50210fe0b50923bf2f8eb2904"
STEM = field.STEM + "-holdout"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "33a36dc0055670057ba429862de26b1a37e7e37f168ef0c62e23362679c9f792"
PIN = "18f89e92da66890f7c1212fb32f3c680c3b715ca0d7ede302c9f34046d271141"
CREDIT = poll.CREDIT | {
    "archives": {
        YEAR: {
            "url": "https://donnees.roulez-eco.fr/opendata/annee/2021",
            "sha256": SHA,
        }
    },
    "changes": "2021 French diesel integer notices retained as simulated totals. Offline replay of 20-item catalog queries. First 100 selected histories are also reported as a subset.",
}
FORMAT = {"three": 234, "four": 1276306, "minimum": 150, "maximum": 8888}


def normalize(raw_prices):
    """Reverse the decimal reader's factor of 1000 on this integer-only archive."""
    return poll.years.normalize("2019", raw_prices)


def histories(support):
    for times, raw in field.histories(YEAR, SHA, support):
        yield times, normalize(raw)


def units(stream):
    """Check every diesel record before filtering stations or dates."""
    counts = {"three": 0, "four": 0, "minimum": 10000, "maximum": 0}
    for _, node in ElementTree.iterparse(stream):
        if node.tag == "prix" and (
            node.get("id") == "1" or node.get("nom") == "Gazole"
        ):
            require(node.get("nom") == "Gazole" and node.get("id") == "1")
            raw = node.get("valeur", "")
            require(re.fullmatch(r"[1-9][0-9]{2,3}", raw))
            counts["three" if len(raw) == 3 else "four"] += 1
            counts["minimum"] = min(counts["minimum"], int(raw))
            counts["maximum"] = max(counts["maximum"], int(raw))
        node.clear()
    require(counts["three"] + counts["four"] > 0)
    return counts


def archive_format():
    path = source.ARCHIVE.with_name("2021.zip")
    with path.open("rb") as raw:
        require(hashlib.file_digest(raw, "sha256").hexdigest() == SHA)
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2021.xml") as stream:
        return units(stream)


def audit_week(audit, stations, week):
    """An independent chronological simulation for the primary aligned hour.

    At a tied second apply every quote first, then delayed signals in item
    order, then the scheduled observation. Work from source notices, not the
    optimized interval or version accounting functions.
    """
    n = len(stations)
    origin = base.START + week * 604800
    caps = [prices[0] - 20 for _, prices in stations]
    current = []
    counts = audit["counts"]
    row = audit["rows"][poll.key(60, False, False)]
    events = [(t, 2, 0, 0) for t in range(3600, 604801, 3600)]
    for i, (times, prices) in enumerate(stations):
        left = bisect_right(times, origin)
        require(left and len(times) == len(prices))
        current.append(prices[left - 1])
        for j in range(left, bisect_right(times, origin + 604800)):
            old, new = prices[j - 1], prices[j]
            if old == new:
                continue
            t = times[j] - origin
            events.append((t, 0, i, new))
            if old <= new:
                continue
            counts["sent"] += 1
            arrived = t + 21600
            if (week * 7 + arrived // 86400) % 5 == 2:
                continue
            counts["received"] += 1
            if arrived >= 604800:
                counts["late"] += 1
            elif old > caps[i] >= new:
                events.append((arrived, 1, i, 0))
    active = [None] * n
    seen = [0] * n
    pool = 4 * n
    extra = 3 * n
    triggered = {k: set() for k in poll.POLICIES}
    changed = False
    previous = current.copy()
    history = set()
    latest = set()
    entries = 0
    for t, kind, i, new in sorted(events):
        if kind == 0:
            counts["edits"] += 1
            changed = True
            if new > caps[i]:
                active[i] = None
            elif current[i] > caps[i]:
                active[i] = (i, t)
                entries += 1
            current[i] = new
        elif kind == 1:
            protected = not seen[i]
            allowed = {
                "solo": seen[i] < 4,
                "pool": pool > 0,
                "guard": protected or extra > 0,
            }
            seen[i] += 1
            pool -= int(allowed["pool"])
            extra -= int(allowed["guard"] and not protected)
            for name, chosen in allowed.items():
                if chosen:
                    audit["push"][name]["wakes"] += 1
                    if active[i] is not None:
                        triggered[name].add(active[i])
        else:
            row["requests"] += 1
            if changed:
                row["updated"] += 1
                row["roundtrips"] += previous == current
                for k, item in enumerate(active):
                    if item is not None:
                        history.add(item)
                        if previous[k] > caps[k]:
                            latest.add(item)
                previous = current.copy()
                changed = False
    at_close = set(active) - {None}
    require(at_close <= history)
    counts["episodes"] += entries
    counts["close"] += len(at_close)
    counts["ended"] += entries - len(at_close)
    row["current_ended"] += len(latest - at_close)
    row["current_close"] += len(latest & at_close)
    row["history_ended"] += len(history - at_close)
    for name, found in triggered.items():
        row[name] += len(found - history)
        audit["push"][name]["recovered"] += len(found - at_close)
        audit["push"][name]["earlier"] += len(found & at_close)


def checked_group(panel, stations):
    group = poll.blank()
    poll.batch(group, stations)
    audit = poll.blank()
    audit["counts"]["stations"] = len(stations)
    audit["counts"]["catalogs"] = 1
    for week in range(24):
        audit_week(audit, stations, week)
    require(group["counts"] == audit["counts"] and group["push"] == audit["push"])
    aligned = poll.key(60, False, False)
    require(group["rows"][aligned] == audit["rows"][aligned])
    for k, v in group["counts"].items():
        panel["counts"][k] += v
    for part in ("push", "rows"):
        for name, fields in group[part].items():
            for k, v in fields.items():
                panel[part][name][k] += v


def totals(doc, minutes=60, outage=False, shifted=False, sample=False):
    name = "first100" if sample else YEAR
    return poll.totals(doc, minutes, outage, shifted, selected=(name,))


def validate(panel, stations):
    require(set(panel) == set(poll.blank()))
    c = panel["counts"]
    base.counts(c, poll.COMMON)
    require(c["stations"] == stations and c["catalogs"] == (stations + 19) // 20)
    require(c["close"] + c["ended"] == c["episodes"] <= c["sent"] <= c["edits"])
    require(c["late"] <= c["received"] <= c["sent"])
    require(set(panel["push"]) == set(poll.POLICIES))
    for a in panel["push"].values():
        base.counts(a, poll.PUSH)
        require(a["recovered"] <= c["ended"] and a["earlier"] <= c["close"])
        require(
            a["recovered"] + a["earlier"]
            <= a["wakes"]
            <= min(stations * 96, c["received"] - c["late"])
        )
    require(set(panel["rows"]) == set(poll.blank()["rows"]))
    for clock in poll.CLOCKS:
        m, outage, shift = clock
        r = panel["rows"][poll.key(*clock)]
        base.counts(r, poll.FIELDS)
        requests = 24 * c["catalogs"] * (10080 // m + int(shift))
        good = c["catalogs"] * sum(len(poll.schedule(w, *clock)[1]) for w in range(24))
        require(r["requests"] == requests and r["failed"] == requests - good)
        require(r["roundtrips"] <= r["updated"] <= min(good, c["edits"]))
        require(
            r["current_close"] <= c["close"]
            and r["current_ended"] <= r["history_ended"] <= c["ended"]
        )
        for name in poll.POLICIES:
            require(
                r[name]
                <= panel["push"][name]["recovered"]
                <= r["history_ended"] + r[name]
                <= c["ended"]
            )
        if outage:
            ok = panel["rows"][poll.key(m, False, shift)]
            require(
                r["updated"] <= ok["updated"]
                and r["history_ended"] <= ok["history_ended"]
            )


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "format", "support", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["reference"] == poll.PIN and doc["credit"] == CREDIT)
    base.counts(doc["format"], FORMAT)
    require(doc["format"] == FORMAT)
    s = doc["support"]
    base.counts(s, field.SUPPORT)
    require(s["stations"] >= s["automatic"] >= s["diesel"] + s["invalid"])
    require(s["diesel"] == s["selected"] + s["no_fresh_start"] + s["interrupted"])
    require(s["selected"] > 100)
    require(set(doc["panels"]) == {YEAR, "first100"})
    parent, part = doc["panels"][YEAR], doc["panels"]["first100"]
    validate(parent, s["selected"])
    validate(part, 100)
    for k, n in part["counts"].items():
        require(n <= parent["counts"][k])
    for section in ("rows", "push"):
        for name, row in part[section].items():
            for k, v in row.items():
                require(v <= parent[section][name][k])
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    observed = archive_format()
    require(observed == FORMAT)
    support = dict.fromkeys(field.SUPPORT, 0)
    panel = poll.blank()
    panels = {YEAR: panel}
    group = []
    for station in histories(support):
        group.append(station)
        if len(group) == 20:
            checked_group(panel, group)
            group = []
            if panel["counts"]["stations"] == 100:
                panels["first100"] = deepcopy(panel)
    if group:
        checked_group(panel, group)
    return check(
        {
            "plan": PLAN_SHA,
            "reference": poll.PIN,
            "credit": CREDIT,
            "format": observed,
            "support": support,
            "panels": panels,
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    print(data["support"])
    print(totals(data))
    print(totals(data, sample=True))
