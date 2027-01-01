"""Expected independent coverage under hypothetical missed and extra advance notices."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product

from . import catch_renew_arrival_history as cohort

need = cohort.need
PLAN = cohort.ROOT / "research/catch-renew-arrival-notice-plan.ko.md"
OUT = cohort.ROOT / "results/measured/catch-renew-arrival-notice.json"
PIN = "8345806f43b1a61d1c5928f3ef4028dd602970f65be714494dac2e0ea3308b31"
P = (1000, 950, 800, 500)
Q = (0, 1, 10, 50)
LEAD = (3, 4, 5)
FAMILY = ("lower", "large")


def probability(days, flags, lead, p, q):
    """Scan possible notice dates backwards. One notice covers all preceding lead slots."""
    need(
        len(days) == lead + 6
        and len(flags) == 7
        and set(days) <= set("-yn")
        and set(flags) <= set("01x")
    )
    states = {(0, 0): 1}
    for i in reversed(range(len(days))):
        odds = {"-": 0, "y": p, "n": q}[days[i]]
        out = defaultdict(int)
        for (left, hits), weight in states.items():
            for remaining, m in ((lead, odds), (left, 1000 - odds)):
                if not m:
                    continue
                if i == 6 and (not remaining or flags[i] == "x"):
                    continue
                add = int(i < 7 and remaining > 0 and flags[i] == "1")
                out[(max(0, remaining - 1), hits + add)] += weight * m
        states = out
    return sum(w for (_, hits), w in states.items() if hits >= 5) / 1000 ** len(days)


def summarize(hist, p, q, lead):
    n = sum(
        val * (1 - (1 - p / 1000) ** int(key[0]) * (1 - q / 1000) ** int(key[1]))
        for key, val in sorted(hist["cost"].items())
    )
    total = sum(
        val * probability(*key.split("/"), lead, p, q)
        for key, val in sorted(hist["hits"].items())
    )
    return [round(n, 5), round(total, 5)]


def collect(dest, days):
    series = defaultdict(dict)
    for i, day in enumerate(days):
        for key, cash in day.items():
            series[key][i] = cash
    n = len(days)
    for row in series.values():
        start = next(iter(row))
        cap, drop = cohort.weekly.policies(row[start])[0]
        signs = ["-"] * (n + 6)
        opportunities = []
        for t, v in row.items():
            prev = row.get(t - 1)
            if prev is not None:
                signs[t] = "n" if v >= prev else "L" if 100 * v <= 95 * prev else "y"
            if t >= start + 7 and v <= cap and prev is not None and prev > cap:
                past = [row.get(i) for i in range(t - 7, t)]
                if None in past or sum(x >= v + drop for x in past) < 5:
                    continue
                label = "".join(
                    "x" if i - 1 not in row else str(int(row[i] >= v + drop))
                    for i in range(t - 7, t)
                )
                opportunities.append((t, label))
        runs = "".join(signs)
        for lead in LEAD:
            for t in row:
                if t + 1 >= n:
                    continue
                # The quote on t permits a check on t+1 for an event on t+2 or later.
                block = runs[t + 2 : t + 2 + lead]
                large, small, other = (
                    block.count("L"),
                    block.count("y"),
                    block.count("n"),
                )
                dest["lower"][lead]["cost"][str(large + small) + str(other)] += 1
                dest["large"][lead]["cost"][str(large) + str(other + small)] += 1
            for t, label in opportunities:
                block = runs[t - 6 : t + lead]
                dest["lower"][lead]["hits"][block.replace("L", "y") + "/" + label] += 1
                dest["large"][lead]["hits"][
                    block.replace("y", "n").replace("L", "y") + "/" + label
                ] += 1


def extract():
    data = {
        str(i): {
            f: {n: {"cost": Counter(), "hits": Counter()} for n in LEAD} for f in FAMILY
        }
        for i in cohort.source.WINDOWS
    }
    with gzip.open(cohort.source.CACHE, "rb") as f:
        for label, _, days in cohort.panels(f):
            collect(data[label], days)
    return json.loads(json.dumps(data))


def payload(data):
    baseline = cohort.read()["panels"]
    control = cohort.scenarios()["panels"]
    summary = {}
    need(set(data) == set(baseline))
    for k, s in data.items():
        b = baseline[k]
        full = b["cost"]["allYesterday"]["attempted"]
        count = b["requests"]["initial"]["qualified"]
        rows = []
        for kind, lead in product(FAMILY, LEAD):
            h = s[kind][str(lead)]
            need(sum(h["hits"].values()) == count and sum(h["cost"].values()) == full)
            for p, q in product(P, Q):
                cost, hits = summarize(h, p, q, lead)
                need(0 <= hits <= count and 0 <= cost <= full)
                if p == 1000 and q == 0 and lead in (3, 5):
                    label = f"{kind}-{lead}"
                    need(cost == control[k]["cost"][label]["attempted"])
                    need(
                        hits
                        == control[k]["requests"]["initial"]["arms"][label]["confirmed"]
                    )
                rows.append([kind, lead, p, q, cost, hits])
        summary[k] = rows
    return {
        "source": cohort.PIN,
        "reservations": cohort.RES_PIN,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "columns": [
            "family",
            "leadDays",
            "coveragePer1000",
            "extraPer1000",
            "expectedChecks",
            "expectedVerified",
        ],
        "summary": summary,
        "histograms": data,
    }


def main():
    if sys.argv[1:] == ["--write"]:
        result = payload(extract())
        OUT.write_text(json.dumps(result, indent=2) + "\n")
        print(sha256(OUT.read_bytes()).hexdigest())
    raw = OUT.read_bytes()
    if sys.argv[1:] != ["--write"]:
        need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    need(data == payload(data["histograms"]))
    if sys.argv[1:] == ["--daily"]:
        need(extract() == data["histograms"])
    print("notice", len(data["summary"]["1"]), "policies on two cohorts")


if __name__ == "__main__":
    main()
