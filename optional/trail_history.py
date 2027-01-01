"""Single-URL change files across real observed prices. Emit only aggregates."""

import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

from optional import pulse_history as p

REPORT = p.REPORT.with_name("trail-history.json")
INTRADAY = REPORT.with_name("trail-history-spot.json")
SITE = "https://offerwatch.invalid"
DAY = 86400
MODES = (
    "board",
    "pulse",
    "four",
    "eight",
    "sixteen",
    "twentyfour",
    "thirtytwo",
    "hundred",
    "chain",
)
WOO = REPORT.with_name("board-woo.json")
WIDTHS = (1, 5, 20)


def require(ok):
    if not ok:
        raise ValueError("inconsistent trail replay")


def size(data):
    return len(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()) + 1


def row(i, amt, end, retail):
    return [10 + i, f"BOARD-{i + 1:03}", amt, 250 if retail and amt < 2000 else 0, end]


def version(i):
    return f"{i:032x}"


def decoded(body, rows):
    """Count the bytes sent and extract the actual serialized tags and public row slots."""
    wire = (json.dumps(body, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    value = json.loads(wire)
    old = value["from"]
    tags = old if type(old) is list else ([old] if old else [])
    selected = []
    for record in value["rows"]:
        i = record[0] - 10
        require(0 <= i < len(rows) and record == rows[i] and i not in selected)
        selected.append(i)
    require(bool(tags) == bool(selected))
    return len(wire), tags, selected


def build(timeline, start, period, retail):
    """A changelog truncation cannot be mistaken for a usable predecessor."""
    end = start + period * len(timeline) + 120
    prior = None
    rev = 0
    history = []
    for tick, amounts in enumerate(timeline):
        require(len(amounts) == 100)
        now = start + period * tick
        rows = [row(i, v, end, retail) if v else None for i, v in enumerate(amounts)]
        changes = {
            i for i in range(100) if prior is not None and amounts[i] != prior[i]
        }
        removed = {i for i in changes if not amounts[i]}
        if prior is None or changes:
            if prior is not None:
                history.append((version(rev), changes, removed))
                history = history[-4:]
            rev += 1
        tag = version(rev)
        prior = amounts
        base = {"origin": SITE, "at": now, "read": now, "tag": tag}
        sheet = {
            "format": "offerwatch-kr-1",
            "origin": SITE,
            "read": now,
            "tag": tag,
            "rows": [r for r in rows if r],
        }
        payloads = {
            "board": (0, [], []),
            "pulse": (size({"format": "ow-signal-1", **base}), [], []),
        }
        for name, limit, depth in (
            ("four", 4, 1),
            ("eight", 8, 1),
            ("sixteen", 16, 1),
            ("twentyfour", 24, 1),
            ("thirtytwo", 32, 1),
            ("hundred", 100, 1),
            ("chain", 16, 4),
        ):
            union = set()
            tags = []
            for prev, changed, missing in reversed(history[-depth:]):
                if missing or len(union | changed) > limit:
                    break
                union.update(changed)
                tags.append(prev)
            target = sorted(union)
            body = {
                "format": "ow-trail-1",
                **base,
                "from": tags if depth > 1 else (tags[0] if tags else None),
                "rows": [rows[i] for i in target],
            }
            payloads[name] = decoded(body, rows)
        yield {
            "tag": tag,
            "prices": amounts,
            "rows": rows,
            "sheet": size(sheet),
            "payloads": payloads,
            "changed": len(changes),
            "removed": len(removed),
        }


@cache
def woo_bytes():
    raw = json.loads(WOO.read_bytes())["phases"]["base"]["scans"]["include100"]
    return raw["calls"][0][-1] - 1


def size_direct(widths):
    woo = woo_bytes()
    return sum(((woo * n + 99) // 100 + 1) * freq for n, freq in widths.items())


def replay(timeline, start, period, profiles, retail=False):
    frames = list(build(timeline, start, period, retail))
    record = Counter(ticks=len(frames))
    for frame in frames:
        record["revisions"] += bool(frame["changed"])
        record["changed_rows"] += frame["changed"]
        record["removed_rows"] += frame["removed"]
        record["wide"] += frame["changed"] > 4
        record["deletions"] += bool(frame["removed"])
        record["connectable"] += bool(frame["payloads"]["four"][1])
        record["unavailable"] += frame["prices"].count(0)
    return {
        "observations": dict(record),
        "profiles": {
            str(k): calculate(frames, people) for k, people in profiles.items()
        },
        "outage": calculate(frames, profiles[5], True),
    }


def calculate(frames, people, outage=False):
    """All devices on one page see the same revisions. Count their GETs separately."""
    n = len(people)
    weights = Counter(i for group in people for i in group)
    widths = Counter(map(len, people))
    require(n and max(weights) < 100 and min(weights) >= 0)
    count = sum(weights.values())
    total = Counter(people=n, watches=count)
    costs = {k: Counter() for k in MODES}
    previous = None
    unchecked = None
    silent = None
    silent_tag = None
    for j, frame in enumerate(frames):
        if outage and j % 12 in (3, 4, 5):
            total["offline"] += 1
            continue
        prices = frame["prices"]
        total["online"] += 1
        total["direct_get"] += n
        total["direct_weak_bytes"] += size_direct(widths)
        # Compact control for the same 5-field rows. A missing row is explicit.
        lengths = [size(r) - 1 for r in frame["rows"]]
        total["compact_bytes"] += (
            sum(lengths[i] * w for i, w in weights.items()) + count + 2 * n
        )
        for group in people:
            if not previous or any(prices[i] != previous["prices"][i] for i in group):
                total["conditional_get_body"] += 1
                total["conditional_bytes"] += (
                    sum(lengths[i] for i in group) + len(group) + 2
                )
        total["checked"] += count
        unknown = sum(w for i, w in weights.items() if not prices[i])
        total["unknown"] += unknown
        if unknown:
            total["unknown_get"] += sum(
                any(not prices[i] for i in group) for group in people
            )
        tag = frame["tag"]
        for name, result in costs.items():
            length, tags, indices = frame["payloads"][name]
            same = previous and previous["tag"] == tag
            full = not previous or name == "board"
            if previous and name != "board":
                result["signal_get"] += n
                result["signal_bytes"] += n * length
                if name == "four" and j % 7 == 0:
                    result["rejects"] += n
                    if same or previous["tag"] in tags:
                        result["extra_get"] += n
                        result["extra_bytes"] += frame["sheet"] * n
                if same:
                    require(prices == previous["prices"])
                    result["same"] += n
                elif previous["tag"] in tags:
                    computed = list(previous["prices"])
                    for i in indices:
                        computed[i] = prices[i]
                    require(tuple(computed) == prices)
                    result["patched"] += n
                else:
                    full = True
            if full:
                result["sheets"] += n
                result["sheet_bytes"] += n * frame["sheet"]
        # Two failure controls. One ignores the predecessor after reconnect.
        # The second suppresses changed rows in a syntactically valid publication.
        if previous is None:
            unchecked = list(prices)
            silent = list(prices)
        elif previous["tag"] != tag:
            _, tags, indices = frame["payloads"]["four"]
            if not tags:
                unchecked = list(prices)
            else:
                for i in indices:
                    unchecked[i] = prices[i]
            if silent_tag not in tags:
                silent = list(prices)
            elif len(indices) == 1:
                silent[indices[0]] = prices[indices[0]]
            else:
                for i in indices[1:]:
                    silent[i] = prices[i]
                total["incomplete"] += 1
        for key, values in (
            ("ignored_predecessor", unchecked),
            ("missing_row", silent),
        ):
            total[key] += sum(w for i, w in weights.items() if values[i] != prices[i])
        previous = frame
        silent_tag = tag
    for result in costs.values():
        result["get"] = result["sheets"] + result["signal_get"]
        result["bytes"] = result["sheet_bytes"] + result["signal_bytes"]
        result["plus_unknown_get"] = result["get"] + total["unknown_get"]
        result["with_woo_retry_bytes"] = result["bytes"] + total["unknown"] * 729
        result["with_rejections_get"] = result["get"] + result["extra_get"]
        result["with_rejections_bytes"] = result["bytes"] + result["extra_bytes"]
    return {"base": dict(total), "costs": {k: dict(v) for k, v in costs.items()}}


def baskets():
    return {
        width: [tuple((i + x) % 100 for x in range(width)) for i in range(100)]
        for width in WIDTHS
    }


def retail(folder):
    results = {}
    for month in list(p.board.MONTHS)[1:]:
        ranked, scheduled, prices = p.read_retail(folder / (month + ".csv.gz"), month)
        head = ranked[:100]
        mapping = {k: i for i, k in enumerate(head)}
        profiles = baskets()
        profiles["members"] = [
            tuple(mapping[k] for k, _, _ in group)
            for _, group in scheduled
            if all(k in mapping for k, _, _ in group)
        ]
        timeline = [tuple(day.get(k, 0) for k in head) for day in prices]
        start = int(
            datetime.strptime(month + "-16", "%Y-%b-%d")
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )
        results[month] = {
            "source": p.board.MONTHS[month],
            "cohort": len(scheduled),
            **replay(timeline, start, DAY, profiles, True),
        }
        print(month, results[month]["observations"], flush=True)
    return results


def spot_sequences(folder):
    path = folder / (p.MONTH + ".tsv.zst")
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == p.SOURCES[p.MONTH][1]
        )
    products = defaultdict(dict)
    with subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE) as proc:
        for line in proc.stdout:
            if (
                line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                and b"\tLinux/UNIX\t" in line
            ):
                k, t, unit = p.spot.point(line, p.MONTH)
                if re.fullmatch("(apne2|euc1|use1)-az[0-9]+", k[0]):
                    require(products[k].setdefault(t, unit) == unit)
        require(proc.wait() == 0)
    sequences = []
    for product in sorted(products):
        if 0 not in products[product]:
            continue
        series = []
        for t, amount in sorted(products[product].items()):
            if not series or series[-1][1] != amount:
                series.append((t, amount))
        sequences.append(series)
    require(len(sequences) == 7039 and sum(len(s) - 1 for s in sequences) == 770939)
    return sequences


def pick(sequences):
    pages = [sequences[i : i + 100] for i in range(0, len(sequences) - 99, 100)]
    ranked = sorted(pages, key=training)
    return {"low": ranked[0], "middle": ranked[len(ranked) // 2], "high": ranked[-1]}


def training(page):
    return sum(0 < t < 7 * DAY for series in page for t, v in series)


def snapshots(page, period):
    snapshots = []
    cursor = [0] * 100
    for tick in range(7 * DAY, 31 * DAY, period):
        values = []
        for i, series in enumerate(page):
            while cursor[i] + 1 < len(series) and series[cursor[i] + 1][0] <= tick:
                cursor[i] += 1
            values.append(series[cursor[i]][1])
        snapshots.append(tuple(values))
    return snapshots


def offers(series):
    """Every contiguous interval at least 1% below the UTC day opening."""
    clock = 0
    for d in range(7, 31):
        while clock + 1 < len(series) and series[clock + 1][0] <= d * DAY:
            clock += 1
        cap = series[clock][1] * 99 // 100
        opening = None
        while clock + 1 < len(series) and series[clock + 1][0] < (d + 1) * DAY:
            clock += 1
            t, price = series[clock]
            if price <= cap and opening is None:
                opening = t
            if price > cap and opening is not None:
                yield opening, t
                opening = None
        if opening is not None:
            yield opening, (d + 1) * DAY


def deadlines(page, frames, period, interrupted):
    paths = {k: {} for k in ("direct", "pulse", "four", "sixteen", "hundred", "chain")}
    previous = None
    for i, frame in enumerate(frames):
        if interrupted and i % 12 in (3, 4, 5):
            continue
        tick = 7 * DAY + i * period
        for method, visits in paths.items():
            extra = False
            if previous and method != "direct" and previous != frame["tag"]:
                extra = previous not in frame["payloads"][method][1]
            visits[tick] = 2 * (3 + extra)
        previous = frame["tag"]
    count = Counter()
    for series in page:
        for start, end in offers(series):
            count["opportunities"] += 1
            count["short"] += end - start < period
            first = ((start + period - 1) // period) * period
            for method, visits in paths.items():
                seen = next((t for t in range(first, end, period) if t in visits), None)
                if seen is None:
                    continue
                count[method + "_seen"] += 1
                done = seen + visits[seen]
                if done + 60 <= end:
                    count[method + "_timely"] += 1
                    count[method + "_quick"] += done <= start + 900
    return dict(count)


def spot_run(folder):
    seq = spot_sequences(folder)
    result = {"source": p.SOURCES[p.MONTH][1], "boards": {}}
    for name, page in pick(seq).items():
        stats = {"training": training(page)}
        start = 1720396800  # July 8, 2024 UTC
        for period in (3600, 900):
            timeline = snapshots(page, period)
            r = replay(timeline, start, period, baskets())
            frames = list(build(timeline, start, period, False))
            r["timing"] = deadlines(page, frames, period, False)
            r["offline_timing"] = deadlines(page, frames, period, True)
            stats[str(period)] = r
        result["boards"][name] = stats
        print(name, stats["training"], stats["3600"]["observations"], flush=True)
    return result


def combine(entries):
    base = Counter()
    costs = {k: Counter() for k in MODES}
    for entry in entries:
        base.update(entry["base"])
        for k, v in entry["costs"].items():
            costs[k].update(v)
    return base, costs


def verify_entry(entry, obs, outage=False):
    base = Counter(entry["base"])
    costs = entry["costs"]
    require(set(entry) == {"base", "costs"} and set(costs) == set(MODES))
    require(all(type(v) is int and v >= 0 for v in base.values()))
    n = base["people"]
    requests = base["direct_get"]
    require(n > 0 and n <= base["watches"] <= 100 * n)
    require(
        requests == base["online"] * n
        and base["checked"] == base["online"] * base["watches"]
    )
    require(base["online"] + base["offline"] == obs["ticks"])
    require(
        base["conditional_bytes"] <= base["compact_bytes"]
        and base["conditional_get_body"] <= requests
    )
    require(base["unknown_get"] <= base["unknown"] <= base["checked"])
    require(
        base["missing_row"] <= base["checked"]
        and base["ignored_predecessor"] <= base["checked"]
    )
    if not outage:
        require(base["ignored_predecessor"] == base["offline"] == 0)
        require(costs["pulse"]["sheets"] == n * (1 + obs["revisions"]))
        require(costs["hundred"]["sheets"] == n * (1 + obs["deletions"]))
    for name, counts in costs.items():
        require(all(type(v) is int and v >= 0 for v in counts.values()))
        r = Counter(counts)
        require(r["signal_get"] == (0 if name == "board" else requests - n))
        require(r["get"] == r["sheets"] + r["signal_get"] >= requests)
        require(r["sheets"] + r["patched"] + r["same"] == requests)
        require(r["bytes"] == r["sheet_bytes"] + r["signal_bytes"])
        require(r["with_woo_retry_bytes"] == r["bytes"] + 729 * base["unknown"])
        require(r["plus_unknown_get"] == r["get"] + base["unknown_get"])
        require(r["with_rejections_get"] == r["get"] + r["extra_get"])
        require(r["with_rejections_bytes"] == r["bytes"] + r["extra_bytes"])
        require(r["extra_get"] <= r["rejects"] <= r["signal_get"])
        if name != "board":
            require(r["same"] == costs["pulse"].get("same", 0))
    sequence = [costs[k]["sheets"] for k in MODES[1:-1]]
    require(sequence == sorted(sequence, reverse=True))
    require(costs["chain"]["sheets"] <= costs["sixteen"]["sheets"])


def verify_trial(trial, ticks, retail=False):
    obs = trial["observations"]
    require(obs["ticks"] == ticks and 0 <= obs["deletions"] <= obs["revisions"] < ticks)
    require(obs["wide"] <= obs["revisions"] <= obs["changed_rows"])
    require(obs["removed_rows"] <= obs["unavailable"])
    profiles = trial["profiles"]
    require(
        set(profiles) == ({"1", "5", "20", "members"} if retail else {"1", "5", "20"})
    )
    for k, entry in profiles.items():
        verify_entry(entry, obs)
        if k != "members":
            width = int(k)
            require(
                entry["base"]["people"] == 100
                and entry["base"]["watches"] == width * 100
            )
            require(entry["base"]["unknown"] == width * obs["unavailable"])
            for mode in MODES:
                require(
                    entry["costs"][mode]["bytes"]
                    == profiles["1"]["costs"][mode]["bytes"]
                )
    verify_entry(trial["outage"], obs, True)
    if not retail:
        require(obs["removed_rows"] == obs["unavailable"] == 0)
        for source in ("timing", "offline_timing"):
            result = Counter(trial[source])
            for mode in ("direct", "pulse", "four", "sixteen", "hundred", "chain"):
                require(
                    result[mode + "_quick"]
                    <= result[mode + "_timely"]
                    <= result[mode + "_seen"]
                    <= result["opportunities"]
                )
                require(result[mode + "_seen"] == result["direct_seen"])
                require(result[mode + "_timely"] <= result["direct_timely"])
        require(
            trial["timing"]["opportunities"] == trial["offline_timing"]["opportunities"]
        )


def verify(shop, market):
    require(list(shop) == list(p.board.MONTHS)[1:])
    for month, trial in shop.items():
        require(trial["source"] == p.board.MONTHS[month])
        verify_trial(trial, 14, True)
    require(market["source"] == p.SOURCES[p.MONTH][1])
    boards = market["boards"]
    require(list(boards) == ["low", "middle", "high"])
    training_counts = [v["training"] for v in boards.values()]
    require(training_counts == sorted(training_counts))
    for data in boards.values():
        for period in ("3600", "900"):
            verify_trial(data[period], 24 * DAY // int(period))
        require(
            data["3600"]["timing"]["opportunities"]
            == data["900"]["timing"]["opportunities"]
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    parser.add_argument("--spot", type=Path)
    args = parser.parse_args()
    shop = json.loads(REPORT.read_bytes())
    market = json.loads(INTRADAY.read_bytes())
    verify(shop, market)
    if args.cosmetics:
        require(retail(args.cosmetics) == shop)
    if args.spot:
        require(spot_run(args.spot) == market)
    for name, records in [
        ("members", [v["profiles"]["members"] for v in shop.values()])
    ] + [
        (s, [v[s]["profiles"]["1"] for v in market["boards"].values()])
        for s in ("3600", "900")
    ]:
        base, costs = combine(records)
        print(
            name,
            base["direct_get"],
            {
                k: (v["plus_unknown_get"], v["with_woo_retry_bytes"])
                for k, v in costs.items()
            },
        )


if __name__ == "__main__":
    main()
