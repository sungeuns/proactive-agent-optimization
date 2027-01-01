"""Count observed revisions and replay limited schedule changes on public retail notices."""

import argparse
import csv
import json
from collections import Counter
from datetime import date
from itertools import pairwise
from pathlib import Path

from . import activation_history as a
from . import bouquet_history as b

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/shift-history.json"
PLAN = ROOT / "research/shift-history-plan.ko.md"
FOLDER = ROOT / "artifacts/shift-history"
SELLERS = {"citymarketshops": "city_market_shops", "bareket": "bareket"}
VERSIONS = range(749, 763)
SCOPES = ("id", "terms")
MODES = ("initial", "once", "latest")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent Shift history or sample")


def read(path, collect=None):
    raw = path.read_bytes()
    require(0 < len(raw) <= 128_000_000)
    old = csv.field_size_limit(32_000_000)
    try:
        days = Counter()
        last = None
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in a.c.restore(csv.DictReader(f)):
                m = a.h.PATTERN.fullmatch(row.pop("file_name"))
                require(m)
                day = date.fromisoformat(m[3])
                days[str(day)] += 1
                if last is None or last.day < day:
                    last = a.Snapshot(day)
                    if collect is not None:
                        collect.clear()
                if last.day == day:
                    if collect is not None:
                        collect.add(row)
                    last.add(row, m)
        require(last is not None)
        valid = {k: v for k, v in last.offers.items() if k not in last.blocked}
        require(valid)
        return (
            last.day,
            valid,
            {
                "sha256": b.digest(raw),
                "bytes": len(raw),
                "days": days,
                "day": str(last.day),
                "valid": len(valid),
                "blocked": len(last.blocked),
                "other": last.counts,
            },
        )
    finally:
        csv.field_size_limit(old)


def transitions(series):
    result = Counter()
    gaps = Counter()
    prior = {}
    for i, (day, items) in enumerate(series):
        for key, v in items.items():
            if key in prior:
                index, old = prior[key]
                if i > index + 1:
                    gaps["returns"] += 1
                    gaps["same_terms"] += int(old.terms == v.terms)
                    gaps["exact"] += int(old == v)
                    gaps["exact_live"] += int(old == v and v.start <= day < v.end)
                else:
                    result["pairs"] += 1
                    result["terms_changed"] += int(old.terms != v.terms)
                    for edge in ("start", "end"):
                        before, after = getattr(old, edge), getattr(v, edge)
                        if before == after:
                            continue
                        result[edge + "_edits"] += 1
                        if min(before, after) > day:
                            result[edge + "_future"] += 1
                            if old.terms == v.terms:
                                result[edge + "_future_same_terms"] += 1
                                if edge == "start" or old.start == v.start <= day:
                                    result[edge + "_strict"] += 1
            prior[key] = i, v
    return {"adjacent": result, "gaps": gaps, "distinct": len(prior)}


def chains(series, scope, edge):
    """Do not retroactively join changing terms, missing branches or ID reuse."""
    active = {}
    for day, offers in series:
        nxt = {}
        for key, offer in offers.items():
            if not offer.start < offer.end:
                raise ValueError("inverted interval")
            past = active.pop(key, [])
            if past and scope == "terms":
                old = past[-1][1]
                if offer.terms != old.terms or (
                    edge == "end" and old.start != offer.start
                ):
                    yield past, "break"
                    past = []
            past.append((day, offer))
            nxt[key] = past
        for seq in active.values():
            yield seq, "missing"
        active = nxt
    for seq in active.values():
        yield seq, "panel"


def replay(items, stop, edge):
    candidates = [
        (day, getattr(s, edge))
        for day, s in items
        if (edge == "start" and day < s.start)
        or (edge == "end" and s.start <= day < s.end)
    ]
    if not candidates:
        return None
    day0, initial = candidates[0]
    history = [(d, getattr(s, edge)) for d, s in items if d >= day0]
    # For an opening, the witness is the first report at/after that report's date.
    # For a deadline, reserve the final panel day for validation even if still active.
    witness = next((j for j, (d, t) in enumerate(history) if d >= t), None)
    terminal = "observed"
    if witness is None and edge == "end" and stop == "panel" and len(history) >= 2:
        witness = len(history) - 1
        terminal = "holdout"
    usable = history[:witness] if witness is not None else history
    seen = [initial]
    for day, scheduled in usable[1:]:
        # Consumption precedes any edit printed that same day.
        if day >= seen[-1]:
            break
        if scheduled != seen[-1] and day < scheduled:
            seen.append(scheduled)
    verdict = stop if witness is None else terminal
    oracle = history[witness][1] if witness is not None else None
    targets = [initial, seen[min(1, len(seen) - 1)], seen[-1]]
    outcome = (
        "".join("1" if target == oracle else "0" for target in targets)
        if oracle
        else "?"
    )
    return (
        verdict,
        len(seen) - 1,
        int(len(set(seen)) < len(seen)),
        int(seen[-1] == initial and len(seen) > 1),
        outcome,
    )


def summarize(rows):
    c = Counter(
        {
            k: 0
            for k in (
                "registered",
                "observed",
                "holdout",
                "panel",
                "missing",
                "break",
                "moves",
                "moved",
                "multiple",
                "any_return",
                "back",
                "judged",
                "moved_judged",
                "multiple_judged",
                "once_gain",
                "once_loss",
                "latest_gain",
                "latest_loss",
                *MODES,
            )
        }
    )
    for verdict, edits, loop, back, outcome, n in rows:
        require(
            verdict in ("observed", "holdout", "panel", "missing", "break")
            and type(n) is int
            and n > 0
        )
        require(
            type(edits) is int and 0 <= edits < 30 and loop in (0, 1) and back in (0, 1)
        )
        require(not back or loop)
        require(not loop or edits >= 2)
        require((outcome == "?") == (verdict not in ("observed", "holdout")))
        require(outcome == "?" or (len(outcome) == 3 and set(outcome) <= set("01")))
        c["registered"] += n
        c[verdict] += n
        c["moves"] += edits * n
        c["moved"] += int(edits > 0) * n
        c["multiple"] += int(edits > 1) * n
        c["any_return"] += loop * n
        c["back"] += back * n
        if outcome == "?":
            continue
        if edits == 0:
            require(len(set(outcome)) == 1)
        if edits <= 1:
            require(outcome[1] == outcome[2])
        if back:
            require(outcome[0] == outcome[2])
        require(not edits or outcome[:2] != "11")
        c["judged"] += n
        c["moved_judged"] += n * int(edits > 0)
        c["multiple_judged"] += n * int(edits > 1)
        for mode, hit in zip(MODES, outcome, strict=True):
            c[mode] += n * int(hit)
        for i, key in ((0, "once"), (1, "latest")):
            c[key + "_gain"] += n * int(outcome[i : i + 2] == "01")
            c[key + "_loss"] += n * int(outcome[i : i + 2] == "10")
    require(c["once"] - c["initial"] == c["once_gain"] - c["once_loss"])
    require(c["latest"] - c["once"] == c["latest_gain"] - c["latest_loss"])
    return dict(c)


def score(series, edge, scope):
    counts = Counter()
    for items, stop in chains(series, scope, edge):
        answer = replay(items, stop, edge)
        if answer:
            counts[answer] += 1
    rows = [[*k, n] for k, n in sorted(counts.items())]
    return {"rows": rows, "totals": summarize(rows)}


def run(folder, seller, versions=VERSIONS):
    files = {}
    series = []
    for version in versions:
        name = f"{seller}-{version}.csv"
        day, items, audit = read(folder / name)
        files[name] = audit
        require(not series or series[-1][0] <= day)
        if series and series[-1][0] == day:
            series.pop()
        series.append((day, items))
    require(len(series) >= 3)
    return {
        "files": files,
        **transitions(series),
        **{
            edge: {mode: score(series, edge, mode) for mode in SCOPES}
            for edge in ("start", "end")
        },
    }


def build(folder):
    return {
        "plan": b.digest(PLAN.read_bytes()),
        "sellers": {name: run(folder, name) for name in SELLERS},
    }


def verify(data):
    require(
        data["plan"] == b.digest(PLAN.read_bytes())
        and data["sellers"].keys() == SELLERS.keys()
    )
    for name, record in data["sellers"].items():
        files = record["files"]
        require(set(files) == {f"{name}-{v}.csv" for v in VERSIONS})
        days = []
        for version in VERSIONS:
            meta = files[f"{name}-{version}.csv"]
            days.append(date.fromisoformat(meta["day"]))
            require(
                meta["day"] == max(meta["days"])
                and 0 < meta["valid"] <= meta["days"][meta["day"]]
            )
            require(
                len(meta["sha256"]) == 64
                and int(meta["sha256"], 16) > 0
                and 0 < meta["bytes"] <= 128_000_000
            )
            if name == "bareket" and version in a.c.SHA:
                require(a.c.SHA[version] == meta["sha256"])
        require(all(x <= y for x, y in pairwise(days)))
        vals = {
            files[f"{name}-{v}.csv"]["day"]: files[f"{name}-{v}.csv"]["valid"]
            for v in VERSIONS
        }
        require(
            all(
                type(n) is int and n >= 0
                for k in ("adjacent", "gaps")
                for n in record[k].values()
            )
        )
        gaps = Counter(record["gaps"])
        require(
            gaps["exact_live"] <= gaps["exact"] <= gaps["same_terms"] <= gaps["returns"]
        )

        stats = record["adjacent"]
        require(
            sum(vals.values())
            == record["distinct"] + record["gaps"].get("returns", 0) + stats["pairs"]
        )
        for edge in ("start", "end"):
            require(
                0
                <= stats.get(edge + "_strict", 0)
                <= stats.get(edge + "_future_same_terms", 0)
                <= stats.get(edge + "_future", 0)
                <= stats.get(edge + "_edits", 0)
                <= stats["pairs"]
            )
            for scope in SCOPES:
                part = record[edge][scope]
                require(summarize(part["rows"]) == part["totals"])
                require(part["totals"]["moves"] <= stats.get(edge + "_future", 0))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path)
    parser.add_argument("--replay", type=Path)
    opts = parser.parse_args()
    if opts.measure:
        result = verify(build(opts.measure))
        OUT.write_text(
            json.dumps(result, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
        )
    result = verify(json.loads(OUT.read_bytes()))
    if opts.replay:
        require(build(opts.replay) == result)
    for name, record in result["sellers"].items():
        print(name, record["adjacent"], record["gaps"])
        for edge in ("start", "end"):
            print(edge, record[edge]["terms"]["totals"])
