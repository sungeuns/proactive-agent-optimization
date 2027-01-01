"""Restartable, per-product watches for one trusted local host.

A store has no subscriber data. One changed export advances one revision.
An unchanged observation only renews freshness. All device replies are private.
"""

import secrets
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_audit as audit
from . import lantern_latch_pulse_local as local
from . import lantern_latch_pulse_time as timed

need, f = p.need, p.f
ROLE = "product-history-v1"
LIMIT = 32
AGE_MS = local.AGE_MS


def _restore(record, seq, current):
    """A strictly decreasing stack in chronological order, newest price last."""
    need(type(record) is list and len(record) == 2)
    cut, pairs = record
    need(type(cut) is int and 0 <= cut < seq)
    need(type(pairs) is list and 1 <= len(pairs) <= LIMIT)
    previous, last = 10**12, cut
    for pair in pairs:
        need(type(pair) is list and len(pair) == 2)
        price, t = pair
        f.positive(price)
        need(price < previous and type(t) is int and last < t <= seq)
        previous, last = price, t
    need(last == seq and previous == current)
    track = audit.Peaks(LIMIT)
    track.cut, track.pairs = cut, pairs
    return track


def _stamp(state):
    # Detect accidental local corruption. Authenticity requires a trusted host.
    return p.digest(
        [
            state[key]
            for key in ("series", "uid", "identity", "head", "terms", "history")
        ]
    )


def _renew(state):
    state["observed_stamp"] = p.digest([state["stamp"], state["seen"]])


def _check(state):
    need(state["observed_stamp"] == p.digest([state["stamp"], state["seen"]]))
    need(state["stamp"] == _stamp(state))
    prices = state["prices"]
    p.totals(prices)
    seq, at, _ = state["head"]
    need(state["head"] == p.checkpoint(state["series"], seq, at, prices))
    need(type(state["seen"]) is int and at <= state["seen"])
    need(state["terms"].keys() == state["history"].keys() == prices.keys())
    for sku, current in prices.items():
        unit, fee, end = state["terms"][sku]
        f.positive(unit)
        need(type(fee) is int and fee >= 0 and unit + fee == current)
        need(end is None or type(end) is int and end > state["seen"])


def capture(source, series, raw):
    """Commit one whole merchant export. A missing or changed SKU invalidates it."""
    p.series_id(series)
    path = Path(source).absolute()
    at, prices, terms, identity = local._read(raw)
    if not path.exists():
        state = {
            "series": series,
            "uid": secrets.token_hex(16),
            "identity": identity,
            "head": p.checkpoint(series, 1, at, prices),
            "prices": prices,
            "terms": terms,
            "history": {k: [0, [[v, 1]]] for k, v in prices.items()},
            "seen": at,
        }
        state["stamp"] = _stamp(state)
        _renew(state)
        try:
            p.create(path, ROLE, state)
        except FileExistsError:
            pass
        else:
            return local._reply(state, "created")
    with p.locked(path, ROLE) as state:
        _check(state)
        need(state["series"] == series and state["identity"] == identity)
        need(prices.keys() == state["prices"].keys() and at >= state["seen"])
        if terms == state["terms"]:
            status = "observed" if at > state["seen"] else "duplicate"
            state["seen"] = at
            _renew(state)
            return local._reply(state, status)
        need(at > state["seen"])
        seq = state["head"][0]
        history = state["history"]
        for sku, price in prices.items():
            track = _restore(history[sku], seq, state["prices"][sku])
            track.push(price, seq + 1)
            history[sku] = [track.cut, track.pairs]
        state.update(
            head=p.checkpoint(series, seq + 1, at, prices),
            prices=prices,
            terms=terms,
            seen=at,
        )
        state["stamp"] = _stamp(state)
        _renew(state)
        return local._reply(state, "changed")


def _snapshot(source, series, age_ms):
    p.series_id(series)
    with p.locked(source, ROLE) as state:
        _check(state)
        local._fresh(state, series, age_ms)
        return state


def _binding(state):
    return {key: state[key] for key in ("uid", "identity", "stamp", "seen")}


def _reply(device, status):
    return p.reply(device, status) | {"unknown": device.get("unknown", [])}


def enroll(device, source, series, caps, *, age_ms=AGE_MS):
    """No initial notification, even if the enrollment price meets the cap."""
    state = _snapshot(source, series, age_ms)
    p.totals(caps)
    need(caps.keys() <= state["prices"].keys())
    watcher = {
        "series": series,
        "caps": caps,
        "prices": state["prices"],
        "head": state["head"],
        "continuous": _binding(state),
        "pending": {},
        "unknown": [],
    }
    p.create(Path(device).absolute(), "agent", watcher)
    return _reply(watcher, "enrolled")


def _advance(watcher, state):
    anchor, seq = watcher["head"][0], state["head"][0]
    pending = watcher["pending"]
    held = set(watcher["unknown"])
    for sku, cap in watcher["caps"].items():
        price = state["prices"][sku]
        track = _restore(state["history"][sku], seq, price)
        start = track.query(cap, anchor)
        if start == audit.UNKNOWN and track.cut == anchor:
            # Only the boundary witness was cut. This device still holds its
            # exact price, and every later exceedance would be in the stack.
            start = anchor + 1 if watcher["prices"][sku] > cap else None
        if price > cap:
            held.discard(sku)
            pending.pop(sku, None)
        elif start == audit.UNKNOWN:
            # Do not carry forward an unverified episode or guess its start.
            pending.pop(sku, None)
            held.add(sku)
        elif start is not None:
            held.discard(sku)
            pending[sku] = {"origin": start}
        else:
            # No new crossing. A prior hold survives until actual evidence
            # arrives. Previously handed-off work stays consumed.
            need(watcher["prices"][sku] <= cap)
        if sku in pending:
            pending[sku].update(through=seq, total=price)
    watcher.update(prices=state["prices"], head=state["head"], unknown=sorted(held))


def _apply(device, state, series, age_ms):
    with p.locked(device, "agent") as watcher:
        if watcher.get("closed"):
            return _reply(watcher, "withdrawn")
        local._fresh(state, series, age_ms)
        prior = watcher.get("continuous")
        need(prior and watcher["series"] == series)
        need(prior["uid"] == state["uid"] and prior["identity"] == state["identity"])
        need(prior["seen"] <= state["seen"])
        anchor, seq = watcher["head"][0], state["head"][0]
        need(anchor <= seq)
        if anchor == seq:
            need(prior["stamp"] == state["stamp"] and watcher["head"] == state["head"])
        else:
            need(state["head"][1] > prior["seen"])
            _advance(watcher, state)
        watcher["continuous"] = _binding(state)
        return _reply(watcher, "updated" if anchor < seq else "unchanged")


def withdraw(device):
    """A wrong-mode CLI invocation must not erase a different kind of watch."""
    with p.locked(device, "agent") as watcher:
        if not watcher.get("closed"):
            need(watcher.get("continuous"))
            seq = watcher["head"][0]
            watcher.clear()
            watcher.update(closed=True, head=[seq])
        return _reply(watcher, "withdrawn")


def follow(device, source, series, *, age_ms=AGE_MS):
    return _apply(device, _snapshot(source, series, age_ms), series, age_ms)


def visit(
    device, source, series, *, allowed, carts, emit, page=1, capacity=2, age_ms=AGE_MS
):
    """Reserve once, verify new quotes and hand off under the same store revision."""
    need(all(callable(cb) for cb in (allowed, carts, emit)))
    state = _snapshot(source, series, age_ms)
    reply = _apply(device, state, series, age_ms)
    if reply["status"] == "withdrawn":
        return timed.gate.reply(reply["through"], "withdrawn")
    terms = state["terms"]
    doc = {
        "v": 1,
        "series": series,
        "head": state["head"],
        "ends": {k: t[2] for k, t in terms.items()},
    }

    def matches(latest):
        return state["stamp"] == latest["stamp"] and state["seen"] <= latest["seen"]

    def permitted():
        return allowed() is True and matches(_snapshot(source, series, age_ms))

    def checked(keys):
        if not permitted():
            return {}
        receipts = carts(keys)
        need(type(receipts) is dict and receipts.keys() <= set(keys))
        valid = {}
        for k, q in receipts.items():
            timed.gate.check(q, k, state["head"][1], f.now())
            if not q["stock"] or [q["unit"], q["fee"]] == terms[k][:2]:
                valid[k] = q
        return valid

    def bounded(items, limit):
        # Only the short local handoff executes under both locks.
        with p.locked(source, ROLE) as latest:
            _check(latest)
            local._fresh(latest, series, age_ms)
            if not matches(latest) or f.now() >= limit:
                return False
            return emit(items, limit)

    return timed.visit(
        device,
        doc,
        stamp=p.digest(doc),
        allowed=permitted,
        carts=checked,
        emit=bounded,
        page=page,
        capacity=capacity,
    )
