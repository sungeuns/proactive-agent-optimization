"""One explicitly selected set of products. Delivery is applied once to the joint price."""

from . import offerwatch_renew_firstrelay as feed

FORMAT = "offerwatch-basket/1"
need, number, label = feed.need, feed.number, feed.label
encode, decode, cut = feed.encode, feed.decode, feed.cut
INTENT = feed.desk.public.INTENT
LIMIT = 11_000_000_000
MAX = feed.MAX


def header(doc):
    need(type(doc) is dict and doc.get("format") == FORMAT)
    return doc | {"format": feed.FORMAT}


def shape(doc):
    return feed.shape(header(doc))


def basic(doc):
    """Reuse offer identity and chronology checks. Keep shipping rules in the public frame."""
    shape(doc)
    frames = []
    for frame in doc["frames"]:
        need(type(frame) is list and len(frame) == 5)
        seq, at, fee, threshold, edits = frame
        number(threshold, 10**10)
        frames.append([seq, at, fee, edits])
    return header(doc) | {"frames": frames}


def snapshots(doc):
    for seq, at, fee, rows in feed.snapshots(basic(doc)):
        yield seq, at, fee, doc["frames"][seq - 1][3], rows


def validate(doc):
    feed.validate(basic(doc))
    return doc


def observe(doc, items, fee, threshold, at, shop, series, until):
    changed = feed.observe(
        basic(doc) if doc else None, items, fee, at, shop, series, until
    )
    j, t, f, edits = changed["frames"][-1]
    frames = doc["frames"] if doc is not None else []
    return validate(
        changed | {"format": FORMAT, "frames": frames + [[j, t, f, threshold, edits]]}
    )


def checkpoint(doc):
    return feed.checkpoint(header(doc))


def packet(doc, after):
    validate(doc)
    if not number(after, doc["to"] + 1, 0):
        return doc
    return doc | {
        "from": after,
        "base": checkpoint(cut(doc, after)),
        "frames": doc["frames"][after:],
    }


def merge(old, part):
    need(shape(old) == shape(part) and old["to"] <= part["to"])
    start = part["from"]
    if start:
        need(start <= old["to"] and checkpoint(cut(old, start)) == part["base"])
        part = old | {
            "to": part["to"],
            "frames": old["frames"][:start] + part["frames"],
        }
    validate(part)
    need(old["frames"] == part["frames"][: old["to"]])
    return part


def selection(names):
    need(type(names) is list and 2 <= len(names) <= 10)
    for name in names:
        label(name)
    need(len(set(names)) == len(names))
    return sorted(names)


def terms(names, rows, fee, threshold):
    chosen = {}
    unknown = False
    for sku in names:
        if sku not in rows or rows[sku][1] is None:
            unknown = True
        elif rows[sku][1] == 0:
            return {"state": "out"}
        else:
            chosen[sku] = rows[sku]
    if unknown:
        return {"state": "unknown"}
    subtotal = sum(v[1] for v in chosen.values())
    free = subtotal >= threshold
    shipping = 0 if free else fee
    return {
        "state": "in",
        "subtotal": subtotal,
        "shipping": shipping,
        "free": free,
        "total": subtotal + shipping,
        "items": chosen,
    }


def evaluate(doc, names, register, limit, intent, now):
    names = selection(names)
    number(register, doc["to"] + 1)
    number(limit, LIMIT)
    need(intent in INTENT)
    first = True
    high = out = None
    eligible = True
    for seq, at, fee, threshold, rows in snapshots(doc):
        if seq < register:
            continue
        item = terms(names, rows, fee, threshold)
        if first:
            eligible = item["state"] == "in"
            first = False
        if seq == doc["to"]:
            break
        if item["state"] == "out":
            out = seq
        if item["state"] == "in" and item["total"] > limit:
            high = seq
    need(at <= number(now, 10**10))
    result = {
        "edition": seq,
        "initiallyAvailable": eligible,
        "lastAbove": high,
        "lastOut": out,
        "reason": None,
        "current": item,
    }
    if (
        eligible
        and now < doc["until"]
        and item["state"] == "in"
        and item["total"] <= limit
    ):
        result["reason"] = feed.desk.public.reason(bool(high), bool(out), intent)
    return result
