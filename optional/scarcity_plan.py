"""Exact single-issue plans and replay against archived WooCommerce guest carts."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from tools.scarcity import design, estimate, initialize, run

from . import scarcity_check

DEST = Path(__file__).resolve().parents[1] / "results/scarcity-plan.json"
FLOORS = (1, 5, 10, 25, 50, 100)


def metric(actual, sizes):
    stats = estimate(100, actual, sizes)
    return {
        **stats,
        "ready_calls": 5 * stats["mean"],
        "first_calls": 100 + 5 * stats["mean"],
        "without_last": estimate(100, actual, sizes[:-1])["probability"],
    }


def replay(rows, first, sweep):
    # Same fixed, successful real carts. Only local watch caps differ.
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        initialize(db)

        def act(action, now, **kw):
            return run(
                db, {"op": action, "at": now, "sale": "LAST-LAMP-1", "rev": 1, **kw}
            )

        plan = act("publish", 0, limit=1, end=7, plan=[100, 50, 3, sweep])
        checks = 0
        winners = []
        for i, size in enumerate(plan["sizes"]):
            tickets = act("offer", 2 * i + 1, turn=i + 1)["checks"]
            assert len(tickets) == size
            checks += size
            for op, code in tickets:
                row = rows[op - 1]["seen"]
                eligible = bool(
                    row["valid"]
                    and not row["errors"]
                    and int(row["total"]) <= (100000 if op >= first else 99999)
                )
                if act("finish", 2 * i + 2, operator=op, ticket=code, ok=eligible)[
                    "issue"
                ]:
                    winners.append(op)
            if winners:
                break
        assert winners == ([first] if first <= sum(plan["sizes"]) else [])
        return [checks, *winners]


def evaluate():
    records = json.loads(scarcity_check.REPORT.read_text())
    scarcity_check.verify(records)
    rows = records["waves"][0]["fresh"]["rows"]
    plans = []
    for floor in FLOORS:
        for waves in (1, 2, 3):
            for sweep in (False, True):
                sizes = design(100, floor, waves, sweep)
                scenarios = {str(x): metric(x, sizes) for x in (0, *FLOORS)}
                plans.append(
                    {
                        "floor": floor,
                        "waves": waves,
                        "sweep": sweep,
                        "sizes": sizes,
                        "actual": scenarios,
                    }
                )
    return {
        "plans": plans,
        "by_first": {
            k: [replay(rows, i, k == "sweep") for i in range(1, 102)]
            for k in ("short", "sweep")
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    data = evaluate()
    if args.write:
        DEST.write_text(json.dumps(data, indent=2) + "\n")
    elif json.loads(DEST.read_text()) != data:
        raise SystemExit("Unexpected change")
    print(
        "Verified",
        len(data["plans"]),
        "plans and",
        sum(map(len, data["by_first"].values())),
        "replays",
    )
