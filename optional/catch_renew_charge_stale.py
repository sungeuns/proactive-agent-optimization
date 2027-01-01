"""Sensitivity of full recovery to a superseded public freight floor."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from . import catch_renew_charge_data as data
from .catch_renew_charge_data import check, olist

PIN = "e67b6344f0eb5b6549b0ecc205754c4ba018c0d492eb4cd6e21189410b23e394"
OUT = data.OUT.with_name("catch-renew-charge-stale.json")
PLAN = olist.ROOT / "research/catch-renew-charge-stale-plan.ko.md"
RATES = (0, 1, 2, 5, 10, 25, 50, 100)


def sources():
    source = Path(__file__).read_bytes()
    key = f'\nPIN = "{PIN}"'.encode()
    check(source.count(key) == 1)
    return {
        "data": data.sources(),
        "plan": olist.digest(PLAN),
        "module": sha256(source.replace(key, b'\nPIN = ""')).hexdigest(),
    }


def cells(group, step):
    # For each position store counts if current, using the enrollment floor,
    # or bypassing a known superseded tariff. No product labels are serialized.
    bins = [[0] * 4 for _ in range(100)]
    for i, x in enumerate(group):
        w = x.watch
        room = w.limit - w.current.price
        valid = data.eligible(x)
        today = w.current.cost // step * step <= room
        old = w.initial.cost // step * step <= room
        check(not valid or today)
        bucket = bins[i % 100]
        for j, v in enumerate(
            (not valid, today and not valid, old and not valid, valid and not old)
        ):
            bucket[j] += int(v)
    base = sum(x[1] for x in bins)
    rows = {}
    for pct in RATES:
        keys = ("discardWaste", "trustWaste", "trustMissed")
        totals = {key: [] for key in keys}
        for start in range(100):
            changing = (bins + bins)[start : start + pct]
            discard = trust = base
            missed = 0
            for waste, fresh, old, lost in changing:
                discard += waste - fresh
                trust += old - fresh
                missed += lost
            for key, n in zip(keys, (discard, trust, missed), strict=True):
                totals[key].append(n)
        rows[str(pct)] = {
            key: {"sum": sum(v), "min": min(v), "max": max(v)}
            for key, v in totals.items()
        }
    return rows


def replay():
    check(olist.digest(olist.SOURCE) == olist.ZIP_SHA)
    with ZipFile(olist.SOURCE) as arc:
        orders, _ = olist.purchase_rows(*(olist.read(arc, k) for k in olist.HEADERS))
    _, watches = data.pairs(orders, "state", 95)
    ranked = sorted(
        data.rankable(orders, watches),
        key=lambda x: (
            x.watch.current.day,
            x.watch.current.seller,
            x.watch.current.product,
            x.watch.region,
        ),
    )
    positives = [x for x in ranked if data.eligible(x)]
    cutoff = min(x.cdf for x in positives)
    checked = sum(x.cdf >= cutoff for x in ranked)
    return {
        "sources": sources(),
        "offers": len(ranked),
        "hits": len(positives),
        "oracleThreshold": str(cutoff),
        "oracleChecks": checked,
        "one": cells(ranked, 100),
        "five": cells(ranked, 500),
    }


def audit(doc):
    check(doc["sources"] == sources())
    check(doc["hits"] == 1269 and doc["offers"] == 9018)
    check(doc["hits"] <= doc["oracleChecks"] <= doc["offers"])
    waste = doc["offers"] - doc["hits"]
    for key, base in (("one", 105), ("five", 1553)):
        rows = doc[key]
        check(set(rows) == set(map(str, RATES)))
        full = rows["100"]
        for pct in RATES:
            stats = rows[str(pct)]
            for name, cell in stats.items():
                high = doc["hits"] if name == "trustMissed" else waste
                check(
                    0
                    <= 100 * cell["min"]
                    <= cell["sum"]
                    <= 100 * cell["max"]
                    <= high * 100
                )
                begin = 0 if name == "trustMissed" else base
                check(cell["sum"] == (100 - pct) * begin + pct * full[name]["max"])
        check(full["discardWaste"]["min"] == waste)


def main():
    raw = OUT.read_bytes()
    check(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    audit(doc)
    if sys.argv[1:] == ["--raw"]:
        check(doc == replay())
    print("Checks at full recovery", doc["oracleChecks"], "stale 5%", doc["one"]["5"])


if __name__ == "__main__":
    main()
