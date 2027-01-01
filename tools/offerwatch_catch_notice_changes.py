"""Advisory discovery only. No message, sequence or cursor authorizes a display."""

from tools import offerwatch_catch_notice as notice

w, need = notice.w, notice.need
MAX_AGE = 5000
FULL_INTERVAL = 60000


def validate(message):
    w.fields(message, "store", "series", "seq", "at_ms", "floor", "updates")
    w.sku(message["store"])
    w.sku(message["series"])
    seq = w.num(message["seq"])
    w.num(message["at_ms"])
    floor = w.num(message["floor"], 1, seq)
    need(type(message["updates"]) is list and len(message["updates"]) <= 100)
    last = 0
    for pair in message["updates"]:
        need(type(pair) is list and len(pair) == 2)
        last = w.num(pair[0], last + 1, 2**53 - 1)
        w.num(pair[1], floor + 1, seq)
    return seq


def publish(*, store, series, approved, products, at_ms, prior, keep=12):
    """Private snapshot + separate public revisions. Use one fixed public group, never one per user."""
    names = notice.scope(approved)
    w.num(keep, 1, 64)
    at_ms = w.num(at_ms)
    items = notice.snapshot(approved, w.encode(products).encode())
    changes = {}
    seq = floor = 1
    if prior is not None:
        w.fields(prior, "approved", "message", "items")
        old = prior["message"]
        seq = validate(old) + 1
        need(old["store"] == store and old["series"] == series and old["at_ms"] < at_ms)
        need(w.encode(prior["approved"]) == w.encode(approved))
        need(type(prior["items"]) is dict and prior["items"].keys() <= approved.keys())
        # If access or availability changed, retire the old public IDs and
        # require a fresh list. Never repeat a disappeared ID in the signal.
        if items.keys() != prior["items"].keys():
            floor = seq
        else:
            floor = max(old["floor"], seq - keep)
            changes = {i: r for i, r in old["updates"] if r > floor}
            need(changes.keys() <= {approved[s] for s in items})
            for name in names:
                if name in items and items[name] != prior["items"][name]:
                    changes[approved[name]] = seq
    message = {
        "store": store,
        "series": series,
        "at_ms": at_ms,
        "seq": seq,
        "floor": floor,
        "updates": [[i, changes[i]] for i in sorted(changes)],
    }
    validate(message)
    return {
        "state": {"items": items, "approved": approved, "message": message},
        "public": message,
    }


def plan(*, store, series, watch, consent, until_ms, now_ms, last, message):
    """Call on a host timer even in silence. Persist after_success only after the full read succeeds."""
    need(consent is True and w.num(now_ms) < w.num(until_ms))
    names = notice.scope(watch)
    identity = {
        "store": w.sku(store),
        "series": w.sku(series),
        "watch": watch,
        "until_ms": until_ms,
    }

    def result(reason, selected, cursor):
        return {
            "reason": reason,
            "skus": selected,
            "path": notice.path({s: watch[s] for s in selected}) if selected else None,
            "after_success": cursor,
        }

    try:
        seq = validate(message)
        need(message["store"] == store and message["series"] == series)
        at = message["at_ms"]
        need(at <= now_ms <= at + MAX_AGE)
    except (TypeError, ValueError, KeyError):
        return result("no_current_signal", names, None)

    full = identity | {"seq": seq, "at_ms": at, "last_full_ms": now_ms}
    if last is None:
        return result("start", names, full)
    try:
        w.fields(last, *identity, "seq", "at_ms", "last_full_ms")
        need(all(w.encode(last[k]) == w.encode(v) for k, v in identity.items()))
        ack = w.num(last["seq"])
        seen = w.num(last["at_ms"])
        prev = w.num(last["last_full_ms"])
        need(prev <= now_ms)
    except (TypeError, ValueError, KeyError):
        return result("reset", names, full)
    if seq <= ack or at <= seen:
        return result("replay", names, None)
    if now_ms - prev >= FULL_INTERVAL:
        return result("periodic", names, full)
    if ack < message["floor"]:
        return result("gap", names, full)
    changed = {i for i, r in message["updates"] if r > ack}
    selected = [s for s in names if watch[s] in changed]
    return result("changes", selected, full | {"last_full_ms": prev})
