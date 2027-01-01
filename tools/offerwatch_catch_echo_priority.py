"""Device-only priority for first alerts. Nothing here suppresses a repeat or permits display."""

from tools import offerwatch_catch_echo_scan as scan

w, need = scan.w, scan.need


def choose(*, mode, shown, **data):
    """Keep the full queue. Only demote an identical previously displayed amount and window."""
    need(mode in ("unseen", "added") and type(shown) is dict)
    queue = scan.plan(**data)
    names = queue["check"] + queue["deferred"]
    need(shown.keys() <= set(data["watches"]))
    current = scan.echo.fare.snapshot(
        data["approved"], w.encode(data["products"]).encode()
    )
    repeats = set()
    for name, past in shown.items():
        w.fields(past, "id", "unit", "fee", "start_ms", "end_ms", "shown_ms")
        need(w.num(past["id"], 1, 2**53 - 1) == data["approved"][name])
        start, end = w.num(past["start_ms"]), w.num(past["end_ms"])
        sent = w.num(past["shown_ms"])
        need(start <= sent < end and sent <= data["now_ms"])
        w.num(past["unit"])
        w.num(past["fee"], 0)
        if name in names and all(
            current[name][key] == past[key]
            for key in ("unit", "fee", "start_ms", "end_ms")
        ):
            repeats.add(name)
    added = set(queue["added"])
    order = sorted(
        names, key=lambda s: (s in repeats, mode == "added" and s not in added)
    )
    limit = data["limit"]
    return queue | {
        "check": order[:limit],
        "deferred": order[limit:],
        "same_as_shown": sorted(repeats),
    }


def rebuild(read, *, store, origin_current, now_ms, **options):
    need(
        type(read) is scan.echo.Read and read.store == store and origin_current is True
    )
    need(
        read.requested_ms
        <= read.observed_ms
        <= w.num(now_ms)
        <= read.requested_ms + 1000
    )
    return choose(
        approved=dict(read.scope), products=w.read(read.raw), now_ms=now_ms, **options
    )
