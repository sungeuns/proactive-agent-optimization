"""Experimental single-batch checks on an anonymous, one-unit laboratory tariff."""

from tools import offerwatch_renew_pocket as w


def groups(pending, *, public=False):
    """Group local request indices. No reuse outside this already-open batch."""
    sets = {}
    tickets = set()
    w.need(type(public) is bool and type(pending) is list and 0 < len(pending) <= 128)
    for i, (scope, row, request) in enumerate(pending):
        w.p.scope(scope)
        w.p.validate([row])
        w.need(
            row[4]
            and request["status"] == "ask"
            and type(request["revision"]) is int
            and request["revision"] == row[0]
        )
        ticket = request["ticket"]
        w.need(type(ticket) is str and ticket and ticket not in tickets)
        tickets.add(ticket)
        key = (tuple(scope), tuple(row)) if public else i
        sets.setdefault(key, []).append(i)
    return list(sets.values())


def issue(batch, reader, *, public=False):
    """Trusted host. Reader accepts a public scope only, never a user secret."""
    planned = groups(batch, public=public)
    replies = [None] * len(batch)
    for indices in planned:
        scope, row, _ = batch[indices[0]]
        start = w.now()
        w.fresh(row, start)
        unit, fee, total, checked = reader(scope.copy())
        w.need(
            w.p.number(unit, 10**10, 1)
            and w.p.number(fee)
            and w.p.number(total, 2 * 10**10, 1)
            and unit + fee == total
            and w.p.number(checked, w.now() + 1, start)
        )
        for i in indices:
            replies[i] = {
                "scope": scope.copy(),
                "ticket": batch[i][2]["ticket"],
                "revision": row[0],
                "checked": checked,
                "unit": unit,
                "fee": fee,
                "available": True,
                "until": row[5],
            }
    return replies
