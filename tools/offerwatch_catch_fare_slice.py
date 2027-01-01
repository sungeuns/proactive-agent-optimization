"""Bounded second checks for already approved, independent guest quotes."""

from tools import offerwatch_catch_fare as fare

w, need = fare.w, fare.need


def groups(approved, size=10):
    """Deterministic batches for independent decisions. No cross-batch snapshot."""
    names = fare.notice.scope(approved)
    w.num(size, 1, 100)
    return [
        {s: approved[s] for s in names[i : i + size]}
        for i in range(0, len(names), size)
    ]


def recheck(
    *,
    approved,
    products,
    bills,
    requested_ms,
    observed_ms,
    now_ms,
    consent,
    fresh,
    kr_single,
    reserve_ms=200,
):
    """Select candidates only. In all cases repeat fare.review after rechecking."""
    need(consent is True and fresh is True and kr_single is True)
    need(w.num(requested_ms) <= w.num(observed_ms) <= w.num(now_ms))
    need(type(bills) is dict and bills.keys() == approved.keys())
    latest = fare.snapshot(approved, w.encode(products).encode())
    life = 1000 - w.num(reserve_ms, 0, 1000)
    states = fare.changes(
        latest, {s: {k: b[k] for k in ("unit", "fee")} for s, b in bills.items()}
    )
    for name, bill in bills.items():
        w.fields(
            bill, "sku", "unit", "fee", "total", "stock", "on_sale", "qty", "checked_ms"
        )
        need(
            bill["sku"] == name
            and bill["stock"] is True
            and bill["on_sale"] is True
            and w.num(bill["qty"]) == 1
        )
        need(bill["unit"] + bill["fee"] == w.num(bill["total"]))
        checked = w.num(bill["checked_ms"])
        need(checked <= requested_ms)
        if states[name] != "hold":
            item = latest[name]
            if (
                item["start_ms"] > now_ms
                or item["end_ms"] <= now_ms + fare.notice.batch.DISPLAY_MS
            ):
                states[name] = "hold"
            elif checked < item["start_ms"] or now_ms - checked > life:
                states[name] = "recheck"
    return {
        key: sorted(s for s, value in states.items() if value == key)
        for key in ("hold", "recheck", "same_amount")
    }
