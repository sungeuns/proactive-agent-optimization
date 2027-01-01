"""Reach and cost thresholds from the same complete shopping sample."""

import json
import sys

from tools.offerwatch_renew_firstlook_work import compare

from . import catch_renew_firstlook_cache as cache
from . import catch_renew_firstlook_demand as demand


def cases():
    observed = cache.frozen()
    history = demand.frozen()
    for step in ("300", "3600"):
        for label in ("Short", "Long"):
            yield (
                step + label,
                {
                    "reads": observed["batch"][step]["hundred"],
                    "read_cost": 1,
                    "runs": observed["all"]["runs"],
                    "run_cost": 2,
                    "events": history["work"]["broadcasts"],
                    "event_cost": 2,
                    "extra": 0,
                    "common": 0,
                    "check_hits": observed["hits"][step + label],
                    "signal_hits": history["groups"]["all"]["signal60" + label],
                },
            )


def audit():
    rows = dict(cases())
    first = rows["300Long"]
    result = {key: compare(r) for key, r in rows.items()}
    demand.need([z["hit_margin"] for z in result.values()] == [538, 77, 2890, 2388])
    for q in result.values():
        demand.need(q["signal_cost"] == 797302)
    for field, max_add in (("common", 98430), ("extra", 88587)):
        for bonus in (0, 1):
            r = compare(first | {field: max_add + bonus})
            demand.need(r["cost_10x_and_reach_preserved"] == (bonus == 0))
    return result


if __name__ == "__main__":
    demand.need(sys.argv[1:] == [])
    print(json.dumps(audit()))
