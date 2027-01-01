"""Trusted local snapshots for adjacent revisions, seller history for missed ones.

The host authenticates the seller, revision and observation time separately.
None denotes an explicit revalidation of the same complete cached catalog. A
timeout, missing file or unverified empty response must never become None.
"""

from copy import deepcopy

from . import lantern_latch_pulse as p

need = p.need


def read(device, series, caps, expected_seq, at, prices):
    """Enroll on a trusted current table without emitting pre-existing deals."""
    p.series_id(series)
    p.totals(prices)
    doc = {
        "v": 1,
        "series": series,
        "head": p.checkpoint(series, expected_seq, at, prices),
        "prices": prices,
    }
    return p.enroll(device, series, caps, doc, expected_seq)


def _mode(state, expected_seq):
    p.f.positive(expected_seq)
    if state.get("closed"):
        return "withdrawn"
    gap = expected_seq - state["head"][0]
    need(0 <= gap <= p.WINDOW)
    if gap == 0:
        return "unchanged"
    return "current" if gap == 1 else "changes"


def plan(device, expected_seq):
    """Only the shared revision boundary leaves the device, never the watches."""
    with p.locked(device, "agent") as state:
        return {
            "after": state["head"][0],
            "through": expected_seq,
            "mode": _mode(state, expected_seq),
        }


def _adjacent(state, seq, at, table):
    old = state["prices"]
    if table is None:
        table = old
    else:
        p.totals(table)
        need(old.keys() == table.keys())
    rows = [[k, old[k], table[k]] for k in sorted(old) if old[k] != table[k]]
    series = state["series"]
    _, _, stamp = p.checkpoint(series, seq, at, table)
    return {
        "v": 1,
        "series": series,
        "base": state["head"],
        "steps": [[seq, at, rows, stamp]],
    }


def _retry(state, doc):
    if doc is None:
        return
    # An exact replay after the host lost its response may be a gap document.
    # Plain catalogs may themselves contain SKUs called "base" or "steps".
    if type(doc) is dict and type(doc.get("steps")) is list:
        p.validate(doc, state["series"], "base steps", (1, 2))
        need(p.digest(doc) == state.get("last"))
    else:
        p.totals(doc)
        need(doc == state["prices"])


def advance(device, series, expected_seq, at, doc):
    """Consume only the representation appropriate to the device's current head."""
    p.series_id(series)
    need(type(at) is int and 0 < at < 253402300800000)
    with p.locked(device, "agent") as state:
        mode = _mode(state, expected_seq)
        if mode == "withdrawn":
            return p.reply(state, mode)
        need(series == state["series"])
        after, previous, _ = state["head"]
        if mode == "unchanged":
            need(at == previous)
            _retry(state, doc)
            return p.reply(state, mode)
        need(at > previous)
        if mode == "current":
            patch = _adjacent(state, expected_seq, at, doc)
        else:
            p.validate(doc, series, "base steps", (1, 2))
            patch = deepcopy(doc)
            steps = patch["steps"]
            need(type(steps) is list and len(steps) == expected_seq - after)
            final = steps[-1]
            need(type(final) is list and len(final) >= 2 and final[1] == at)
    # p.sync verifies the original base, each resulting checkpoint and any
    # competing sync or withdrawal under a new write lock, or rejects all work.
    return p.sync(device, patch, expected_seq)
