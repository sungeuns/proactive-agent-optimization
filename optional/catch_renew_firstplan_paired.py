"""Same targets for the two ways to select a peer. Counts only."""

import json
import sys
from collections import Counter, defaultdict

from . import catch_renew_firstplan_history as history

need = history.need
OUT = history.OUT.with_name("catch-renew-firstplan-paired.json")
PLAN = history.PLAN.with_name("catch-renew-firstplan-history-paired.ko.md")
PIN = "f1d94543b9fcbae0e9d7aeeba17e3ae918923d5a02cad5c9c97c89a4a7ceed99"


def measure(groups, summary):
    c = Counter()
    for rows in groups.values():
        if len(rows) < 2:
            continue
        by_fee = defaultdict(list)
        for row in rows:
            by_fee[row[3]].append(row)
        if len(by_fee) == len(rows):
            continue
        common = min(rows)
        c["shops"] += 1
        for part in by_fee.values():
            if len(part) < 2:
                continue
            first, *others = sorted(part)
            c["groups"] += 1
            for at, _, price, prior, fee in others:
                c["others"] += 1
                need(common[0] <= first[0] <= at < common[0] + 3600)
                for pct in (1, 5):
                    cap = (price + prior) * (100 - pct) // 100
                    win = price + fee <= cap
                    c[f"hits{pct}"] += win
                    for label, marker in (("store", common), ("same", first)):
                        k = f"{label}{pct}"
                        selected = price + marker[4] <= cap
                        c[k + "Queries"] += selected
                        c[k + "Found"] += selected and win
                        c[k + "Outside"] += selected and not win
                        c[k + "Miss"] += not selected and win
    return dict(c)


def run():
    return history.reduce_archive(measure) | {"paired": history.original.digest(PLAN)}


def check():
    prior = history.check()
    need(history.original.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    need(data["paired"] == history.original.digest(PLAN))
    for run, p in prior["panels"].items():
        stats = data["panels"][run]
        need(stats["others"] == p["same"]["others"])
        need(stats["groups"] == p["same"]["groups"] >= stats["shops"])
        for pct in ("1", "5"):
            need(stats["hits" + pct] == p["same"][pct + "hit"])
            need(stats["same" + pct + "Outside"] == p["same"][pct + "outside"])
            for mode in ("store", "same"):
                k = mode + pct
                need(stats[k + "Queries"] == stats[k + "Found"] + stats[k + "Outside"])
                need(stats[k + "Miss"] + stats[k + "Found"] == stats["hits" + pct])
    return data


if __name__ == "__main__":
    result = check()
    if sys.argv[1:] == ["--rebuild"]:
        need(result == run())
    else:
        need(not sys.argv[1:])
    print(json.dumps(result["panels"]))
