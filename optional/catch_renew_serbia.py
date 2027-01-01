"""Registered sale expiry versus sparse public price checks across Serbian retailers."""

import csv
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "artifacts/renew-serbia"
FILE = ROOT / "results/measured/catch-renew-serbia.json"
PLAN = ROOT / "research/catch-renew-serbia-plan.ko.md"
PLAN_HASH = "036782cd45e15e70968d02cad45ae2715e67a52c1369780278e05d141a934431"
PIN = "d9ecba1abf8dee033f76594856ac651e970be04327640420d9cd355db268a4d4"
DATES = tuple(date(2026, i, 1) for i in range(9, 13)) + (date(2026, 12, 29),)
CHAINS = {
    "metro": (
        "6a96d3a0338fe94f9cc9a03f",
        "https://data.gov.rs/s/resources/cenovnici-proizvoda-prema-pravilniku-o-uslovima-sadrzaju-i-nacinu-objavljivanja-cenovnika-metro/20261229-061921/cene-proizvoda-metro.csv",
        "fbac0cb5460466d2c154be304fb2259c2b91046fce3968c368df069287772b5d",
    ),
    "gomex": (
        "68f76ce9f9a700f329626af1",
        "https://aswcene.gomex.rs/upload/cene_proizvoda_gomex.csv",
        "b06dbf332ff0fbbb771f26ab09e4b3590d1aa8f16d5435cec0866d4f1b8edc83",
    ),
    "univerexport": (
        "6a995df0dd81fa516823b4d2",
        "https://ucloud.univerexport.rs/opendata/univer.csv",
        "0cf9151495d278b45a315b68eee7370e27514a8910eb784ec186a0a5bcb21b96",
    ),
    "delhaize": (
        "68f203a18b8ba3a1d826fa77",
        "https://tsmdelhaizeserbia.delhaize.rs/PublicDoc/cene_proizvoda_Delhaize.csv",
        "b5a06d18b3038bfbcadcda9b6ede626defbc3a212ab20d261a7fd99e719940b6",
    ),
}
WINDOWS = {"main": (0, 4), "early": (0, 3), "late": (1, 4)}


def check(condition):
    if not condition:
        raise ValueError("Serbian price panel mismatch")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    check(digest(PLAN) == PLAN_HASH)
    return {
        k: {
            "reference": f"https://data.gov.rs/sr/datasets/{key}/",
            "url": url,
            "sha256": pin,
            "download_utc": "2026-12-29",
            "license": "Serbian Open Data License",
        }
        for k, (key, url, pin) in CHAINS.items()
    }


class Price(NamedTuple):
    regular: int
    unit: int
    start: date | None
    end: date | None
    product: str


@lru_cache(maxsize=4096)
def day(text):
    if not re.fullmatch(r"[0-9]{2}-[0-9]{2}-[0-9]{4}", text):
        raise ValueError("calendar day")
    return date(*map(int, reversed(text.split("-"))))


def cents(value):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError("price")
    main, _, fraction = value.partition(".")
    return int(main) * 100 + int(fraction.ljust(2, "0"))


def price(row, when, zero=False):
    regular = cents(row[8])
    if regular <= 0:
        raise ValueError("regular")
    amount, start, end = row[10:13]
    if not start and not end and (not amount or zero and amount == "0"):
        return Price(regular, regular, None, None, row[2])
    unit = cents(amount)
    if not (0 < unit < regular and day(start) <= when <= day(end)):
        raise ValueError("sale")
    return Price(regular, unit, day(start), day(end), row[2])


def read(path, zero=False):
    panels = [{} for _ in DATES]
    audit = [Counter() for _ in DATES]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=";", strict=True)
        header = next(reader)
        check(
            len(header) == 15
            and header[7:9] == ["Datum cenovnika", "Redovna cena"]
            and header[10:13]
            == ["Snižena cena", "Datum početka sniženja", "Datum kraja sniženja"]
        )
        for raw in reader:
            check(len(raw) == 15)
            row = [s.strip() for s in raw]
            when = day(row[7])
            index = DATES.index(when)
            check(row[-1] == ("VAZECI_CENOVNIK" if index == 4 else "MESECNI_PRESEK"))
            items, c = panels[index], audit[index]
            c["rows"] += 1
            if not row[6] or not re.fullmatch(r"[0-9]+", row[4]):
                c["bad_key"] += 1
                continue
            key = row[4], row[6], row[5]
            if key in items:
                c["extra_key"] += 1
                items[key] = None
                continue
            try:
                items[key] = price(row, when, zero)
            except ValueError:
                items[key] = None
        for items, c in zip(panels, audit):
            check(c["rows"] > 0)
            c["unknown_keys"] = sum(r is None for r in items.values())
            c["sale"] = sum(r is not None and r.end is not None for r in items.values())
            c["regular"] = sum(r is not None and r.end is None for r in items.values())
    return panels, audit


@lru_cache(maxsize=2048)
def midnight(day):
    return datetime.combine(day, time.min, ZoneInfo("Europe/Belgrade")).astimezone(
        timezone.utc
    )


def probe(end, dates):
    expires = midnight(end + timedelta(days=1))
    for i, d in enumerate(dates[1:-1], 1):
        delay = midnight(d) - expires
        if delay >= timedelta(hours=24):
            return i, delay // timedelta(hours=1)
    return 0, 0


def features(prices, dates, first):
    initial, current = prices[0], prices[-1]
    check(initial.end is not None)
    point, hours = probe(initial.end, dates)
    second = 0
    if point and prices[point].end:
        second = probe(prices[point].end, dates)[0]
        check(not second or second > point)
    normal = larger = 0
    for i, r in enumerate(prices[1:-1], 1):
        if r.end is None:
            normal |= 1 << (i - 1)
            if r.regular > current.unit:
                larger |= 1 << (i - 1)
    return tuple(
        map(
            int,
            (
                all(r.regular == initial.regular for r in prices),
                all(r.product == initial.product for r in prices)
                and bool(initial.product),
                first,
                current.end is not None,
                current.unit == initial.unit,
                current.start is not None and current.start > dates[0],
                point,
                hours,
                second,
                normal,
                larger,
            ),
        )
    )


def sample(panels, a, b):
    subset = panels[a : b + 1]
    init = subset[0]
    first = {}
    for key in sorted(init):
        if init[key] and init[key].end:
            first.setdefault(key[0], key)
    count = Counter()
    split = Counter()
    for key, r in init.items():
        if r is None or r.end is None:
            continue
        split["enrolled"] += 1
        if any(key not in tab for tab in subset):
            split["missing"] += 1
        elif any(tab[key] is None for tab in subset):
            split["unknown"] += 1
        else:
            group = features(
                [tab[key] for tab in subset], DATES[a : b + 1], first[key[0]] == key
            )
            count[group] += 1
            split["stable" if group[0] else "changed"] += 1
    return {"flow": split, "groups": sorted([list(k), v] for k, v in count.items())}


def sizes(path, audit):
    """Estimate an alternative current-only download preserving original records."""
    header, *lines = path.read_bytes().splitlines(keepends=True)
    current = [line for line in lines if line.rstrip().endswith(b"VAZECI_CENOVNIK")]
    check(len(lines) == sum(x["rows"] for x in audit))
    check(len(current) == audit[-1]["rows"])
    return {
        "archive_bytes": path.stat().st_size,
        "current_bytes": len(header) + sum(map(len, current)),
    }


def extract():
    out = {}
    for label, info in sources().items():
        path = RAW / (label + ".csv")
        check(digest(path) == info["sha256"])
        for zero in [False, True] if label == "univerexport" else [False]:
            panels, audit = read(path, zero)
            out[label + ("_zero" if zero else "")] = {
                "audit": audit,
                "bytes": sizes(path, audit),
                "samples": {k: sample(panels, a, b) for k, (a, b) in WINDOWS.items()},
            }
    return out


def until_normal(indices, normal):
    for j, i in enumerate(indices):
        if normal & (1 << (i - 1)):
            return indices[: j + 1]
    return indices


def schedules(point, second, normal, last):
    """Index 0 means the first eligible date did not occur within the gap."""
    first = (point,) if point else ()
    last_only = (last,)
    two = tuple(sorted({*first, last}))
    stop = first if point and normal & (1 << (point - 1)) else two
    result = {
        "after": first,
        "last": last_only,
        "two": two,
        "stop": stop,
        "updated": (point, second) if second else stop,
        "all": tuple(range(1, last + 1)),
        "all_stop": until_normal(tuple(range(1, last + 1)), normal),
    }
    for pair in combinations(range(1, last + 1), 2):
        result["pair" + "".join(map(str, pair))] = pair
        result["stop" + "".join(map(str, pair))] = until_normal(pair, normal)
    return result


def qualifies(normal, larger, selected):
    for i in reversed(selected):
        bit = 1 << (i - 1)
        if normal & bit:
            return bool(larger & bit)
    return False


def score(rows, last, mode="stable"):
    check(mode in {"stable", "all", "same_name", "first"})
    totals = Counter(enrolled=0, final=0, truth=0, equal=0, absent=0)
    delays = Counter()
    methods = {
        k: Counter(reads=0, hit=0, outside=0, miss=0)
        for k in ["sale", "change", "new_start", *schedules(0, 0, 0, last)]
    }
    for flags, n in rows:
        (
            stable,
            name,
            first,
            sale,
            equal,
            start,
            point,
            hours,
            second,
            normal,
            larger,
        ) = flags
        check(type(n) is int and n > 0 and all(type(x) is int for x in flags))
        check(all(x in {0, 1} for x in flags[:6]))
        check(0 <= point <= last and (not second or 0 < point < second <= last))
        check(hours >= 24 if point else hours == 0)
        check(0 <= larger <= normal < 1 << last and larger & normal == larger)
        check(not second or not normal & (1 << (point - 1)))
        check(not stable or not sale or normal == larger)
        check(not start or sale)
        if mode != "all" and not stable:
            continue
        if mode == "same_name" and not name:
            continue
        if mode == "first" and not first:
            continue
        selected = schedules(point, second, normal, last)
        truth = bool(sale and qualifies(normal, larger, selected["all"]))
        totals.update(
            enrolled=n,
            final=n * sale,
            truth=n * truth,
            equal=n * truth * equal,
            absent=n * (not point),
        )
        if point:
            delays[hours] += n
        for key, method in methods.items():
            probes = selected.get(key, ())
            pick = sale and (
                key == "sale"
                or key == "change"
                and not equal
                or key == "new_start"
                and start
                or qualifies(normal, larger, probes)
            )
            method.update(
                reads=n * len(probes),
                hit=n * int(pick and truth),
                outside=n * int(pick and not truth),
                miss=n * int(not pick and truth),
            )
    return {
        "total": totals,
        "methods": methods,
        "wait_hours": [min(delays), max(delays)] if delays else [],
    }


def report(evidence):
    check(set(evidence) == set(CHAINS) | {"univerexport_zero"})
    for entry in evidence.values():
        check(len(entry["audit"]) == 5)
        for audit in entry["audit"]:
            check(audit["rows"] == sum(v for k, v in audit.items() if k != "rows"))
        for name, (a, b) in WINDOWS.items():
            group = entry["samples"][name]
            flow = Counter(group["flow"])
            check(flow["enrolled"] == entry["audit"][a]["sale"])
            check(
                flow["enrolled"]
                == flow["missing"] + flow["unknown"] + flow["stable"] + flow["changed"]
            )
            check(
                sum(n for _, n in group["groups"]) == flow["stable"] + flow["changed"]
            )
            check(sum(n * g[0] for g, n in group["groups"]) == flow["stable"])

    def run(labels, window="main", mode="stable"):
        a, b = WINDOWS[window]
        rows = (
            pair
            for label in labels
            for pair in evidence[label]["samples"][window]["groups"]
        )
        return score(rows, b - a - 1, mode)

    return {
        **{label: run([label]) for label in evidence},
        "main": run(CHAINS),
        "early": run(CHAINS, "early"),
        "late": run(CHAINS, "late"),
        **{k: run(CHAINS, mode=k) for k in ("first", "all", "same_name")},
    }


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def verify(doc):
    check(doc["sources"] == sources() and doc["plan"] == PLAN_HASH)
    check(hashlib.sha256(encode(doc["evidence"])).hexdigest() == PIN)
    check(encode(doc["score"]) == encode(report(doc["evidence"])))
    return doc["score"]["main"]


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--replay"]))
    doc = json.loads(FILE.read_bytes())
    answer = verify(doc)
    if sys.argv[1:]:
        check(encode(extract()) == encode(doc["evidence"]))
    print(json.dumps(answer, ensure_ascii=False))
