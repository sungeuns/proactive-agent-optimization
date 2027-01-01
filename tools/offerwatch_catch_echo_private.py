"""Project a checked public group locally, without a query for a private subset."""

import json

from tools import offerwatch_catch_echo as echo

w, need = echo.w, echo.need


def review_selected(
    read, *, store, entries, now_ms, consent, origin_current, kr_single
):
    """Use a Read obtained by this host. Do not deserialize external Read objects."""
    need(type(read) is echo.Read and read.store == store)
    need(consent is True and origin_current is True and kr_single is True)
    need(
        read.requested_ms
        <= read.observed_ms
        <= w.num(now_ms)
        <= read.requested_ms + 1000
    )
    group = dict(read.scope)
    need(type(entries) is dict and entries and entries.keys() <= group.keys())
    echo.fare.snapshot(group, read.raw)
    subset = {s: group[s] for s in entries}
    selected = [p for p in json.loads(read.raw) if p["sku"] in subset]
    return echo.fare.review(
        approved=subset,
        products=selected,
        entries=entries,
        requested_ms=read.requested_ms,
        observed_ms=read.observed_ms,
        now_ms=now_ms,
        consent=True,
        fresh=True,
        kr_single=True,
    )
