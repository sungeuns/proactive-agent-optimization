"""A bounded public change feed over recorded diesel prices. One reader, many watches."""

import argparse
import hashlib
import json
import random
from bisect import bisect_left, bisect_right
from collections import Counter, OrderedDict, deque
from typing import NamedTuple
from xml.etree import ElementTree
from zipfile import ZipFile

from . import station_history as history

REPORT = history.ROOT / "results/feed-retention.json"
WEEK = history.WEEK
DELAY = history.DELAY
STARTS = tuple(s + k * WEEK for s in history.BLOCKS[1:] for k in range(4))
# Each arrival has an independent public revision. Repeated reads of a revision
# do not cause another fresh price check.
METHODS = (
    "head",
    "latest",
    "drops",
    "cursor",
    "pending",
    "pending_drops",
    "backfill",
    "cuts_first",
    "newest_cursor",
)


class Event(NamedTuple):
    at: int
    key: int
    total: int | None
    cut: bool


def week_data(traces, start):
    """Include changes from stations that supplied no valid enrollment price."""
    events, watches = [], {}
    for key, data in enumerate(traces):
        window = history.window(data, start)
        if window is not None:
            watches[key] = window
        _, times, amounts = data
        for i in range(bisect_right(times, start), bisect_left(times, start + WEEK)):
            old = amounts[i - 1] if i else None
            value = amounts[i]
            drop = value is not None and (old is None or value < old)
            events.append(Event(times[i] - start, key, value, drop))
    return sorted(events), watches


def load(path=history.ARCHIVE):
    if hashlib.sha256(path.read_bytes()).hexdigest() != history.DIGEST:
        raise ValueError("Expected the pinned 2025 archive")
    traces, seen = [], set()
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            ident = station.attrib["id"]
            if ident in seen:
                raise ValueError("Station repeated")
            seen.add(ident)
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                data = history.trace(station)
                if data:
                    traces.append(data)
            station.clear()
    random.Random(61226).shuffle(traces)
    return traces


def pages(events, method, limit, period, *, lag=0, phase=0, burst=None):
    """Yield poll time, *new* entries, transmitted rows and live queue size.

    Head modes show the newest N. A row pushed below the head can never
    return, since the number of newer distinct stations never decreases.
    Only fresh arrivals can therefore be new to this reader. Reconstruct
    full-page transfer under a perfect conditional GET when unchanged.
    Cursor modes transmit once and remove pending entries.
    """
    if (
        method not in METHODS
        or min(period, limit) < 1
        or not 0 <= phase < period
        or lag < 0
        or (
            burst is not None
            and (method in ("head", "latest", "drops") or burst < limit)
        )
    ):
        raise ValueError("Unsupported policy or clock")
    index = 0
    queue = deque()
    mapping = OrderedDict()
    n_head = 0
    refill, credit = limit, 0
    for now in range(phase or period, WEEK, period):
        if burst is not None:
            limit = min(burst, credit + refill)
        previous = index
        while index < len(events) and events[index].at + lag <= now:
            index += 1
        arrival = events[previous:index]
        if method in ("head", "drops"):
            if method == "drops":
                arrival = [r for r in arrival if r.cut]
            n_head = min(limit, n_head + len(arrival))
            yield now, arrival[-limit:], n_head if arrival else 0, 0
        elif method == "latest":
            fresh = {}
            for e in arrival:
                fresh.pop(e.key, None)
                fresh[e.key] = e
                mapping[e.key] = None
            yield (
                now,
                list(fresh.values())[-limit:],
                min(limit, len(mapping)) if arrival else 0,
                0,
            )
        elif method in ("cursor", "newest_cursor"):
            queue.extend(arrival)
            take = queue.popleft if method == "cursor" else queue.pop
            rows = [take() for _ in range(min(limit, len(queue)))]
            if method == "newest_cursor":
                rows.reverse()
            credit = limit - len(rows)
            yield now, rows, len(rows), len(queue)
        else:
            if method in ("backfill", "cuts_first"):
                # Give current revisions priority. Spare slots go to the oldest
                # outstanding station. Its new quote supersedes the old one.
                latest = {}
                for e in arrival:
                    mapping.pop(e.key, None)
                    latest.pop(e.key, None)
                    latest[e.key] = e
                recent = list(latest.values())
                if method == "cuts_first":
                    recent.sort(key=lambda r: r.cut)  # stable, take the suffix
                rows = recent[-limit:]
                for _ in range(min(limit - len(rows), len(mapping))):
                    rows.append(mapping.popitem(last=False)[1])
                for e in sorted(recent[:-limit], key=lambda r: r.at):
                    mapping[e.key] = e
                credit = limit - len(rows)
                yield now, rows, len(rows), len(mapping)
                continue
            for e in arrival:
                if method == "pending_drops" and not e.cut:
                    mapping.pop(e.key, None)
                else:
                    # Preserve the first outstanding place, replace the quote.
                    mapping[e.key] = e
            rows = [
                mapping.popitem(last=False)[1] for _ in range(min(limit, len(mapping)))
            ]
            credit = limit - len(rows)
            yield now, rows, len(rows), len(mapping)


def first_end(w):
    if w.first is None:
        return None
    for tick, value in zip(w.times, w.totals, strict=True):
        if tick > w.first and (value is None or value > w.ceiling):
            return tick
    return WEEK


def score(events, watches, method, limit, period, **options):
    """A simulated receiver stops on its first display. Never display a hint."""
    budget = 2
    reads = Counter()
    newest = {}
    stats = Counter(
        dict.fromkeys(
            (
                "polls",
                "rows",
                "new",
                "peak_queue",
                "largest_page",
                "last_queue",
                "checks",
                "wrong",
                "exact",
                "first_window",
                "fast",
                "stale_checks",
                "superseded",
            ),
            0,
        )
    )
    exact, first, fast, stopped = set(), set(), set(), set()
    for now, items, sent, left in pages(events, method, limit, period, **options):
        stats["polls"] += 1
        stats["rows"] += sent
        stats["largest_page"] = max(stats["largest_page"], sent)
        stats["new"] += len(items)
        stats["peak_queue"] = max(stats["peak_queue"], left)
        stats["last_queue"] = left
        if now + DELAY >= WEEK:
            continue
        # Oldest-to-newest within a page. Combine same-station requests.
        for key, event in {e.key: e for e in items}.items():
            if event.at <= newest.get(key, -1):
                stats["superseded"] += 1
                continue
            newest[key] = event.at
            w = watches.get(key)
            if w is None or key in stopped or reads[key] >= budget:
                continue
            if event.total is None or event.total > w.ceiling:
                continue
            reads[key] += 1
            stats["checks"] += 1
            price = w.current(now)
            if price is None or price > w.ceiling:
                stats["stale_checks"] += 1
                continue
            stopped.add(key)
            shown = now + DELAY
            if w.current(shown) != price:
                stats["wrong"] += 1
                continue
            exact.add(key)
            if shown < first_end(w):
                first.add(key)
                if shown - w.first < 900:
                    fast.add(key)
    stats.update(exact=len(exact), first_window=len(first), fast=len(fast))
    return stats, (exact, first, fast)


def summarize(weeks, limit, period, *, lag=0, phase=0, burst=None):
    modes = (
        METHODS if burst is None else ("head", "cursor", "newest_cursor", "cuts_first")
    )
    rows = {mode: Counter() for mode in modes}
    for events, watches in weeks:
        for mode in modes:
            stats, cases = score(
                events,
                watches,
                mode,
                limit,
                period,
                lag=lag,
                phase=phase,
                burst=None if mode == "head" else burst,
            )
            if mode == "head":
                base = cases
            for measure, treatment, control in zip(
                ("exact", "first", "fast"), cases, base, strict=True
            ):
                stats[measure + "_won"] = len(treatment - control)
                stats[measure + "_lost"] = len(control - treatment)
            for metric in ("peak_queue", "largest_page"):
                stats[metric] = max(stats[metric], rows[mode].pop(metric, 0))
            rows[mode].update(stats)
    return {
        "limit": limit,
        "period": period,
        "lag": lag,
        "phase": phase,
        "rows": rows,
        "burst": burst,
    }


def threshold(weeks, cents):
    result = []
    for events, watches in weeks:
        panel = {}
        for key, w in watches.items():
            ceiling = w.totals[0] - cents
            first = next(
                (
                    t
                    for t, p in zip(w.times, w.totals, strict=True)
                    if p and p <= ceiling
                ),
                None,
            )
            panel[key] = w._replace(ceiling=ceiling, first=first)
        result.append((events, panel))
    return result


def population(weeks):
    result = Counter()
    for events, watches in weeks:
        result["changes"] += len(events)
        result["watched_changes"] += sum(e.key in watches for e in events)
        result["cut_or_restored"] += sum(e.cut for e in events)
        result["watches"] += len(watches)
        for w in watches.values():
            if w.first is not None:
                result["eligible"] += 1
                result["under_hour"] += int(first_end(w) - w.first < 3600)
    return result


def run(traces):
    weeks = [week_data(traces, start) for start in STARTS]
    alternate = [
        (sorted(events, key=lambda e: (e.at, -e.key)), watches)
        for events, watches in weeks
    ]
    if max(len(events) for events, _ in weeks) >= 100000:
        raise ValueError("Control head cannot fit the whole week")
    out = {
        "blocks": [
            summarize(weeks[i : i + 4], 30, 900)
            | {"population": population(weeks[i : i + 4])}
            for i in (0, 4, 8)
        ],
        "burst": [summarize(weeks, 30, 900, burst=n) for n in (60, 120, 240, 500)],
        "archive": history.DIGEST,
        "stations": len(traces),
        "weeks": len(weeks),
        "population": population(weeks),
        "main": [
            summarize(weeks, limit, period)
            for period in (300, 900, 3600, 21600)
            for limit in (10, 30, 100, 500)
        ],
        "unlimited": [
            summarize(weeks, 100000, period)["rows"]["head"] | {"period": period}
            for period in (300, 900, 3600, 21600)
        ],
        "sensitivity": {
            "late": summarize(weeks, 30, 900, lag=600),
            "shift": summarize(weeks, 30, 900, phase=450),
            "reverse_ties": summarize(alternate, 30, 900),
        },
    }
    for value in (10, 40):
        panel = threshold(weeks, value)
        out["sensitivity"][f"save_{value}"] = summarize(panel, 30, 900) | {
            "population": population(panel)
        }
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = run(load())
    payload = json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n"
    if args.check:
        if REPORT.read_text(encoding="utf-8") != payload:
            raise SystemExit("Changed retention totals")
    else:
        REPORT.write_text(payload, encoding="utf-8")
    print(report["population"])
