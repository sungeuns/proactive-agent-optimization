"""Offline replay of interrupted price-drop handling. No identifying records exported."""

import csv
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from typing import NamedTuple

from . import catch_renew_stockbell_subset as archive

base = archive.base
OUT = base.ROOT / "results/catch-renew-feedresume-prior.json"
BUDGETS = (90, 98)
PIN = "c2739ba8093bfff27d5bf21f12dd3f668f825e90612162fed4be62aaedeb7f2c"
UNKNOWN = {"missing", "unclear", "rules"}
LOW = {"equal", "price", "terms", "both"}
NAMES = (*archive.MARKETS, "Unleaded", "Diesel", "Other")


def need(ok):
    if not ok:
        raise ValueError("Unexpected offer recovery history")


class State(NamedTuple):
    label: str
    price: int = 0
    terms: tuple = ()


ABSENT = State("missing")
OFF = State("off")
UNCLEAR = State("unclear")
RULES = State("rules")


def decode(blob):
    from compression import zstd

    size = 48 * 1024 * 1024
    raw = zstd.ZstdDecompressor().decompress(blob, max_length=size)
    need(len(raw) < size)
    lines = raw.split(b"\n")[:-1]
    audit = base.tally("rows badKey duplicates unavailable ready unknownRows")
    audit.update(bytes=len(blob), lines=len(lines))
    cells = {}
    for line in lines:
        row = json.loads(line, parse_float=Decimal)
        if row["store"] != 0:
            continue
        audit["rows"] += 1
        record = base.fields(row, False)
        if record is None:
            audit["badKey"] += 1
            continue
        key, (flag, amount) = record
        if key in cells:
            audit["duplicates"] += 1
            cells[key] = UNCLEAR
        elif flag == archive.OFF:
            cells[key] = OFF
        elif flag == archive.ON and amount:
            q = base.archive.quote(row)
            need(q.price == amount and q.available)
            cells[key] = (
                State("ready", amount, (q.special, q.limit))
                if q.qualified and q.limit >= 1
                else RULES
            )
        else:
            cells[key] = UNCLEAR
    audit["items"] = len(cells)
    for item in cells.values():
        audit[
            "unavailable"
            if item == OFF
            else "unknownRows"
            if item == UNCLEAR
            else "ready"
        ] += 1
    return cells, audit


def relative(origin, cap, point):
    if point is None:
        return "outside"
    if point.label != "ready":
        return point.label
    if point.price > cap:
        return "high"
    if point.price != origin.price:
        return "both" if point.terms != origin.terms else "price"
    return "terms" if point.terms != origin.terms else "equal"


def process(seq, out, horizon=3):
    first = next((p.price for p in seq if p.price), None)
    if first is None:
        return
    for pct in BUDGETS:
        cap = first * pct // 100
        repeat = False
        for t in range(1, len(seq)):
            q = seq[t]
            if seq[t - 1].price > cap >= q.price > 0:
                path = [
                    relative(q, cap, seq[i] if i < len(seq) else None)
                    for i in range(t + 1, t + horizon + 1)
                ]
                out[pct, int(repeat), int(bool(q.terms and q.terms[0])), *path] += 1
                repeat = True


def table(out):
    return [[*k, n] for k, n in sorted(out.items())]


def coles_series(name="colesDaily", *, book=None):
    """Local noncommercial research input only. Export counts without product keys."""
    need(name in archive.MARKETS)
    if book is None:
        book = archive.read()
    items = {}
    files = book["sources"]["inputs"][name]
    for i, meta in enumerate(files):
        blob = (base.ROOT / "artifacts" / meta["file"]).read_bytes()
        need(base.digest(blob) == meta["sha256"])
        cells, audit = decode(blob)
        evidence = book["groups"][name]["days"][meta["day"]]
        need(all(evidence[k] == v for k, v in audit.items()))
        for key, item in cells.items():
            if key not in items:
                items[key] = [ABSENT] * len(files)
            items[key][i] = item
    return items


def coles(name, book):
    out = Counter()
    for seq in coles_series(name, book=book).values():
        process(seq, out, 14 if name == "colesDaily" else 3)
    return table(out)


def gas():
    series = defaultdict(list)
    out = {k: Counter() for k in base.TYPES}
    cross = base.archive.cross
    for i, meta in enumerate(cross.qld.sources()["files"], 1):
        file = base.ROOT / "artifacts/cross-market" / cross.qld.path(i).name
        need(base.digest(file.read_bytes()) == meta["sha256"])
        with file.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                series[row["Fuel_Type"], int(row["SiteId"])].append(
                    (cross.minute(row["TransactionDateutc"]), int(row["Price"]))
                )
    audit = {k: base.gas_book()["audit"] for k in out}
    for (kind, _), timeline in series.items():
        category = kind if kind in base.TYPES[:2] else "Other"
        rows = base.archive.timeline(timeline, audit[category])
        seq = [
            UNCLEAR if v is None else OFF if v == 0 else State("ready", v)
            for _, v in rows
        ]
        process(seq, out[category])
    for k, z in base.read()["fuel"]["groups"].items():
        need(z["audit"] == audit[k])
    return {k: table(z) for k, z in out.items()}


def capture():
    book = archive.read()
    sections = {}
    for name in archive.MARKETS:
        print(name, file=sys.stderr, flush=True)
        sections[name] = coles(name, book)
    print("Queensland", file=sys.stderr, flush=True)
    sections.update(gas())
    return {
        "sources": [archive.PIN, base.PIN],
        "groups": sections,
        "credit": [
            "Coles price prefixes, libre.net.au, CC0",
            "State of Queensland, 2025 fuel price reporting, CC BY 4.0",
            "Changes: anonymous counts of delayed offer observations, research only",
        ],
    }


def classify(path):
    """The last break governs the latest run. Do not infer a new drop after a gap."""
    if path[-1] not in LOW:
        return path[-1]
    for point in reversed(path[:-1]):
        if point in LOW:
            continue
        if point == "high":
            return "new"
        if point == "off":
            return "reopened"
        need(point in UNKNOWN)
        return "uncertain"
    return "continuous"


def report(rows, pct, delay, *, repeat=False, fixed=False, special=False):
    need(delay in (1, 2, 3, 7, 14) and pct in BUDGETS)
    counts = Counter(
        dict.fromkeys(
            (
                "total",
                "outside",
                "missing",
                "unclear",
                "rules",
                "off",
                "high",
                "continuous",
                "reopened",
                "new",
                "uncertain",
                "ready",
                "sameFields",
                "sameEpisodeAndFields",
                "sameFieldsNew",
                "sameFieldsRestart",
                "sameFieldsGap",
                "price",
                "terms",
                "both",
                "oldContradicted",
                "oldUnknown",
                "continuousOrNew",
                "sameEpisodeNewFields",
                "exactAmount",
            ),
            0,
        )
    )
    for budget, later, discount, *tail, n in rows:
        if (
            budget != pct
            or later != repeat
            or (special and not discount)
            or (fixed and tail[2] == "outside")
        ):
            continue
        need(delay <= len(tail))
        path = tail[:delay]
        mark = path[-1]
        state = classify(path)
        counts["total"] += n
        counts[state] += n
        if mark == "outside":
            continue
        if mark in LOW:
            counts["ready"] += n
            if mark == "equal":
                counts["sameFields"] += n
                counts[
                    {
                        "continuous": "sameEpisodeAndFields",
                        "new": "sameFieldsNew",
                        "reopened": "sameFieldsRestart",
                        "uncertain": "sameFieldsGap",
                    }[state]
                ] += n
            else:
                counts[mark] += n
        if mark in UNKNOWN or (mark == "equal" and state == "uncertain"):
            counts["oldUnknown"] += n
        elif not (mark == "equal" and state == "continuous"):
            counts["oldContradicted"] += n
    counts["continuousOrNew"] = counts["continuous"] + counts["new"]
    counts["sameEpisodeNewFields"] = (
        counts["continuous"] - counts["sameEpisodeAndFields"]
    )
    counts["exactAmount"] = counts["sameFields"] + counts["terms"]
    need(
        counts["total"]
        == sum(
            counts[k]
            for k in ("outside", "missing", "unclear", "rules", "off", "high", "ready")
        )
    )
    need(
        counts["ready"]
        == sum(counts[k] for k in ("continuous", "new", "reopened", "uncertain"))
        == sum(counts[k] for k in ("sameFields", "price", "terms", "both"))
    )
    need(
        counts["sameFields"]
        == sum(
            counts[k]
            for k in (
                "sameEpisodeAndFields",
                "sameFieldsNew",
                "sameFieldsRestart",
                "sameFieldsGap",
            )
        )
    )
    need(
        counts["total"]
        == sum(
            counts[k]
            for k in (
                "outside",
                "oldUnknown",
                "oldContradicted",
                "sameEpisodeAndFields",
            )
        )
    )
    return dict(counts)


def summary(doc):
    need(doc["sources"] == [archive.PIN, base.PIN] and set(doc["groups"]) == set(NAMES))
    archive.read()
    result = {}
    for name, rows in doc["groups"].items():
        need(rows == sorted(rows))
        for budget, later, special, *path, n in rows:
            need(budget in BUDGETS and later in (0, 1) and special in (0, 1))
            need(type(n) is int and n > 0)
            need(len(path) == (14 if name == "colesDaily" else 3))
            need(set(path) <= LOW | UNKNOWN | {"high", "off", "outside"})
            if "outside" in path:
                need(set(path[path.index("outside") :]) == {"outside"})
            if name in base.TYPES:
                need(
                    not special
                    and not set(path) & {"terms", "both", "missing", "rules"}
                )
        result[name] = {}
        if name == "colesDaily":
            result[name]["weekly"] = [report(rows, 90, j) for j in (7, 14)]
            follow = [r for r in rows if r[-2] != "outside"]
            result[name]["fixed14"] = [report(follow, 90, j) for j in (1, 2, 3, 7, 14)]
        for cap in BUDGETS:
            for kind, opts in (
                ("first", {}),
                ("more", {"repeat": True}),
                ("fixed", {"fixed": True}),
                ("special", {"special": True}),
            ):
                result[name][str(cap) + "_" + kind] = [
                    report(rows, cap, i, **opts) for i in (1, 2, 3)
                ]
    return result


def frozen():
    raw = OUT.read_bytes()
    need(base.digest(raw) == PIN)
    return json.loads(raw)


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    doc = frozen()
    if sys.argv[1:]:
        need(capture() == doc)
    for name, d in summary(doc).items():
        print(
            name,
            [
                (
                    z["total"],
                    z["outside"],
                    z["sameEpisodeAndFields"],
                    z["continuous"],
                    z["new"],
                    z["reopened"],
                    z["uncertain"],
                )
                for z in d["90_first"]
            ],
        )


if __name__ == "__main__":
    main()
