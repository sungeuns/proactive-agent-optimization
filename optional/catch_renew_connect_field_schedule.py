"""Small local experiment scheduling verification windows for a single authorized shop."""

if __package__:
    from tools import offerwatch_renew_connect as connect
else:
    import offerwatch_renew_connect as connect


def positive(x):
    return type(x) is int and 0 < x < 10**13


def interests(watches):
    connect.need(type(watches) is dict)
    for key, w in watches.items():
        connect.need(type(key) is str and connect.ID.fullmatch(key))
        connect.need(
            type(w) is dict and set(w) == {"prior", "limit", "enabled", "until"}
        )
        connect.need(type(w["enabled"]) is bool)
        for f in ("prior", "limit", "until"):
            connect.need(positive(w[f]))


def fits(row, w):
    price, sale, start, end, available, fee = row
    return (
        start is not None
        and w["enabled"]
        and available == "in_stock"
        and w["prior"] > w["limit"] >= sale + fee
        and sale < price
        and start < end
    )


def windows(raw, watches, now, wait=3000, reserve=2000):
    """Closed intervals for one local timer. The actual cart deadline remains exclusive."""
    connect.need(positive(now) and positive(reserve))
    connect.need(wait is None or (type(wait) is int and 0 <= wait < 10**13))
    table = connect.feed(raw)
    interests(watches)
    limits = {}
    for k, w in watches.items():
        row = table.get(k)
        if row is None or not fits(row, w):
            continue
        begin = row[2] * 1000
        left = max(now, begin)
        right = min(w["until"], row[3] * 1000) - reserve
        if wait is not None:
            right = min(right, begin + wait)
        if left <= right:
            limits[k] = (left, right)
    return limits


def combine(limits):
    """Greedy interval stabbing, each selected point shifted to the first common instant."""
    entries = []
    for k, (start, end) in limits.items():
        connect.need(positive(start) and positive(end) and start <= end)
        entries.append((start, end, k))
    groups = []
    left = right = None
    batch = []
    for start, end, k in sorted(entries):
        if batch and right < start:
            groups.append((left, sorted(batch)))
            batch = []
        right = min(right, end) if batch else end
        left = start
        batch.append(k)
    if batch:
        groups.append((left, sorted(batch)))
    return groups


def schedule(raw, watches, now, wait=3000, reserve=2000):
    return combine(windows(raw, watches, now, wait, reserve))


def active(row, w, now):
    return (
        row is not None
        and fits(row, w)
        and row[2] * 1000 <= now < min(row[3] * 1000, w["until"])
    )


def review(key, row, w, quote, fired, now):
    """A candidate needs current consent and a fresh, correctly bound single-item cart."""
    interests({key: w})
    connect.need(positive(fired) and positive(now) and fired <= now)
    if not active(row, w, now):
        return "closed"
    connect.need(
        type(quote) is dict
        and set(quote) == {"id", "total", "stock", "seen", "expires"}
    )
    connect.need(type(quote["stock"]) is bool)
    for f in ("total", "seen", "expires"):
        connect.need(positive(quote[f]))
    if not (quote["id"] == key and fired <= quote["seen"] <= now < quote["expires"]):
        return "hold"
    if not quote["stock"]:
        return "stock"
    if quote["total"] != row[1] + row[5] or quote["total"] > w["limit"]:
        return "price"
    return "candidate"
