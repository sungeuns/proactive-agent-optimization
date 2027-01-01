"""Offline correction experiment for a single trusted stream of complete bulletins.

The surrounding host authenticates the store and its immutable ordered revisions.
A result applies only to an alert already authorized at the exact base revision.
It never authorizes a new display, restores a withdrawn one or extends its lifetime.
"""

import argparse
import json
import re
import sys
from itertools import pairwise

from docs.downloads import offerwatch_clear as clear

LIMIT = 8 * 1024 * 1024
MAX_SEQ = (1 << 53) - 1
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
need = clear.require
number = clear.number


def scope(store, base, head):
    need(type(store) is str and 3 <= len(store) <= 253 and "." in store)
    need(all(LABEL.fullmatch(label) for label in store.split(".")))
    number(base, 1, MAX_SEQ - 1)
    number(head, base + 1, min(MAX_SEQ, base + 127))


def publish(store, revisions):
    """Merge consecutive public corrections for all items in the base bulletin."""
    need(type(revisions) is list and 2 <= len(revisions) <= 128)
    need(all(type(r) is list and len(r) == 2 for r in revisions))
    base, first = revisions[0]
    head, last = revisions[-1]
    scope(store, base, head)
    ids = clear._rows(first)
    cuts = {}
    for (before, a), (after, b) in pairwise(revisions):
        number(after, before + 1, before + 1)
        for pid, end in clear.compact(a, b):
            if pid in ids and end < ids[pid][-1]:
                cuts[pid] = min(cuts.get(pid, end), end)
    return {
        "store": store,
        "base": base,
        "head": head,
        "at": last["at"],
        "cuts": [[pid, cuts[pid]] for pid in sorted(cuts)],
    }


def active_page(row, at):
    need(type(row) is list and len(row) == 9)
    page = {"v": 1, "at": at, "items": [row], "next": None, "more": False}
    clear._rows(page)
    need(row[5])
    return page


def decision(end, limit, now_ms):
    until = min(end, limit)
    if now_ms >= until * 1000:
        return {"decision": "close", "until_ms": 0}
    return {"decision": "shorten" if until < end else "keep", "until_ms": until * 1000}


def apply_packet(store, base, head, active, now_ms, packet):
    """Reject any coverage mismatch. The base and latest head must be known locally."""
    scope(store, base, head)
    number(now_ms, 1, clear.MAX_TIME * 1000)
    need(
        type(packet) is dict and set(packet) == {"store", "base", "head", "at", "cuts"}
    )
    scope(packet["store"], packet["base"], packet["head"])
    need((store, base, head) == (packet["store"], packet["base"], packet["head"]))
    need(type(active) is list and len(active) == 9)
    active_page(active, active[7])
    number(packet["at"], active[7], now_ms // 1000)
    cuts = packet["cuts"]
    need(type(cuts) is list and len(cuts) <= 1000)
    limit = active[8]
    previous = 0
    for row in cuts:
        need(type(row) is list and len(row) == 2)
        previous = number(row[0], previous + 1, 2147483647)
        end = number(row[1], 0, clear.MAX_TIME)
        if previous == active[0]:
            # Even an expired earlier cut that was later extended must still close.
            limit = min(limit, end)
    return decision(active[8], limit, now_ms)


def replay(active, revisions, now_ms):
    """Independent ordered reference. Compare each issue with the displayed claim."""
    first = active_page(active, revisions[0][1]["at"])
    end = active[8]
    for _, page in revisions[1:]:
        result = clear.check(first, page, now_ms)
        end = min(end, result.get("until_ms", 0) // 1000)
        if not end:
            break
    return decision(active[8], end, now_ms)


def compare(store, revisions, active, now_ms):
    packet = publish(store, revisions)
    first, last = revisions[0][1], revisions[-1][1]
    original = active_page(active, first["at"])
    need(active in first["items"])
    folded = apply_packet(
        store, revisions[0][0], revisions[-1][0], active, now_ms, packet
    )
    # Deliberately incorrect baseline: use one delta against a different base.
    changes = dict(clear.compact(revisions[-2][1], last))
    return {
        "last": decision(active[8], changes.get(active[0], active[8]), now_ms),
        "latest": {"until_ms": 0, **clear.check(original, last, now_ms)},
        "replay": replay(active, revisions, now_ms),
        "folded": folded,
        "packet": packet,
    }


def example(case):
    def page(t, rows):
        return {"v": 1, "at": t, "items": rows, "next": None, "more": False}

    original = [10, "CL-01", 120000, 95000, 5000, True, 95000, 100, 110]
    interim = {"restore": [], "shorten": [original[:-1] + [105]], "same": [original]}[
        case
    ]
    return {
        "store": "shop.example",
        "revisions": [
            [1, page(100, [original])],
            [2, page(101, interim)],
            [3, page(102, [original])],
        ],
        "active": original,
        "now_ms": 102100,
    }


def main():
    modes = {"publish": publish, "apply": apply_packet, "compare": compare}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["demo", *modes])
    mode = parser.parse_args().mode
    try:
        if mode == "demo":
            result = {k: compare(**example(k)) for k in ("restore", "shorten", "same")}
        else:
            raw = sys.stdin.buffer.read(LIMIT + 1)
            need(len(raw) <= LIMIT)
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=clear._unique)
            need(type(doc) is dict)
            result = modes[mode](**doc)
    except (ValueError, TypeError, RecursionError, OSError):
        print(
            json.dumps({"decision": "close", "until_ms": 0, "error": "invalid_input"})
        )
        return 2
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
