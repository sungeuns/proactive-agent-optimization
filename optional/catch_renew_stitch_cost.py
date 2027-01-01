"""Expected cost of one or two accurate observations with correlated missing days."""

import json
import sys
from collections import defaultdict
from hashlib import sha256
from itertools import product
from math import comb, fsum

from . import catch_renew_arrival_cadence as cadence
from . import catch_renew_arrival_notice as notice

need = notice.need
OUT = notice.OUT.with_name("catch-renew-stitch-cost.json")
PLAN = notice.PLAN.with_name("catch-renew-stitch-cost-plan.ko.md")
PIN = "2f6be57164a9d92f5ad5ce40a039da06a27c9b1be0a238632a53ed0316a0daca"
LOSSES = (0, 10, 50, 100, 200, 500)
SCHEDULES = ((4, 10), (5, 10), (4, 1), (5, 1), (0, 0))


def policies(loss, shared):
    """Return (probability of enough readings, expected number of attempts)."""
    need(type(loss) is int and 0 <= loss <= 1000 and type(shared) is bool)
    p = loss / 1000
    s = 1 - p
    quorum = s if shared else s * s * (1 + 2 * p)
    return {
        "single": (s, 1),
        "retry": (s if shared else 1 - p**3, 1 + p + (p if shared else p * p)),
        "both": (s if shared else s * s, 2),
        "vote": (quorum, 3),
        "decide": (quorum, 2 if shared else 2 + 2 * s * p),
    }


def chance(before, last, success):
    """Yesterday must survive. It may or may not count toward five expensive days."""
    need(
        type(before) is int
        and 0 <= before <= 6
        and last in (0, 1)
        and 0 <= success <= 1
    )
    return success * fsum(
        comb(before, i) * success**i * (1 - success) ** (before - i)
        for i in range(5 - last, before + 1)
    )


def counts(h, lead, q):
    """Expected number of opportunities by reserved expensive days before yesterday."""
    tallies = defaultdict(float)
    for pattern, n in sorted(h["hits"].items()):
        days, flags = pattern.split("/")
        if flags[-1] == "x":
            continue
        eligible = sum(1 << i for i, f in enumerate(flags[:6]) if f == "1")
        dist = cadence.bookings(days, lead, 950, q) if lead else ((127, 1),)
        total = 1000 ** len(days) if lead else 1
        for mask, w in dist:
            if mask & 64:
                tallies[(eligible & mask).bit_count(), int(flags[-1])] += n * w / total
    return tallies


def payload():
    raw = notice.OUT.read_bytes()
    need(sha256(raw).hexdigest() == notice.PIN)
    data = json.loads(raw)
    ref = notice.cohort.read()["panels"]
    rows = {}
    for k, table in data["histograms"].items():
        full = ref[k]["cost"]["allYesterday"]["attempted"]
        maximum = ref[k]["requests"]["initial"]["arms"]["allYesterday"]["confirmed"]
        panel = []
        for lead, q in SCHEDULES:
            h = table["large"][str(lead or 5)]
            freq = counts(h, lead, q)
            if lead:
                (line,) = [
                    x for x in data["summary"][k] if x[:4] == ["large", lead, 950, q]
                ]
                base, control = line[4:]
            else:
                base, control = full, maximum
            for loss, shared in product(LOSSES, (False, True)):
                for name, (s, n) in policies(loss, shared).items():
                    hits = fsum(v * chance(*key, s) for key, v in freq.items())
                    need(0 <= hits <= control + 0.00001)
                    if not loss:
                        need(round(hits, 5) == control)
                    panel.append(
                        [
                            lead,
                            q,
                            loss,
                            shared,
                            name,
                            round(base * n, 5),
                            round(hits, 5),
                        ]
                    )
        rows[k] = panel
    return {
        "source": notice.PIN,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "columns": [
            "leadOrDaily",
            "extraPer1000",
            "lossPer1000",
            "sharedLoss",
            "method",
            "attempts",
            "verified",
        ],
        "panels": rows,
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
        print(sha256(OUT.read_bytes()).hexdigest())
    raw = OUT.read_bytes()
    if sys.argv[1:] != ["--write"]:
        need(sha256(raw).hexdigest() == PIN)
    need(json.loads(raw) == result)
    print("observer costs", len(result["panels"]["1"]), "policies per cohort")


if __name__ == "__main__":
    main()
