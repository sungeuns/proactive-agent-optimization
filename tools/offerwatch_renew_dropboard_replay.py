"""Private historical comparison. A calendar day with no data breaks continuity."""

import sys

from . import offerwatch_renew_dropboard as db


def replay(raw, watch, period):
    shop, days = db.parse(raw)
    source, caps = db.read_watch(watch)
    db.need(source == shop)
    db.number(period, 31)
    first, last = min(days), max(days)
    db.need(first < last and last - first <= 366)
    targets = set()
    truth = {}
    local = {}
    for d in range(first + 1, last + 1):
        prior = days.get(d - 1, {})
        frame = days.get(d, {})
        entries = {}
        for sku, p in frame.items():
            if sku not in caps or p > caps[sku]:
                continue
            if prior.get(sku, 0) > caps[sku]:
                entries[sku] = (sku, d)
                targets.add((sku, d))
            elif sku in truth.get(d - 1, {}):
                entries[sku] = truth[d - 1][sku]
        truth[d] = entries
        local[d] = db.public(shop, days, d)
    profiles = []
    for shift in range(1, period + 1):
        count = 0
        visible = set()
        previous = days[first]
        last_entry = {}
        direct = set()
        hits = set()
        unsupported = 0
        body = 0
        before = 0
        for d in range(first + shift, last + 1, period):
            visible.update(truth[d].values())
            cur = days.get(d, {})
            count += 1
            for k, p in cur.items():
                if k not in caps or not p <= caps[k] < previous.get(k, 0):
                    continue
                if k in truth[d]:
                    direct.add(truth[d][k])
                else:
                    unsupported += 1
            previous = cur
            content = local[d]["windows.jsonl"]
            body += len(content)
            before += len(local[d]["prices.jsonl"])
            for row in db.choose(
                db.intervals(content, shop, d), caps, first, last_entry
            ):
                k = row["sku"]
                entry = db.day(row["entry"])
                db.need((k, entry) == truth[d].get(k))
                hits.add((k, entry))
                last_entry[k] = entry
        db.need(hits <= visible and direct <= visible)
        profiles.append(
            {
                "offset": shift,
                "visits": count,
                "overlap": len(visible),
                "current_hits": len(direct),
                "unsupported": unsupported,
                "window_hits": len(hits),
                "window_body_bytes": body,
                "current_body_bytes": before,
            }
        )
    return {
        "simulation": True,
        "step_days": period,
        "opportunities": len(targets),
        "starts": profiles,
    }


def pool(paths, raw, clock=db.stamp):
    """Same trusted operator only. Return at most a check hint."""
    db.need(1 <= len(paths) <= 100)
    day = db.today(clock())
    needed = set()
    shop = None
    covered = set()
    for path in paths:
        loc = db.place(path)
        db.need(loc not in covered)
        covered.add(loc)
        with db.closing(db.connect(path)) as conn:
            conn.execute("BEGIN")
            info = conn.execute("SELECT shop FROM enrollment WHERE id=1").fetchone()
            if not info:
                continue
            if shop is None:
                shop = db.key(info[0])
            db.need(info == (shop,))
            result = db.decide(conn, "scan", raw, b"", clock)
            needed.update(result["items"])
    db.need(db.today(clock()) == day and len(needed) <= 10000)
    if not needed:
        return {"status": "idle" if shop else "retired"}
    return {
        "status": "check",
        "shop": shop,
        "day": db.iso(day),
        "items": sorted(needed),
    }


def main(args):
    if args[:1] == ["pool"]:
        return db.encode(pool(args[1:], sys.stdin.buffer.read(db.WIRE + 1))) + b"\n"
    if args[:1] != ["replay"]:
        return db.main(args)
    _, name, period = args
    with db.Path(name).open("rb") as f:
        raw = f.read(db.LIMIT + 1)
    return (
        db.encode(replay(sys.stdin.buffer.read(db.LIMIT + 1), raw, db.integer(period)))
        + b"\n"
    )
