"""Offline French diesel replay separating lost evidence from episodes over before return."""

import argparse
import hashlib
import json
from bisect import bisect_right
from xml.etree import ElementTree
from zipfile import ZipFile

from tools import lantern_latch_pulse_audit as audit
from tools.sale_times import require, unique

from . import station_history as source

OUT = source.ROOT / "results/measured/lantern-latch-pulse-continuous-field.json"
PLAN = source.ROOT / "research/lantern-latch-pulse-continuous-field-plan.ko.md"
PLAN_SHA = "f2a2b2de287f616f3bb0327a9a82a114b657e8813fc1036d23e8365a3d451491"
PIN = "d759f0cf94c54fd58cb58598da573b31855e8e2f7167c67c8834a7ca50ae1e5d"
CREDIT = {
    "author": "French Ministry of Economy, Prix Carburants",
    "source": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
    "archive": "2025, file dated 2026-01-05",
    "sha256": source.DIGEST,
    "license": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
    "changes": "Selected continuously available diesel histories. Simulated observation schedules and price thresholds, aggregated results only.",
}
ENROLL = source.instant("2025-04-07T00:00:00")
START = ENROLL + source.WEEK
END = source.instant("2025-09-29T00:00:00")
HOURS = (6, 24, 168, 672, 1344, 4032)
METHODS = ("recent32", "peaks32", "recent8", "peaks8")
SUPPORT = (
    "stations",
    "automatic",
    "diesel",
    "source_updates",
    "no_fresh_start",
    "interrupted",
    "selected",
    "scored_updates",
    "scored_changes",
    "unchanged",
    "no_updates",
    "max_changes",
)
VISIT = (
    "visits",
    "no_update",
    "no_change",
    "stale",
    "episodes",
    "ended",
    "active",
    "stale_active",
    "reentries",
    "snapshot_found",
)
SCORE = ("exact", "missed", "reentries_missed", "unknown", "wrong")
SPACE = ("peak_pairs", "stations_cut")


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def empty():
    return {
        "support": dict.fromkeys(SUPPORT, 0),
        "storage": {m: dict.fromkeys(SPACE, 0) for m in METHODS},
        "hours": {
            str(h): dict.fromkeys(VISIT, 0)
            | {m: dict.fromkeys(SCORE, 0) for m in METHODS}
            for h in HOURS
        },
    }


class Recent:
    """Keep only the most recent constant-price runs, including the current run."""

    def __init__(self, limit):
        self.limit = limit
        self.pairs = []
        self.cut = 0

    def push(self, price, t):
        if self.pairs and self.pairs[-1][0] == price:
            self.pairs.pop()
        self.pairs.append((price, t))
        if len(self.pairs) > self.limit:
            _, self.cut = self.pairs.pop(0)

    def query(self, cap, after):
        if self.pairs[-1][0] > cap:
            return None
        for price, t in reversed(self.pairs):
            if t < after:
                break
            if price > cap:
                return t + 1
        return audit.UNKNOWN if self.cut >= after else None


def select(data, support):
    stamps, changes, amounts = data
    support["diesel"] += 1
    support["source_updates"] += len(stamps)
    first = bisect_right(stamps, ENROLL)
    i = bisect_right(changes, ENROLL)
    if (
        not first
        or stamps[first - 1] < ENROLL - source.WEEK
        or not i
        or not amounts[i - 1]
    ):
        support["no_fresh_start"] += 1
        return None
    j = bisect_right(changes, END)
    if None in amounts[i:j]:
        support["interrupted"] += 1
        return None
    # Position 1 is the published price at enrollment; keep its real quote age.
    times = stamps[first - 1 : bisect_right(stamps, END)]
    prices = [amounts[i - 1]]
    for t in times[1:]:
        if i < j and changes[i] == t:
            i += 1
        prices.append(amounts[i - 1])
    require(i == j and prices[0] > 20)
    return times, prices


def score(row, answer, start, reentry):
    exact = start is not None and answer == start
    row["exact"] += exact
    row["missed"] += start is not None and not exact
    row["reentries_missed"] += reentry and not exact
    row["unknown"] += answer == audit.UNKNOWN
    row["wrong"] += answer not in (audit.UNKNOWN, start)


def replay_station(doc, times, prices):
    cap = prices[0] - 20
    methods = {
        "recent32": Recent(32),
        "peaks32": audit.Peaks(32),
        "recent8": Recent(8),
        "peaks8": audit.Peaks(8),
    }
    support = doc["support"]
    support["selected"] += 1
    snapshots = {}
    latest = None
    pos = episodes = changes = 0
    for dt in range(0, (END - START) // 3600 + 1, HOURS[0]):
        visit = START + dt * 3600
        while pos < len(times) and times[pos] <= visit:
            price = prices[pos]
            if pos and price != prices[pos - 1]:
                changes += 1
                if price > cap:
                    latest = None
                elif prices[pos - 1] > cap:
                    latest = pos + 1
                    episodes += 1
            pos += 1
            for name, state in methods.items():
                state.push(price, pos)
                space = doc["storage"][name]
                space["peak_pairs"] = max(space["peak_pairs"], len(state.pairs))
        if not dt:
            base_pos, base_changes = pos, changes
        stale = visit - times[pos - 1] > source.WEEK
        for h in HOURS:
            if dt % h:
                continue
            last = snapshots.get(h)
            snapshots[h] = pos, episodes, changes
            if last is None:
                continue
            anchor, prior, edits = last
            row = doc["hours"][str(h)]
            row["visits"] += 1
            row["no_update"] += pos == anchor
            row["no_change"] += changes == edits
            row["stale"] += stale
            starts = episodes - prior
            active = latest is not None and latest > anchor
            reentry = active and prices[anchor - 1] <= cap
            row["episodes"] += starts
            row["ended"] += starts - int(active)
            row["active"] += active
            row["stale_active"] += active and stale
            row["reentries"] += reentry
            row["snapshot_found"] += prices[anchor - 1] > cap >= prices[pos - 1]
            # Without a new observation the latest position is the anchor.
            # Every history still ends there and its cut is strictly earlier.
            if pos == anchor:
                require(not starts and not active)
                continue
            for name, state in methods.items():
                score(
                    row[name],
                    state.query(cap, anchor),
                    latest if active else None,
                    reentry,
                )
    require(pos == len(times))
    support["scored_updates"] += pos - base_pos
    support["scored_changes"] += changes - base_changes
    support["unchanged"] += changes == base_changes
    support["no_updates"] += pos == base_pos
    support["max_changes"] = max(support["max_changes"], changes - base_changes)
    for name, state in methods.items():
        doc["storage"][name]["stations_cut"] += state.cut > 0


def report():
    path = source.ARCHIVE
    require(hashlib.sha256(path.read_bytes()).hexdigest() == source.DIGEST)
    doc = empty() | {"credit": CREDIT, "plan_sha256": PLAN_SHA}
    support = doc["support"]
    ids = set()
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            key = station.attrib["id"]
            require(key not in ids)
            ids.add(key)
            support["stations"] += 1
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                support["automatic"] += 1
                data = source.trace(station)
                if data:
                    sample = select(data, support)
                    if sample:
                        replay_station(doc, *sample)
            station.clear()
    return doc


def counts(row, keys):
    require(set(row) == set(keys))
    require(all(type(x) is int and x >= 0 for x in row.values()))


def validate(doc):
    require(set(doc) == {"credit", "plan_sha256", "support", "hours", "storage"})
    require(doc["credit"] == CREDIT)
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    s = doc["support"]
    counts(s, SUPPORT)
    require(s["stations"] >= s["automatic"] >= s["diesel"] > 0)
    require(s["diesel"] == s["selected"] + s["no_fresh_start"] + s["interrupted"])
    require(
        s["source_updates"]
        >= s["scored_updates"]
        >= s["scored_changes"]
        >= s["max_changes"]
    )
    require(s["no_updates"] <= s["unchanged"] <= s["selected"])
    require(set(doc["storage"]) == set(METHODS))
    for key, stats in doc["storage"].items():
        counts(stats, SPACE)
        limit = 32 if key.endswith("32") else 8
        require(1 <= stats["peak_pairs"] <= limit)
        require(stats["stations_cut"] <= s["selected"])
        if stats["stations_cut"]:
            require(stats["peak_pairs"] == limit)
    require(set(doc["hours"]) == set(map(str, HOURS)))
    episodes = doc["hours"]["6"]["episodes"]
    previous = episodes
    for h in HOURS:
        row = doc["hours"][str(h)]
        require(row.keys() == empty()["hours"][str(h)].keys())
        counts({k: row[k] for k in VISIT}, VISIT)
        visits = row["visits"]
        active = row["active"]
        require(visits == s["selected"] * ((END - START) // (h * 3600)))
        require(row["no_update"] <= row["no_change"] <= visits - active)
        require(row["stale_active"] <= row["stale"] <= visits)
        require(row["stale_active"] <= active <= previous)
        require(row["episodes"] == episodes == row["ended"] + active)
        require(active == row["snapshot_found"] + row["reentries"])
        previous = active
        for key in METHODS:
            method = row[key]
            counts(method, SCORE)
            require(method["wrong"] == 0)
            require(method["exact"] + method["missed"] == active)
            require(
                method["reentries_missed"] <= min(row["reentries"], method["missed"])
            )
            require(row["reentries"] - method["reentries_missed"] <= method["exact"])
            require(method["missed"] <= method["unknown"] <= visits - row["no_update"])
            if not doc["storage"][key]["stations_cut"]:
                require(method["unknown"] == 0)
    last = doc["hours"]["4032"]
    require(
        last["no_update"] == s["no_updates"] and last["no_change"] == s["unchanged"]
    )
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(canonical(report()) == canonical(saved))
    print("stations", saved["support"]["selected"])
    for h in HOURS:
        r = saved["hours"][str(h)]
        print(
            h,
            "hours, active",
            f"{r['active']}/{r['episodes']}",
            "ended",
            r["ended"],
            "reentries",
            r["reentries"],
            "missed recent32/peaks32/recent8/peaks8",
            *(r[m]["missed"] for m in METHODS),
        )
