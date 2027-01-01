"""Post-hoc Coles availability audit with item, quantity and promotion conditions."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from . import catch_renew_stockbell_data as base

ROOT = base.ROOT
PLAN = ROOT / "research/catch-renew-stockbell-subset-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-stockbell-subset.json"
PIN = "cc005f074f0810a77fa02eb914857bb0e8a9d7a325e9802f9108662aea0d972f"
MARKETS = ("colesDaily", "colesSpring", "colesLate")
TIERS = ("all", "qualified", "one", "oneSpecial", "twelve", "twelveSpecial")
OFF, ON, UNKNOWN = base.OFF, base.ON, base.MAYBE
digest, encode = base.digest, base.encode


def check(ok):
    if not ok:
        raise ValueError("inconsistent stock subset evidence")


class Cell(NamedTuple):
    state: int
    amount: int
    tiers: tuple = ()


def tiers(q):
    if not q.qualified:
        return TIERS[:1]
    if q.limit < 1:
        return TIERS[:2]
    if q.limit < 12:
        return TIERS[:4] if q.special else TIERS[:3]
    return TIERS if q.special else (*TIERS[:3], "twelve")


def classify(row):
    item = base.fields(row, False)
    if item is None:
        return None
    key, (state, price) = item
    if state == ON and price:
        q = base.archive.quote(row)
        check(q.available and q.price == price)
        return key, Cell(ON, price, tiers(q))
    return key, Cell(OFF if state == OFF else UNKNOWN, price)


def decode(blob):
    from compression import zstd

    upper = 48 * 1024 * 1024
    raw = zstd.ZstdDecompressor().decompress(blob, max_length=upper)
    check(len(raw) < upper)
    lines = raw.split(b"\n")[:-1]
    audit = base.tally("rows badKey duplicates unavailable ready unknownRows")
    audit.update(bytes=len(blob), lines=len(lines))
    cells = {}
    for line in lines:
        row = json.loads(line, parse_float=Decimal)
        if row["store"] != 0:
            continue
        audit["rows"] += 1
        item = classify(row)
        if item is None:
            audit["badKey"] += 1
            continue
        sku, cell = item
        if sku in cells:
            audit["duplicates"] += 1
            cell = Cell(UNKNOWN, 0)
        cells[sku] = cell
    audit["items"] = len(cells)
    for cell in cells.values():
        audit[
            {ON: "ready", OFF: "unavailable", UNKNOWN: "unknownRows"}[cell.state]
        ] += 1
    return cells, audit


def blank():
    return {
        level: base.tally(
            "confirmed blank same drop rise before sameBefore belowBefore aboveBefore unknown absent empty rememberOff"
        )
        for level in TIERS
    }


class Replay:
    def __init__(self):
        self.last = {}
        self.prior = {}
        self.known = {}
        self.out = blank()

    def update(self, items):
        """The price before an OFF run expires after a single unobserved panel."""
        before = {}
        events = base.tally("confirmed unknown absent empty rememberOff")
        for key, now in items.items():
            old = self.last.get(key)
            if now.state == OFF:
                if old is not None:
                    if old.state == ON:
                        before[key] = old
                    elif old.state == OFF and key in self.prior:
                        before[key] = self.prior[key]
            elif now.state == ON and key in self.known:
                if old is not None and old.state == OFF:
                    events["confirmed"] += 1
                    prior = self.prior.get(key)
                    for level in now.tiers:
                        z = self.out[level]
                        z["confirmed"] += 1
                        z[
                            "blank"
                            if not old.amount
                            else "same"
                            if now.amount == old.amount
                            else "drop"
                            if now.amount < old.amount
                            else "rise"
                        ] += 1
                        if prior is not None and level in prior.tiers:
                            z["before"] += 1
                            z[
                                "sameBefore"
                                if prior.amount == now.amount
                                else "belowBefore"
                                if now.amount < prior.amount
                                else "aboveBefore"
                            ] += 1
                elif old is None or old.state == UNKNOWN:
                    for z in (events, *(self.out[t] for t in now.tiers)):
                        z["unknown"] += 1
                        z["absent"] += old is None
                        z["empty"] += not self.last
                        z["rememberOff"] += self.known[key] == OFF
            if now.state == UNKNOWN:
                self.known.setdefault(key, UNKNOWN)
            else:
                self.known[key] = now.state
        self.last = items
        self.prior = before
        return events


def group(root, records):
    replay = Replay()
    panels = {}
    for meta in records:
        content = (root / meta["file"]).read_bytes()
        check(digest(content) == meta["sha256"] and 0 < len(content) <= base.ext.RANGE)
        data, a = decode(content)
        panels[meta["day"]] = {**a, **replay.update(data)}
    return {"days": panels, "counts": replay.out}


def sources():
    src = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(src.count(tag) == 1)
    records = base.files()
    return {
        "script": digest(src.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "parent": base.PIN,
        "parsers": {
            module.__name__: digest(Path(module.__file__).read_bytes())
            for module in (base, base.archive, base.ext)
        },
        "inputs": {k: records[k] for k in MARKETS},
        "license": "CC0. libre.net.au Coles historical prices. https://libre.net.au/",
        "changes": "Store 0, file prefixes. Daily gaps, return eligibility, restrictions and pre-interruption price evidence.",
    }


def raw(root):
    meta = sources()
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        work = {k: pool.submit(group, root, meta["inputs"][k]) for k in MARKETS}
        return {"sources": meta, "groups": {k: job.result() for k, job in work.items()}}


def verify_counts(counts, prior):
    check(counts.keys() == set(TIERS))
    base.natural(counts)
    ref = blank()
    for name, z in counts.items():
        check(z.keys() == ref[name].keys())
        check(z["confirmed"] == sum(z[k] for k in ("blank", "same", "drop", "rise")))
        check(
            z["before"]
            == z["sameBefore"] + z["belowBefore"] + z["aboveBefore"]
            <= z["confirmed"]
        )
        check(
            z["empty"] <= z["absent"] <= z["unknown"]
            and z["rememberOff"] <= z["unknown"]
        )
    for child, parent in (
        ("qualified", "all"),
        ("one", "qualified"),
        ("oneSpecial", "one"),
        ("twelve", "one"),
        ("twelveSpecial", "twelve"),
        ("twelveSpecial", "oneSpecial"),
    ):
        check(all(counts[child][k] <= counts[parent][k] for k in counts[parent]))
    z = counts["all"]
    e, p = prior["events"], prior["policies"]
    check(z["confirmed"] == e["returns"] and z["blank"] == p["price"]["hit"])
    check(z["drop"] == e["lowerThanOff"] and z["same"] == e["sameOffPrice"])
    check(
        z["unknown"] == p["anyGap"]["uncertain"]
        and z["absent"] == p["anyGap"]["absent"]
    )
    check(z["rememberOff"] == p["seenOff"]["uncertain"])


def verify(doc):
    check(doc["sources"] == sources() and doc["groups"].keys() == set(MARKETS))
    prior = base.read()["retail"]
    for name, g in doc["groups"].items():
        history = prior[name]
        expected = history["stores"]["0"]
        verify_counts(g["counts"], expected)
        days = g["days"]
        base.natural(days)
        check(sorted(days) == [rec["day"] for rec in doc["sources"]["inputs"][name]])
        totals = base.tally("")
        last = None
        for day in sorted(days):
            a = days[day]
            check(a["rows"] == a["items"] + a["badKey"] + a["duplicates"] <= a["lines"])
            check(a["items"] == a["ready"] + a["unavailable"] + a["unknownRows"])
            check(a["confirmed"] + a["unknown"] <= a["ready"])
            check(a["empty"] == (a["unknown"] if last and not last["items"] else 0))
            check(
                a["empty"] <= a["absent"] <= a["unknown"]
                and a["rememberOff"] <= a["unknown"]
            )
            check(not a["confirmed"] or last and a["confirmed"] <= last["unavailable"])
            totals.update(a)
            last = a
        check(totals["lines"] == history["lines"])
        check(sum(not a["items"] for a in days.values()) == expected["input"]["empty"])
        for field in ("rows", "badKey", "duplicates"):
            check(totals[field] == expected["input"][field])
        check(
            totals["ready"] == expected["audits"]["available"]
            and totals["unavailable"] == expected["audits"]["unavailable"]
        )
        for field in ("confirmed", "unknown", "absent", "empty", "rememberOff"):
            check(totals[field] == g["counts"]["all"][field])


def read():
    blob = OUT.read_bytes()
    check(digest(blob) == PIN)
    doc = json.loads(blob)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for name, g in doc["groups"].items():
        counts = g["counts"]
        print(
            name,
            "returns",
            *[f"{tier}={counts[tier]['confirmed']}" for tier in TIERS],
            "unknown",
            counts["all"]["unknown"],
            "after-empty",
            [(k, v["empty"]) for k, v in g["days"].items() if v["empty"]],
        )


if __name__ == "__main__":
    main()
