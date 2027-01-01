"""Bounded final checks over Serbian price histories. Offline research, no carts."""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from typing import NamedTuple

from . import catch_renew_serbia as lab

FILE = lab.FILE.with_name("catch-renew-budget.json")
PLAN = lab.PLAN.with_name("catch-renew-budget-plan.ko.md")
PLAN_PIN = "e1bc72ff5e67d020cdf4877e7adcd91d07f4880c03e812a182a034136af1d43e"
FOLLOW = PLAN.with_name("catch-renew-budget-followup.ko.md")
FOLLOW_PIN = "8d0e901ce5c5a7b574b807e3e7280f6f3fe628fdd3afec22bb72ee41b2b3b63c"
PIN = "6bb8bcd15a309d442ac52408127f81e3d91b66d223489739088624959861a5f6"
ZERO_PIN = "1548f42021cffebb52631b9a5787a9b9d0f8c1538434a58bdb4282d1aa384f81"
check = lab.check
CAPS = (1, 4, 10, 50, 200, None)
COVERAGE = ("none", "q1", "q2", "q3", "except_delhaize", "only_delhaize", "all")
BASES = (
    "expiry",
    "price",
    "discount",
    "changed",
    "after",
    "two",
    "oct_nov",
    "oct_dec",
    "nov_dec",
    "archive",
)
FIXED = {"oct_nov": (1, 2), "oct_dec": (1, 3), "nov_dec": (2, 3), "archive": (1, 2, 3)}


class Row(NamedTuple):
    group: int
    due: int
    price: int
    discount: int
    changed: int
    first: int
    missing: int
    normal: int
    higher: int
    today: int

    @property
    def complete(self):
        return self.missing == 0

    @property
    def truth(self):
        if not self.complete:
            return None
        return bool(self.normal and self.higher & (1 << (self.normal.bit_length() - 1)))


def draw(key, purpose):
    return hashlib.sha256(lab.encode(["OW-20261229", purpose, *key])).digest()


def group(key):
    return draw(key, "availability")[0] // 64


def offered(coverage, chain, q):
    if coverage == "except_delhaize":
        return chain != "delhaize"
    if coverage == "only_delhaize":
        return chain == "delhaize"
    return q < {"none": 0, "q1": 1, "q2": 2, "q3": 3, "all": 4}[coverage]


def discount(price):
    return Fraction(price.regular - price.unit, price.regular)


def extract_chain(chain, panels):
    queues = defaultdict(list)
    for key, r in panels[0].items():
        if r and r.end:
            queues[key[1]].append(key)
    result = []
    for label in sorted(queues):
        enrolled = sorted(queues[label], key=lambda k: draw((chain, *k), "tie"))
        costs = Counter()
        active = []
        for key in enrolled:
            initial = panels[0][key]
            point = lab.probe(initial.end, lab.DATES)[0]
            q = group((chain, *key))
            costs[q, point] += 1
            final = panels[-1].get(key)
            if not final or final.end is None:
                continue
            normal = higher = 0
            missing = 0
            for i, tab in enumerate(panels[1:-1]):
                middle = tab.get(key)
                if middle is None:
                    missing |= 1 << i
                elif middle.end is None:
                    normal |= 1 << i
                    if middle.unit > final.unit:
                        higher |= 1 << i
            active.append(
                (
                    q,
                    final,
                    int(initial.unit != final.unit),
                    point,
                    missing,
                    normal,
                    higher,
                )
            )

        # Dense ranks preserve comparison and ties. None discloses an amount or barcode.
        def rank(fn, active=active):
            return {v: i for i, v in enumerate(sorted({fn(r[1]) for r in active}))}

        deadlines = rank(lambda p: p.end)
        amounts = rank(lambda p: p.unit)
        rates = rank(lambda p: -discount(p))
        rows = [
            Row(
                q,
                deadlines[r.end],
                amounts[r.unit],
                rates[-discount(r)],
                changed,
                point,
                missing,
                normal,
                higher,
                int(r.end == lab.DATES[-1]),
            )
            for q, r, changed, point, missing, normal, higher in active
        ]
        result.append(
            {"cost": [[q, p, n] for (q, p), n in sorted(costs.items())], "rows": rows}
        )
    return result


def extract():
    evidence = {}
    for chain, source in lab.sources().items():
        path = lab.RAW / (chain + ".csv")
        check(lab.digest(path) == source["sha256"])
        evidence[chain] = extract_chain(chain, lab.read(path)[0])
    return evidence


def probes(method, point):
    if method == "after":
        return (point,) if point else ()
    if method == "two":
        return (1, 3) if point == 1 else (2, 3) if point == 2 else (3,)
    return FIXED.get(method, ())


def route(mode, chain, q):
    if ":" not in mode:
        return mode
    coverage, fallback = mode.split(":")
    if offered(coverage, chain, q):
        return "record"
    return fallback


def candidate(method, row):
    if method == "hold":
        return False
    if method == "changed":
        return bool(row.changed)
    if method in {"expiry", "price", "discount"}:
        return True
    steps = FIXED["archive"] if method == "record" else probes(method, row.first)
    return lab.qualifies(row.normal, row.higher, steps)


def order(method, row):
    if method == "price":
        return row.price, row.due
    if method == "discount":
        return row.discount, row.due, row.price
    return row.due, row.price


def pick(rows, mode):
    return sorted(rows, key=lambda x: order(mode, x))


def score(pool, mode, cap):
    """Tied final slot may be filled by any subset with the same public ranking."""
    n = min(cap, len(pool)) if cap is not None else len(pool)
    selected = pool[:n]
    hits = sum(r.truth is True for r in selected)
    unknown = sum(r.truth is None for r in selected)
    due = sum(r.truth is True and r.today for r in selected)
    low = high = hits
    if 0 < n < len(pool) and order(mode, pool[n - 1]) == order(mode, pool[n]):
        boundary = order(mode, pool[n - 1])
        tie = [r for r in pool if order(mode, r) == boundary]
        filled = [r for r in selected if order(mode, r) == boundary]
        true = sum(r.truth is True for r in tie)
        before = hits - sum(r.truth is True for r in filled)
        low = before + max(0, len(filled) - (len(tie) - true))
        high = before + min(true, len(filled))
    return {
        "checks": n,
        "hits": hits,
        "outside": n - hits - unknown,
        "unknown": unknown,
        "today": due,
        "low": low,
        "high": high,
    }


def summarize(queue, chain, mode, caps):
    rows = [Row(*v) for v in queue["rows"]]
    reads = covered = 0
    for q, point, n in queue["cost"]:
        method = route(mode, chain, q)
        reads += n * len(probes(method, point))
        covered += n * (method == "record")
    pool = pick((r for r in rows if candidate(route(mode, chain, r.group), r)), mode)
    return {
        str(k) if k else "open": score(pool, mode, k)
        | {"reads": reads, "provided": covered}
        for k in caps
    }


def aggregate(evidence, mode, caps=CAPS):
    out = defaultdict(Counter)
    for chain in evidence:
        for queue in evidence[chain]:
            for key, val in summarize(queue, chain, mode, caps).items():
                out[key].update(val)
    return dict(out)


def backwards(rows, limit, stop_gap):
    """An already-indexed archive is queried one dated observation at a time."""
    selected = []
    reads = examined = 0
    for idx in sorted(range(len(rows)), key=lambda i: order("expiry", rows[i])):
        if limit is not None and len(selected) >= limit:
            break
        row = rows[idx]
        examined += 1
        for bit in (4, 2, 1):
            reads += 1
            if stop_gap and row.missing & bit:
                break
            if row.normal & bit:
                if row.higher & bit:
                    selected.append(idx)
                break
    return selected, reads, examined


def lookup(evidence, stop_gap):
    diagnostics = defaultdict(Counter)
    by_chain = {}
    for chain, queues in evidence.items():
        for queue in queues:
            rows = [Row(*v) for v in queue["rows"]]
            expected = sorted(
                (i for i, r in enumerate(rows) if candidate("record", r)),
                key=lambda i: order("expiry", rows[i]),
            )
            for cap in CAPS:
                key = str(cap) if cap else "open"
                chosen, reads, examined = backwards(rows, cap, stop_gap)
                if not stop_gap:
                    check(chosen == expected[:cap])
                counts = Counter(
                    checks=len(chosen),
                    hits=sum(rows[i].truth is True for i in chosen),
                    unknown=sum(rows[i].truth is None for i in chosen),
                    reads=reads,
                    examined=examined,
                )
                check(counts["checks"] == counts["unknown"] + counts["hits"])
                diagnostics[key].update(counts)
                if cap in (4, None):
                    by_chain.setdefault(chain, {}).setdefault(key, Counter()).update(
                        counts
                    )
    return {"overall": dict(diagnostics), "by_chain": by_chain}


def report(evidence, zero=False):
    check(lab.digest(PLAN) == PLAN_PIN and lab.digest(FOLLOW) == FOLLOW_PIN)
    previous = json.loads(lab.FILE.read_bytes())
    lab.verify(previous)
    check(evidence.keys() == lab.CHAINS.keys())
    limits = Counter()
    origins = {}
    for chain, queues in evidence.items():
        totals = Counter(
            scopes=len(queues), enrolled=0, active=0, complete=0, eligible=0, today=0
        )
        for queue in queues:
            cost = queue["cost"]
            counts = Counter()
            for q, p, n in cost:
                check(
                    all(type(x) is int for x in (q, p, n))
                    and 0 <= q <= 3
                    and 0 <= p <= 3
                    and n >= 1
                )
                counts[q, p] += n
            totals.update(enrolled=sum(counts.values()))
            valid = 0
            for v in queue["rows"]:
                r = Row(*v)
                check(all(type(a) is int and a >= 0 for a in r))
                check(
                    r.missing <= 7
                    and r.missing & r.normal == 0
                    and r.changed <= 1
                    and r.today <= 1
                    and r.normal <= 7
                    and r.higher & r.normal == r.higher
                )
                counts[r.group, r.first] -= 1
                check(counts[r.group, r.first] >= 0)
                totals.update(
                    active=1,
                    complete=r.complete,
                    eligible=int(r.truth is True),
                    today=int(bool(r.truth and r.today)),
                )
                valid += int(r.truth is True)
            for limit in CAPS:
                limits[str(limit) if limit else "open"] += (
                    min(valid, limit) if limit else valid
                )
        label = "univerexport_zero" if zero and chain == "univerexport" else chain
        prior = previous["evidence"][label]["samples"]["main"]
        ref = lab.score(prior["groups"], 3, "all")["total"]
        check(totals["enrolled"] == prior["flow"]["enrolled"])
        check(totals["complete"] == ref["final"] and totals["eligible"] == ref["truth"])
        origins[chain] = dict(totals)
    base = {method: aggregate(evidence, method) for method in BASES}
    # Keep the endpoints as exact controls; archived local reads and publisher reads
    # use the same predicate but their intermediate lookup costs differ.
    arms = {
        f"{c}:{m}": aggregate(evidence, f"{c}:{m}", (4, None))
        for c in COVERAGE
        for m in ("two", "hold")
    }
    for k in ("4", "open"):
        for field in ("checks", "hits", "outside", "unknown", "today", "low", "high"):
            check(arms["all:hold"][k][field] == base["archive"][k][field])
            check(arms["none:two"][k][field] == base["two"][k][field])
        check(arms["none:hold"][k]["checks"] == 0)
    unbounded = base["archive"]["open"]
    check(unbounded["hits"] == limits["open"] and not unbounded["outside"])
    return {
        "by_chain": origins,
        "ceiling": limits,
        "baseline": base,
        "arms": arms,
        "lookup": lookup(evidence, False),
        "stop_gap": lookup(evidence, True),
    }


def interpret(data, extra):
    # Post-hoc sensitivity only. Reinterpret non-promotional zeroes in one chain.
    rows = report(data | {"univerexport": extra}, zero=True)
    return {
        "by_chain": rows["by_chain"]["univerexport"],
        "ceiling": rows["ceiling"],
        "baseline": {
            m: {k: row[k] for k in ("4", "open")} for m, row in rows["baseline"].items()
        },
        "lookup": rows["lookup"]["overall"],
        "stop_gap": rows["stop_gap"]["overall"],
    }


def build():
    data = extract()
    source = lab.RAW / "univerexport.csv"
    check(lab.digest(source) == lab.sources()["univerexport"]["sha256"])
    extra = extract_chain("univerexport", lab.read(source, zero=True)[0])
    return {
        "source": lab.digest(lab.FILE),
        "plan": lab.digest(PLAN),
        "followup": lab.digest(FOLLOW),
        "evidence": data,
        "results": report(data),
        "alternate_only": extra,
        "alternate": interpret(data, extra),
    }


def verify(doc):
    check(
        doc["source"] == lab.digest(lab.FILE)
        and doc["plan"] == PLAN_PIN
        and doc["followup"] == FOLLOW_PIN
    )
    check(hashlib.sha256(lab.encode(doc["evidence"])).hexdigest() == PIN)
    check(lab.encode(doc["results"]) == lab.encode(report(doc["evidence"])))
    check(hashlib.sha256(lab.encode(doc["alternate_only"])).hexdigest() == ZERO_PIN)
    check(
        lab.encode(doc["alternate"])
        == lab.encode(interpret(doc["evidence"], doc["alternate_only"]))
    )
    return doc["results"]


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--replay"]))
    doc = json.loads(FILE.read_bytes())
    out = verify(doc)
    if sys.argv[1:]:
        check(lab.encode(build()) == lab.encode(doc))
    print(json.dumps({k: v["4"] for k, v in out["baseline"].items()}, sort_keys=True))
