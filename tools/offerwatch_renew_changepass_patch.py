"""Public board and changed-row validation. Never infer a customer's private terms."""

import runpy
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_changepass as cp
else:
    cp = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("change.py"))))

need = cp.need


def total(row):
    need(
        type(row) is list
        and len(row) == 5
        and all(type(n) is int and 0 <= n <= 1000000000 for n in row)
        and row[0] > 0
    )
    return sum(row[:3]) if row[3] > row[4] else None


def amounts(base, head, watch, saved, reply, *, now, full=False):
    """Return applicable public prices or None if the coverage is uncertain."""
    try:
        items = base["skus"]
        cp.codes(items)
        cp.codes(watch)
        need(set(watch) <= set(items))
        if full:
            cp.keys(reply, "head", "rows")
            need(type(reply["rows"]) is list and len(reply["rows"]) == len(items))
            cp.keys(reply["head"], "scope", "seq", "at")
            cp.integer(reply["head"]["seq"])
            cp.integer(reply["head"]["at"])
            need(reply["head"] == head)
            cp.inspect(
                base,
                head,
                {
                    "scope": base["scope"],
                    "from": base["seq"],
                    "to": head["seq"],
                    "through": head["at"],
                    "bits": "0" * ((len(items) + 3) // 4),
                    "complete": True,
                },
                watch,
                now,
            )
            board = dict(zip(items, map(total, reply["rows"]), strict=True))
            return {k: board[k] for k in watch}
        cp.keys(reply, "signal", "changes")
        changed = cp.inspect(base, head, reply["signal"], watch, now)
        updates = reply["changes"]
        need(type(updates) is list and len(updates) == len(changed))
        result = {}
        for pair in updates:
            need(type(pair) is list and len(pair) == 2)
            index, row = pair
            need(type(index) is int and 0 <= index < len(items))
            k = items[index]
            need(k in changed and k not in result)
            result[k] = total(row)
        for k in watch:
            if k not in changed:
                need(type(saved[k]) is int and 0 < saved[k] <= 3000000000)
                result[k] = saved[k]
        return {k: result[k] for k in watch}
    except (TypeError, KeyError, IndexError, ValueError, OverflowError, RecursionError):
        return None
