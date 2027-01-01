"""Offline rehearsal of fixed catalog groups. Produces no network traffic or alerts."""

import argparse
import json
from pathlib import Path

from . import digest
from .basket_choice import unique
from .digest import require
from .sale_times import iso, parse_time
from .shipping_update import public_code

LIMIT = 24 * 1024 * 1024
MAX = 50000


def check_catalog(keys):
    require(type(keys) is list and 1 <= len(keys) <= MAX)
    for name in keys:
        public_code(name)
    require(keys == sorted(set(keys)))
    return keys


def valid_time(t):
    require(type(t) is str and iso(parse_time(t)) == t)
    return parse_time(t)


def organize(keys, width):
    require(type(width) is int and 1 <= width <= digest.MAX)
    return {key: i // width + 1 for i, key in enumerate(check_catalog(keys))}


def publish(source):
    require(
        type(source) is dict
        and set(source) == {"catalog", "width", "limit", "until", "offers"}
    )
    keys = source["catalog"]
    width, limit, until = source["width"], source["limit"], source["until"]
    valid_time(until)
    index = organize(keys, width)
    require(type(limit) is int and 1 <= limit <= 1048576)
    offers = source["offers"]
    require(type(offers) is list and 1 <= len(offers) <= len(keys))
    values = {}
    for pair in offers:
        require(type(pair) is list and len(pair) == 2)
        key, price = pair
        public_code(key)
        require(key in index and key not in values)
        values[key] = price
    pages = []
    for offset in range(0, len(keys), width):
        block = keys[offset : offset + width]
        group = index[block[0]]
        # Guarantee a full public table fits even if every price has nine digits.
        test = digest.render(
            {"until": until, "offers": [[k, 999999999] for k in block]}, "table"
        )
        require(len(test) <= limit)
        items = [[k, values[k]] for k in block if k in values]
        if items:
            body = digest.render({"until": until, "offers": items}, "table")
            pages.append({"group": group, "count": len(items), "body": body})
    return {
        "catalog": keys,
        "width": width,
        "limit": limit,
        "until": until,
        "count": len(values),
        "pages": pages,
    }


def pick(local, pack):
    require(
        type(local) is dict
        and local.keys() == {"synthetic_approved", "catalog", "width", "at", "watch"}
    )
    require(local["synthetic_approved"] is True)
    index = organize(local["catalog"], local["width"])
    watch = local["watch"]
    require(type(watch) is list and 1 <= len(watch) <= digest.MAX)
    for k in watch:
        public_code(k)
    require(len(set(watch)) == len(watch) and set(watch) <= index.keys())
    require(
        type(pack) is dict
        and set(pack) == {"catalog", "width", "limit", "until", "count", "pages"}
    )
    require(type(pack["width"]) is int)
    if pack["catalog"] != local["catalog"] or pack["width"] != local["width"]:
        return {"status": "reconfirm"}
    if valid_time(local["at"]) >= valid_time(pack["until"]):
        return {"status": "expired"}
    pages = pack["pages"]
    require(type(pages) is list and 1 <= len(pages) <= len(index))
    require(type(pack["count"]) is int and 0 < pack["count"] <= len(index))
    needed = {index[k] for k in watch}
    known = {}
    selected = chosen = 0
    for page in pages:
        require(type(page) is dict and set(page) == {"group", "count", "body"})
        require(type(page["group"]) is int and type(page["count"]) is int)
        raw = page["body"]
        require(type(raw) is str and raw.isascii())
        data = digest.inspect(raw, "table", len(raw))
        require(data and len(data) == page["count"] and known.keys().isdisjoint(data))
        require(all(index.get(k) == page["group"] for k in data))
        known.update(data)
        if page["group"] in needed:
            selected += 1
            chosen += len(raw)
    # Rebuild the complete rehearsal envelope to reject partial, reordered or mixed pages.
    source = {k: pack[k] for k in ("catalog", "width", "limit", "until")}
    require(pack == publish(source | {"offers": [[k, v] for k, v in known.items()]}))
    return {
        "status": "recheck",
        "until": pack["until"],
        "pages": len(pages),
        "relevant_pages": selected,
        "body_bytes": sum(len(p["body"]) for p in pages),
        "relevant_bytes": chosen,
        "hints": [[k, known[k]] for k in watch if k in known],
        "absent": [k for k in watch if k not in known],
    }


def read(path):
    with path.open("rb") as f:
        buf = f.read(LIMIT + 1)
    require(len(buf) <= LIMIT)
    return json.loads(buf.decode("ascii"), object_pairs_hook=unique)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cmds = cli.add_subparsers(dest="action", required=True)
    cmds.add_parser("publish").add_argument("source", type=Path)
    local = cmds.add_parser("pick")
    local.add_argument("local", type=Path)
    local.add_argument("packet", type=Path)
    args = cli.parse_args()
    try:
        if args.action == "publish":
            result = publish(read(args.source))
        else:
            result = pick(read(args.local), read(args.packet))
    except (ValueError, OSError, RecursionError):
        cli.error(
            "Invalid or incomplete. Check the full approved catalog and current public pages."
        )
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
