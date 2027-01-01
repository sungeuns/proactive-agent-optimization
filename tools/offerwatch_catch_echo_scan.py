"""Rebuild a local, consented checkout queue from the entire new public read."""

from tools import offerwatch_catch_echo as echo

w, need = echo.w, echo.need


def plan(
    *, approved, products, watches, previous, cap, limit, now_ms, consent, kr_single
):
    """Offline advisory computation only. Never drop a SKU because it used to miss a sale."""
    need(consent is True and kr_single is True)
    need(type(watches) is list and type(previous) is list)
    names = echo.fare.notice.catalog.scope(watches)
    known = set(echo.fare.notice.catalog.scope(previous)) if previous else set()
    raw = w.encode(products).encode()
    items = echo.fare.snapshot(approved, raw)
    need(known <= set(names) <= approved.keys())
    now = w.num(now_ms)
    w.num(cap)
    w.num(limit, 0, 100)
    active = {}
    for name in names:
        i = items.get(name)
        if (
            i
            and i["status"] == "timed"
            and i["unit"] <= cap
            and i["start_ms"] <= now
            and now + echo.fare.notice.batch.DISPLAY_MS < i["end_ms"]
        ):
            active[name] = i
    rank = {s: n for n, s in enumerate(echo.fare.order(active, cap))}
    order = sorted(active, key=lambda s: (active[s]["end_ms"], s in known, rank[s]))
    return {
        "check": order[:limit],
        "deferred": order[limit:],
        "added": [s for s in order if s not in known],
        "hold": sorted(set(names) - active.keys()),
        "removed": sorted(known - active.keys()),
    }


def rebuild(read, *, store, origin_current, now_ms, **options):
    """Use only the in-memory Read from this visit. Checkout and final guards come later."""
    need(type(read) is echo.Read and read.store == store and origin_current is True)
    need(
        read.requested_ms
        <= read.observed_ms
        <= w.num(now_ms)
        <= read.requested_ms + 1000
    )
    return plan(
        approved=dict(read.scope), products=w.read(read.raw), now_ms=now_ms, **options
    )
