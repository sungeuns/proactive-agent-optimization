"""Offline MQTT 5 byte accounting for a fixed historical price panel."""

import argparse
import json
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from .sub_cost import BREAK, DAY, ROOT, SEED, check, records

RESUME = BREAK + 11 * DAY
OUT = ROOT / "results/mqtt-size.json"
SUB_BATCH = 64
TOPIC = len(b"mx/s/0000000")
WILDCARD = len(b"mx/s/+")
PUBACK = 4
LIMIT = 256 * 1024
FILTERS = 256
SIZES = (8, 512, 4096, 16384, 65536, 131072)


def packet(remaining):
    """Fixed header and the MQTT variable byte integer for Remaining Length."""
    if not 0 <= remaining < 128**4:
        raise ValueError("MQTT packet length")
    return (
        remaining
        + 2
        + (remaining >= 128)
        + (remaining >= 16384)
        + (remaining >= 2097152)
    )


def publication(payload):
    # Topic length + topic, packet id, zero property length, actual body, PUBACK.
    return packet(2 + TOPIC + 2 + 1 + payload) + PUBACK


def control(count, wildcard=False, split=False):
    """One clean subscription, including snapshot unsubscribe for split delivery."""
    width = WILDCARD if wildcard else TOPIC

    def batch(n):
        # Packet id and zero property length. One reason per filter on each ACK.
        ack = packet(3 + n)
        sub = packet(3 + n * (2 + width + 1)) + ack
        unsub = packet(3 + n * (2 + width)) + ack
        return sub * 2 + unsub if split else sub

    full, rest = divmod(1 if wildcard else count, SUB_BATCH)
    return full * batch(SUB_BATCH) + (batch(rest) if rest else 0)


def prepare(series, origin):
    """A row is [public ID, observation Unix time, displayed MXN minor units]."""
    encoded = {}
    for sku, history in series.items():
        check(0 <= sku <= 9999999 and history[0][0] == 0)
        encoded[sku] = [
            (t, sku, len(json.dumps([sku, origin + t, price], separators=(",", ":"))))
            for t, price in history
        ]
    return encoded


@dataclass
class Count:
    topics: int = 0
    initial: int = 0
    back: int = 0
    live: int = 0
    gap: int = 0
    messages: int = 0
    rows: int = 0
    changes: int = 0
    gap_changes: int = 0
    peak: int = 0
    live_peak: int = 0
    covered: int = 0
    owner: int = 0
    before: int = 0
    seed: int = 0

    def merge(self, other):
        self.topics += 1
        self.initial += other.initial
        self.back += other.back
        self.live += other.live
        self.gap += other.gap
        self.messages += other.messages
        self.rows += other.rows
        self.changes += other.changes
        self.gap_changes += other.gap_changes
        self.peak = max(self.peak, other.peak)
        self.live_peak = max(self.live_peak, other.live_peak)
        self.covered += other.covered
        self.seed += other.seed

    def receive(self, mode, wildcard):
        split = mode == "split"
        overhead = control(self.topics, wildcard, split)
        first = self.initial + overhead
        back = self.back + overhead
        return {
            "filters_peak": (1 if wildcard else self.topics) * (1 + int(split)),
            "retained_messages": self.topics,
            "replay_rows": self.covered,
            "control_per_start": overhead,
            "initial": first,
            "resume": back,
            "live": self.live,
            "live_except_pause": self.live - self.gap,
            "total": first + self.live,
            "total_with_pause": first + back + self.live - self.gap,
            "live_messages": self.messages,
            "live_rows": self.rows,
            "live_changes": self.changes,
            "live_changes_except_pause": self.changes - self.gap_changes,
            "largest_publish": self.peak - PUBACK,
            "largest_live_publish": max(0, self.live_peak - PUBACK),
        }


def measure(encoded, group, modes):
    """Simulate a single retained topic. Last-only writes resolve ties by SKU."""
    data = sorted(event for sku in group for event in encoded[sku])
    size = len(group)
    result = {m: Count(covered=1 if m == "last" else size) for m in modes}
    state = {}
    width = 1  # closing bracket, then one separator or opening bracket per row
    index = 0
    while index < len(data):
        t = data[index][0]
        batch = 1
        start = index
        singles = 0
        largest = 0
        while index < len(data) and data[index][0] == t:
            _, sku, length = data[index]
            row = length + 1
            width += row - state.get(sku, 0)
            state[sku] = row
            batch += row
            single = publication(row + 1)
            singles += single
            largest = max(largest, single)
            index += 1
        changed = index - start
        whole = publication(width)
        for mode, stats in result.items():
            snapshot = single if mode == "last" else whole
            if t < RESUME:
                stats.back = snapshot
                stats.owner = sku
            if not t:
                stats.initial = snapshot
                stats.before = sku
                stats.seed = singles if mode == "last" else whole
                stats.peak = snapshot
                continue
            if mode == "last":
                sent, peak, messages = singles, largest, changed
            else:
                sent = publication(batch) if mode == "split" else whole
                peak, messages = sent, 1
            stats.peak = max(stats.peak, peak)
            stats.live_peak = max(stats.live_peak, peak)
            stats.messages += messages
            stats.rows += size if mode == "full" else changed
            stats.changes += changed
            stats.live += sent
            if BREAK <= t < RESUME:
                stats.gap += sent
                stats.gap_changes += changed
    for stats in result.values():
        stats.peak = max(stats.peak, stats.back)
    return result


def targets(encoded, watch):
    changes = gap = 0
    new = set()
    for sku in watch:
        for t, _, _ in encoded[sku][1:]:
            changes += 1
            if BREAK <= t < RESUME:
                gap += 1
                new.add(sku)
    return {
        "watch": len(watch),
        "changes": changes,
        "changes_except_pause": changes - gap,
        "revised_during_pause": len(new),
    }, new


def layout(encoded, watches, updated, key, modes):
    groups = defaultdict(list)
    for sku in encoded:
        groups[key(sku)].append(sku)
    selection = defaultdict(list)
    for cohort, watch in watches.items():
        for b in {key(s) for s in watch}:
            selection[b].append(cohort)
    totals = {name: {m: Count() for m in modes} for name in watches}
    coverage = {name: {"initial": 0, "resume": 0, "revised": 0} for name in watches}
    for b, group in groups.items():
        measured = measure(encoded, group, modes)
        for name in selection[b]:
            for mode, stats in measured.items():
                totals[name][mode].merge(stats)
            if "last" in modes:
                row = measured["last"]
                score = coverage[name]
                score["initial"] += row.before in watches[name]
                score["resume"] += row.owner in watches[name]
                score["revised"] += row.owner in updated[name]
    by_mode = {}
    for mode in modes:
        fleet = totals["all"][mode]
        # Initial broker load for 'last' also writes every row once in sorted order.
        source = fleet.seed + fleet.live
        if mode == "split":
            source += totals["all"]["full"].live
        by_mode[mode] = {
            "publisher": source,
            "wildcard": fleet.receive(mode, True),
            "exact": {k: rows[mode].receive(mode, False) for k, rows in totals.items()},
        }
        if mode == "last":
            by_mode[mode]["recovered"] = coverage
    return by_mode


def winners(layouts, cohort, metric, limited):
    eligible = {}
    for name, info in layouts.items():
        if name.endswith("/last"):
            continue
        for filter_type, row in (
            ("exact", info["exact"][cohort]),
            ("wildcard", info["wildcard"]),
        ):
            if limited and (
                row["filters_peak"] > FILTERS or row["largest_publish"] > LIMIT
            ):
                continue
            eligible[name + "/" + filter_type] = row[metric]
    return min(eligible, key=lambda name: (eligible[name], name))


def available(layouts, cohort, suffix):
    for name, entry in layouts.items():
        if name.endswith(suffix):
            yield name + "/exact", entry["exact"][cohort], entry
            yield name + "/wildcard", entry["wildcard"], entry


def staged(layouts, cohort):
    """First get live confirmations, then replay state in windows of 64 filters."""
    pools = {}
    for state_key, state, state_stream in available(layouts, cohort, "/full"):
        if state_stream["wildcard"]["largest_publish"] > LIMIT:
            continue
        seller = state_stream["publisher"]
        filters = state["filters_peak"]
        if filters <= FILTERS:
            pools[state_key] = (seller, state)
        # Split control includes two subscriptions and one unsubscribe.
        extra = control(filters, state_key.endswith("/wildcard"), True)
        leave = extra - 2 * state["control_per_start"]
        for live_key, live, change_stream in available(layouts, cohort, "/split"):
            changes = change_stream["wildcard"]
            live_filters = live["filters_peak"] // 2
            peak = live_filters + min(filters, SUB_BATCH)
            if peak > FILTERS or changes["largest_live_publish"] > LIMIT:
                continue
            setup = leave + control(live_filters, live_key.endswith("/wildcard"))
            first = state["initial"] + setup
            back = state["resume"] + setup
            key = state_key + " + " + live_key
            pools[key] = (
                seller + changes["live"],
                {
                    "initial": first,
                    "resume": back,
                    "live": live["live"],
                    "live_changes": live["live_changes"],
                    "total": first + live["live"],
                    "total_with_pause": first + back + live["live_except_pause"],
                    "filters_peak": peak,
                    "windows": (filters + SUB_BATCH - 1) // SUB_BATCH,
                },
            )
    return pools


def best(pools, receivers=1, charge_source=True, metric="total"):
    def cost(key):
        seller, row = pools[key]
        return (seller if charge_source else 0) + receivers * row[metric]

    name = min(pools, key=lambda k: (cost(k), k))
    seller, row = pools[name]
    return {
        "design": name,
        "publisher": seller,
        "subscriber": row[metric],
        "sum": cost(name),
        "filters_peak": row["filters_peak"],
        "windows": row.get("windows", 0),
    }


def switches(options):
    """Exact first integer receiver count for each change of the cheapest design."""
    # A currently dearer design can win only with a smaller subscriber slope.
    count = 1
    starts = []
    while True:
        winner = best(options, count)
        name = winner["design"]
        starts.append({"receivers": count, "design": name})
        points = []
        for design, (seller, row) in options.items():
            savings = winner["subscriber"] - row["total"]
            if savings > 0:
                # best() breaks equal-byte ties by lexicographic order.
                required = seller - winner["publisher"] + int(design > name)
                points.append((required + savings - 1) // savings)
        if not points:
            return starts
        count = min(points)


def panel(encoded, watches):
    cohorts, updated = {}, {}
    for name, watch in watches.items():
        cohorts[name], updated[name] = targets(encoded, watch)
    layouts = {}
    for name, key in (
        ("item", lambda i: i),
        ("range100", lambda i: i // 100),
        ("range1000", lambda i: i // 1000),
        ("range10000", lambda i: i // 10000),
        ("range100000", lambda i: i // 100000),
        ("mod256", lambda i: i % 256),
        ("store", lambda i: 0),
    ):
        modes = ["full"]
        if name != "item":
            modes.append("split")
        if name in ("mod256", "store"):
            modes.append("last")
        for mode, info in layout(encoded, watches, updated, key, modes).items():
            layouts[name + "/" + mode] = info
    for name, cohort in cohorts.items():
        for limited in (False, True):
            cohort["limited" if limited else "open"] = {
                metric: winners(layouts, name, metric, limited)
                for metric in ("initial", "total", "total_with_pause")
            }
        options = staged(layouts, name)
        cohort["staged"] = {
            metric: best(options, charge_source=False, metric=metric)
            for metric in ("total", "total_with_pause")
        }
        if name in ("all", "4096", "near4096"):
            cohort["seller_and_subscribers"] = {
                str(n): best(options, n) for n in (1, 8, 64, 512)
            }
        if name == "all":
            cohort["switches"] = switches(options)
    return {"cohorts": cohorts, "layouts": layouts}


def run(archive):
    series, metadata = records(archive)
    encoded = prepare(
        series, int(datetime.fromisoformat(metadata["start"]).timestamp())
    )
    del series
    ids = sorted(encoded)
    watches = {"all": set(ids)}
    center = len(ids) // 2
    for size in (4096, 16384):
        watches[f"near{size}"] = set(ids[center : center + size])
    random.Random(SEED).shuffle(ids)
    watches.update({str(size): set(ids[:size]) for size in SIZES})
    report = panel(encoded, watches)
    report["source"] = metadata
    # Sensitivity to one large, late seasonal sweep. No claim of a fresh holdout.
    early = {sku: [e for e in h if e[0] < 30 * DAY] for sku, h in encoded.items()}
    subset = {k: watches[k] for k in ("all", "4096", "near4096")}
    report["first_30_days"] = panel(early, subset)["cohorts"]
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = json.dumps(run(args.archive), sort_keys=True, indent=2) + "\n"
    if args.save:
        with OUT.open("x") as f:
            f.write(result)
    else:
        check(OUT.read_text() == result)
    print(OUT.name)
