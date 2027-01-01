"""Compare fixed and borrowed price slots under identical committed pair caps."""

import argparse
import json
import sys
from calendar import monthrange
from itertools import chain

from tools import lantern_latch_pulse_pool as pool
from tools.sale_times import require, unique

from . import directory_history as d
from . import lantern_latch_pulse_choose as q
from . import lantern_latch_pulse_pool_fuel as fuel
from . import lantern_latch_pulse_quiet_field as panel
from . import still_history as prior

STEM = "lantern-latch-pulse-pool"
FILE = q.BASE / f"{STEM}.json"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "71c6ffbe6cf267303cbd1ec3baee0b24cfe48df6bd91dadf71be533b40c41e0f"
PIN = "e2da3bfaf1901a3482ed3ab5b5b71435362313af93e0ad11828ab21bb6e1ea89"
NEW = {
    "2025-02": "776d74528d837b5069f67661c73298aa7f125c3ad816cb55d180aea316003072",
    "2026-09": "9378eb266d19ef7901cf162baa2bf6e449ea1e02a832a6cd8d6fefdbaa473830",
}
MONTHS = prior.MONTHS | NEW
PANELS = {
    "feb": (("2025-02",), 25, 5, 10),
    "sep": (("2026-09",), 25, 5, 10),
    "autumn": (("2026-10", "2026-11"), 51, 10, 10),
    "summer": (("2026-06", "2026-07", "2026-08"), 81, 15, 10),
    "fuel": ((), 150, 15, 3),
}
CREDIT = {
    "pricecatcher": {
        "author": "KPDN and DOSM, Malaysia",
        "source": "https://data.gov.my/data-catalogue/pricecatcher",
        "license": panel.CREDIT["license"],
        "changes": "Selected synchronized positive prices by seller; simulated caps and a return gap. No purchase or alert data.",
        "sha256": {m: MONTHS[m] for months, *_ in PANELS.values() for m in months},
    },
    "fuel": fuel.CREDIT,
}
CAPS = (90, 95, 99)
FIELDS = (
    "cases",
    "zero",
    "eligible",
    "reentry",
    "unknown",
    "missed",
    "missed_reentry",
    "wrong_start",
    "false_absence",
    "wins",
    "losses",
    "better_blocks",
    "worse_blocks",
    "mixed_blocks",
    "fewer_holds",
    "more_holds",
)
SPACE = (
    "ceiling",
    "peak",
    "final",
    "bytes",
    "cut",
    "all_fit",
    "fixed_need",
    "shared_need",
    "pretrim_bound",
)


def groups(key):
    months, length, _, width = PANELS[key]
    if not months:
        return fuel.panels()
    raw = chain.from_iterable(
        d.daily(m, MONTHS[m], monthrange(*map(int, m.split("-")))[1]) for m in months
    )
    meta, paths = panel.cohorts(raw, length)
    blocks = [
        rows[i : i + width]
        for rows in paths.values()
        for i in range(0, len(rows) - width + 1, width)
    ]
    return meta | {"groups": len(blocks)}, blocks


def truth(values, cap, anchor):
    """Forward scan of every adjacent observed pair, including the first step back."""
    start = None
    for offset in range(anchor, len(values)):
        if values[offset] > cap:
            start = None
        elif values[offset - 1] > cap:
            start = offset + 1
    return start


def demand(block):
    # No cap. The maximum depth per SKU is charged to every SKU in a
    # uniform reservation. The shared cap is the largest simultaneous sum.
    stacks = [[] for _ in block]
    fixed = shared = 0
    for batch in zip(*block, strict=True):
        for row, price in zip(stacks, batch, strict=True):
            while row and row[-1] <= price:
                row.pop()
            row.append(price)
        sizes = [len(row) for row in stacks]
        fixed = max(fixed, max(sizes) * len(block))
        shared = max(shared, sum(sizes))
    return fixed, shared


def blank():
    return {
        str(k): {
            method: {
                "space": dict.fromkeys(SPACE, 0),
                **{str(pct): dict.fromkeys(FIELDS, 0) for pct in CAPS},
            }
            for method in pool.POLICIES
        }
        for k in pool.LIMITS
    }


def outcomes(stats, book, anchor, queries, reference):
    win = loss = 0
    for i, (limit, target, again) in enumerate(queries):
        if not limit:
            stats["zero"] += 1
            continue
        answer = book.query(i, limit, anchor)
        base = reference.query(i, limit, anchor)
        miss = target is not None and answer != target
        win += int(target is not None and base != target and not miss)
        loss += int(target is not None and base == target and miss)
        stats["cases"] += 1
        stats["eligible"] += int(target is not None)
        stats["reentry"] += again
        stats["missed"] += miss
        stats["missed_reentry"] += miss and again
        stats["unknown"] += answer == pool.UNKNOWN
        stats["wrong_start"] += answer not in (None, pool.UNKNOWN) and answer != target
        stats["false_absence"] += answer is None and target is not None
        stats["fewer_holds"] += base == pool.UNKNOWN and answer != pool.UNKNOWN
        stats["more_holds"] += base != pool.UNKNOWN and answer == pool.UNKNOWN
        if book.policy == "shared":
            require(base == pool.UNKNOWN or answer == base)
    stats["wins"] += win
    stats["losses"] += loss
    stats["better_blocks"] += win > loss
    stats["worse_blocks"] += win < loss
    stats["mixed_blocks"] += bool(win and loss)


def score(stats, block, anchor):
    width = len(block)
    fixed, shared = demand(block)
    queries = {}
    for pct in CAPS:
        tests = []
        for row in block:
            cap = row[0] * pct // 100
            start = truth(row, cap, anchor)
            tests.append((cap, start, start is not None and row[anchor - 1] <= cap))
        queries[str(pct)] = tests
    for slots in pool.LIMITS:
        reference = pool.Book(width, slots, "fixed")
        for method in pool.POLICIES:
            book = reference if method == "fixed" else pool.Book(width, slots, method)
            peak = 0
            for batch in zip(*block, strict=True):
                book.push(batch)
                peak = max(peak, sum(map(len, book.pairs)))
            group = stats[str(slots)][method]
            space = group["space"]
            space["ceiling"] += width * slots
            space["pretrim_bound"] += width * (slots + 1)
            space["peak"] += peak
            space["final"] += sum(map(len, book.pairs))
            space["bytes"] += len(pool.p.encode(book.records()))
            space["cut"] += sum(x > 0 for x in book.cut)
            space["fixed_need"] += fixed
            space["shared_need"] += shared
            space["all_fit"] += not any(book.cut)
            require(
                (not any(book.cut))
                == ((fixed if method == "fixed" else shared) <= width * slots)
            )
            for pct, tests in queries.items():
                outcomes(group[pct], book, anchor, tests, reference)


def analyze(name):
    _, length, anchor, width = PANELS[name]
    meta, blocks = groups(name)
    require(len(blocks) == meta["groups"] > 0)
    stats = blank()
    for b in blocks:
        require(len(b) == width and all(len(row) == length for row in b))
        score(stats, b, anchor)
    return {"support": meta, "results": stats}


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    result = {"plan": PLAN_SHA, "credit": CREDIT, "panels": {}}
    for name in PANELS:
        print(name, file=sys.stderr, flush=True)
        result["panels"][name] = analyze(name)
    return result


def summary(doc):
    key = "95"
    baseline, shared = [
        sum(
            doc["panels"][name]["results"]["4"][method][key]["missed"]
            for name in ("feb", "sep")
        )
        for method in ("fixed", "shared")
    ]
    return {
        "missed": [baseline, shared],
        "reached": shared * 10 <= baseline if baseline else None,
    }


def check(doc):
    require(
        doc.keys() == {"plan", "credit", "panels"}
        and doc["plan"] == PLAN_SHA == q.digest(PLAN.read_bytes())
    )
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    for name, panel_data in doc["panels"].items():
        support = panel_data["support"]
        require(all(type(v) is int and v >= 0 for v in support.values()))
        blocks = support["groups"]
        width = PANELS[name][-1]
        cases = blocks * width
        results = panel_data["results"]
        require(blocks > 0 and results.keys() == blank().keys())
        for slots, policies in results.items():
            require(policies.keys() == set(pool.POLICIES))
            for method, rec in policies.items():
                require(rec.keys() == {"space", *map(str, CAPS)})
                space = rec["space"]
                require(
                    space.keys() == set(SPACE)
                    and all(type(v) is int and v >= 0 for v in space.values())
                )
                require(
                    cases
                    <= space["final"]
                    <= space["peak"]
                    <= space["ceiling"]
                    == cases * int(slots)
                )
                require(space["pretrim_bound"] == space["ceiling"] + cases)
                require(space["all_fit"] <= blocks and space["cut"] <= cases)
                require(cases <= space["shared_need"] <= space["fixed_need"])
                for pct in map(str, CAPS):
                    st = rec[pct]
                    base = policies["fixed"][pct]
                    require(
                        st.keys() == set(FIELDS)
                        and all(type(v) is int and 0 <= v <= cases for v in st.values())
                    )
                    require(
                        st["cases"] + st["zero"] == cases
                        and st["eligible"] <= st["cases"]
                    )
                    require(st["wrong_start"] == st["false_absence"] == 0)
                    require(
                        st["missed_reentry"] <= st["missed"] <= st["eligible"]
                        and st["missed"] <= st["unknown"]
                    )
                    require(st["missed_reentry"] <= st["reentry"] <= st["eligible"])
                    require(st["missed"] == base["missed"] - st["wins"] + st["losses"])
                    require(
                        st["unknown"]
                        == base["unknown"] - st["fewer_holds"] + st["more_holds"]
                    )
                    require(st["better_blocks"] + st["worse_blocks"] <= blocks)
                    require(
                        all(
                            st[k] == results["4"]["fixed"][pct][k]
                            for k in ("cases", "zero", "eligible", "reentry")
                        )
                    )
                    if method in ("fixed", "shared"):
                        require(
                            st["more_holds"] == st["losses"] == st["worse_blocks"] == 0
                        )
    return summary(doc)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    trial = read()
    if cli.parse_args().replay:
        require(measure() == trial)
    print(check(trial))
