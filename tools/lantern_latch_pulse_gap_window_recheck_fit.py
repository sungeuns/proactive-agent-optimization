"""Local eligibility and missing-history audit for a single complete watch week.

Compute hypothetical opportunities only. A contiguous budget interval is not
a price guarantee, a cart, a permission check, or confirmation of display.
"""

from bisect import bisect_right

from . import lantern_latch_pulse_gap_window_pair_audit as slots

w = slots.w
csv = w.csv
EXAMPLE = (slots.HEADER + "\nPRIMARY,0,1000\nBACKUP,7010,3600000\n").encode("ascii")


def prices(items, raw, sku):
    # Use the same validation as the actual merchant and retain opening price.
    csv.parse_edits(raw, items)
    times, amounts = [], []
    for name, _, stamp, price, _ in csv.table(raw, csv.CHANGES, 150000):
        if name == sku:
            times.append(int(stamp))
            amounts.append(int(price))
    return times, amounts


def episodes(times, amounts, cap, stop):
    start = None
    offers = []
    for i in range(1, len(times)):
        t = times[i]
        if t >= stop:
            break
        if amounts[i - 1] > cap >= amounts[i]:
            start = t
        elif start is not None and amounts[i] > cap:
            offers.append((start, t))
            start = None
    if start is not None:
        offers.append((start, stop))
    return offers


def audit(catalog, applied_raw, private_raw, screens_raw):
    sku, cap, stop = csv.private(private_raw, catalog)
    groups = slots.parse(screens_raw, screens_only=True)
    times, amounts = prices(catalog, applied_raw, sku)
    offers = episodes(times, amounts, cap, stop)
    screens = [groups["PRIMARY"], groups["BACKUP"]]
    direct = possible = 0
    for (start, _), a, b in zip(
        offers, *(slots.earliest(offers, s) for s in screens), strict=True
    ):
        possible += a is not None or b is not None
        direct += a == start or b == start

    # Both hourly arms have the same visibility and sampling clock. The
    # reference ledger is used to grade decisions and to supply history only.
    last = amounts[0]
    start_times = [t for t, _ in offers]
    current = set()
    history = set()
    reads = 0
    ticks = [(at, stop) for at in range(w.core.HOUR // 2, stop, w.core.HOUR)]
    for (at, _), a, b in zip(
        ticks, *(slots.earliest(ticks, s) for s in screens), strict=True
    ):
        if a != at and b != at:
            continue
        reads += 1
        value = amounts[bisect_right(times, at) - 1]
        entry = bisect_right(start_times, at) - 1
        if entry >= 0:
            origin, end = offers[entry]
            if at + slots.SPAN < min(end, origin + w.HISTORY):
                w.need(value <= cap)
                history.add(entry)
                if last > cap:
                    current.add(entry)
        last = value
    w.need(current <= history and len(history) <= possible <= len(offers))
    return {
        "mode": "local_estimate",
        "sent": False,
        "opportunities": len(offers),
        "direct": direct,
        "possible": possible,
        "added": possible - direct,
        "reads": reads,
        "hourly_current": len(current),
        "hourly_history": len(history),
        "extra_history": len(history - current),
    }
