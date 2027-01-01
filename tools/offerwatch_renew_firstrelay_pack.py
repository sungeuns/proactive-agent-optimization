"""Lossless gzip suffixes. Introduce each ID and SKU once, then send stable positions."""

import gzip
import io

from . import offerwatch_renew_firstrelay as relay

need, number = relay.need, relay.number
TAG = "offerwatch-positions/1"


def compress(message):
    return gzip.compress(relay.encode(message), compresslevel=6, mtime=0)


def decompress(raw):
    need(type(raw) is bytes and 0 < len(raw) <= relay.MAX)
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as archive:
        return relay.decode(archive.read(relay.MAX + 1))


def write(doc, after, policy="auto"):
    need(policy in ("auto", "changes", "dense"))
    part = relay.packet(doc, after)
    positions = {}
    values = []
    frames = []
    for seq, at, fee, edits in doc["frames"]:
        additions = []
        changed = []
        for key, name, p in edits:
            if key in positions:
                pos = positions[key]
                changed.append((pos, p))
                values[pos] = p
            else:
                positions[key] = len(positions)
                values.append(p)
                additions.append([key, name, p])
        if seq <= after:
            continue
        delta = []
        last = -1
        for pos, p in sorted(changed):
            delta.extend((pos - last, p))
            last = pos
        sparse = ["d", additions, delta]
        dense = ["v", [entry[:2] for entry in additions], values.copy()]
        use_v = policy == "dense" or (
            policy == "auto" and len(compress(dense)) < len(compress(sparse))
        )
        frames.append([seq, at, fee, *(dense if use_v else sparse)])
    out = compress(
        [
            TAG,
            *relay.shape(doc),
            after,
            doc["to"],
            part.get("base"),
            frames,
            relay.checkpoint(doc),
        ]
    )
    need(len(out) <= relay.MAX)
    return out


def read(raw, old=None):
    message = decompress(raw)
    need(type(message) is list and len(message) == 9)
    tag, shop, series, until, start, end, base, frames, digest = message
    need(
        tag == TAG
        and type(frames) is list
        and len(frames) == number(end, 129) - number(start, 129, 0)
    )
    names = []
    known = set()
    prices = []
    out = []
    if start:
        need(old is not None and start <= old["to"])
        head = relay.cut(old, start)
        need(
            relay.shape(head) == (shop, series, until)
            and relay.checkpoint(head) == base
        )
        for _, _, _, items in relay.snapshots(head):
            pass
        for name, (key, p) in items.items():
            names.append((key, name))
            known.add(key)
            prices.append(p)
    else:
        need(base is None)
    for seq, at, fee, kind, new, body in frames:
        need(
            kind in ("v", "d")
            and type(new) is list
            and len(names) + len(new) <= 1000
            and type(body) is list
        )
        offset = len(names)
        result = []
        prior_id = 0
        for row in new:
            need(type(row) is list and len(row) == (2 if kind == "v" else 3))
            key, name = row[:2]
            need(prior_id < number(key, 2**31) and key not in known)
            prior_id = key
            names.append((key, relay.label(name)))
            known.add(key)
            if kind == "d":
                result.append(row)
                prices.append(row[-1])
        if kind == "v":
            need(len(body) == len(names))
            for i, value in enumerate(body):
                if value is not None:
                    number(value, 10**9, 0)
                if i >= offset or prices[i] != value:
                    result.append([*names[i], value])
            prices = body.copy()
        else:
            need(len(body) % 2 == 0)
            pos = -1
            for j in range(0, len(body), 2):
                pos += number(body[j], 1001)
                need(pos < offset)
                prices[pos] = body[j + 1]
                result.append([*names[pos], prices[pos]])
        out.append([seq, at, fee, sorted(result)])
    part = {
        "format": relay.FORMAT,
        "shop": shop,
        "series": series,
        "until": until,
        "from": start,
        "to": end,
        "frames": out,
    }
    if start:
        part["base"] = base
    doc = relay.merge(old, part)
    need(relay.checkpoint(doc) == digest)
    return doc
