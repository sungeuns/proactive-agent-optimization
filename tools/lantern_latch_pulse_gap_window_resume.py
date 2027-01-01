"""A single local watch for fresh group observations. No built-in transport."""

from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_gap_window_topics_cli as csv
from . import lantern_latch_pulse_gate as gate

need, core = p.need, csv.core
ROLE = "resume-1"
FORMAT = "OfferWatch-Resume-preview-1"
HISTORY = 3 * core.HOUR
MARGIN = 3630
MAX_TIME = 253402300799999


def instant(t, lower=1, upper=MAX_TIME):
    return csv.number(t, lower, upper)


def binding(series, epoch, items, width, scope):
    p.series_id(series)
    instant(epoch, 1, MAX_TIME - core.WEEK)
    need(type(items) is dict and 1 <= len(items) <= 100)
    bounds = []
    for sku, pair in items.items():
        need(type(sku) is str and csv.ITEM.fullmatch(sku))
        need(type(pair) is tuple and len(pair) == 2)
        lo, hi = pair
        csv.number(hi, csv.number(lo))
        bounds.append([sku, lo, hi])
    mapping = csv.index(items, width)
    csv.number(scope, 0, max(mapping.values()))
    group = [row for row in bounds if mapping[row[0]] == scope]
    return {
        "format": FORMAT,
        "series": series,
        "epoch": epoch,
        "catalog": p.digest(bounds),
        "width": width,
        "scope": scope,
    }, group


def deadlines(epoch, at, firm, sale):
    end = epoch + core.WEEK
    instant(at, epoch, end - 1)
    instant(firm, at + 1, min(at + core.LAG, end))
    instant(sale, at + 1, end)


def snapshot(series, epoch, items, prices_raw, width, scope, at, firm, sale):
    """Seller side. Timestamps in the ledger are applied offsets, with no assumed delay."""
    meta, group = binding(series, epoch, items, width, scope)
    deadlines(epoch, at, firm, sale)
    edits = csv.parse_edits(prices_raw, items)
    # parse_edits omits opening balances. Read the same validated bytes to
    # include products which never changed and ones last edited before the window.
    last = {}
    for sku, _, _, price, _ in csv.table(prices_raw, csv.CHANGES, 150000):
        last[sku] = int(price)
    names = list(items)
    changes = {sku: [] for sku, _, _ in group}
    for offset, i, before, after in edits:
        when = epoch + offset
        need(when <= at)
        sku = names[i]
        if sku in changes and when > at - HISTORY:
            changes[sku].append((when, before, after))
    rows = []
    for sku, path in changes.items():
        intervals = core.ranges(path, items[sku]) if path else []
        rows.append([sku, last[sku], intervals])
    raw = p.encode(dict(meta, at=at, firm=firm, sale=sale, rows=rows))
    need(len(raw) <= p.LIMIT)
    return raw


def enroll(path, series, epoch, items, watch_raw, width):
    """Create once, in a private directory. No current or past drop is admitted."""
    sku, cap, stop = csv.private(watch_raw, items)
    scope = csv.index(items, width)[sku]
    meta, group = binding(series, epoch, items, width, scope)
    start = instant(p.f.now(), epoch, epoch + stop - 1)
    state = {
        "meta": meta,
        "group": group,
        "sku": sku,
        "cap": cap,
        "start": start,
        "stop": epoch + stop,
        "clock": start,
        "at": 0,
        "pin": None,
        "claimed": 0,
        "outcome": None,
        "pending": None,
        "seen": None,
    }
    p.create(Path(path).absolute(), ROLE, state)
    return view(state, start)


def validate(doc, s):
    meta = s["meta"]
    need(type(doc) is dict and set(doc) == set(meta) | {"at", "firm", "sale", "rows"})
    need(p.encode({k: doc[k] for k in meta}) == p.encode(meta))
    epoch, at = meta["epoch"], doc["at"]
    deadlines(epoch, at, doc["firm"], doc["sale"])
    rows = doc["rows"]
    need(type(rows) is list and len(rows) == len(s["group"]))
    found = None
    remaining = 150000
    for row, (sku, low, high) in zip(rows, s["group"], strict=True):
        need(type(row) is list and len(row) == 3 and row[0] == sku)
        _, price, intervals = row
        left = max(low, csv.number(price))
        latest = at + 1
        need(type(intervals) is list)
        remaining -= len(intervals)
        need(remaining >= 0)
        for part in intervals:
            need(type(part) is list and len(part) == 3)
            lo, hi, stamp = part
            csv.number(lo, left, left)
            left = csv.number(hi, left, high) + 1
            latest = instant(stamp, max(epoch, at - HISTORY) + 1, latest - 1)
        if sku == s["sku"]:
            found = (price, core.match(intervals, s["cap"]))
    need(found is not None)
    return found


def tick(s):
    now = instant(p.f.now(), s["clock"])
    s["clock"] = now
    return now


def closed():
    return {"status": "withdrawn", "pending": None}


def terminal(s):
    """Check authorization before private matching, including after a slow host check."""
    if s.get("closed"):
        return closed()
    if s.get("expired") or tick(s) >= s["stop"]:
        s.clear()
        s["expired"] = True
        return {"status": "expired", "pending": None}
    return None


def view(s, now):
    work = s["pending"]
    expired = now >= s["stop"] or (work and now + MARGIN >= work["until"])
    return {
        "status": "expired" if expired else "pending" if work else "empty",
        "scope": s["meta"]["scope"],
        "at": s["at"],
        "pin": s["pin"],
        "pending": None if expired else work,
        "outcome": s["outcome"],
        "claimed": s["claimed"],
    }


def status(path):
    with p.locked(path, ROLE) as s:
        if stopped := terminal(s):
            return stopped
        return view(s, s["clock"])


def withdraw(path):
    """Permanent tombstone. Never require clock health or a seller to stop."""
    with p.locked(path, ROLE) as s:
        s.clear()
        s["closed"] = True
    return closed()


def receive(path, raw, expected):
    """Pin supplied independently by the host for the latest authoritative response."""
    doc = p.parse(raw)
    need(type(expected) is str and expected == p.digest(doc) and raw == p.encode(doc))
    with p.locked(path, ROLE) as s:
        if stopped := terminal(s):
            return stopped
        price, origin = validate(doc, s)
        if stopped := terminal(s):
            return stopped
        now = s["clock"]
        at = instant(doc["at"], max(s["start"], s["at"]), now)
        if at == s["at"]:
            need(expected == s["pin"])
            return view(s, now)
        if origin is not None and origin <= s["at"]:
            # A complete newer summary cannot resurrect a previously absent entry.
            need(origin == s["seen"])
        # A renewed price promise cannot restart a sale for an old crossing.
        sale = doc["sale"]
        if origin is not None and origin == s["seen"]:
            sale = min(sale, s["sale"])
        s.update(at=at, pin=expected, pending=None, seen=origin, sale=sale)
        if origin is not None and origin > max(s["start"], s["claimed"]):
            until = min(doc["firm"], sale, origin + HISTORY, s["stop"])
            s["pending"] = {
                "sku": s["sku"],
                "total": price,
                "origin": origin,
                "at": at,
                "until": until,
            }
        return view(s, now)


def deliver(path, quote, emit, *, allowed):
    """One bounded local handoff. Callbacks must not reenter this watch.

    The host revalidates current authorization and the observation pin in allowed.
    emit must start before its exclusive cutoff. Exceptions propagate and a crash
    after the durable claim cannot cause an automatic retry of the same entry.
    """
    need(callable(allowed) and callable(emit))
    with p.locked(path, ROLE) as s:
        if stopped := terminal(s):
            return stopped
        current = view(s, s["clock"])
        work = current["pending"]
        if not work:
            return current
        permitted = allowed() is True
        if stopped := terminal(s):
            return stopped
        now = s["clock"]
        if now + MARGIN >= work["until"]:
            return view(s, now)
        if not permitted:
            return {"status": "denied", "pending": work}
        gate.check(quote, work["sku"], work["at"], now)
        if not quote["stock"] or quote["total"] != work["total"]:
            return {"status": "held", "pending": work}
        cutoff = min(
            quote["at"] + gate.WINDOW, min(work["until"], quote["until"]) - MARGIN
        )
        if now >= cutoff:
            return {"status": "expired", "pending": None}
        origin, pin = work["origin"], s["pin"]
        need(origin > s["claimed"] and work["total"] <= s["cap"])
        s.update(pending=None, claimed=origin, outcome="uncertain")
    with p.locked(path, ROLE) as s:
        if stopped := terminal(s):
            return stopped
        if s["pin"] != pin or s["claimed"] != origin:
            return {"status": "superseded", "pending": None}
        cards = ((work["sku"], work["total"], origin),)
        permitted = allowed() is True
        if stopped := terminal(s):
            return stopped
        if permitted and s["clock"] < cutoff and emit(cards, cutoff) is True:
            s["outcome"] = "accepted"
        return {"status": s["outcome"], "pending": None, "claimed": origin}
