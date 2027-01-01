"""Local planning only. Recover post-registration sales at the same advertised price."""

from tools import offerwatch_catch_echo_scan as scan

echo, w, need = scan.echo, scan.w, scan.need


def classify(items, registered_ms, confirmed, cap, limit, now_ms):
    """The caller supplies normalized, timed, available single-item offers in one context."""
    need(
        type(registered_ms) is dict and type(items) is dict and type(confirmed) is list
    )
    names = echo.fare.notice.catalog.scope(list(registered_ms))
    t = w.num(now_ms)
    w.num(cap)
    w.num(limit, 0, 100)
    known = set()
    for s in names:
        w.num(registered_ms[s], 1, t)
    need(len(confirmed) <= 200)
    for key in confirmed:
        w.fields(key, "sku", "unit", "fee", "start_ms", "end_ms", "shown_ms")
        s = w.sku(key["sku"])
        need(s in registered_ms)
        start, end, shown = (w.num(key[k]) for k in ("start_ms", "end_ms", "shown_ms"))
        need(registered_ms[s] < start <= shown < end and shown <= t)
        known.add((s, w.num(key["unit"]), w.num(key["fee"], 0), start, end))
    queue = []
    reasons = {"hold": [], "preexisting": [], "already_shown": []}
    for s in names:
        x = items.get(s)
        if not x or x["status"] != "timed" or x["fee"] is None:
            reasons["hold"].append(s)
            continue
        unit, fee, start, end = (
            w.num(x["unit"]),
            w.num(x["fee"], 0),
            w.num(x["start_ms"]),
            w.num(x["end_ms"]),
        )
        need(x["sku"] == s and start < end)
        if (
            unit + fee > cap
            or start > t
            or t + echo.fare.notice.batch.DISPLAY_MS >= end
        ):
            reasons["hold"].append(s)
        elif start <= registered_ms[s]:
            reasons["preexisting"].append(s)
        elif (s, unit, fee, start, end) in known:
            reasons["already_shown"].append(s)
        else:
            queue.append((end, unit + fee, s))
    order = [r[-1] for r in sorted(queue)]
    return reasons | {"check": order[:limit], "deferred": order[limit:]}


def plan(
    *,
    approved,
    products,
    registered_ms,
    confirmed,
    cap,
    limit,
    now_ms,
    consent,
    kr_single,
):
    """Simulation. Inputs have no authority to approve requests or send notifications."""
    need(consent is True and kr_single is True)
    need(type(approved) is dict)
    need(type(registered_ms) is dict and registered_ms.keys() <= approved.keys())
    items = echo.fare.snapshot(approved, w.encode(products).encode())
    return classify(items, registered_ms, confirmed, cap, limit, now_ms)


def select(read, *, store, origin_current, now_ms, **options):
    """Only pass a Read from this host. New quotes, live consent and a final read follow."""
    need(type(read) is echo.Read and read.store == store and origin_current is True)
    need(type(options.get("registered_ms")) is dict)
    need(
        w.num(read.requested_ms)
        <= w.num(read.observed_ms)
        <= w.num(now_ms)
        <= read.requested_ms + 1000
    )
    need(
        all(w.num(ms) <= read.requested_ms for ms in options["registered_ms"].values())
    )
    return plan(
        approved=dict(read.scope), products=w.read(read.raw), now_ms=now_ms, **options
    )
