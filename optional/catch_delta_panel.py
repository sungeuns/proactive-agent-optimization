"""Matched gzip and reconstruction checks for the pinned noncommercial retail series."""

import argparse
import json
import multiprocessing
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import catch_origin_panel as origin

bridge = origin.bridge
retail = origin.retail
ROOT = retail.ROOT
OUT = ROOT / "results/measured/catch-delta-panel.json"
PLAN = ROOT / "research/catch-delta-panel-plan.ko.md"
PIN = "4705841c0eacf2fe18f881edcb1f37f0445df6a16209249d33e1c1248e714514"
LAGS = (1, 2, 4, 7)
PERIODS = ("early", "late")
SCOPES = ("initial", "unavailable", "same", "changed", "gapSame", "gapChanged")


def require(ok):
    if not ok:
        raise ValueError("Invalid delta retail panel")


@dataclass
class Board:
    data: dict
    rows: dict

    @classmethod
    def read(cls, graph):
        board = bridge.basket(graph, graph)
        rows = {
            (sku, promo): (dates, amount)
            for promo, (dates, items) in board.items()
            for sku, amount in items.items()
        }
        require(len(rows) == sum(map(len, graph.values())) > 0)
        return cls(board, rows)


def classify(base, current):
    """Identify changes that would not change a product's displayed amount."""
    prior = {(sku, price) for (sku, _), (dates, price) in base.items()}
    out = Counter()
    for k, value in current.items():
        dates, price = value
        if k in base:
            old, amount = base[k]
            if dates != old and amount == price:
                out["samePriceDates"] += 1
        elif (k[0], price) in prior:
            out["samePriceNewNumber"] += 1
    return out


def overwrite(base, penultimate, current, day):
    """Apply just the last adjacent link edits, even when their base is wrong."""
    virtual = dict(base)
    for k in penultimate.keys() - current.keys():
        virtual.pop(k, None)
    for k, value in current.items():
        if value != penultimate.get(k):
            virtual[k] = value
    missing = current.keys() - virtual.keys()
    residual = virtual.keys() - current.keys()
    different = sum(current[k] != virtual[k] for k in current.keys() & virtual.keys())
    expire = sum(virtual[k][0][1] <= day for k in residual)
    return Counter(
        usable=1,
        compared=len(current),
        wrong=int(virtual != current),
        missing=len(missing),
        different=different,
        residual=len(residual),
        ended=expire,
    )


def one(previous, old, current, day, gap, calendar, full):
    """A base miss always needs a complete board. Transitions are independent."""
    full_raw, full_zip = full
    changed = old is not None and old.rows != current.rows
    metrics = Counter(boards=1, links=len(current.rows), allBytes=full_zip)
    if not old:
        metrics.update(
            rawFull=full_raw,
            rawPatch=full_raw,
            full=full_zip,
            patch=full_zip,
            best=full_zip,
        )
        return metrics, Counter()
    metrics["calendarGap"] += int(calendar)
    if changed:
        raw, patch = bridge.body(old.data, current.data, True)
        metrics.update(
            rawFull=full_raw,
            rawPatch=raw,
            full=full_zip,
            patch=patch,
            best=min(full_zip, patch),
            win=int(patch < full_zip),
            loss=int(patch > full_zip),
            ten=int(10 * patch <= full_zip),
            hundred=int(100 * patch <= full_zip),
        )
        metrics.update(classify(old.rows, current.rows))
    metrics["leaving"] += len(old.rows.keys() - current.rows.keys())
    metrics["arriving"] += len(current.rows.keys() - old.rows.keys())
    metrics["prior"] += len(old.rows)
    if not previous:
        return metrics, Counter()
    problem = overwrite(old.rows, previous.rows, current.rows, day)
    if gap:
        problem["restored"] += 1
    return metrics, problem


def frame(history, day, current):
    latest = history[-1][1] if history else {}
    tally = Counter(
        boards=len(current), branchesLost=len(latest.keys() - current.keys())
    )
    seen = set().union(*(v.keys() for _, v in history))
    tally["backInWindow"] = len((current.keys() - latest.keys()) & seen)
    result = {"branches": tally}
    for lag in LAGS:
        result[str(lag)] = {s: Counter() for s in (*SCOPES, "last")}
    for store, board in current.items():
        full = bridge.body({}, board.data, True)
        for lag in LAGS:
            previous = latest.get(store)
            old = None
            gap = calendar = False
            if len(history) < lag:
                kind = "initial"
            else:
                when, prior = history[-lag]
                old = prior.get(store)
                if not old:
                    kind = "unavailable"
                else:
                    gap = (
                        any(store not in rows for _, rows in history[-lag + 1 :])
                        if lag > 1
                        else False
                    )
                    calendar = (
                        date.fromisoformat(day) - date.fromisoformat(when)
                    ).days > lag
                    if old.rows == board.rows:
                        kind = "gapSame" if gap else "same"
                    else:
                        kind = "gapChanged" if gap else "changed"
            series = result[str(lag)]
            stats, problem = one(previous, old, board, day, gap, calendar, full)
            series[kind].update(stats)
            series["last"].update(problem)
    return result


def panel(files):
    history = []
    days = []
    for entry in files:
        counts, stores, _ = bridge.observe(*entry)
        current = {k: Board.read(g) for k, g in stores.items() if g}
        values = frame(history, entry[1], current)
        values["scope"] = counts
        days.append(values)
        history.append((entry[1], current))
        history = history[-max(LAGS) :]
    split = len(days) * 2 // 3
    return {"early": retail.roll(days[:split]), "late": retail.roll(days[split:])}


def sources():
    require(retail.digest(origin.OUT) == PIN)
    return {
        "scope": PIN,
        "plan": retail.digest(PLAN),
        "program": retail.digest(Path(__file__)),
        "reader": retail.digest(Path(bridge.__file__)),
    }


def replay():
    before = sources()
    files = {k: paths for k, (_, paths) in bridge.source().items()}
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        series = dict(zip(files, pool.map(panel, files.values()), strict=True))
    require(before == sources())
    return {"sources": before, "series": series, "totals": origin.totals(series)}


def aggregate(row, scopes=SCOPES):
    return Counter(retail.roll(row[s] for s in scopes))


def validate_row(data, prior):
    require(data.keys() == {"scope", "branches", *(str(k) for k in LAGS)})
    require(data["scope"] == prior["scope"])
    branches = data["branches"]
    require(branches.keys() == {"boards", "branchesLost", "backInWindow"})
    require(all(type(n) is int and n >= 0 for n in branches.values()))
    require(
        branches["boards"] == prior["scope"]["shops"] - prior["scope"].get("empty", 0)
    )
    require(branches["backInWindow"] <= branches["boards"])
    links = sum(r.get("rows", 0) for r in prior["links"].values())
    full = None
    for lag in LAGS:
        row = data[str(lag)]
        require(row.keys() == {*SCOPES, "last"})
        for key, v in row.items():
            require(all(type(n) is int and n >= 0 for n in v.values()))
            if key == "last":
                continue
            b = Counter(v)
            require(
                b.keys()
                <= {
                    "boards",
                    "links",
                    "allBytes",
                    "prior",
                    "arriving",
                    "leaving",
                    "calendarGap",
                    "full",
                    "rawFull",
                    "patch",
                    "rawPatch",
                    "best",
                    "ten",
                    "hundred",
                    "win",
                    "loss",
                    "samePriceDates",
                    "samePriceNewNumber",
                }
            )
            require(b["allBytes"] >= b["full"] >= b["best"] >= 0)
            require(b["patch"] >= b["best"])
            require(b["hundred"] <= b["ten"] <= b["win"] <= b["boards"] - b["loss"])
            require(b["samePriceDates"] + b["samePriceNewNumber"] <= b["links"])
            require(
                b["samePriceNewNumber"] <= b["arriving"]
                and b["calendarGap"] <= b["boards"]
            )
            if key in ("initial", "unavailable"):
                require(
                    b["patch"] == b["full"] == b["best"] == b["allBytes"]
                    and b["prior"] == 0
                )
            else:
                require(b["prior"] + b["arriving"] == b["links"] + b["leaving"])
            if key in ("same", "gapSame"):
                require(b["patch"] == b["full"] == b["leaving"] == b["arriving"] == 0)
            if lag == 1 and key in ("gapSame", "gapChanged"):
                require(not v)
        c = aggregate(row)
        require(c["boards"] == branches["boards"] and c["links"] == links)
        if full is None:
            full = c["allBytes"]
        require(c["allBytes"] == full)
        p = Counter(row["last"])
        require(
            p.keys()
            <= {
                "usable",
                "wrong",
                "compared",
                "missing",
                "different",
                "residual",
                "ended",
                "restored",
            }
        )
        warm = aggregate(row, SCOPES[2:])
        require(p["wrong"] <= p["usable"] <= warm["boards"])
        require(p["restored"] <= p["usable"])
        require(p["missing"] + p["different"] <= p["compared"] <= warm["links"])
        require(p["ended"] <= p["residual"] <= warm["leaving"])
        require(bool(p["wrong"]) == bool(p["missing"] + p["different"] + p["residual"]))
        if lag == 1:
            require(not p["wrong"] and p["usable"] == warm["boards"])


def validate(data):
    require(
        data.keys() == {"sources", "series", "totals"} and data["sources"] == sources()
    )
    ref = origin.validate(json.loads(origin.OUT.read_bytes()))
    check = bridge.validate(json.loads(bridge.OUT.read_bytes()))
    require(data["series"].keys() == ref["series"].keys())
    for k, item in data["series"].items():
        require(item.keys() == set(PERIODS))
        for part in PERIODS:
            validate_row(item[part], ref["series"][k][part])
        row = retail.roll(item.values())
        comparable = check["series"][k]["sizes"]["all"]
        require(aggregate(row["1"])["allBytes"] == comparable["groupGzip"])
        require(
            aggregate(row["1"], ("changed", "same"))["boards"] == comparable["warm"]
        )
    require(data["totals"] == origin.totals(data["series"]))
    return data


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = validate(replay())
        OUT.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
    else:
        data = validate(json.loads(OUT.read_bytes()))
        if args.replay:
            require(data == validate(replay()))
    for lag in LAGS:
        row = data["totals"]["all"][str(lag)]
        metrics = aggregate(row)
        print(
            lag,
            metrics["boards"],
            metrics["full"],
            metrics["best"],
            row["last"]["wrong"],
        )


if __name__ == "__main__":
    main()
