"""Use one-tick-old charges as hints and audit deferred products with actual cart receipts."""

import hashlib
import itertools
import json
import sys
from collections import Counter
from fractions import Fraction
from math import comb
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "results/measured"
FILE = HERE / "catch-fare-replay.json"
PLAN = ROOT / "research/catch-fare-replay-plan.ko.md"
PINS = {
    PLAN: "02e7657c009cb265413dfe465190f1dce3267214932ad23d5054d13f9e1f11d2",
    HERE
    / "sieve.json": "f6a606d58d771b3a734fab8c9c375212efe53fff7b6b2ed95bd285057463725f",
    HERE
    / "meter-live.json": "4fcfff2db8acd892d0a6aa619940931f1e7296bd609caa3c881701419165a288",
    HERE
    / "meter-repeat.json": "b2cd394fe9435d6bde490860698c9d8765ac8903d261fa2106e1bc3f0091050e",
}
SAMPLES = (0, 1, 2, 4)
BUDGETS = {"sieve": (4, 8, 12, 24), "meter": (1, 2, 3, 4)}


def need(ok):
    if not ok:
        raise ValueError("Check fare replay inputs")


def encode(obj):
    return (
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Item(NamedTuple):
    """Monetary fields except unit are totals minus the spending cap, in KRW."""

    sku: str
    unit: int
    fixed: int
    prior: int
    actual: int
    first: bool

    @property
    def lower(self):
        return self.actual < self.prior


def sieve(doc):
    need(len(doc["shops"]) == 2)
    for shop in doc["shops"]:
        need(len(shop["cases"]) == 16)
        versions = shop["versions"]
        need(versions["woocommerce"] == "11.4.1")
        before = {}
        fixed = {}
        seen = set()
        for tick, c in enumerate(shop["cases"]):
            rows = c["seller"]["full"][2]
            need(len(rows) == len(c["items"]) == 48)
            need({item[0] for item in c["items"]} == set(rows))
            out = []
            for sku, unit, low, high, _ in c["items"]:
                ship, extra, total = rows[sku]
                need(0 <= low <= ship + extra <= high and unit + ship + extra == total)
                if tick:
                    out.append(
                        Item(
                            sku,
                            unit,
                            unit + fixed[sku] - 10000,
                            unit + before[sku] - 10000,
                            total - 10000,
                            total <= 10000 and sku not in seen,
                        )
                    )
                else:
                    need(total > 10000)
                if total <= 10000:
                    seen.add(sku)
                before[sku] = ship + extra
            if not tick:
                fixed = before.copy()
            else:
                yield out


def charge(policy, unit):
    return policy["fee"] if unit < policy["threshold"] else 0


def meter(doc):
    need(doc["orders"] == 0 and doc["versions"]["woocommerce"] == "11.4.1")
    for panel in ("A", "B"):
        series = doc["scenes"][panel]
        need(len(series) == 10)
        fixed = series[0]["meter"]
        before = fixed
        seen = set()
        for step, c in enumerate(series):
            now = c["meter"]
            need(c["step"] == step and len(now["products"]) == len(c["carts"]) == 5)
            need({p["sku"] for p in now["products"]} == set(c["carts"]))
            out = []
            for product in now["products"]:
                sku = product["sku"]
                bill = c["carts"][sku]
                need(sku.startswith(panel) and product["type"] == "simple")
                unit = int(product["prices"]["price"])
                if not product["is_in_stock"]:
                    need(bill["status"] == "unavailable" and bill["total"] is None)
                    continue
                need(
                    bill["status"] == "ready"
                    and bill["sku"] == sku
                    and bill["count"] == 1
                    and bill["currency"] == "KRW"
                    and bill["tax"] == bill["discount"] == 0
                    and bill["shipping"] == charge(now, unit)
                    and bill["total"] == unit + bill["shipping"]
                )
                if unit > 97000:
                    continue
                need(step != 0 and product["is_purchasable"])
                gap = bill["total"] - 100000
                out.append(
                    Item(
                        sku,
                        unit,
                        unit + charge(fixed, unit) - 100000,
                        unit + charge(before, unit) - 100000,
                        gap,
                        gap <= 0 and sku not in seen,
                    )
                )
                if gap <= 0:
                    seen.add(sku)
            if step:
                yield out
            before = now


def series():
    need(all(digest(path) == pin for path, pin in PINS.items()))
    s = list(sieve(json.loads((HERE / "sieve.json").read_bytes())))
    m = list(meter(json.loads((HERE / "meter-live.json").read_bytes())))
    need(m == list(meter(json.loads((HERE / "meter-repeat.json").read_bytes()))))
    return {"sieve": s, "meter": m}


def priority(row):
    return row.prior, row.sku


def rank(rows, method, k):
    likely = sorted(rows, key=priority)
    valid = [r for r in likely if r.prior <= 0]
    other = [r for r in likely if r.prior > 0]
    if method == "price":
        return sorted(rows, key=lambda r: (r.unit, r.sku))[:k]
    if method == "rank":
        return likely[:k]
    if method == "filter":
        return valid[:k]
    if method == "reserve":
        if other and k and len(valid) >= k:
            return [*valid[: k - 1], other[0]]
        return likely[:k]
    if method == "current":
        return sorted(
            (r for r in rows if r.actual <= 0), key=lambda r: (r.actual, r.sku)
        )[:k]
    raise ValueError(method)


def high(row):
    return -row.unit, row.sku


def descending(rows):
    """Only sound under a common nonincreasing charge and common budget."""
    checked = []
    ceiling = None
    for row in sorted(rows, key=high):
        if ceiling is None or row.unit <= ceiling:
            checked.append(row)
            # The actual gap is item price + charge - budget.
            # Item price minus the gap is exactly budget minus charge.
            ceiling = row.unit - row.actual
    return checked


def monotone(rows):
    """Retrospective diagnostic only. Never used to make selection decisions."""
    order = sorted(rows, key=high)
    for a, b in itertools.pairwise(order):
        left = a.actual - a.unit
        right = b.actual - b.unit
        if left > right or a.unit == b.unit and left != right:
            return False
    return True


def audit(rows, n, random=False, expand=True, key=priority):
    """Expand only on observed decreases. For random sampling, return exact expected counts."""
    need(n >= 0 and (expand or not random))
    initial = [r for r in rows if r.prior <= 0]
    pool = sorted((r for r in rows if r.prior > 0), key=key)
    size = len(pool)
    probe = min(n, size)
    early = expand and any(r.lower for r in initial)
    if early:
        probe = 0
    if not expand:
        return score([*initial, *pool[:probe]]) | {"probes": probe}
    if early:
        miss = Fraction(0)
    elif random:
        unchanged = sum(not r.lower for r in pool)
        miss = Fraction(comb(unchanged, probe), comb(size, probe))
    else:
        miss = Fraction(int(not any(r.lower for r in pool[:probe])))
    deferred = score(pool)
    all_rows = score(rows)
    sampled = score(pool[:probe])
    if random and size:
        sampled = {k: Fraction(v * probe, size) for k, v in deferred.items()}
    # Each deferred hit MUST have a lower actual charge. If no sampled
    # decrease is found, no sampled deferred row can be an eligible one.
    need(all(r.lower for r in pool if r.actual <= 0))
    return {
        "reads": len(rows) - miss * (size - probe),
        "hits": all_rows["hits"] - miss * deferred["hits"],
        "first": all_rows["first"] - miss * deferred["first"],
        "probes": probe,
        "decline_detected": 1 - miss,
        "expanded": (1 - miss) * int(size > probe),
        "empty_expansions": (1 - miss) * int(size > probe and not deferred["hits"]),
        "additional": (1 - miss) * (size - probe),
        "additional_hits": (1 - miss) * deferred["hits"] - sampled["hits"],
        "additional_first": (1 - miss) * deferred["first"] - sampled["first"],
    }


def score(chosen):
    return {
        "reads": len(chosen),
        "hits": sum(r.actual <= 0 for r in chosen),
        "first": sum(r.first for r in chosen),
    }


def strategies(rows):
    yield "all", score(rows)
    yield "fixed", score([r for r in rows if r.fixed <= 0])
    yield "prior", score([r for r in rows if r.prior <= 0])
    yield "exact", score([r for r in rows if r.actual <= 0])
    yield "probe", audit(rows, 1, expand=False)
    yield "highest", audit(rows, 1, key=high)
    measured = score(descending(rows))
    yield (
        "descending",
        measured
        | {
            "violations": int(not monotone(rows)),
            "missed_rounds": int(measured["hits"] < score(rows)["hits"]),
        },
    )
    for n in SAMPLES:
        yield f"expand_{n}", audit(rows, n)
        if n:
            yield f"uniform_{n}", audit(rows, n, random=True)


def clean(counter):
    return {
        k: int(x) if int(x) == x else round(float(x), 6) for k, x in counter.items()
    }


def collect(data):
    policies = {}
    for rows in data:
        for name, metric in strategies(rows):
            policies.setdefault(name, Counter()).update(metric)
    return {key: clean(counter) for key, counter in policies.items()}


def budget(data, k):
    return {
        name: score([r for rows in data for r in rank(rows, name, k)])
        for name in ("price", "rank", "filter", "reserve", "current")
    }


def run():
    out = {}
    for label, data in series().items():
        size = len(data) // 2
        need(size == (15 if label == "sieve" else 9))
        out[label] = {
            "all": collect(data),
            "panels": [collect(data[:size]), collect(data[size:])],
            "limits": {str(n): budget(data, n) for n in BUDGETS[label]},
        }
    return {
        "inputs": {str(p.relative_to(ROOT)): v for p, v in PINS.items()}
        | {str(Path(__file__).relative_to(ROOT)): digest(Path(__file__))},
        "results": out,
    }


def verify(record):
    need(encode(record) == encode(run()))


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--write"]))
    if sys.argv[1:]:
        result = encode(run())
        with FILE.open("xb") as f:
            f.write(result)
    saved = json.loads(FILE.read_bytes())
    verify(saved)
    print("Verified prior-fee audit and bounded quote replay")
