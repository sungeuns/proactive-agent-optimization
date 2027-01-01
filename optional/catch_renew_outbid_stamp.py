"""Reusable public shipping revision for a fixed seller pair and seven start slots."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_outbid_signal as reference
from .catch_renew_rival_asin import need

base = reference.base
OUT = reference.OUT.with_name("catch-renew-outbid-stamp.json")
PIN = "4e009bc4bbce31d240908f0b1439667b251fd6266b92020521e4071798413969"
GROUPS = ("A", "B", "tie")
POLICIES = ("exact", "bits", "stamp", "retry")
POP = (
    "pairs",
    "possible",
    "changedA",
    "changedB",
    "bothChanged",
    "stampA",
    "stampB",
    "bothStamped",
    "returnedA",
    "returnedB",
    "returnedAny",
    "bothEligible",
)
METRICS = (
    "checks",
    "triedA",
    "triedB",
    "skipped",
    "second",
    "hitA",
    "hitB",
    "hits",
    "missed",
    "failed",
    "dearer",
    "extraCents",
    "lostCents",
)


def report():
    return {
        "pop": Counter(dict.fromkeys(POP, 0)),
        **{name: Counter(dict.fromkeys(METRICS, 0)) for name in POLICIES},
    }


def revisions(rows):
    return tuple(
        max(
            (t for t in range(1, len(rows)) if rows[t][i][1] != rows[t - 1][i][1]),
            default=0,
        )
        for i in range(2)
    )


def plan(start, item, unknown, cap):
    """Rank from registration fees, current items and two uncertainty bits only."""
    floor = tuple(
        p if u else p + old[1] for p, old, u in zip(item, start, unknown, strict=True)
    )
    return sorted(
        (i for i in range(2) if floor[i] < cap), key=lambda i: (unknown[i], floor[i], i)
    )


def score(out, order, totals, cap, retry=False):
    out["skipped"] += not order
    for j, i in enumerate(order):
        if j and not retry:
            break
        out["checks"] += 1
        out["tried" + "AB"[i]] += 1
        out["second"] += j
        if totals[i] < cap:
            out["hits"] += 1
            out["hit" + "AB"[i]] += 1
            out["dearer"] += totals[i] > min(totals)
            out["extraCents"] += totals[i] - min(totals)
            return
        out["failed"] += 1
    out["missed"] += min(totals) < cap
    out["lostCents"] += max(0, cap - min(totals))


def series(cases, rows):
    need(len(rows) == 8 and min(q[1] for row in rows for q in row) >= 0)
    rev = revisions(rows)
    now = rows[-1]
    item = tuple(q[0] for q in now)
    totals = tuple(map(sum, now))
    for t, start in enumerate(rows[:-1]):
        a, b = map(sum, start)
        group = "A" if a < b else "B" if b < a else "tie"
        r = cases[str(t)][group]
        cap = min(a, b)
        changed = tuple(q[1] != n[1] for q, n in zip(start, now, strict=True))
        unknown = tuple(v > t for v in rev)
        order = plan(start, item, unknown, cap)
        d = r["pop"]
        d["pairs"] += 1
        d["possible"] += min(totals) < cap
        d["bothChanged"] += all(changed)
        d["bothStamped"] += all(unknown)
        d["bothEligible"] += all(unknown) and len(order) == 2
        d["returnedAny"] += changed != unknown
        for i, s in enumerate("AB"):
            d["changed" + s] += changed[i]
            d["stamp" + s] += unknown[i]
            d["returned" + s] += unknown[i] and not changed[i]
        score(r["exact"], plan(now, item, (False, False), cap), totals, cap)
        score(r["bits"], plan(start, item, changed, cap), totals, cap)
        score(r["stamp"], order, totals, cap)
        score(r["retry"], order, totals, cap, all(unknown))


def credit():
    return base.credit() | {
        "reference": reference.PIN,
        "reader": sha256(Path(reference.__file__).read_bytes()).hexdigest(),
        "note": "Simulated monotone shipping revisions, seven overlapping starts per complete fixed pair. No identifiers, raw offers or network calls.",
    }


def empty():
    return {str(i): {g: report() for g in GROUPS} for i in range(7)}


def measure():
    cases = empty()
    for slots in base.archive.products():
        for start in base.BLOCKS:
            if start not in slots:
                continue
            keys = base.pair(slots[start][1])
            if keys is None or base.follow(slots, start, keys)[1] != "full":
                continue
            series(
                cases,
                [
                    tuple(slots[t][1][key][:2] for key in keys)
                    for t in range(start, start + 8)
                ],
            )
    return {"source": credit(), "cases": cases}


def combine(cases):
    out = report()
    for row in cases:
        for part in out:
            out[part].update(row[part])
    return out


def check_case(row):
    need(set(row) == {"pop", *POLICIES})
    d = row["pop"]
    reference.prior.integers(d, POP)
    for s in "AB":
        need(d["changed" + s] + d["returned" + s] == d["stamp" + s] <= d["pairs"])
        need(
            d["bothChanged"] <= d["changed" + s] and d["bothStamped"] <= d["stamp" + s]
        )
        need(d["returned" + s] <= d["returnedAny"])
    need(d["returnedAny"] <= d["returnedA"] + d["returnedB"])
    need(d["bothChanged"] <= d["bothStamped"] and d["bothEligible"] <= d["bothStamped"])
    for k in POLICIES:
        m = row[k]
        reference.prior.integers(m, METRICS)
        need(
            m["checks"]
            == m["triedA"] + m["triedB"]
            == d["pairs"] - m["skipped"] + m["second"]
        )
        need(m["hits"] + m["missed"] == d["possible"] <= d["pairs"])
        need(m["hits"] == m["hitA"] + m["hitB"] == m["checks"] - m["failed"])
        need(m["dearer"] <= m["extraCents"] and m["missed"] <= m["lostCents"])
        need(m["second"] <= (d["bothEligible"] if k == "retry" else 0))
    exact, bits, one, two = (row[k] for k in POLICIES)
    need(
        exact["checks"] == exact["hits"] == two["hits"] == d["possible"]
        and exact["extraCents"] == 0
    )
    need(bits["missed"] <= d["bothChanged"] and one["missed"] <= d["bothEligible"])
    need(
        exact["checks"]
        <= bits["checks"]
        <= one["checks"]
        == two["checks"] - two["second"]
    )
    need(one["checks"] - bits["checks"] <= d["returnedAny"])
    need(one["missed"] <= two["second"] and not two["lostCents"])


def validate(data):
    raw = reference.OUT.read_bytes()
    need(sha256(raw).hexdigest() == reference.PIN and data["source"] == credit())
    prior = json.loads(raw)
    reference.validate(prior)
    cases = data["cases"]
    need(set(cases) == set(empty()))
    n = prior["policies"]["memory/every"]["checks"]
    for part in cases.values():
        need(set(part) == set(GROUPS))
        for row in part.values():
            check_case(row)
        need(combine(part.values())["pop"]["pairs"] == n)
    need(not cases["0"]["B"]["pop"]["pairs"])
    initial = combine(cases["0"].values())
    for k, name in (("bits", "bits"), ("exact", "both/predicted")):
        before = prior["policies"][name]
        for metric in (
            "checks",
            "hits",
            "hitA",
            "hitB",
            "dearer",
            "extraCents",
            "lostCents",
            "failed",
        ):
            need(initial[k][metric] == before[metric])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay:
        need(data == measure())
    total = combine(row for part in data["cases"].values() for row in part.values())
    print(
        "Public fee revisions",
        total["pop"]["pairs"],
        "starts",
        total["stamp"]["checks"],
        "checks",
        total["stamp"]["hits"],
        "eligible recommendations",
    )


if __name__ == "__main__":
    main()
