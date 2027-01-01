"""Estimate the error of applying one product's market history to a specific offer."""

import gzip
import json
import sys
from collections import defaultdict
from datetime import date
from hashlib import sha256
from itertools import groupby

from . import catch_renew_usual_history as prior

source = prior.source
need = prior.need
ROOT = prior.ROOT
PLAN = ROOT / "research/catch-renew-arrival-scope-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-arrival-scope.json"
PIN = "6708ae17951430ca41f4fac6b337a2c50d8082426a7b8be441d657d22c49b95d"
RANKS = (0, 1, 3)
SEGMENTS = ("all", "cheapest", "higher")
RULES = ("exact", "market", "flags", "middle", "sameYesterday")


def empty():
    return {
        prior.POLICIES[n]: {s: {r: [0] * 4 for r in RULES} for s in SEGMENTS}
        for n in RANKS
    }


def score(meter, past, now, market, matching, middle, minimum, cheapest):
    target = now + minimum
    truth = sum(x >= target for x in past) >= 5
    low = sorted(market)[2] >= target
    decisions = (
        truth,
        low,
        sorted(matching)[2] >= target,
        sorted(middle)[2] >= target,
        low and market[-1] == past[-1],
    )
    need(decisions[4] <= decisions[1] <= decisions[2] <= truth)
    for segment in ("all", "cheapest" if cheapest else "higher"):
        for key, selected in zip(RULES, decisions, strict=True):
            meter[segment][key][(0 if truth else 2) + (0 if selected else 1)] += 1


def gather(out, board, lo, hi):
    tables = defaultdict(dict)
    market = {}
    matching = defaultdict(dict)
    middle = {}
    for day in range(lo, hi + 1):
        if day not in board or board[day][0] % 86400 >= 3600:
            continue
        values = []
        for seller, offer in board[day][1].items():
            if not isinstance(offer, tuple):
                continue
            service = offer[2:]
            total = offer[0] + offer[1]
            tables[(seller, service)][day] = total
            row = matching[service]
            row[day] = min(total, row.get(day, total))
            values.append(total)
        if values:
            values.sort()
            market[day] = values[0]
            middle[day] = values[(len(values) - 1) // 2]
    for (_, service), daily in tables.items():
        at = next(iter(daily))
        policies = prior.policies(daily[at])
        for day, total in daily.items():
            if day < at + 7 or daily.get(day - 1, 0) <= total:
                continue
            relevant = [
                (n, policies[n][1])
                for n in RANKS
                if total <= policies[n][0] < daily[day - 1]
            ]
            if not relevant:
                continue
            days = range(day - 7, day)
            if any(d not in daily for d in days):
                continue
            values = [
                [table[d] for d in days]
                for table in (daily, market, matching[service], middle)
            ]
            for n, minimum in relevant:
                score(
                    out[prior.POLICIES[n]],
                    values[0],
                    total,
                    *values[1:],
                    minimum,
                    market[day] == total,
                )


def build():
    digest = sha256()
    result = {str(k): empty() for k in source.WINDOWS}
    windows = {
        str(k): [(date.fromisoformat(v) - source.DAY0).days for v in days]
        for k, days in source.WINDOWS.items()
    }

    def records(f):
        for line in f:
            digest.update(line)
            yield line.rstrip(b"\n").split(b"\t")

    with gzip.open(source.CACHE, "rb") as f:
        for key, g in groupby(records(f), lambda r: (r[0], r[1])):
            if key[0] != b"#":
                k = key[0].decode()
                gather(result[k], source.parse(g), *windows[k])
    need(digest.hexdigest() == prior.DAILY)
    return {
        "source": prior.credit(),
        "reference": prior.PIN,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "order": ["truePositive", "falseNegative", "falsePositive", "trueNegative"],
        "panels": result,
    }


def verify(data):
    raw = prior.OUT.read_bytes()
    need(sha256(raw).hexdigest() == prior.PIN == data["reference"])
    need(
        data["source"] == prior.credit()
        and data["plan"] == sha256(PLAN.read_bytes()).hexdigest()
    )
    panels = json.loads(raw)["panels"]
    need(set(panels) == set(data["panels"]))
    for k, panel in data["panels"].items():
        need(set(panel) == set(empty()))
        for policy, table in panel.items():
            need(set(table) == set(SEGMENTS))
            ref = panels[k]["policies"][policy]["counts"]
            need(
                table["all"]["exact"]
                == [ref["qualified"], 0, 0, ref["entered"] - ref["qualified"]]
            )
            for counts in table.values():
                need(set(counts) == set(RULES))
                tp, fn, fp, tn = counts["exact"]
                need(fn == fp == 0)
                for name, r in counts.items():
                    need(len(r) == 4 and all(type(x) is int and x >= 0 for x in r))
                    need(sum(r[:2]) == tp and sum(r[2:]) == tn)
                    if name != "middle":
                        need(r[2] == 0)
                need(
                    counts["sameYesterday"][0]
                    <= counts["market"][0]
                    <= counts["flags"][0]
                    <= tp
                )
            for name in RULES:
                need(
                    table["all"][name]
                    == [
                        a + b
                        for a, b in zip(
                            table["cheapest"][name], table["higher"][name], strict=True
                        )
                    ]
                )


def main():
    if sys.argv[1:] == ["--write"]:
        data = build()
        verify(data)
        OUT.write_text(json.dumps(data, indent=2) + "\n")
        print(sha256(OUT.read_bytes()).hexdigest())
    raw = OUT.read_bytes()
    if sys.argv[1:] != ["--write"]:
        need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    verify(data)
    if sys.argv[1:] == ["--daily"]:
        need(data == build())
    for k, v in data["panels"].items():
        print(k, v[prior.POLICIES[0]]["all"])


if __name__ == "__main__":
    main()
