"""Shared merchant observations with an append-only, locally filtered change history."""

import json
from hashlib import sha256

from . import offerwatch_renew_firstdesk as desk

FORMAT = "offerwatch-relay/1"
need, number, label = desk.need, desk.number, desk.label
MAX = 16 * 1024 * 1024
FIELDS = {"format", "shop", "series", "until", "from", "to", "frames"}


def encode(value):
    raw = json.dumps(
        value, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    ).encode()
    need(len(raw) <= MAX)
    return raw


def decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX)
    return desk.public.catalog.single.loads(raw.decode("utf-8-sig"))


def shape(doc):
    need(type(doc) is dict and doc.get("format") == FORMAT)
    start = number(doc["from"], 129, 0)
    end = number(doc["to"], 129)
    need(set(doc) == (FIELDS | {"base"} if start else FIELDS))
    need(type(doc["frames"]) is list and len(doc["frames"]) == end - start)
    return (label(doc["shop"]), label(doc["series"]), number(doc["until"], 4102444801))


def snapshots(doc):
    """Validate a whole history while projecting every edition. Rows are ID, SKU, price."""
    _, _, end = shape(doc)
    need(doc["from"] == 0)
    known = {}
    current = {}
    last = 0
    for j, frame in enumerate(doc["frames"], 1):
        need(type(frame) is list and len(frame) == 4)
        seq, at, fee, edits = frame
        need(number(seq, 129) == j and last <= number(at, 4102444801) < end)
        number(fee, 10**9, 0)
        need(type(edits) is list and len(edits) <= 1000)
        prev = 0
        for entry in edits:
            need(type(entry) is list and len(entry) == 3)
            key, sku, p = entry
            need(prev < number(key, 2**31))
            prev = key
            label(sku)
            if p is not None:
                number(p, 10**9, 0)
            if key not in known:
                need(p is not None and sku not in current and len(known) < 1000)
                known[key] = sku
            else:
                need(known[key] == sku and current[sku][1] != p)
            current[sku] = (key, p)
        need(current)
        last = at
        yield seq, at, fee, current.copy()


def validate(doc):
    for _ in snapshots(doc):
        pass
    return doc


def cut(doc, seq):
    number(seq, doc["to"] + 1)
    return doc | {"to": seq, "frames": doc["frames"][:seq]}


def checkpoint(doc):
    return sha256(encode([*shape(doc), doc["frames"]])).hexdigest()


def packet(doc, start):
    """Send only the suffix. Prefix fingerprints detect divergence, not publisher identity."""
    validate(doc)
    if not number(start, doc["to"] + 1, 0):
        return doc
    return doc | {
        "from": start,
        "base": checkpoint(cut(doc, start)),
        "frames": doc["frames"][start:],
    }


def merge(old, doc):
    scope = shape(doc)
    if old is None:
        return validate(doc)
    need(shape(old) == scope and doc["to"] >= old["to"])
    start = doc["from"]
    if start:
        need(start <= old["to"] and doc["base"] == checkpoint(cut(old, start)))
        doc = old | {"to": doc["to"], "frames": old["frames"][:start] + doc["frames"]}
    validate(doc)
    need(doc["frames"][: old["to"]] == old["frames"])
    return doc


def observe(doc, items, fee, at, shop, series, until):
    """Only full native editions are accepted as observations, never partial edit sets."""
    rows = {}
    if doc is None:
        doc = {
            "format": FORMAT,
            "shop": shop,
            "series": series,
            "until": until,
            "from": 0,
            "to": 0,
            "frames": [],
        }
    else:
        need(shape(doc) == (shop, series, until))
        for _, _, _, rows in snapshots(doc):
            pass
    ids = {i: sku for sku, (i, _) in rows.items()}
    seen = desk.reduce_items(items)
    latest = {sku: (i, None) for sku, (i, _) in rows.items()}
    for sku, (i, value) in seen.items():
        if (sku in rows and rows[sku][0] != i) or ids.get(i, sku) != sku:
            continue
        latest[sku] = (i, value or 0)
    edits = sorted(
        [i, sku, p] for sku, (i, p) in latest.items() if rows.get(sku) != (i, p)
    )
    seq = doc["to"] + 1
    return validate(
        doc | {"to": seq, "frames": doc["frames"] + [[seq, at, fee, edits]]}
    )


def decisions(doc, register, limit, intent, now, *, sku=None, prefix=None):
    """Local, explicit registration. New matches have no evidence before first sale."""
    number(register, doc["to"] + 1)
    number(limit, 2 * 10**9)
    need(intent in desk.public.INTENT and not (sku and prefix))
    if sku is not None:
        label(sku)
    if prefix is not None:
        label(prefix)
    prior = {}
    result = {}
    for seq, at, fee, rows in snapshots(doc):
        if seq < register:
            continue
        for name, (i, p) in rows.items():
            if (sku is not None and sku != name) or (
                prefix is not None and not name.startswith(prefix)
            ):
                continue
            if name not in prior:
                if not p:
                    continue
                prior[name] = [seq, False, False]
            evidence = prior[name]
            if seq == doc["to"] and p and p + fee <= limit:
                why = desk.public.reason(evidence[1], evidence[2], intent)
                if why:
                    result[name] = {
                        "id": i,
                        "sku": name,
                        "price": p,
                        "fee": fee,
                        "total": p + fee,
                        "reason": why,
                        "first": evidence[0],
                        "seq": seq,
                    }
            if p == 0:
                evidence[2] = True
            elif p and p + fee > limit:
                evidence[1] = True
    need(at <= number(now, 10**10))
    return result if now < doc["until"] else {}
