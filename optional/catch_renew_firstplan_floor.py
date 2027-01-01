"""Full denominator follow-up. Counts include the first item inspected per group."""

import json
import sys
from collections import Counter

from . import catch_renew_firstplan_history as history

need = history.need
OUT = history.OUT.with_name("catch-renew-firstplan-floor.json")
PLAN = history.PLAN.with_name("catch-renew-firstplan-floor.ko.md")
PIN = "99a6cc974f537dcc909c4c896b875d9367ec33dfcbed3aca1e741cd2e3874a7a"


def measure(groups, summary):
    c = {str(n): Counter() for n in (1, 5)}
    for rows in groups.values():
        for pct in (1, 5):
            tally = c[str(pct)]
            observed = {}
            for _, _, price, prior, fee in sorted(rows):
                spare = (price + prior) * (100 - pct) // 100 - price
                tally["all"] += 1
                if spare < 0:
                    need(fee >= 0)
                    continue
                tally["possible"] += 1
                win = fee <= spare
                tally["hits"] += win
                for k, group in (("shop", -1), ("peer", prior)):
                    if group not in observed:
                        observed[group] = fee
                        tally[k + "First"] += 1
                    elif observed[group] > spare:
                        tally[k + "Missed"] += win
                        continue
                    tally[k + "Checks"] += 1
                    tally[k + "Found"] += win
    return {key: dict(v) for key, v in c.items()}


def run():
    return history.reduce_archive(measure) | {"floor": history.original.digest(PLAN)}


def check():
    prior = history.check()
    need(history.original.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    need(data["floor"] == history.original.digest(PLAN))
    for name, part in prior["panels"].items():
        for pct in ("1", "5"):
            r = data["panels"][name][pct]
            need(r["all"] == part["counts"]["included"] >= r["possible"] >= r["hits"])
            need(r["peerFirst"] >= r["shopFirst"])
            for method in ("shop", "peer"):
                need(r[method + "First"] <= r[method + "Checks"] <= r["possible"])
                need(r[method + "Found"] + r[method + "Missed"] == r["hits"])
    return data


if __name__ == "__main__":
    result = check()
    if sys.argv[1:] == ["--rebuild"]:
        need(result == run())
    else:
        need(not sys.argv[1:])
    print(json.dumps(result["panels"]))
