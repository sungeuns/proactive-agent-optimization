"""Offline replay of delayed handoff from approved price to display eligibility."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from decimal import Decimal
from hashlib import sha256
from itertools import pairwise, product
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from . import catch_cross as cross
from . import catch_renew_notice as notices

ROOT = cross.ROOT
OUT = ROOT / "results/measured/catch-renew-queueonce-data.json"
PLAN = ROOT / "research/catch-renew-queueonce-data-plan.ko.md"
PIN = "f0d983c59445a4c6187560c70dd13278eb0524a9509cd80bfe02b3a5a591a3b0"
MINUTES = (1, 5, 30, 60, 360, 1440)
PAGES = (1, 3, 7)
QUANTITIES = (1, 12)
BATCHES = (1, 4, 16, 64)
SALE = ("schedule", "supplement")
DIFFERENT, OVER, STOP, TERMS, PROMO, LIMIT, GAP = (1, 2, 4, 8, 16, 32, 64)
FAIL = OVER | STOP | TERMS | PROMO | LIMIT
FIELDS = {
    "amount": DIFFERENT | OVER,
    "stock": STOP,
    "terms": TERMS,
    "promo": PROMO,
    "quantity": LIMIT,
}


def check(ok):
    if not ok:
        raise ValueError("delayed approval replay inconsistent")


def counters(keys):
    return Counter(dict.fromkeys(keys, 0))


def retail_files():
    payload = notices.OUT.read_bytes()
    check(sha256(payload).hexdigest() == notices.RESULT)
    groups = json.loads(payload)["groups"]
    return {
        name: [
            {k: r[k] for k in ("day", "url", "file", "sha256", "lines")}
            for r in groups[name]["files"]
        ]
        for name in SALE
    }


class Quote(NamedTuple):
    price: int
    available: bool
    qualified: bool
    special: bool
    limit: int
    size: str


def quote(row):
    price = row.get("pricing") or {}
    unit = price.get("unit") or {}
    limits = row.get("restrictions") or {}
    now = notices.ext.cents(price.get("now")) or 0
    was = notices.ext.cents(price.get("was")) or 0
    caps = (limits.get("promotionalLimit"), limits.get("retailLimit"))
    valid_cap = all(type(n) is int and n >= 0 for n in caps)
    return Quote(
        now,
        row.get("availability") is True
        and row.get("availabilityType") == "InStoreAndOnline",
        unit.get("isWeighted") is False
        and type(unit.get("quantity")) in (int, Decimal)
        and unit.get("quantity") == 1
        and price.get("onlineSpecial") is False
        and all(
            price.get(k) is None
            for k in ("multiBuyPromotion", "memberPriceInfo", "memberPrice")
        )
        and all(
            limits.get(k) is False
            for k in (
                "liquorAgeRestrictionFlag",
                "tobaccoAgeRestrictionFlag",
                "restrictedByOrganisation",
            )
        ),
        price.get("promotionType") == "SPECIAL" and was > now > 0,
        min(caps) if valid_cap else 0,
        row.get("size") or "",
    )


def classify(initial, current, quantity):
    """Condition differences against a fixed, already approved request."""
    if current is None:
        return GAP
    status = 0
    if current.price != initial.price:
        status |= DIFFERENT
    if current.price > initial.price:
        status |= OVER
    if not current.available:
        status |= STOP
    if not current.qualified or current.size != initial.size:
        status |= TERMS
    if not current.special:
        status |= PROMO
    if current.limit < quantity:
        status |= LIMIT
    return status


def page(folder, record, audit):
    from compression import zstd

    data = (folder / "renew-notice" / record["file"]).read_bytes()
    check(
        len(data) == notices.ext.RANGE and sha256(data).hexdigest() == record["sha256"]
    )
    raw = zstd.ZstdDecompressor().decompress(data, max_length=48 * 1024**2)
    check(len(raw) < 48 * 1024**2)
    lines = raw.split(b"\n")[:-1]
    check(len(lines) == record["lines"])
    audit["lines"] += len(lines)
    result = {}
    for line in lines:
        row = json.loads(line, parse_float=Decimal)
        if row["store"] != 0:
            continue
        audit["store"] += 1
        key = row["id"]
        check(type(key) is int and key > 0)
        if key in result:
            result[key] = None
            audit["duplicate"] += 1
        else:
            result[key] = quote(row)
    return result


def blocks(signals):
    """Counts and ideal bit budgets for one common approval and wake snapshot."""
    groups = {}
    for width in BATCHES:
        counts = counters(("bits", "positive", "checks", "individual", "refinedBits"))
        for pos in range(0, len(signals), width):
            part = signals[pos : pos + width]
            count = sum(part)
            counts["bits"] += 1
            counts["refinedBits"] += 1
            if count:
                counts["positive"] += 1
                counts["checks"] += len(part)
                counts["individual"] += count
                if len(part) > 1:
                    counts["refinedBits"] += len(part)
        groups[str(width)] = counts
    return groups


def retail(folder, name):
    files = retail_files()[name]
    days = [date.fromisoformat(r["day"]) for r in files]
    stride = 1 if name == "schedule" else 2
    check(all((b - a).days == stride for a, b in pairwise(days)))
    audit = counters(("lines", "store", "duplicate", "pages"))
    audit["pages"] = len(files)
    panels = [page(folder, record, audit) for record in files]
    result = {}
    for qty in QUANTITIES:
        for lag in PAGES:
            paths = Counter()
            budgets = blocks([])
            for i, first in enumerate(panels[:-lag]):
                signals = []
                for sku, initial in sorted(first.items()):
                    if (
                        initial is None
                        or not initial.size.strip()
                        or classify(initial, initial, qty)
                    ):
                        continue
                    path = 0
                    for frame in panels[i + 1 : i + lag + 1]:
                        previous = path
                        now = classify(initial, frame.get(sku), qty)
                        path |= now
                    paths[path, now, previous] += 1
                    if not path & GAP:
                        signals.append(bool(path))
                for width, count in blocks(signals).items():
                    budgets[width].update(count)
            result[f"q{qty}d{lag}"] = (paths, budgets)
    return audit, result


def fuel_rows(folder):
    data = {name: defaultdict(list) for name in cross.FUELS}
    total = 0
    for number, record in enumerate(cross.qld.sources()["files"], 1):
        path = folder / "cross-market" / cross.qld.path(number).name
        check(
            path.stat().st_size == record["size"]
            and sha256(path.read_bytes()).hexdigest() == record["sha256"]
        )
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for r in csv.DictReader(stream):
                total += 1
                kind = r["Fuel_Type"]
                if kind in data:
                    check(r["SiteId"].isdigit() and r["Price"].isdigit())
                    data[kind][int(r["SiteId"])].append(
                        (cross.minute(r["TransactionDateutc"]), int(r["Price"]))
                    )
    return total, data


def timeline(events, audit):
    prices = defaultdict(set)
    audit["input"] += len(events)
    for minute, value in events:
        prices[minute].add(value)
    audit["duplicates"] += len(events) - sum(map(len, prices.values()))
    rows = []
    for t, values in sorted(prices.items()):
        value = next(iter(values))
        if len(values) != 1:
            audit["conflicts"] += 1
            audit["conflictRows"] += len(values)
            value = None
        elif value == 9999:
            audit["unavailable"] += 1
            value = 0
        elif not 500 <= value <= 3500:
            audit["outside"] += 1
            value = None
        else:
            audit["valid"] += 1
        rows.append((t, value))
    return rows


def fuel_mask(approved, price):
    if price is None:
        return GAP
    # The unavailability marker does not publish a new usable amount.
    if not price:
        return STOP
    if price > approved:
        return OVER | DIFFERENT
    return DIFFERENT if price < approved else 0


def fuel_paths(rows, i):
    """Carry forward the last reported value, including changes at wake time."""
    start, price = rows[i]
    j = i + 1
    path = now = 0
    for delay in MINUTES:
        stop = start + delay
        while j < len(rows) and rows[j][0] < stop:
            now = fuel_mask(price, rows[j][1])
            path |= now
            j += 1
        delayed = path
        if j < len(rows) and rows[j][0] == stop:
            now = fuel_mask(price, rows[j][1])
            path |= now
            j += 1
        yield delay, (path, now, delayed)


def fuel(folder):
    total, data = fuel_rows(folder)
    results = {}
    for name, stations in data.items():
        audit = counters(
            (
                "input",
                "valid",
                "conflicts",
                "conflictRows",
                "duplicates",
                "unavailable",
                "outside",
                "stations",
                "starts",
            )
        )
        audit["stations"] = len(stations)
        counts = {str(lag): Counter() for lag in MINUTES}
        races = {
            str(lag): {str(render): race_counter() for render in RENDER}
            for lag in MINUTES
        }
        for seq in stations.values():
            rows = timeline(seq, audit)
            for i in range(1, len(rows)):
                t, price = rows[i]
                before, old = rows[i - 1]
                if (
                    not 31 * 1440 - 600 <= t < 334 * 1440 - 600
                    or not price
                    or not old
                    or old - price < 20
                    or t - before > 31 * 1440
                ):
                    continue
                audit["starts"] += 1
                races_for_start(rows, i, races)
                for delay, key in fuel_paths(rows, i):
                    counts[str(delay)][key] += 1
        results[name] = (audit, counts, races)
    return total, results


RENDER = (1, 5)
SKIP = -1
REUSE = 0
REVIEW = 1
APPROVALS = (
    "approved",
    "unknown",
    "known",
    "eligible",
    "correct",
    "lower",
    "invalid",
    "changed",
    "restored",
    "restoredSame",
    "priceUp",
    "stock",
    "terms",
    "promo",
    "quantity",
    "finalDifference",
)
ACTIONS = ("checks", "correct", "wrong", "lost", "silence", "reused")
RACE = (
    "approved",
    "unknown",
    "known",
    "atWake",
    "stillValid",
    "stale",
    "invalid",
    "differentPrice",
    "heldValid",
    "safe",
)


def race_counter():
    return counters(RACE)


def races_for_start(rows, i, races):
    """Recheck, render, then compare with the state actually reached at display."""
    start, cap = rows[i]
    j = i + 1
    val = cap
    broken = False
    unknown = False
    for lag in MINUTES:
        deadline = start + lag
        while j < len(rows) and rows[j][0] <= deadline:
            val = rows[j][1]
            unknown |= val is None
            broken |= not val or val > cap
            j += 1
        for delay in RENDER:
            stats = races[str(lag)][str(delay)]
            stats["approved"] += 1
            end = deadline + delay
            current = val
            uncertain = unknown
            violation = broken
            k = j
            while k < len(rows) and rows[k][0] <= end:
                current = rows[k][1]
                uncertain |= current is None
                violation |= not current or current > cap
                k += 1
            if uncertain:
                stats["unknown"] += 1
                continue
            stats["known"] += 1
            if broken:
                continue
            stats["atWake"] += 1
            if not violation:
                stats["stillValid"] += 1
            if violation or current != val:
                stats["stale"] += 1
                stats["invalid" if violation else "differentPrice"] += 1
                stats["heldValid"] += not violation
            else:
                stats["safe"] += 1


def decisions(path, now, prior):
    """Full review is assumed to read the history and latest amount atomically."""
    modes = {
        "reuse": REUSE,
        "always": REVIEW,
        "latestPrice": bool(now & DIFFERENT),
        "latestPriceStock": bool(now & (DIFFERENT | STOP)),
        "latestAll": bool(now),
        "pathPriceStock": bool(path & (DIFFERENT | STOP)),
        "pathAll": bool(path),
        "lagged": bool(prior),
        "quiet": SKIP if path else REUSE,
        "triage": SKIP if path & FAIL else bool(now & DIFFERENT),
    }
    modes.update({"omit_" + name: bool(path & ~mask) for name, mask in FIELDS.items()})
    return modes


def replay(paths, blocks=None):
    stats = counters(APPROVALS)
    methods = {name: counters(ACTIONS) for name in decisions(0, 0, 0)}
    for (path, now, previous), n in paths.items():
        check(type(n) is int and n > 0 and path >= 0 and now >= 0 and previous >= 0)
        check((now | previous) & ~path == 0 and not path & ~(FAIL | DIFFERENT | GAP))
        stats["approved"] += n
        if path & GAP:
            stats["unknown"] += n
            continue
        stats["known"] += n
        eligible = not path & FAIL
        exact = eligible and not now & DIFFERENT
        stats["eligible"] += n * eligible
        stats["correct"] += n * exact
        stats["lower"] += n * (eligible and not exact)
        stats["invalid"] += n * (not eligible)
        stats["changed"] += n * bool(path)
        stats["restored"] += n * (not eligible and not now & FAIL)
        stats["restoredSame"] += n * (not eligible and not now)
        stats["priceUp"] += n * bool(path & OVER)
        stats["finalDifference"] += n * bool(now)
        for name in ("stock", "terms", "promo", "quantity"):
            stats[name] += n * bool(path & FIELDS[name])
        for mode, action in decisions(path, now, previous).items():
            result = methods[mode]
            if action == REVIEW:
                result["checks"] += n
                result["correct" if eligible else "silence"] += n
            elif action == SKIP:
                result["silence"] += n
                result["lost"] += n * eligible
            else:
                result["reused"] += n
                result["correct" if exact else "wrong"] += n
                result["lost"] += n * (eligible and not exact)
    case = {"outcomes": stats, "methods": methods, "cost": cost(stats)}
    if blocks is not None:
        case["blocks"] = blocks
    return case


def synthetic():
    """Vary price and conditions independently for two complete snapshots."""
    initial = Quote(100, True, True, True, 12, "fixed")
    states = [
        Quote(p, available, qualified, special, cap, "fixed")
        for p, available, qualified, special, cap in product(
            (90, 100, 110), (False, True), (False, True), (False, True), (11, 12)
        )
    ]
    paths = Counter()
    for left, right in product(states, repeat=2):
        before = classify(initial, left, 12)
        now = classify(initial, right, 12)
        path = before | now
        # Independent direct truth from public attributes, without consulting masks.
        valid = all(
            q.available
            and q.qualified
            and q.special
            and q.limit >= 12
            and q.price <= 100
            for q in (left, right)
        )
        check(valid == (not path & FAIL))
        check((right.price != initial.price) == bool(now & DIFFERENT))
        paths[path, now, before] += 1
    return replay(paths)


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    return {
        "script": sha256(text.replace(tag, b"PIN = " + b'""')).hexdigest(),
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "extension": sha256(
            PLAN.with_name("catch-renew-queueonce-data-extension.ko.md").read_bytes()
        ).hexdigest(),
        "parsers": {
            m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (cross, cross.qld, notices, notices.ext)
        },
        "fuel": cross.qld.sources()
        | {
            "changes": "Queensland 2025. Price decreases, unavailable markers, delayed display, mock checking and render windows."
        },
        "retail": {
            "source": notices.ext.COLES,
            "credit": "libre.net.au Coles raw prices. CC0. Archived public quotes only.",
            "files": retail_files(),
            "prefixBytes": notices.ext.RANGE,
            "changes": "Store 0. Anonymous summaries of published price, promotion, availability and order constraints. Simulated quantities, eligibility and delay.",
        },
    }


def combine(rows):
    if type(rows[0]) is int:
        return sum(rows)
    check(all(row.keys() == rows[0].keys() for row in rows))
    return {key: combine([row[key] for row in rows]) for key in rows[0]}


def assemble(market, retail):
    total, products = market
    reports = {}
    for name, (audit, paths, races) in products.items():
        reports[name] = {
            "audit": audit,
            "delays": {key: replay(value) for key, value in paths.items()},
            "render": races,
        }
    reports["total"] = combine(list(reports.values()))
    panels = {
        name: {
            "audit": audit,
            "delays": {key: replay(*values) for key, values in paths.items()},
        }
        for name, (audit, paths) in retail.items()
    }
    return {
        "sources": sources(),
        "rawRows": total,
        "fuel": reports,
        "retail": panels,
        "synthetic": synthetic(),
    }


def raw(folder):
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        market = pool.submit(fuel, folder)
        jobs = {name: pool.submit(retail, folder, name) for name in SALE}
        return assemble(
            market.result(), {key: job.result() for key, job in jobs.items()}
        )


def cost(stats):
    """Units of 1/100 full review. Signal coverage of known paths is assumed."""
    n = stats["known"]
    return {
        "always": 100 * n,
        "withInitialAlways": 200 * n,
        **{
            str(percent): {
                "checking": n * percent + 100 * stats["changed"],
                "withInitial": n * (percent + 100) + 100 * stats["changed"],
                "triage": n * percent + 100 * stats["lower"],
            }
            for percent in (1, 10)
        },
    }


def nonnegative(row):
    if isinstance(row, dict):
        check(row)
        for value in row.values():
            nonnegative(value)
    else:
        check(type(row) is int and row >= 0)


def verify_case(case, grouped=False):
    check(
        set(case)
        == (
            {"outcomes", "methods", "cost", "blocks"}
            if grouped
            else {"outcomes", "methods", "cost"}
        )
    )
    stats = case["outcomes"]
    modes = case["methods"]
    check(set(stats) == set(APPROVALS) and set(modes) == set(decisions(0, 0, 0)))
    check(case["cost"] == cost(stats))
    n = stats["known"]
    check(n + stats["unknown"] == stats["approved"])
    check(stats["eligible"] + stats["invalid"] == n)
    check(stats["eligible"] == stats["correct"] + stats["lower"])
    check(stats["restoredSame"] <= stats["restored"] <= stats["invalid"])
    check(
        stats["invalid"] + stats["lower"]
        == stats["restoredSame"] + stats["finalDifference"]
    )
    check(stats["invalid"] + stats["lower"] <= stats["changed"] <= n)
    disqualifiers = [
        stats[key] for key in ("priceUp", "stock", "terms", "promo", "quantity")
    ]
    check(max(disqualifiers) <= stats["invalid"] <= sum(disqualifiers))
    for row in modes.values():
        check(set(row) == set(ACTIONS))
        check(row["checks"] + row["reused"] <= n)
        check(row["correct"] + row["wrong"] + row["silence"] == n)
        check(row["correct"] + row["lost"] == stats["eligible"])
        check(row["wrong"] <= row["reused"])
        check(row["checks"] + row["wrong"] <= n)
    for name in ("always", "pathAll", "triage"):
        check(not modes[name]["wrong"] and not modes[name]["lost"])
    check(modes["reuse"]["reused"] == modes["always"]["checks"] == n)
    check(modes["reuse"]["correct"] == stats["correct"])
    check(modes["pathAll"]["checks"] == stats["changed"])
    check(modes["latestAll"]["checks"] == stats["finalDifference"])
    check(modes["latestAll"]["wrong"] == stats["restoredSame"])
    check(
        modes["latestPrice"]["checks"]
        <= modes["latestPriceStock"]["checks"]
        <= modes["latestAll"]["checks"]
    )
    check(
        modes["latestPrice"]["wrong"]
        >= modes["latestPriceStock"]["wrong"]
        >= modes["latestAll"]["wrong"]
    )
    check(modes["pathPriceStock"]["checks"] >= modes["latestPriceStock"]["checks"])
    check(modes["quiet"]["reused"] == n - stats["changed"])
    check(modes["quiet"]["checks"] == modes["quiet"]["wrong"] == 0)
    check(
        modes["triage"]["checks"] == stats["lower"]
        and modes["triage"]["reused"] == stats["correct"]
    )
    for key in FIELDS:
        arm = modes["omit_" + key]
        check(arm["checks"] + arm["wrong"] <= stats["changed"])
    if grouped:
        check(set(case["blocks"]) == set(map(str, BATCHES)))
        prev = 0
        for width in BATCHES:
            budget = case["blocks"][str(width)]
            check(
                set(budget)
                == {"bits", "positive", "checks", "individual", "refinedBits"}
            )
            check(budget["individual"] == stats["changed"])
            check(budget["positive"] <= min(budget["bits"], stats["changed"]))
            check(budget["bits"] <= n <= width * budget["bits"])
            check(
                stats["changed"]
                <= budget["checks"]
                <= min(n, budget["positive"] * width)
            )
            check(
                budget["bits"]
                <= budget["refinedBits"]
                <= budget["bits"] + budget["checks"]
            )
            check(prev <= budget["checks"])
            prev = budget["checks"]
            if width == 1:
                check(budget["bits"] == budget["refinedBits"] == n)


def verify_fuel(report):
    audit = report["audit"]
    check(
        sum(
            audit[k]
            for k in ("valid", "conflictRows", "duplicates", "unavailable", "outside")
        )
        == audit["input"]
    )
    check(2 * audit["conflicts"] <= audit["conflictRows"])
    check(audit["starts"] <= audit["valid"])
    check(set(report["delays"]) == set(report["render"]) == set(map(str, MINUTES)))
    previous = 0
    for lag in map(str, MINUTES):
        case = report["delays"][lag]
        verify_case(case)
        stats = case["outcomes"]
        check(stats["approved"] == audit["starts"])
        check(previous <= stats["unknown"] <= stats["approved"])
        previous = stats["unknown"]
        check(not stats["terms"] and not stats["promo"] and not stats["quantity"])
        check(case["methods"]["pathPriceStock"] == case["methods"]["pathAll"])
        check(set(report["render"][lag]) == set(map(str, RENDER)))
        for race in report["render"][lag].values():
            check(set(race) == set(RACE))
            check(
                stats["unknown"]
                <= race["unknown"]
                <= race["approved"]
                == audit["starts"]
            )
            check(race["known"] + race["unknown"] == race["approved"])
            check(race["atWake"] <= min(stats["eligible"], race["known"]))
            check(race["safe"] + race["stale"] == race["atWake"])
            check(race["safe"] + race["heldValid"] == race["stillValid"])
            check(race["heldValid"] == race["differentPrice"])
            check(race["differentPrice"] + race["invalid"] == race["stale"])


def verify(doc):
    check(set(doc) == {"fuel", "retail", "sources", "rawRows", "synthetic"})
    check(doc["sources"] == sources())
    for key, row in doc.items():
        if key != "sources":
            nonnegative(row)
    check(doc["synthetic"] == synthetic())
    verify_case(doc["synthetic"])
    check(set(doc["fuel"]) == set(cross.FUELS) | {"total"})
    total = doc["fuel"]["total"]
    check(total == combine([doc["fuel"][name] for name in cross.FUELS]))
    check(total["audit"]["input"] <= doc["rawRows"])
    for panel in doc["fuel"].values():
        verify_fuel(panel)
    check(set(doc["retail"]) == set(SALE))
    for name, report in doc["retail"].items():
        files = doc["sources"]["retail"]["files"][name]
        audit = report["audit"]
        check(audit["pages"] == len(files))
        check(audit["store"] <= audit["lines"] == sum(r["lines"] for r in files))
        cases = report["delays"]
        check(set(cases) == {f"q{q}d{d}" for q in QUANTITIES for d in PAGES})
        for row in cases.values():
            verify_case(row, True)
        for lag in PAGES:
            check(
                cases[f"q12d{lag}"]["outcomes"]["approved"]
                <= cases[f"q1d{lag}"]["outcomes"]["approved"]
            )
        for q in QUANTITIES:
            check(not cases[f"q{q}d1"]["outcomes"]["restored"])
            check(
                cases[f"q{q}d1"]["methods"]["lagged"]
                == cases[f"q{q}d1"]["methods"]["reuse"]
            )
            prior = audit["store"]
            for d in PAGES:
                known = cases[f"q{q}d{d}"]["outcomes"]["known"]
                check(known <= prior)
                prior = known


def read():
    data = OUT.read_bytes()
    check(sha256(data).hexdigest() == PIN)
    doc = json.loads(data)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Replay local price files with Python 3.14 or newer",
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    selected = {
        "fuel60m": doc["fuel"]["total"]["delays"]["60"],
        "colesNextDaily": doc["retail"]["schedule"]["delays"]["q1d1"],
    }
    summary = {
        name: {
            "known": case["outcomes"]["known"],
            "unknown": case["outcomes"]["unknown"],
            "oldWrong": case["methods"]["reuse"]["wrong"],
            "lastPriceWrong": case["methods"]["latestPrice"]["wrong"],
            "pathChecks": case["methods"]["pathAll"]["checks"],
            "laggedWrong": case["methods"]["lagged"]["wrong"],
        }
        for name, case in selected.items()
    }
    print(
        json.dumps(
            {"verified": "aggregate+raw" if args.raw else "aggregate", **summary},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
