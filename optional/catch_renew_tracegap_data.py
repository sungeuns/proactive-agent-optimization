"""Deterministic seller outages on recorded public prices. Offline aggregate checks only by default."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import pairwise
from multiprocessing import get_context
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
from zlib import crc32

from . import catch_renew_handoff_data as gas
from . import catch_renew_spacing as digital

ROOT = gas.ROOT
PLAN = ROOT / "research/catch-renew-tracegap-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-tracegap-data.json"
PIN = "8425816995186077967a7081a78db5c028559522aa2dbe6ef8f2711ffdc67b7b"
N = 12
LOSSES = (1, 2, 4, 8)
WATCH = 4
MODES = (
    "ignore",
    "hold",
    "fresh",
    "one",
    "two",
    "adaptive",
    "budget",
    "all",
    "confirm",
)
KEYS = ("windows", "affected", "eligible", "target", "hiddenPrice", "hiddenStop")
PROBES = ("tp", "fp", "miss", "unknown", "queries", "rows")
GROUPS = ("all", "affected", "hiddenStop")
COSTS = {mode: len(KEYS) + i * len(PROBES) for i, mode in enumerate(MODES)}
WIDTH = len(KEYS) + len(PROBES) * len(MODES)
DAY = gas.price.DAY
CLOCK = gas.price.fuel.station
DAYS = gas.DAYS | gas.price.TRANSITIONS
DIGITAL = "SteamCozy"
DIGITAL_URL = "https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data"


def check(ok):
    if not ok:
        raise ValueError("check trace replay, prices and loss accounting")


def sha(raw):
    return sha256(raw).hexdigest()


def sources():
    raw = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(raw.count(tag) == 1)
    return {
        "plan": sha(PLAN.read_bytes()),
        "script": sha(raw.replace(tag, b"PIN = " + b'""')),
        "archives": gas.ARCHIVES,
        "calendar": sha(digital.INPUTS.read_bytes()),
        "parsers": {
            m.__name__: sha(Path(m.__file__).read_bytes())
            for m in (
                digital,
                digital.earlier,
                digital.model,
                digital.earlier.source,
                gas,
                gas.price,
                CLOCK,
            )
        },
        "credit": [
            gas.sources()["credit"]
            | {
                "changes": "Diesel quote and interruption sequences. Simulated consent, loss and recovery. 2018–2021 integers use 1000 units per euro."
            },
            {
                "source": "SteamCozy price snapshots, 2026-10 to 2026-11",
                "url": DIGITAL_URL,
                "changes": "First 60 scans in the stored interval. Aggregated continuous paid-price traces only.",
            },
        ],
        "group": N,
        "oneIn": WATCH,
        "lengths": list(LOSSES),
    }


def encode(levels):
    """The final price is above budget (+), affordable (=) or unavailable (!)."""
    cap = levels[0]
    check(len(levels) == N and cap > 0 and min(levels) >= 0)
    return "".join("!" if not p else "+" if p > cap else "=" for p in levels)


def add(sample, levels, key):
    token = crc32(key.encode())
    # The two high bits select affected watches. 2520 is divisible by 10, 9, 7 and 3.
    check(WATCH == 4)
    bucket = token >> 30
    code = 0 if bucket else 1 + (token & 0xFFFF) % 2520
    sample[(encode(levels), code)] += 1


def episodes(row, year, stats):
    prices = {}
    starts = set()
    activity = Counter()
    bad = False
    for el in row.findall('./prix[@id="1"]'):
        check(el.get("nom") == "Gazole")
        t = CLOCK.instant(el.attrib["maj"])
        raw = el.attrib["valeur"]
        p = int(raw) if year in gas.OLD else CLOCK.amount(raw)
        if p <= 0 or prices.setdefault(t, p) != p:
            bad = True
    for tag, key in (('./rupture[@id="1"]', "outages"), ("fermeture", "closures")):
        for el in row.findall(tag):
            if not el.attrib:
                continue
            stats[key] += 1
            t = CLOCK.instant(el.attrib["debut"])
            starts.add(t)
            activity[t] += 1
            if el.get("fin"):
                end = CLOCK.instant(el.attrib["fin"])
                bad |= end <= t
                activity[end] -= 1
    if bad:
        stats["ambiguous"] += 1
        return []
    events = []
    state = 0
    for t in sorted(prices.keys() | activity.keys()):
        state += activity[t]
        check(state >= 0)
        if t in starts:
            events.append((t, 0))
        elif not state and t in prices:
            events.append((t, prices[t]))
        elif t in prices:
            stats["duringStop"] += 1
    return events


def fuel_file(root, year):
    source = root / "station-prices" / f"{year}.zip"
    check(sha(source.read_bytes()) == gas.ARCHIVES[year])
    changes = [CLOCK.instant(f"{year}-{day}T00:00:00") for day in DAYS[year]]
    samples = Counter()
    stats = Counter()
    seen = set()
    with (
        ZipFile(source) as archive,
        archive.open(f"PrixCarburants_annuel_{year}.xml") as stream,
    ):
        for _, row in ElementTree.iterparse(stream):
            if row.tag != "pdv":
                continue
            station = row.attrib["id"]
            check(station not in seen)
            seen.add(station)
            stats["rows"] += len(row.findall('./prix[@id="1"]'))
            if row.find('./horaires[@automate-24-24="1"]') is None:
                row.clear()
                continue
            stats["automatic"] += 1
            observations = episodes(row, year, stats)
            row.clear()
            stats["availableEvents"] += len(observations)
            stats["trailing"] += len(observations) % N
            for i in range(0, len(observations) - N + 1, N):
                frame = observations[i : i + N]
                times, levels = zip(*frame, strict=True)
                if not levels[0]:
                    stats["startStop"] += 1
                elif any(times[0] < t + DAY and t <= times[-1] for t in changes):
                    stats["clockChange"] += 1
                elif any(t - s > 3 * DAY for s, t in pairwise(times)):
                    stats["sparse"] += 1
                else:
                    stats["complete"] += 1
                    stats["withStop"] += int(0 in levels)
                    add(samples, levels, f"gas:{year}:{station}:{i}")
    stats["stations"] = len(seen)
    return collect(samples, stats)


def digital_file(root):
    files = digital.metadata()[:60]
    check(len(files) == 60 and len(files) % N == 0)
    samples = Counter()
    stats = Counter()
    for i, meta in enumerate(files):
        readings = digital.earlier.read(meta, stats, root / "renew-spacing")
        if i % N == 0:
            panel = {k: [abs(v)] for k, v in readings.items() if v}
            stats["starts"] += len(panel)
        else:
            for k in list(panel):
                amount = readings.get(k)
                if not amount:
                    del panel[k]
                    stats["incomplete"] += 1
                else:
                    panel[k].append(abs(amount))
        if i % N == N - 1:
            for k, series in panel.items():
                stats["complete"] += 1
                add(samples, series, f"digital:{k}:{i // N}")
    return collect(samples, stats)


def target(values):
    witness = False
    for v in values:
        if v == "!":
            witness = False
        elif v == "+":
            witness = True
    return values[-1] == "=" and witness


def recover(values, lo, hi, limit):
    """None signals missing evidence. Scan backwards until the first decisive row."""
    if values[-1] != "=":
        return False, 0
    reads = 0
    for i in range(len(values) - 2, 0, -1):
        if lo <= i < hi:
            if reads == limit:
                return None, reads
            reads += 1
        if values[i] != "=":
            return values[i] == "+", reads
    return False, reads


def score(values, lo, n):
    hi = lo + n
    lost = values[lo:hi]
    enough = values[-1] == "="
    truth = target(values)
    strict = (None if enough and n else truth, 0)
    skip = target(values[:lo] + values[hi:])
    methods = [(skip, 0), strict]
    methods.extend(recover(values, lo, hi, b) for b in (0, 1, 2, n))
    complete = methods[-1][0]
    fresh = methods[2][0]
    # Batch-recover only stale positive claims. A hidden rise can still go undetected.
    confirm = (complete, n) if skip and fresh is None else (fresh, 0)
    methods.extend(((complete, n if enough else 0), (complete, n), confirm))
    out = [1, int(n > 0), int(enough), int(truth), int("+" in lost), int("!" in lost)]
    for i, (vote, reads) in enumerate(methods):
        check(i == 0 or vote is None or vote == truth)
        calls = reads if i < 6 else int(reads > 0)
        out.extend(
            [
                int(vote and truth or False),
                int(vote and not truth or False),
                int(truth and not vote),
                int(vote is None),
                calls,
                reads,
            ]
        )
    return out


def as_dict(row):
    return dict(zip(KEYS, row[: len(KEYS)], strict=True)) | {
        key: dict(zip(PROBES, row[i : i + len(PROBES)], strict=True))
        for key, i in COSTS.items()
    }


def compare(samples, n):
    compact = Counter()
    for (pattern, seed), freq in samples.items():
        start = 1 + (seed - 1) % (N - n - 1) if seed else 0
        compact[pattern, start] += freq
    results = {tag: [0] * WIDTH for tag in GROUPS}
    for (pattern, start), freq in compact.items():
        values = score(pattern, start, n if start else 0)
        for key, active in zip(GROUPS, (True, start, values[5]), strict=True):
            if active:
                for i, x in enumerate(values):
                    results[key][i] += freq * x
    return {k: as_dict(v) for k, v in results.items()}


def collect(samples, stats):
    check(stats["complete"] == sum(samples.values()))
    return {
        "records": dict(stats),
        "trials": {str(k): compare(samples, k) for k in LOSSES},
    }


def task(spec):
    root, source = spec
    return digital_file(root) if source == DIGITAL else fuel_file(root, source)


def total(rows):
    values = list(rows)
    if isinstance(values[0], int):
        check(all(type(v) is int and v >= 0 for v in values))
        return sum(values)
    keys = set().union(*(v.keys() for v in values))
    return {key: total(v.get(key, 0) for v in values) for key in keys}


def raw(root):
    names = (*gas.ARCHIVES, DIGITAL)
    with ProcessPoolExecutor(max_workers=5, mp_context=get_context("spawn")) as pool:
        entries = dict(
            zip(names, pool.map(task, ((root, key) for key in names)), strict=True)
        )
    scans = entries.pop(DIGITAL)
    return {
        "sources": sources(),
        "years": entries,
        "diesel": total(entries.values()),
        "digital": scans,
    }


def verify_table(table, lost):
    w, a, e, t, hidden, stops = (table[k] for k in KEYS)
    check(w >= e >= t and w >= a >= max(hidden, stops))
    check(table.keys() == set(KEYS + MODES))
    for method in MODES:
        row = table[method]
        check(row.keys() == set(PROBES))
        tp, fp, miss, unknown, queries, reads = (row[k] for k in PROBES)
        check(tp + miss == t and tp + fp + unknown <= e)
        check(unknown <= a and queries <= reads <= a * lost)
        if method == "ignore":
            check(fp <= stops and miss <= hidden and unknown == 0)
        else:
            check(fp == 0 and miss <= unknown)
        if method in ("ignore", "hold", "fresh"):
            check(reads == 0)
        if method in ("adaptive", "budget", "all"):
            check(unknown == 0)
        if method in ("one", "two", "adaptive"):
            check(queries == reads)
    check(table["all"]["rows"] == a * lost and table["all"]["queries"] == a)
    check(table["budget"]["rows"] == table["hold"]["unknown"] * lost)
    check(table["budget"]["queries"] == table["hold"]["unknown"])
    check(table["one"]["rows"] == table["fresh"]["unknown"])
    check(table["two"]["rows"] == table["one"]["rows"] + table["one"]["unknown"])
    confirm = table["confirm"]
    check(confirm["tp"] == table["ignore"]["tp"])
    check(
        confirm["queries"]
        == confirm["tp"] - table["fresh"]["tp"] + table["ignore"]["fp"]
    )
    check(confirm["rows"] == confirm["queries"] * lost)
    check(confirm["queries"] + confirm["unknown"] == table["fresh"]["unknown"])
    for prev, cur in pairwise(MODES[1:-1]):
        check(table[prev]["tp"] <= table[cur]["tp"])
        check(table[prev]["unknown"] >= table[cur]["unknown"])
        check(table[prev]["rows"] <= table[cur]["rows"])


def verify_panel(data, fuel):
    stats = Counter(data["records"])
    if fuel:
        groups = sum(
            stats[k] for k in ("complete", "startStop", "sparse", "clockChange")
        )
        check(stats["availableEvents"] == stats["trailing"] + groups * N)
        check(stats["withStop"] <= stats["complete"])
    else:
        check(stats["starts"] == stats["incomplete"] + stats["complete"])
    trials = data["trials"]
    check(set(trials) == set(map(str, LOSSES)))
    for k, trial in trials.items():
        check(trial.keys() == set(GROUPS))
        full, affected, stop = (trial[key] for key in GROUPS)
        check(full["windows"] == stats["complete"] >= full["affected"])
        check(affected["windows"] == affected["affected"] == full["affected"])
        check(
            stop["windows"]
            == stop["hiddenStop"]
            == full["hiddenStop"]
            <= stats["withStop"]
        )
        check(affected["eligible"] == full["hold"]["unknown"])
        check(affected["target"] == full["hold"]["miss"])
        for group, entry in trial.items():
            verify_table(entry, int(k))
            if group != "hiddenStop":
                check(all(entry[key] == trials["1"][group][key] for key in KEYS[:4]))
        for method in MODES:
            for key in PROBES:
                check(stop[method][key] <= affected[method][key] <= full[method][key])
                if key != "tp":
                    check(affected[method][key] == full[method][key])


def verify(doc):
    check(doc["sources"] == sources())
    check(doc["years"].keys() == gas.ARCHIVES.keys())
    check(total(doc["years"].values()) == doc["diesel"])
    check(total([doc["digital"]]) == doc["digital"])
    for data in (*doc["years"].values(), doc["diesel"]):
        verify_panel(data, True)
    verify_panel(doc["digital"], False)


def read():
    payload = OUT.read_bytes()
    check(sha(payload) == PIN)
    doc = json.loads(payload)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Rebuild from the local source archives and compare.",
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    print(
        json.dumps(
            {k: doc[k]["trials"]["2"]["affected"] for k in ("diesel", "digital")},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
