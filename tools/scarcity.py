"""One-sale rehearsal for cooperating operators. No stock holds, orders or delivery."""

import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory

MAX = 1000
WINDOW = 5


def require(ok):
    if not ok:
        raise ValueError("Invalid rehearsal action or state")


def integer(x, low=1, high=10**12):
    require(type(x) is int and low <= x <= high)
    return x


def design(n, floor, waves, sweep=False):
    """Fewest expected invitations at a given count, for 99% coverage or a full fallback."""
    integer(n, 1, 200)
    integer(floor, 1, n)
    integer(waves, 1, 3)
    require(type(sweep) is bool)
    # All sets of eligible positions are equiprobable. The kth entry counts
    # those for which none of the first k invitations can lead to an issue.
    miss = [comb(n - i, floor) for i in range(n + 1)]
    k = n if sweep else next(i for i, v in enumerate(miss) if 100 * v <= miss[0])
    # A longer plan can always be truncated at k. Store integer costs in
    # units of 1 / C(n,floor) so tie breaking is exact and reproducible.
    dp = {0: (0, ())}
    for _ in range(min(k, waves)):
        dp = {
            j: min(
                (cost + (j - i) * miss[i], seq + (j - i,))
                for i, (cost, seq) in dp.items()
                if i < j
            )
            for j in range(min(dp) + 1, k + 1)
        }
    return list(dp[k][1])


def estimate(n, actual, sizes):
    """Expected number of invites and at least one match under random ordering."""
    integer(n, 1, 200)
    integer(actual, 0, n)
    denom = comb(n, actual)
    cost = sent = 0
    for count in sizes:
        integer(count, 1, n - sent)
        cost += count * comb(n - sent, actual)
        sent += count
    return {
        "mean": cost / denom,
        "probability": (denom - comb(n - sent, actual)) / denom,
    }


def order(ready, previous, room):
    """Allocate one check per operator per pass, up to each local queue length."""
    require(type(ready) is list and 1 <= len(ready) <= MAX)
    left = {}
    for pair in ready:
        require(type(pair) is list and len(pair) == 2)
        operator, count = pair
        require(integer(operator, 1, MAX) not in left)
        left[operator] = integer(count, 1, MAX)
    queue = sorted(left, key=lambda n: (n <= previous, n))
    take = []
    while room and queue:
        for operator in queue:
            take.append(operator)
            left[operator] -= 1
            room -= 1
            if not room:
                break
        queue = [n for n in queue if left[n]]
    return take


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS sale(
        id TEXT PRIMARY KEY, rev INTEGER, cap INTEGER, ends INTEGER, clock INTEGER,
        cursor INTEGER, turn INTEGER, width INTEGER, plan TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS checks(
        ticket INTEGER PRIMARY KEY, operator INTEGER, deadline INTEGER, state TEXT)""")


def totals(db):
    return dict(db.execute("SELECT state,count(*) FROM checks GROUP BY state"))


def update(db, event):
    """Handle one local action under the caller's write lock."""
    sale = event["sale"]
    require(type(sale) is str and re.fullmatch("[A-Z0-9-]{1,40}", sale))
    now = integer(event["at"], 0)
    rev = integer(event["rev"])
    action = event["op"]
    extra = event.keys() - {"sale", "at", "rev", "op"}
    old = db.execute("SELECT * FROM sale").fetchone()
    if old:
        name, version, cap, end, clock, cursor, turn, width, plan = old
        require(sale == name and now >= clock)
        db.execute("UPDATE sale SET clock=?", (now,))
        db.execute(
            "UPDATE checks SET state='expired' WHERE state='open' AND deadline<=?",
            (now,),
        )
    if action == "publish":
        require(
            extra
            in (
                {"limit", "end"},
                {"limit", "end", "parallel"},
                {"limit", "end", "plan"},
            )
        )
        parallel = integer(event.get("parallel", 1), 1, 4)
        limit = integer(event["limit"], 0, MAX)
        ends = integer(event["end"], now + 1)
        schedule = ""
        if "plan" in event:
            params = event["plan"]
            require(type(params) is list and len(params) in (3, 4) and limit <= 1)
            schedule = json.dumps([params, design(*params)])
        if not old:
            db.execute(
                "INSERT INTO sale VALUES(?,?,?,?,?,0,0,?,?)",
                (sale, rev, limit, ends, now, parallel, schedule),
            )
        else:
            require(now < end and rev >= version and schedule == plan)
            if rev == version:
                require((cap, end, width) == (limit, ends, parallel))
            else:
                db.execute("UPDATE checks SET state='void' WHERE state='open'")
                db.execute(
                    "UPDATE sale SET rev=?,cap=?,ends=?,width=?",
                    (rev, limit, ends, parallel),
                )
        result = {"published": rev, "issued": totals(db).get("issued", 0)}
        if schedule:
            result["sizes"] = json.loads(schedule)[1]
        return result
    require(old and rev == version)
    if action == "status":
        require(not extra)
        return {
            "turn": turn,
            "end": end,
            "limit": cap,
            **({"sizes": json.loads(plan)[1]} if plan else {"parallel": width}),
            "states": totals(db),
        }
    require(now < end)
    if action == "offer":
        require(
            extra == ({"turn"} if plan else {"ready", "turn"})
            and integer(event["turn"]) == turn + 1
        )
        counts = totals(db)
        # One simultaneous wave. Retry after all outstanding checks finish or expire.
        require(not counts.get("open"))
        room = max(0, cap - counts.get("issued", 0))
        if plan:
            sizes = json.loads(plan)[1]
            require(turn < len(sizes) and room)
            picked = list(range(cursor + 1, cursor + 1 + sizes[turn]))
        else:
            picked = order(event["ready"], cursor, room * width)
        due = min(now + WINDOW, end)
        tickets = []
        for operator in picked:
            row = db.execute(
                "INSERT INTO checks(operator,deadline,state) VALUES(?,?,'open')",
                (operator, due),
            )
            tickets.append([operator, row.lastrowid])
        db.execute(
            "UPDATE sale SET cursor=?,turn=turn+1", (picked[-1] if picked else cursor,)
        )
        return {"checks": tickets, "before": due}
    if action == "finish":
        require(extra == {"operator", "ticket", "ok"} and type(event["ok"]) is bool)
        owner = integer(event["operator"], 1, MAX)
        ticket = integer(event["ticket"])
        state = "passed"
        if event["ok"]:
            state = "issued" if totals(db).get("issued", 0) < cap else "full"
        changed = db.execute(
            "UPDATE checks SET state=? WHERE ticket=? AND operator=? AND state='open' AND deadline>?",
            (state, ticket, owner, now),
        )
        # A repeated or lost response cannot authorize a second display.
        return {
            "issue": bool(changed.rowcount and state == "issued"),
            "accepted": bool(changed.rowcount),
        }
    raise ValueError("Unknown action")


def run(db, event):
    require(type(event) is dict)
    db.execute("BEGIN IMMEDIATE")
    try:
        result = update(db, event)
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise


def step(path, event):
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        initialize(db)
        return run(db, event)


def sample():
    # First operator declines after seeing shipping. A late replay cannot issue twice.
    return [
        {"op": "publish", "at": 0, "limit": 1, "end": 12},
        {"op": "offer", "at": 1, "turn": 1, "ready": [[1, 2], [2, 1]]},
        {"op": "finish", "at": 2, "operator": 1, "ticket": 1, "ok": False},
        {"op": "offer", "at": 3, "turn": 2, "ready": [[1, 1], [2, 1]]},
        {"op": "finish", "at": 4, "operator": 2, "ticket": 2, "ok": True},
        {"op": "finish", "at": 4, "operator": 2, "ticket": 2, "ok": True},
        {"op": "status", "at": 5},
    ]


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("operation", choices=["demo", "step", "plan"])
    cli.add_argument("file", nargs="?", type=Path)
    args = cli.parse_args()
    try:
        if args.operation == "demo":
            require(args.file is None)
            with TemporaryDirectory() as folder:
                out = [
                    step(Path(folder) / "demo.sqlite", dict(e, sale="DEMO-1", rev=1))
                    for e in sample()
                ]
        elif args.operation == "plan":
            require(args.file is None)
            raw = sys.stdin.buffer.read(1025)
            require(len(raw) <= 1024)
            inputs = json.loads(raw.decode())
            require(type(inputs) is list and len(inputs) in (4, 5))
            n, floor, waves, actual, *options = inputs
            sizes = design(n, floor, waves, *options)
            out = {"sizes": sizes, **estimate(n, actual, sizes)}
        else:
            path = args.file
            require(path and path.suffix == ".sqlite" and not path.is_symlink())
            raw = sys.stdin.buffer.read(65537)
            require(len(raw) <= 65536)
            event = json.loads(raw.decode(), object_pairs_hook=unique)
            out = step(path, event)
    except (KeyError, TypeError, ValueError, RecursionError, sqlite3.Error, OSError):
        cli.error(
            "Check the sale, clock, queue and revision. Use a dedicated rehearsal file."
        )
    print(json.dumps(out))


if __name__ == "__main__":
    main()
