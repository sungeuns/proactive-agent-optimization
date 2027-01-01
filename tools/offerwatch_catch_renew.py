"""First discount after a witnessed regular price. No transport, cart or display authority."""

from dataclasses import replace

from tools import offerwatch_catch_echo_private as private

echo, w, need = private.echo, private.w, private.need
EXT = "offerwatch_renew"


def path(approved):
    return echo.path(approved) + "%2Cextensions." + EXT


def read(*, store, approved, fetch, consent, until_ms, clock=echo.utc_ms):
    """Use the same request/response pairing as the earlier whole-group reader."""

    def request(base, headers, deadline):
        target = path(approved)
        need(base == echo.path(approved))
        reply = fetch(target, headers, deadline)
        need(type(reply) is echo.Response and reply.path == target)
        return replace(reply, path=base)

    return echo.read(
        store=store,
        approved=approved,
        fetch=request,
        consent=consent,
        until_ms=until_ms,
        clock=clock,
    )


def _proof(row, identifier):
    w.fields(row, "id", "from_ms", "to_ms", "unit")
    need(w.num(row["id"], 1, 2**53 - 1) == identifier)
    a, b = w.num(row["from_ms"]), w.num(row["to_ms"])
    need(a <= b <= a + 1000)
    w.num(row["unit"])
    return a, b


def _live(current, store, now_ms, origin_current):
    need(
        type(current) is echo.Read
        and current.store == w.sku(store)
        and origin_current is True
    )
    need(
        w.num(current.requested_ms)
        <= w.num(current.observed_ms)
        <= w.num(now_ms)
        <= current.requested_ms + 1000
    )
    group = dict(current.scope)
    need(current.scope == tuple(sorted(group.items())))
    return group, echo.fare.snapshot(group, current.raw)


def observe(current, *, store, origin_current, now_ms, previous):
    """Maintain a public, single-shop snapshot with no watch list or consent data."""
    group, items = _live(current, store, now_ms, origin_current)
    if previous is None:
        rows = {}
    else:
        w.fields(previous, "store", "approved", "through_ms", "regular")
        need(
            previous["store"] == store
            and w.encode(previous["approved"]) == w.encode(group)
        )
        last = w.num(previous["through_ms"], 1, current.requested_ms - 1)
        rows = previous["regular"]
        need(type(rows) is dict and rows.keys() <= group.keys())
        for sku, p in rows.items():
            need(_proof(p, group[sku])[1] <= last)
        rows = {k: dict(v) for k, v in rows.items()}
    for sku, item in items.items():
        if item["status"] == "no_discount":
            rows[sku] = {
                "id": group[sku],
                "unit": item["unit"],
                "from_ms": current.requested_ms,
                "to_ms": current.observed_ms,
            }
    return {
        "store": store,
        "approved": group,
        "through_ms": current.observed_ms,
        "regular": rows,
    }


def plan(
    *, approved, products, watches, now_ms, limit, consent, kr_single, requested_ms
):
    """Advisory offline comparison. A supplied record is never evidence of its own origin."""
    need(consent is True and kr_single is True and type(watches) is dict)
    names = echo.fare.notice.catalog.scope(list(watches))
    items = echo.fare.snapshot(approved, w.encode(products).encode())
    need(watches.keys() <= approved.keys())
    first = w.num(requested_ms)
    need(first <= w.num(now_ms) <= first + 1000)
    w.num(limit, 0, 100)
    rows = {p["sku"]: p for p in products}
    reasons = {}
    candidates = []
    for name in names:
        req = watches[name]
        w.fields(req, "registered_ms", "cap", "last_shown_ms")
        bound = w.num(req["registered_ms"], 1, first)
        cap = w.num(req["cap"])
        if req["last_shown_ms"] is not None:
            bound = w.num(req["last_shown_ms"], bound, first)
        x = items.get(name)
        if (
            not x
            or x["status"] != "timed"
            or x["fee"] is None
            or x["unit"] + x["fee"] > cap
            or not (
                x["start_ms"] <= first
                and now_ms + echo.fare.notice.batch.DISPLAY_MS < x["end_ms"]
            )
        ):
            reasons[name] = "hold"
            continue
        p = (rows[name].get("extensions") or {}).get(EXT)
        if p is None or p == [] or p == {}:
            reasons[name] = "unconfirmed"
            continue
        a, b = _proof(p, approved[name])
        if b >= first or p["unit"] <= x["unit"]:
            reasons[name] = "inconsistent"
        elif a <= bound:
            reasons[name] = "no_new_evidence"
        else:
            candidates.append((x["end_ms"], x["unit"] + x["fee"], name))
    order = [r[-1] for r in sorted(candidates)]
    return {"check": order[:limit], "deferred": order[limit:], "reasons": reasons}


def select(current, *, store, origin_current, **opts):
    group, _ = _live(current, store, opts["now_ms"], origin_current)
    return plan(
        approved=group,
        products=w.read(current.raw),
        requested_ms=current.requested_ms,
        **opts,
    )


def review(
    first,
    last,
    *,
    store,
    origin_current,
    watches,
    limit,
    entries,
    consent,
    kr_single,
    now_ms,
):
    """Host retains private permission, cart identity, budget and one-shot send guards."""
    need(type(first) is type(last) is echo.Read and first.scope == last.scope)
    need(first.observed_ms < last.requested_ms)
    opts = {
        "store": store,
        "origin_current": origin_current,
        "watches": watches,
        "limit": limit,
        "consent": consent,
        "kr_single": kr_single,
    }
    initial = select(first, now_ms=first.observed_ms, **opts)
    need(type(entries) is dict and entries.keys() <= set(initial["check"]))
    latest = select(last, now_ms=now_ms, **opts)
    valid = set(latest["check"] + latest["deferred"])
    states = private.review_selected(
        last,
        store=store,
        entries=entries,
        now_ms=now_ms,
        consent=consent,
        origin_current=origin_current,
        kr_single=kr_single,
    )

    def terms(r):
        items = echo.fare.snapshot(dict(r.scope), r.raw)
        return {
            p["sku"]: (items.get(p["sku"]), (p.get("extensions") or {}).get(EXT))
            for p in w.read(r.raw)
        }

    before, after = terms(first), terms(last)
    for name in states:
        if (
            name not in valid
            or before[name] != after.get(name)
            or not first.observed_ms
            <= w.num(entries[name]["bill"]["checked_ms"])
            <= last.requested_ms
        ):
            states[name] = {"status": "hold"}
    return states
