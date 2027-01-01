"""Public five-minute product changes versus already-batched private reads."""

import argparse
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import accumulate, groupby
from pathlib import Path
from unittest.mock import patch

from . import lantern_flare_scale as scale
from . import lantern_persist_history as history

f = history.f
PLAN = history.PLAN.with_name("lantern-sparse-history-plan.ko.md")
OUT = history.OUT.with_name("lantern-sparse-history.json")
PIN = "2ad00a2e44058179beae83183fa9d62ea523b21d9e5c9f724f6a9ac940a7a907"
STEP = 300
CUTS = (0, 1, 4, 16, 64, 256, 1024)
FIELDS = [
    "watches",
    "opportunities",
    "events",
    "changes",
    "published",
    "products",
    "active_slots",
    "empty",
    "peak",
    "initial",
    "batches",
    "items",
    "global_batches",
    "global_items",
    "selected_batches",
    "selected_items",
    "unnecessary",
    "added_batches",
    "added_items",
    "checked_batches",
    "checked_items",
    "distinct_reads",
    "price_reads",
    "ids_body",
    "pairs_body",
    "delivered_ids",
    "delivered_pairs",
    "covered_ids",
    "covered_pairs",
    "baseline",
    "first",
    "priced",
    "partial",
    "repaired",
    "late",
    "under60",
    "short",
    "short_first",
    "before_return",
    "before_return_first",
    "unknown",
    "stamp_batches",
    "stamps_body",
    "delivered_stamps",
    "restored",
    "restored_batches",
    "restored_items",
    "restored_slots",
    "restored_body",
    "restored_short",
    "restored_first_body",
    "catalog_rows",
    "catalog_body",
    "catalog_fresh",
    "catalog_sent",
    "pool_rows",
    "pool_body",
    "pool_fresh",
    "pool_sent",
    "delta_body",
    "delta_rows",
    "delta_sent",
]


def require(ok):
    if not ok:
        raise ValueError("Inconsistent sparse public-price replay")


def interval(start, stop, when):
    """The first tick is strictly after enrollment. A hit ends its watch."""
    return start // STEP + 1, min(stop - 1, when) // STEP + 1


def groups(intervals):
    begin = end = None
    for a, b in sorted(intervals):
        if a == b:
            continue
        if end is None or a > end:
            if end is not None:
                yield begin, end
            begin, end = a, b
        else:
            end = max(end, b)
    if end is not None:
        yield begin, end


def assess(changes, start, stop, limit, tick_list, finals):
    """Check sparse filters against a separate periodic walk of price ranges."""
    floor = start - start % STEP
    base = f.evaluate(changes, floor, stop, limit, STEP, 0, False)[0]
    times = [r[0] for r in changes]

    def good(tick):
        t = tick * STEP
        if not start < t < stop:
            return False
        i = bisect_right(times, t) - 1
        return i >= 0 and 0 < changes[i][1] <= limit

    direct = priced = partial = late = restored = stop
    for k in tick_list:
        now = k * STEP
        if good(k):
            direct = min(direct, now)
            if k % 10:
                partial = min(partial, now)
        if start < now < stop and 0 < finals[k] <= limit:
            priced = min(priced, now)
        if good(k + 1):
            late = min(late, now + STEP)
        retry = k + int(k % 10 == 0)
        if good(retry):
            restored = min(restored, retry * STEP)
    # A missing public page falls back to one full read on the gap tick.
    repaired = min(
        partial,
        f.evaluate(
            changes, start - start % (STEP * 10), stop, limit, STEP * 10, 0, False
        )[0],
    )
    require(base == direct == priced == repaired and min(late, partial) >= base)
    require(base <= restored <= partial)
    return base, direct, priced, partial, repaired, late, restored


class Snapshots:
    """Integrate exact compact [id,cents] list sizes over disjoint product intervals."""

    def __init__(self):
        self.rows = Counter()
        self.lengths = Counter()
        self.changed = {1}
        self.delta = Counter()
        self.edits = 0

    def add(self, sku, edits, intervals):
        times = list(edits)
        for lo, hi in intervals:
            j = bisect_right(times, lo)
            require(j > 0)
            while lo < hi:
                end = min(hi, times[j]) if j < len(times) else hi
                p = edits[times[j - 1]]
                # [id,price], including one comma between neighbors.
                width = len(str(sku)) + len(str(p)) + 4
                self.rows[lo] += 1
                self.rows[end] -= 1
                self.lengths[lo] += width
                self.lengths[end] -= width
                self.changed.update((lo, end))
                self.delta[lo] += width
                self.edits += 1
                lo = end
                j += 1

    def finish(self, n, prefix, r):
        items = size = 0
        for k in range(1, n + 1):
            items += self.rows[k]
            size += self.lengths[k]
            length = max(2, 1 + size)
            r[prefix + "_rows"] += items
            r[prefix + "_body"] += length
            if k in self.changed:
                r[prefix + "_fresh"] += 1
                r[prefix + "_sent"] += length
            if prefix == "catalog":
                r["delta_body"] += max(2, 1 + self.delta[k])
                r["delta_sent"] += (1 + self.delta[k]) if self.delta[k] else 0
        if prefix == "catalog":
            r["delta_rows"] = self.edits


class Replay:
    def __init__(self):
        self.per_user = defaultdict(list)
        self.dirty = set()
        self.stamped = set()
        self.restored = set()
        self.qualifying = set()
        self.start_slots = Counter()
        self.feed = defaultdict(list)
        self.counts = Counter(dict.fromkeys(FIELDS, 0))
        self.catalog = Snapshots()
        self.pool = Snapshots()

    def product(self, rows, last, unused, seed):
        rows.sort()
        self.last = last
        entries = {}
        values = {}
        prices = []
        ticks = []
        sku = int(seed.split("/")[-1])
        for t, events in groupby(rows, key=lambda row: row[0]):
            samples = []
            for _, kind, user, price in events:
                entry = entries.get(user)
                if kind == 0:
                    samples.append(price)
                    if entry is None:
                        entries[user] = [t, bool(price), t + f.DAY, False]
                        continue
                if entry is None:
                    continue
                if t == entry[0]:
                    if kind:
                        entry[3] = True
                    elif price:
                        entry[1] = True
                elif t < entry[2]:
                    entry[2] = t
            if samples:
                values[t] = p = f.history.one(samples)
                if not prices or prices[-1][1] != p:
                    prices.append((t, p, False))
                    ticks.append(t)
        r = self.counts
        if not prices:
            return
        r["products"] += 1
        finals = {}
        stamps = {}
        for t, price, _ in prices[1:]:
            k = (t + STEP - 1) // STEP
            if 1 <= k <= last // STEP:
                finals[k] = price
                stamps[k] = t
                r["changes"] += 1
                r["unknown"] += price == 0
        for k, price in finals.items():
            self.feed[k].append((sku, price, stamps[k] - (k - 1) * STEP))
        indexes = list(finals)
        spans = []
        for user, (start, known, stop, tied) in entries.items():
            if start + f.DAY > last or tied or not known or not values[start]:
                continue
            r["watches"] += 1
            base = stop
            a = start // STEP + 1
            high = (stop - 1) // STEP
            left = bisect_right(indexes, a - 1)
            if left < len(indexes) and indexes[left] <= high:
                right = bisect_right(indexes, high, lo=left)
                dirty = indexes[left:right]
                i = bisect_right(ticks, start)
                changes = prices[i : bisect_right(ticks, stop - 1, lo=i)]
                limit = 95 * values[start] // 100
                outcome = assess(changes, start, stop, limit, dirty, finals)
                base = outcome[0]
                previous = None
                for k in dirty:
                    trigger = k + int(k % 10 == 0)
                    if trigger * STEP >= stop or trigger * STEP > outcome[-1]:
                        break
                    if stamps[k] > start and trigger != previous:
                        r["restored_items"] += 1
                        self.restored.add((user, trigger))
                        previous = trigger
                for k in dirty:
                    if k * STEP > base:
                        break
                    r["selected_items"] += 1
                    if k % 10 == 0:
                        r["checked_items"] += 1
                    self.dirty.add((user, k))
                    if stamps[k] <= start:
                        r["unnecessary"] += 1
                    else:
                        self.stamped.add((user, k))
                if base < stop:
                    self.qualifying.add((user, base // STEP))
            else:
                i = bisect_right(ticks, start)
                changes = prices[i : bisect_right(ticks, stop - 1, lo=i)]
                limit = 95 * values[start] // 100
                outcome = (stop,) * 7
            if changes:
                point = f.opportunity(changes, limit, stop)
                if point:
                    begin, end = point
                    r["opportunities"] += 1
                    for key, t in zip(
                        (
                            "baseline",
                            "first",
                            "priced",
                            "partial",
                            "repaired",
                            "late",
                            "restored",
                        ),
                        outcome,
                        strict=True,
                    ):
                        r[key] += t < end
                    r["short"] += end - begin < STEP
                    r["short_first"] += base < end and end - begin < STEP
                    r["restored_short"] += outcome[-1] < end and end - begin < STEP
                    r["under60"] += base < end and base - begin < 60
                    r["before_return"] += stop < start + f.DAY
                    r["before_return_first"] += base < end and stop < start + f.DAY
                    r["price_reads"] += base < stop
            lo, hi = interval(start, stop, base)
            self.per_user[user].append(
                (start, hi, interval(start, stop, outcome[-1])[1])
            )
            self.start_slots[lo] += 1
            self.start_slots[hi] -= 1
            if hi > lo:
                spans.append((lo, hi))
        at = max(1, (prices[0][0] + STEP - 1) // STEP)
        if at <= last // STEP:
            prices_by_slot = {at: prices[0][1], **finals}
            edits = {}
            previous = None
            for k, price in prices_by_slot.items():
                if price != previous:
                    edits[k] = previous = price
            self.catalog.add(sku, edits, [(at, last // STEP + 1)])
            self.pool.add(sku, edits, groups(spans))

    def finish(self, events):
        r = self.counts
        r["events"] = events
        r["selected_batches"] = len(self.dirty)
        r["stamp_batches"] = len(self.stamped)
        r["restored_batches"] = len(self.restored)
        r["checked_batches"] = sum(k % 10 == 0 for _, k in self.dirty)
        r["distinct_reads"] = len(self.qualifying)
        active = Counter()
        second = Counter()
        for entries in self.per_user.values():
            r["initial"] += len({a for a, _, _ in entries})
            for a, b in groups((t // STEP + 1, end) for t, end, _ in entries):
                active[a] += 1
                active[b] -= 1
            for a, b in groups((t // STEP + 1, end) for t, _, end in entries):
                second[a] += 1
                second[b] -= 1
        n = self.last // STEP
        self.catalog.finish(n, "catalog", r)
        self.pool.finish(n, "pool", r)
        batches = accumulate(active[k] for k in range(1, n + 1))
        items = accumulate(self.start_slots[k] for k in range(1, n + 1))
        hist = Counter(dict.fromkeys(map(str, CUTS), 0))
        prior = []
        restored = 0
        for k, (count, lines) in enumerate(zip(batches, items, strict=True), 1):
            page = self.feed[k]
            size = len(page)
            hist[str(max(m for m in CUTS if m <= size))] += 1
            r["published"] += size
            r["active_slots"] += 1
            r["peak"] = max(size, r["peak"])
            r["empty"] += not size
            r["batches"] += count
            r["items"] += lines
            if k % 10 == 0:
                r["added_batches"] += count
                r["added_items"] += lines
            if size:
                r["global_batches"] += count
                r["global_items"] += lines
            stamps = [(sku, t) for sku, price, t in page]
            for name, entries in (
                ("ids", [row[0] for row in page]),
                ("pairs", [(sku, price) for sku, price, t in page]),
                ("stamps", stamps),
            ):
                length = len(json.dumps(entries, separators=(",", ":")).encode("ascii"))
                r[name + "_body"] += length
                r["delivered_" + name] += length * count
                if name != "stamps":
                    r["covered_" + name] += length * count if size else 0
            restored += second[k]
            size = len(
                json.dumps([prior, stamps], separators=(",", ":")).encode("ascii")
            )
            r["restored_slots"] += restored
            r["restored_body"] += size * restored
            r["restored_first_body"] += size
            prior = stamps
        return {"counts": r, "hist": hist}


def replay(root, key):
    run = Replay()
    with patch.object(f, "product", run.product):
        _, part = f.replay((root, key))
    return run.finish(part["coverage"]["rows"])


def collect(root):
    return {
        "plan": f.history.digest(PLAN),
        "source": history.PIN,
        "parts": {k: replay(root, k) for k in history.MONTHS},
    }


def combine(doc, months=history.MONTHS):
    counts = Counter()
    hist = Counter()
    peak = 0
    for key in months:
        row = doc["parts"][key]
        counts.update(row["counts"])
        hist.update(row["hist"])
        peak = max(peak, row["counts"]["peak"])
    counts["peak"] = peak
    return counts, hist


def cases(c):
    """Global costs are public GETs, account batches after enrollment, item rows."""
    return {
        "batch": (0, c["batches"], c["items"]),
        "any": (c["batches"], c["global_batches"], c["global_items"]),
        "ids": (c["batches"], c["selected_batches"], c["selected_items"]),
        "stamps": (
            c["batches"],
            c["stamp_batches"],
            c["selected_items"] - c["unnecessary"],
        ),
        "prices": (c["batches"], 0, 0),
        "fallback": (
            c["batches"],
            c["added_batches"] + c["selected_batches"] - c["checked_batches"],
            c["added_items"] + c["selected_items"] - c["checked_items"],
        ),
        "restore": (c["restored_slots"], c["restored_batches"], c["restored_items"]),
    }


def shared_bytes(c, common_bytes, *, registrations=True):
    """Sensitivity only. Identical per-request overhead plus compact public bodies."""
    require(type(common_bytes) is int and common_bytes >= 0)
    extra = common_bytes * (c["active_slots"] + (c["initial"] if registrations else 0))
    return {
        kind: extra + c[kind] for kind in ("catalog_sent", "pool_sent", "delta_body")
    }


def verify(doc):
    require(set(doc) == {"source", "plan", "parts"} and doc["source"] == history.PIN)
    require(doc["plan"] == f.history.digest(PLAN))
    require(set(doc["parts"]) == set(history.MONTHS))
    previous = history.load()["parts"]
    for key, row in doc["parts"].items():
        require(set(row) == {"counts", "hist"})
        c, h = row["counts"], row["hist"]
        require(set(c) == set(FIELDS) and set(h) == set(map(str, CUTS)))
        for part in (c, h):
            require(all(type(value) is int and value >= 0 for value in part.values()))
        old = previous[key]["coverage"]
        for name, source in [
            ("watches", "watches"),
            ("opportunities", "opportunity"),
            ("events", "rows"),
            ("short", "short"),
            ("before_return", "before_return"),
        ]:
            require(c[name] == old[source])
        counts = dict(zip(scale.NAMES, scale.PARTS[key], strict=True))
        for name, source in [
            ("initial", "initial"),
            ("batches", "aligned"),
            ("items", "raw_aligned"),
            ("baseline", "aligned_hit"),
        ]:
            require(c[name] == counts[source])
        slots = c["active_slots"]
        require(h["0"] == c["empty"] and sum(h.values()) == slots)
        require(c["peak"] <= c["published"] <= c["changes"] <= c["events"])
        require(c["unknown"] <= c["changes"])
        require(
            c["peak"] <= c["products"]
            and h[str(max(k for k in CUTS if k <= c["peak"]))] > 0
        )
        require(sum(int(k) * v for k, v in h.items()) <= c["published"])
        require(
            c["published"]
            <= sum(
                min(b - 1, c["peak"]) * h[str(a)]
                for a, b in zip(CUTS, (*CUTS[1:], c["peak"] + 1), strict=True)
            )
        )
        require(
            c["baseline"]
            == c["first"]
            == c["priced"]
            == c["repaired"]
            <= c["price_reads"]
            <= c["opportunities"]
        )
        require(
            c["partial"] <= c["restored"] <= c["baseline"]
            and c["late"] <= c["baseline"]
        )
        require(
            c["restored_short"] <= c["short_first"] <= c["short"]
            and c["short_first"] <= c["baseline"]
        )
        require(c["under60"] <= c["baseline"])
        require(c["before_return_first"] <= min(c["before_return"], c["baseline"]))
        require(c["distinct_reads"] <= min(c["price_reads"], c["stamp_batches"]))
        require(
            c["checked_batches"]
            <= min(c["added_batches"], c["selected_batches"], c["checked_items"])
        )
        require(c["checked_items"] <= min(c["added_items"], c["selected_items"]))
        require(
            c["stamp_batches"]
            <= c["selected_batches"]
            <= c["global_batches"]
            <= c["batches"]
            <= c["restored_slots"]
        )
        require(c["selected_items"] <= c["global_items"] <= c["items"])
        for _, requests, items in cases(c).values():
            require(0 <= requests <= items)
        for name in ("ids", "pairs"):
            require(
                c["delivered_" + name] - c["covered_" + name]
                == 2 * (c["batches"] - c["global_batches"])
            )
        require(
            c["restored_first_body"] >= c["stamps_body"] >= c["ids_body"] >= 2 * slots
        )
        require(c["restored_body"] >= c["delivered_stamps"] >= c["delivered_ids"])
        require(c["delivered_pairs"] >= c["delivered_ids"])
        require(
            c["pool_body"] <= c["catalog_body"]
            and c["pool_rows"] <= min(c["catalog_rows"], c["items"])
        )
        for mode in ("catalog", "pool"):
            require(c[mode + "_rows"] * 6 <= c[mode + "_body"])
            require(1 <= c[mode + "_fresh"] <= slots)
            require(c[mode + "_sent"] <= c[mode + "_body"])
        require(c["delta_sent"] <= c["delta_body"] <= c["catalog_body"])
        require(c["delta_rows"] <= c["products"] + c["published"])
    return doc


def load():
    require(f.history.digest(OUT) == PIN)
    data = verify(json.loads(OUT.read_bytes()))
    require(f.raw(data) == OUT.read_bytes())
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    args = parser.parse_args()
    doc = load()
    if args.archives:
        require(f.raw(verify(collect(args.archives))) == OUT.read_bytes())
    for months in (history.MONTHS, history.MONTHS[1:]):
        c, h = combine(doc, months)
        print(months, dict(c))
        print("bucket counts", dict(h))
        print("arm public private_batches private_items including_initial")
        for mode, (pub, private, items) in cases(c).items():
            print(mode, pub, private, items, pub + private + c["initial"])
        for amount in (0, 100, 300, 1200):
            print("public body plus common bytes", amount, shared_bytes(c, amount))


if __name__ == "__main__":
    main()
