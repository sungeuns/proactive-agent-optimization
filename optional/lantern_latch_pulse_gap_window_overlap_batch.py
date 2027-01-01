"""Audit paired on-device timings. Optional source replay never repeats the timings."""

import argparse
import json
import re
from statistics import median

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_batch_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "16baeb680972e572bcfaee704509d68859ebca3fbcc2a1ad3eb815d05307ae36"
PANELS = ("diesel", "example")
ROUNDS = 6
STAGES = ("init", "visit", "replay")
ENVIRONMENT = {
    "arch": "x86_64",
    "os": "Linux",
    "python": "3.14.6",
    "sqlite": "3.53.1",
    "page_size": 4096,
    "journal_mode": "delete",
    "synchronous": 2,
}


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def fingerprint(value):
    need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value))


def method(data, expected, files):
    need(type(data) is dict and set(data) == {"db", "digest", *STAGES})
    exact(data["digest"], expected)
    page = ENVIRONMENT["page_size"]
    size = data["db"]
    need(type(size) is int and size >= files * page and size % page == 0)
    for stage in STAGES:
        times = data[stage]
        need(type(times) is list and len(times) == 2)
        need(all(type(t) is int and t > 0 for t in times))


def check(row, panel, rep, size, n):
    need(
        type(row) is dict
        and set(row)
        == {
            "panel",
            "round",
            "size",
            "n",
            "end",
            "price_sheets",
            "reviews",
            "expected",
            "order",
            "methods",
        }
    )
    # 12 May 2025 at 11:00 CEST, then five more Mondays.
    end = 1747040400 + rep * 7 * 86400
    exact(
        [row[k] for k in ("panel", "round", "size", "n", "end")],
        [panel, rep, size, n, end],
    )
    sheets = row["price_sheets"]
    need(type(sheets) is list and len(sheets) == 2)
    for sheet in sheets:
        need(type(sheet) is list and len(sheet) == 2)
        length, stamp = sheet
        need(type(length) is int and 0 < length <= run.one.merchant.PACKET_LIMIT)
        fingerprint(stamp)
    need(sheets[0][1] != sheets[1][1])
    tickets = row["reviews"]
    need(type(tickets) is int and 0 <= tickets <= n)
    fingerprint(row["expected"])
    if panel == "example":
        truth = {
            f"a{i:04d}": run.one.view(
                "review", observed=end, over_at=end - 3600, total=99000
            )
            for i in range(0, n, 2)
        }
        exact(tickets, len(truth))
        exact(row["expected"], digest(canonical(truth)))
    exact(row["expected"] == digest(canonical({})), tickets == 0)
    offset = (rep + run.PAIRS.index((size, n)) + (panel == "example")) % 4
    order = run.ARMS[offset:] + run.ARMS[:offset] if n < 2000 else ("batch",)
    exact(row["order"], order)
    methods = row["methods"]
    need(type(methods) is dict and set(methods) == set(order))
    for arm, data in methods.items():
        method(data, row["expected"], 1 if arm == "batch" else n)
    if n < 2000:
        exact(len({methods[k]["db"] for k in run.ARMS[:-1]}), 1)


def groups(doc):
    need(type(doc) is dict and set(doc) == {"sources", "environment", "cases"})
    exact(doc["sources"], run.sources())
    exact(doc["environment"], ENVIRONMENT)
    need(type(doc["cases"]) is list and len(doc["cases"]) == 60)
    rows = iter(doc["cases"])
    out = {panel: {pair: [] for pair in run.PAIRS} for panel in PANELS}
    for rep in range(ROUNDS):
        for panel in PANELS:
            old = None
            for size, n in run.PAIRS:
                row = next(rows)
                check(row, panel, rep, size, n)
                if old is not None:
                    if size == old["size"]:
                        exact(row["price_sheets"], old["price_sheets"])
                        need(0 <= row["reviews"] - old["reviews"] <= n - old["n"])
                        exact(
                            row["expected"] == old["expected"],
                            row["reviews"] == old["reviews"],
                        )
                    # Both catalogs share the same first 100 SKUs and private caps.
                    if n == 100:
                        smaller = out[panel][100, 100][-1]
                        exact(
                            [row["reviews"], row["expected"]],
                            [smaller["reviews"], smaller["expected"]],
                        )
                out[panel][size, n].append(row)
                old = row
    return out


def statistics(rows):
    methods, ratios = {}, {}
    for arm in run.ARMS:
        if arm not in rows[0]["methods"]:
            continue
        data = [row["methods"][arm] for row in rows]
        methods[arm] = {
            "wall_ms": median(d["visit"][0] for d in data) / 1e6,
            "cpu_ms": median(d["visit"][1] for d in data) / 1e6,
            "init_ms": median(d["init"][0] for d in data) / 1e6,
            "replay_ms": median(d["replay"][0] for d in data) / 1e6,
            "db_bytes": median(d["db"] for d in data),
            "over_1370": sum(d["visit"][0] >= 1370000000 for d in data),
        }
        if arm != "batch":
            pairs = [
                (r["methods"][arm]["visit"][0], r["methods"]["batch"]["visit"][0])
                for r in rows
            ]
            relative = [a / b for a, b in pairs]
            ratios[arm] = {
                "median": median(relative),
                "min": min(relative),
                "max": max(relative),
                "ge10": sum(a >= 10 * b for a, b in pairs),
                "ge100": sum(a >= 100 * b for a, b in pairs),
            }
    return {
        "tickets": sum(row["reviews"] for row in rows),
        "rounds": len(rows),
        "methods": methods,
        "ratios": ratios,
    }


def summarize(doc):
    return {
        panel: {f"{size}/{n}": statistics(rows) for (size, n), rows in sets.items()}
        for panel, sets in groups(doc).items()
    }


def replay(doc):
    """Rebuild the two seller publications and independent decisions for each cohort."""
    panels = groups(doc)
    for panel, sets in panels.items():
        source = run.feed.fuel() if panel == "diesel" else None
        for rep in range(ROUNDS):
            sheets = {size: run.issue(source, size, rep) for size in (100, 2000)}
            for (size, n), rows in sets.items():
                row = rows[rep]
                start, end, first, last, users, truth = sheets[size]
                exact([start, end, len(users)], [row["end"] - 7200, row["end"], size])
                exact(
                    row["price_sheets"],
                    [[len(raw), digest(raw)] for raw in (first, last)],
                )
                selected = {k: truth[k] for k in list(users)[:n] if k in truth}
                exact(row["reviews"], len(selected))
                exact(row["expected"], digest(canonical(selected)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = read()
    if args.replay:
        replay(data)
    print(json.dumps(summarize(data), sort_keys=True))
