"""Offline paired public prices. One joint quote per date, no cart or user data."""

import csv
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from . import catch_renew_serbia as base
from .catch_renew_chain import RAW as OTHER
from .catch_renew_chain import SOURCES as EXTRA

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-renew-dailywatch-serbia.json"
PLAN = ROOT / "research/catch-renew-dailywatch-serbia-plan.ko.md"
PLAN_PIN = "b0e78a594774c0ba063d0b294390af40434f14376066d9b85d7bda084936c813"
PIN = "f38b67dc395991091e0439be4551603299f7c49b1553edb4f8efeb2dec365eed"
DATES = base.DATES
SOURCES = base.CHAINS | EXTRA
BUDGETS = (80, 90, 95)
DELAYS = (0, 1, 3, 7)
MISSING, BAD, CHANGED = -3, -2, -1


def need(ok):
    if not ok:
        raise ValueError("dailywatch price evidence mismatch")


class Item(NamedTuple):
    category: str
    price: base.Price


def stamp():
    need(base.digest(PLAN) == PLAN_PIN)
    meta = {}
    for key, (slug, url, digest) in SOURCES.items():
        if key == "univerexport":
            slug = "cenovnici-proizvoda-prema-pravilniku-o-uslovima-sadrzaju-i-nacinu-objavljivanja-cenovnika-univerexport-export-import-doo-1"
        meta[key] = {
            "portal": f"https://data.gov.rs/sr/datasets/{slug}/",
            "uri": url,
            "sha256": digest,
        }
    return {
        "plan": PLAN_PIN,
        "download_utc": "2026-12-29",
        "sources": meta,
        "license": "Serbian Open Data License",
        "dates": [d.isoformat() for d in DATES],
    }


def parse(raw, when, chain, relax):
    r = [v.strip() for v in raw]
    if not r[0] or not r[2]:
        return None
    if (
        relax
        and chain == "idea"
        and raw[10:13] == ["\x00"] * 3
        and not any("\x00" in x for x in raw[:10] + raw[13:])
    ):
        r[10:13] = [""] * 3
    try:
        return Item(r[0], base.price(r, when, zero=relax and chain == "univerexport"))
    except ValueError:
        return None


def read(chain, relax):
    path = (OTHER if chain in EXTRA else base.RAW) / f"{chain}.csv"
    need(base.digest(path) == SOURCES[chain][2])
    snapshots = [{} for _ in DATES]
    audit = Counter()
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, delimiter=";", strict=True)
        header = next(reader)
        need(
            len(header) == 15
            and header[7:9] == ["Datum cenovnika", "Redovna cena"]
            and header[10:13]
            == ["Snižena cena", "Datum početka sniženja", "Datum kraja sniženja"]
        )
        for raw in reader:
            need(len(raw) == 15)
            audit["rows"] += 1
            when = base.day(raw[7].strip())
            pos = DATES.index(when)
            need(
                raw[14].strip() == ("VAZECI_CENOVNIK" if pos == 4 else "MESECNI_PRESEK")
            )
            code, unit, store = (s.strip() for s in raw[4:7])
            if (
                not store
                or not code.isascii()
                or not code.isdecimal()
                or not code.strip("0")
            ):
                audit["bad_key"] += 1
                continue
            key = code, store, unit
            catalog = snapshots[pos]
            if key in catalog:
                audit["duplicates"] += 1
                catalog[key] = None
            else:
                catalog[key] = parse(raw, when, chain, relax)
    audit["unknown"] = sum(x is None for d in snapshots for x in d.values())
    need(all(snapshots))
    return snapshots, audit


def pairings(chain, first, seed):
    chosen = {}
    for key in sorted(first):
        if first[key] is not None:
            chosen.setdefault(key[0], key)
    groups = defaultdict(list)
    for key in chosen.values():
        groups[key[1], first[key].category].append(key)

    def rank(key):
        return sha256(f"dailywatch-{seed}|{chain}|{key[0]}".encode()).digest()

    for keys in groups.values():
        keys.sort(key=rank)
        yield from zip(keys[::2], keys[1::2])


def bucket(amt, reference):
    for cutoff in BUDGETS:
        if amt * 100 <= reference * cutoff:
            return cutoff
    return 101


def level(first, current, keys):
    if any(key not in current for key in keys):
        return MISSING
    if any(current[key] is None for key in keys):
        return BAD
    if any(
        first[key].category != current[key].category
        or first[key].price.product != current[key].price.product
        for key in keys
    ):
        return CHANGED
    return tuple(current[key].price for key in keys)


def encode(panels, keys):
    prices = [level(panels[0], tick, keys) for tick in panels]
    first = prices[0]
    reference = 2 * first[0].regular + first[1].regular
    bands = tuple(
        p if type(p) is int else bucket(2 * p[0].unit + p[1].unit, reference)
        for p in prices
    )
    peak = 0
    if min(bands[:4]) > 0:
        peak = bucket(
            2 * max(p[0].unit for p in prices[:4]) + max(p[1].unit for p in prices[:4]),
            reference,
        )
    same = starts = 0
    deadline = -1
    if bands[-1] > 0:
        last = prices[-1]
        sales = [x for x in last if x.end]
        if sales:
            days = (min(x.end for x in sales) - DATES[-1]).days
            deadline = max(k for k in DELAYS if k <= days)
            starts = int(any(x.start > DATES[0] for x in sales))
        same = int(all(a.unit == b.unit for a, b in zip(first, last, strict=True)))
    return (*bands, peak, deadline, starts, same)


def collect(chain, relax):
    panels, audit = read(chain, relax)
    initial = panels[0]
    count = len({k[0] for k, v in initial.items() if v})
    audit["initial"] = sum(v is not None for v in initial.values())
    audit["dedup"] = count
    result = {"audit": dict(audit)}
    for seed in "AB":
        groups = Counter(
            encode(panels, pair) for pair in pairings(chain, initial, seed)
        )
        result[seed] = [list(key) + [n] for key, n in sorted(groups.items())]
    return result


def extract():
    result = stamp()
    result["strict"] = {chain: collect(chain, False) for chain in SOURCES}
    result["sensitivity"] = {
        chain: collect(chain, True) for chain in ("univerexport", "idea")
    }
    return result


def render(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


REASONS = {MISSING: "missing", BAD: "ambiguous", CHANGED: "changed"}


def validate(data):
    meta = stamp()
    need(set(data) == set(meta) | {"strict", "sensitivity"})
    need(all(data[k] == value for k, value in meta.items()))
    need(
        set(data["strict"]) == set(SOURCES)
        and set(data["sensitivity"]) == {"idea", "univerexport"}
    )
    price_bins = (*BUDGETS, 101)
    for panel in (data["strict"], data["sensitivity"]):
        for name, source in panel.items():
            need(set(source) == {"audit", "A", "B"})
            audit = source["audit"]
            need(
                set(audit)
                <= {"rows", "initial", "bad_key", "unknown", "duplicates", "dedup"}
            )
            need(all(type(x) is int and x >= 0 for x in audit.values()))
            need(0 < audit["dedup"] <= audit["initial"] <= audit["rows"])
            need(audit["rows"] == data["strict"][name]["audit"]["rows"])
            sizes = []
            for seed in "AB":
                rows = source[seed]
                need(
                    rows == sorted(rows)
                    and len({tuple(r[:-1]) for r in rows}) == len(rows)
                )
                for row in rows:
                    need(len(row) == 10 and all(type(z) is int for z in row))
                    a, b, c, d, e, peak, due, starts, same, n = row
                    need(a in price_bins and n > 0)
                    need(all(z in price_bins or z in REASONS for z in (b, c, d, e)))
                    if min(b, c, d) < 0:
                        need(peak == 0)
                    else:
                        need(peak in price_bins and peak >= max(a, b, c, d))
                    need(due in (-1, *DELAYS) and starts in (0, 1) and same in (0, 1))
                    need(
                        (due < 0 or e > 0)
                        and (not starts or due >= 0)
                        and (not same or a == e)
                    )
                sizes.append(sum(r[-1] for r in rows))
            need(sizes[0] == sizes[1] and 2 * sizes[0] <= audit["dedup"])


def tally(rows, cap):
    need(cap in BUDGETS)
    c = Counter()
    for a, b, d, e, z, peak, due, starts, same, n in rows:
        c["pairs"] += n
        gap = min(b, d, e)
        if z < 0:
            c["final_" + REASONS[z]] += n
            # Favour history when bounding its maximum possible advantage. A
            # missing final quote cannot hide a *middle-only* crossing if the
            # initial quote was already over budget or every middle quote fit.
            c["final_possible_hidden"] += n * (
                a <= cap and (gap < 0 or max(b, d, e) > cap)
            )
            continue
        c["current_known"] += n
        if gap < 0:
            c["mid_" + REASONS[gap]] += n
        else:
            c["complete"] += n
        if due < 0:
            c["no_current_sale"] += n
            continue
        if z > cap:
            c["over_now"] += n
            continue
        c["in_now"] += n
        visible = a > cap
        actual = max(a, b, d, e) > cap
        c["all_visible"] += n * visible
        c["lower"] += n * actual
        c["upper"] += n * (actual or gap < 0)
        if gap < 0:
            c["unclear_" + REASONS[gap]] += n
            continue
        c["eligible_complete"] += n
        c["visible"] += n * visible
        c["hidden"] += n * (actual and not visible)
        c["same_hidden"] += n * (actual and not visible and same)
        c["continued"] += n * (not actual)
        c["history"] += n * actual
        c["december"] += n * (max(a, e) > cap)
        c["oct_dec"] += n * (max(a, b, e) > cap)
        for k, take in (("dates", bool(starts)), ("peak", peak > cap)):
            c[k + "_hit"] += n * (take and actual)
            c[k + "_extra"] += n * (take and not actual)
        for t in DELAYS:
            if due >= t:
                c[f"visible_{t}"] += n * visible
                c[f"history_{t}"] += n * actual
    need(c["visible"] <= c["december"] <= c["oct_dec"] <= c["history"] == c["peak_hit"])
    need(c["visible"] + c["hidden"] == c["history"] == c["history_0"])
    need(c["eligible_complete"] == c["history"] + c["continued"])
    need(c["history"] <= c["lower"] <= c["upper"] <= c["in_now"])
    need(
        c["eligible_complete"] + sum(c["unclear_" + v] for v in REASONS.values())
        == c["in_now"]
    )
    need(c["current_known"] == c["in_now"] + c["no_current_sale"] + c["over_now"])
    need(
        c["current_known"]
        == c["complete"] + sum(c["mid_" + v] for v in REASONS.values())
    )
    need(
        c["pairs"]
        == c["current_known"] + sum(c["final_" + v] for v in REASONS.values())
    )
    need(
        c["all_visible"] <= c["lower"]
        and c["final_possible_hidden"] <= c["pairs"] - c["current_known"]
    )
    return c


def grid(buckets):
    """Each cell is a chain and a budget, not a distinct merchant or customer."""
    out = {}
    for t in DELAYS:
        counts = Counter()
        for col in buckets.values():
            for stats in col.values():
                base_n = stats[f"visible_{t}"]
                total = stats["history"]
                if not total:
                    counts["no_cases"] += 1
                elif not base_n:
                    counts["zero_baseline"] += 1
                else:
                    counts["defined"] += 1
                    counts["at_least_7"] += total >= 7 * base_n
                    counts["at_least_10"] += total >= 10 * base_n
                    counts["at_least_10_5"] += 2 * total >= 21 * base_n
        need(
            counts["defined"] + counts["zero_baseline"] + counts["no_cases"]
            == len(SOURCES) * len(BUDGETS)
        )
        out[t] = counts
    return out


def report(data):
    validate(data)
    result = {}
    for mode, seed in (
        ("main", "A"),
        ("alternate_pairs", "B"),
        ("assumed_markers", "A"),
    ):
        selected = data["strict"].copy()
        if mode == "assumed_markers":
            selected.update(data["sensitivity"])
        buckets = {}
        totals = {}
        for cap in BUDGETS:
            buckets[cap] = {
                name: tally(source[seed], cap) for name, source in selected.items()
            }
            totals[cap] = Counter()
            for c in buckets[cap].values():
                totals[cap].update(c)
        result[mode] = {"totals": totals, "grid": grid(buckets), "chains": buckets}
    return result


def frozen():
    need(base.digest(FILE) == PIN)
    return json.loads(FILE.read_bytes())


def summary(report):
    keys = (
        "pairs",
        "complete",
        "visible",
        "history",
        "hidden",
        "same_hidden",
        "all_visible",
        "lower",
        "upper",
        "final_possible_hidden",
        "visible_1",
        "visible_3",
        "visible_7",
    )
    main = report["main"]
    return {
        "main": main["totals"][90],
        "sensitivity": {
            name: {
                "grid": section["grid"],
                "totals": {
                    cap: [row[k] for k in keys]
                    for cap, row in section["totals"].items()
                },
            }
            for name, section in report.items()
        },
        "keys": keys,
        "by_chain": {
            cap: {chain: [row[k] for k in keys] for chain, row in by_chain.items()}
            for cap, by_chain in main["chains"].items()
        },
    }


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--raw"]):
        sys.exit(
            "usage: python3 -B -S -m optional.catch_renew_dailywatch_serbia [--raw]"
        )
    data = frozen()
    if sys.argv[1:]:
        need(render(extract()) == FILE.read_bytes())
    print(json.dumps(summary(report(data)), sort_keys=True, indent=2))
