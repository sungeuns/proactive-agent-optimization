"""One trusted Linux host. Observe a private merchant snapshot and resume locally.

Only importer-visible prices, fees and active deadlines advance the bounded
change log. No commands, network transport or display code are loaded from data.
Use a dedicated merchant database and a separate private database per watcher.
"""

import secrets
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_time as timed

need, f = p.need, p.f
AGE_MS = 90_000
ROLE = "observations"


def _read(raw):
    table = p.importer.read(raw)
    at, items = table["at"], table["items"]
    need(at <= f.now())
    rows = p.importer.records(raw.decode("utf-8-sig"))
    names = next(rows)
    terms = {}
    prices = {}
    for cells in rows:
        row = dict(zip(names, cells, strict=True))
        sku = row["id"]
        end = None
        period = row.get("sale_price_effective_date")
        if period:
            begin, last = map(p.importer.timestamp, period.split("/"))
            if begin <= at < last:
                end = last
        unit, fee, _ = items[sku]
        terms[sku] = [unit, fee, end]
        prices[sku] = unit + fee
    p.totals(prices)
    return at, prices, terms, p.digest({k: v[2] for k, v in items.items()})


def _reply(state, status):
    return {"through": state["head"][0], "observed": state["seen"], "status": status}


def capture(source, series, raw):
    """One complete export. An unchanged heartbeat advances freshness only."""
    source = Path(source).absolute()
    p.series_id(series)
    at, prices, terms, identity = _read(raw)
    if not source.exists():
        state = {
            "series": series,
            "uid": secrets.token_hex(16),
            "identity": identity,
            "head": p.checkpoint(series, 1, at, prices),
            "prices": prices,
            "terms": terms,
            "log": [],
            "seen": at,
        }
        try:
            p.create(source, ROLE, state)
        except FileExistsError:
            pass
        else:
            return _reply(state, "created")
    with p.locked(source, ROLE) as state:
        need(state["series"] == series and state["identity"] == identity)
        old = state["prices"]
        need(old.keys() == prices.keys() and at >= state["seen"])
        if state["terms"] == terms:
            status = "duplicate" if state["seen"] == at else "observed"
            state["seen"] = at
            return _reply(state, status)
        need(at > state["seen"])
        seq = state["head"][0] + 1
        head = p.checkpoint(series, seq, at, prices)
        changes = [
            [k, old[k], prices[k]] for k in sorted(prices) if old[k] != prices[k]
        ]
        state["log"].append([state["head"], [seq, at, changes, head[2]]])
        state.update(
            log=state["log"][-p.WINDOW :],
            head=head,
            prices=prices,
            terms=terms,
            seen=at,
        )
        return _reply(state, "changed")


def _fresh(state, series, age_ms):
    need(type(age_ms) is int and 0 < age_ms <= 86_400_000)
    need(state["series"] == series and 0 <= f.now() - state["seen"] <= age_ms)


def _snapshot(source, series, age_ms):
    p.series_id(series)
    with p.locked(source, ROLE) as state:
        _fresh(state, series, age_ms)
        return state


def _binding(state):
    return {
        "uid": state["uid"],
        "seen": state["seen"],
        "terms": p.digest(state["terms"]),
    }


def enroll(device, source, series, caps, *, age_ms=AGE_MS):
    """Explicit enrollment only. Do not notify on prices already in budget."""
    state = _snapshot(source, series, age_ms)
    p.totals(caps)
    need(caps.keys() <= state["prices"].keys())
    agent = {
        "series": series,
        "caps": caps,
        "head": state["head"],
        "prices": state["prices"],
        "pending": {},
        "local": _binding(state),
    }
    p.create(Path(device).absolute(), "agent", agent)
    return p.reply(agent, "enrolled")


def _apply(device, state, series, age_ms):
    with p.locked(device, "agent") as s:
        if s.get("closed"):
            return p.reply(s, "withdrawn")
        _fresh(state, series, age_ms)
        binding = _binding(state)
        prior = s.get("local")
        need(s["series"] == series and prior and prior["uid"] == binding["uid"])
        need(prior["seen"] <= binding["seen"])
        after = s["head"][0]
        seq = state["head"][0]
        update = p.public(state, after)
        need(update["base"] == s["head"])
        if after == seq:
            need(prior["terms"] == binding["terms"])
        else:
            need(state["head"][1] > prior["seen"])
            for step in update["steps"]:
                p.changes(s, step)
            for sku, work in s["pending"].items():
                work.update(through=seq, total=s["prices"][sku])
        need(s["head"] == state["head"] and s["prices"] == state["prices"])
        s["local"] = binding
        return p.reply(s, "unchanged" if after == seq else "updated")


def follow(device, source, series, *, age_ms=AGE_MS):
    """Resume through the latest visible transaction, without acknowledging work."""
    state = _snapshot(source, series, age_ms)
    return _apply(device, state, series, age_ms)


def visit(
    device, source, series, *, allowed, carts, emit, page=1, capacity=2, age_ms=AGE_MS
):
    """Host call on startup, timer or wake-up. Network I/O belongs in carts only."""
    need(all(callable(fn) for fn in (allowed, carts, emit)))
    state = _snapshot(source, series, age_ms)
    reply = _apply(device, state, series, age_ms)
    seq = reply["through"]
    if reply["status"] == "withdrawn":
        return timed.gate.reply(seq, "withdrawn")
    terms = state["terms"]
    doc = {
        "v": 1,
        "series": series,
        "head": state["head"],
        "ends": {k: t[2] for k, t in terms.items()},
    }

    def matches(latest):
        return (
            state["uid"] == latest["uid"]
            and state["head"] == latest["head"]
            and state["seen"] <= latest["seen"]
            and state["terms"] == latest["terms"]
        )

    def permitted():
        if allowed() is not True:
            return False
        return matches(_snapshot(source, series, age_ms))

    def quotes(keys):
        if not permitted():
            return {}
        evidence = carts(keys)
        need(type(evidence) is dict and evidence.keys() <= set(keys))
        result = {}
        for sku, item in evidence.items():
            timed.gate.check(item, sku, state["head"][1], f.now())
            if not item["stock"] or [item["unit"], item["fee"]] == terms[sku][:2]:
                result[sku] = item
        return result

    def bounded(items, limit):
        # Hold the source just for the last comparison and bounded synchronous
        # handoff. A newer revision cannot commit between those two operations.
        with p.locked(source, ROLE) as latest:
            _fresh(latest, series, age_ms)
            if not matches(latest) or f.now() >= limit:
                return False
            return emit(items, limit)

    return timed.visit(
        device,
        doc,
        stamp=p.digest(doc),
        allowed=permitted,
        carts=quotes,
        emit=bounded,
        page=page,
        capacity=capacity,
    )
