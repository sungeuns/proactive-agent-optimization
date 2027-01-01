"""Test daily product feeds against individual quotes, with no advance notice."""

import argparse
import gzip
import json
from datetime import date
from itertools import pairwise

from . import catch_renew_arrival_history as history

source = history.source
weekly = history.weekly
need = history.need
PLAN = history.PLAN.with_name("catch-renew-daybook-market-plan.ko.md")
OUT = history.OUT.with_name("catch-renew-daybook-market.json")
PLAN_PIN = "071d1cc57702d47fade417251ec74a68bf3b8264584d5abcfc1d3e5f7b8e11bf"
PIN = "1e9eb2917156159f2097816c5b834b520dd252e90973f45d5cbbc0d84b03f406"

WIDTHS = (10, 20, 50)
LIMITS = (1, *WIDTHS)
DEMAND = tuple(range(1, 31))
SIZES = ("1-4", "5-9", "10-19", "20-49", "50+")
BOOK = ("files", "empty", "rows", "kept", "pages10", "pages20", "pages50")
LOOKUPS = ("asked", "found", "pages20", "rows20", "moreReads", "onePage")
CUT = ("rows", "kept")
RESULT = ("confirmed", "missingYesterday", "tooFew", "contradicted")
FIELDS = ("products", "entered", "qualified")
SCOPES = ("prior", "catalog")


def zeros(fields):
    return dict.fromkeys(fields, 0)


def blank():
    return {
        **zeros(FIELDS),
        "books": {s: zeros(BOOK) for s in SCOPES},
        "sizes": {s: zeros(("asked", *BOOK)) for s in SIZES},
        "demand": {str(n): zeros(LOOKUPS) for n in (*DEMAND, "all")},
        "prefix": {f"{s}-{n}": zeros(CUT) for s in SCOPES for n in LIMITS},
        "evidence": {
            name: zeros(RESULT)
            for name in [
                *SCOPES,
                *(f"{s}-{n}" for s in SCOPES for n in LIMITS),
                *(f"target-{n}" for n in DEMAND),
            ]
        },
    }


def pages(count, width):
    """A request for an empty product still has a cost."""
    return max(1, (count + width - 1) // width)


def rank(today):
    return {
        key: pos
        for pos, key in enumerate(sorted(today, key=lambda k: (today[k], k)), 1)
    }


def append(book, rows, kept):
    book["files"] += 1
    book["empty"] += rows == 0
    book["rows"] += rows
    book["kept"] += kept
    for width in WIDTHS:
        book[f"pages{width}"] += pages(rows, width)


def allocations(out, prior, current):
    """A full stable list has an end marker. A vanished seller requires reading to the end."""
    size = len(current)
    append(out["books"]["catalog"], size, size)
    for n in LIMITS:
        cut = out["prefix"][f"catalog-{n}"]
        cut["rows"] += min(n, size)
        cut["kept"] += min(n, size)
    if not prior:
        return
    wanted = len(prior)
    group = SIZES[sum(wanted >= n for n in (5, 10, 20, 50))]
    counts = out["sizes"][group]
    counts["asked"] += wanted
    found = 0
    last = 0
    selected = {}
    for i, key in enumerate(prior, 1):
        pos = current.get(key)
        if pos is not None:
            found += 1
            last = max(last, pos)
        if i <= DEMAND[-1]:
            selected[i] = (found, last)
    for n in (*DEMAND, "all"):
        limit = wanted if n == "all" else min(n, wanted)
        have, final = selected.get(limit, (found, last))
        reads = pages(final if have == limit else size, 20)
        vals = out["demand"][str(n)]
        vals["asked"] += limit
        vals["found"] += have
        vals["pages20"] += reads
        vals["rows20"] += min(size, reads * 20)
        vals["moreReads"] += reads > limit
        vals["onePage"] += reads == 1
    for book in (counts, out["books"]["prior"]):
        append(book, size, found)
    for n in LIMITS:
        cut = out["prefix"][f"prior-{n}"]
        cut["rows"] += min(n, size)
        cut["kept"] += sum(1 for k, r in current.items() if r <= n and k in prior)


def evidence(out, key, ranks, i, values, target):
    """Only the target seller's own dated observations can count toward its rule."""
    out["entered"] += 1
    qualified = sum(v >= target for v in values) >= 5
    out["qualified"] += qualified
    now = [r[key] for r in ranks[i - 7 : i]]
    old = [ranks[d - 1].get(key) if d else None for d in range(i - 7, i)]
    carried = [pos is not None for pos in old]
    masks = {"catalog": [True] * 7, "prior": carried}
    for n in LIMITS:
        masks[f"catalog-{n}"] = [v <= n for v in now]
        masks[f"prior-{n}"] = [
            v <= n and ok for v, ok in zip(now, carried, strict=True)
        ]
    for n in DEMAND:
        masks[f"target-{n}"] = [v is not None and v <= n for v in old]
    for name, flags in masks.items():
        verdict = history.verdict(values, flags, target)
        if qualified:
            out["evidence"][name][verdict] += 1
        elif verdict == "confirmed":
            out["evidence"][name]["contradicted"] += 1


def product(out, days):
    out["products"] += 1
    settings = {}
    ranks = []
    for i, today in enumerate(days):
        positions = rank(today)
        allocations(out, ranks[-1] if i else {}, positions)
        ranks.append(positions)
        if not i:
            previous = {}
        else:
            previous = days[i - 1]
        for key, total in today.items():
            if key not in settings:
                settings[key] = weekly.policies(total)[0]
                continue
            cap, minimum = settings[key]
            if i < 7 or not total <= cap < previous.get(key, 0):
                continue
            prices = [row.get(key) for row in days[i - 7 : i]]
            if None not in prices:
                evidence(out, key, ranks, i, prices, total + minimum)


def credit():
    return source.CREDIT | {
        "changes": "Compared simulated product files and paginated lists for seven-day seller histories. No identifiers or individual price rows published."
    }


def generate():
    panels = {str(k): blank() for k in source.WINDOWS}
    with gzip.open(source.CACHE, "rb") as f:
        for label, _, days in history.panels(f):
            product(panels[label], days)
    return {
        "plan": source.digest(PLAN),
        "reference": history.PIN,
        "daily": weekly.DAILY,
        "source": credit(),
        "panels": panels,
    }


def validate_panel(section, ref, span):
    history.counts({k: section[k] for k in FIELDS}, FIELDS)
    old = ref["requests"]["initial"]
    need(section["products"] == ref["calendar"]["products"])
    need(all(section[k] == old[k] for k in ("entered", "qualified")))
    template = blank()
    need(set(section) == set(template))
    for table, rows in template.items():
        if table in FIELDS:
            continue
        need(section[table].keys() == rows.keys())
        for row, fields in rows.items():
            history.counts(section[table][row], fields)

    before, full = (section["books"][s] for s in SCOPES)
    for key in BOOK:
        need(sum(r[key] for r in section["sizes"].values()) == before[key] <= full[key])
    need(full["rows"] == full["kept"] == ref["calendar"]["validRows"])
    need(full["files"] == section["products"] * span)
    for b in (*section["books"].values(), *section["sizes"].values()):
        need(
            b["empty"]
            <= b["files"]
            <= b["pages50"]
            <= b["pages20"]
            <= b["pages10"]
            <= b["rows"] + b["empty"]
        )
        need(b["kept"] <= b["rows"])
    demand = section["demand"]
    need(sum(r["asked"] for r in section["sizes"].values()) == demand["all"]["asked"])
    need(demand["all"]["found"] == before["kept"])
    evidence_rows = section["evidence"]
    for row in evidence_rows.values():
        need(
            row["confirmed"] + row["tooFew"] + row["missingYesterday"]
            == section["qualified"]
        )
        need(row["contradicted"] == 0)
    need(evidence_rows["catalog"]["confirmed"] == section["qualified"])
    for n in (*DEMAND, "all"):
        d = demand[str(n)]
        need(before["files"] <= d["asked"] <= demand["all"]["asked"])
        if n != "all":
            need(d["asked"] <= before["files"] * n)
        need(d["found"] <= d["asked"] and d["found"] <= d["rows20"] <= before["rows"])
        need(
            d["onePage"] + d["moreReads"]
            <= before["files"]
            <= d["pages20"]
            <= before["pages20"]
        )
        if n == "all" or n in history.LIMITS:
            old_key = "allYesterday" if n == "all" else f"low-{n}"
            key = "prior" if n == "all" else f"target-{n}"
            need(d["asked"] == ref["cost"][old_key]["attempted"])
            need(d["found"] == ref["cost"][old_key]["retained"])
            need(all(evidence_rows[key][f] == old["arms"][old_key][f] for f in RESULT))
    for x, y in pairwise([demand[str(n)] for n in (*DEMAND, "all")]):
        need(all(x[k] <= y[k] for k in ("asked", "found", "pages20", "rows20")))
    for s in SCOPES:
        book = section["books"][s]
        for n in LIMITS:
            cut = section["prefix"][f"{s}-{n}"]
            need(
                cut["kept"]
                <= cut["rows"]
                <= min(book["rows"], (book["files"] - book["empty"]) * n)
            )
            if s == "catalog":
                need(cut["kept"] == cut["rows"])
            else:
                other = section["prefix"][f"catalog-{n}"]
                need(cut["rows"] <= other["rows"])
                need(
                    evidence_rows[f"prior-{n}"]["confirmed"]
                    <= evidence_rows[f"catalog-{n}"]["confirmed"]
                )
        for x, y in pairwise([section["prefix"][f"{s}-{n}"] for n in LIMITS] + [book]):
            need(x["kept"] <= y["kept"] and x["rows"] <= y["rows"])
    for prefix, end, limits in (
        ("prior", "prior", LIMITS),
        ("catalog", "catalog", LIMITS),
        ("target", "prior", DEMAND),
    ):
        for x, y in pairwise(
            [evidence_rows[f"{prefix}-{n}"] for n in limits] + [evidence_rows[end]]
        ):
            need(
                x["confirmed"] <= y["confirmed"]
                and x["missingYesterday"] >= y["missingYesterday"]
            )


def validate(data):
    ref = history.read()
    need(source.digest(PLAN) == PLAN_PIN == data["plan"])
    need(data["reference"] == history.PIN and data["daily"] == weekly.DAILY)
    need(data["panels"].keys() == ref["panels"].keys())
    need(data["source"] == credit())
    for label, section in data["panels"].items():
        lo, hi = map(date.fromisoformat, source.WINDOWS[int(label)])
        validate_panel(section, ref["panels"][label], (hi - lo).days + 1)


def read():
    need(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    validate(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daily", action="store_true")
    args = parser.parse_args()
    data = read()
    if args.daily:
        need(generate() == data)
    for panel, d in data["panels"].items():
        print(
            panel,
            d["qualified"],
            "eligible",
            d["books"]["prior"],
            d["evidence"]["prior"]["confirmed"],
            "confirmed",
        )


if __name__ == "__main__":
    main()
