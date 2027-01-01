"""Vary the cost of an independent audit and hide every tenth event at its source."""

from collections import Counter

from . import catch_renew_firstlist_cost_replay as c

METHODS = ("buckets", "head", "hour", "sixHours", "day", "week", "backup", "counts")
PERIOD = {
    "hour": 12,
    "sixHours": 72,
    "day": 288,
    "week": 2016,
    "backup": 12,
    "counts": 12,
}


def simulate(events, fault, rounds):
    c.need(fault in ("none", "list", "both"))
    rows = {name: Counter() for name in METHODS}
    board = c.sim.Active()
    public = c.Book()
    source = Counter()
    seen = Counter()
    missed = {name: [] for name in PERIOD}
    audit = Counter()
    pos = 0
    for tick in range(rounds):
        now = 300 * tick
        start = len(public.ids)
        groups = set()
        windows = []
        starts = set()
        while pos < len(events) and events[pos][0] <= now:
            _, kind, pid, x, y = events[pos]
            pos += 1
            if kind == "interest":
                board.change(pid, x)
                if x == 1:
                    starts.add(pid)
            elif kind == "target":
                windows.append((pid, x, y))
            else:
                c.need(kind in ("up", "down"))
                audit["changes"] += 1
                skip = fault != "none" and audit["changes"] % 10 == 0
                if not skip or fault != "both":
                    source[pid % 64] += 1
                    groups.add(pid % 64)
                if not skip:
                    public.add(pid)
                    seen[pid % 64] += 1
                else:
                    audit["dropped"] += 1
        names = set(public.ids[start:])
        direct = (names | starts) & board.items
        starts &= board.items
        audit["initial"] += len(starts)
        parts = public.fetch(start)
        c.need(not parts[2])
        learned = set()
        if not tick % 12:
            learned = {g for g in source if source[g] != seen[g]}
            audit["mismatchedGroups"] += len(learned)
        for method, row in rows.items():
            period = PERIOD.get(method)
            due = period is not None and tick % period == 0
            full = due and method not in ("backup", "counts")
            extra = (
                groups
                if method == "buckets"
                else source
                if due and method == "backup"
                else learned
                if due and method == "counts"
                else ()
            )
            items = starts if method == "buckets" else direct
            if full:
                quantity = len(board.items)
            else:
                quantity = sum(board.groups[c.sim.MODULO][g] for g in extra) + sum(
                    1 for p in items if p % 64 not in extra
                )
            if method == "buckets":
                row.update(c.bill(516, (quantity, 0)))
            else:
                row.update(
                    c.bill(public.head, (quantity, 0), (0, 0, False) if full else parts)
                )
                if due and not full:
                    row.update(c.bill(516))
            pending = missed.get(method)
            if due:
                for pid, short, long in pending:
                    if (full or pid % 64 in extra) and pid in board.items:
                        row["shortLater"] += int(now < short)
                        row["longLater"] += int(now < long)
                pending.clear()
            for pid, short, long in windows:
                hit = pid in board.items and (full or pid in items or pid % 64 in extra)
                if hit:
                    row["shortFirst"] += int(now < short)
                    row["longFirst"] += int(now < long)
                elif pending is not None and not due and now < long:
                    pending.append((pid, short, long))
        if not tick % 12:
            source.clear()
            seen.clear()
    result = {}
    for name, row in rows.items():
        result[name] = c.cost(row) | {
            k: row[k] for k in ("shortFirst", "longFirst", "shortLater", "longLater")
        }
    return {"audit": audit, "methods": result}
