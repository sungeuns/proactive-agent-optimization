"""Measure complete catch-up replies, each in one envelope and one gzip stream."""

import argparse
import json
import zlib
from collections import Counter
from itertools import pairwise
from pathlib import Path

from tools import offerwatch_renew_fold as fold

OUT = Path(__file__).resolve().parents[1] / "results/catch-renew-fold-scale.json"
STORE = "shop.example"
START = 1800000000
CASES = ("adjacent", "quiet", "sparse", "dense", "repeat", "shorten", "empty", "groups")


def wire(payload):
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def sizes(payload):
    raw = wire(payload)
    return {"json": len(raw), "gzip": len(zlib.compress(raw, level=6, wbits=31))}


def history(case, count=100, steps=32):
    fold.need(case in CASES)
    if case == "adjacent":
        steps = 1
    if case == "groups":
        steps = 16
    revisions = []
    for step in range(steps + 1):
        rows = []
        for pid in range(1, count + 1):
            if case == "empty" and step:
                break
            changed = (
                (case == "adjacent" and step == 1)
                or (case == "sparse" and pid == 1 and step > 0)
                or (case == "dense" and step > (pid - 1) % steps)
                or (case == "repeat" and step % 2 == 1)
            )
            price = 95000 + int(changed)
            shortened = case == "shorten" and pid == 1 and step == 1
            end = START + (200 if shortened else 300)
            if case == "groups" and step > (pid - 1) % steps:
                end = START + 200 + (pid - 1) % steps
            rows.append(
                [pid, f"CL-{pid:04}", 120000, price, 5000, True, price, START, end]
            )
        page = {"v": 1, "at": START + step, "next": None, "more": False, "items": rows}
        revisions.append([400 + step, page])
    return revisions


def verify(revisions, packet, changes):
    """Check every displayed row against independent replay and ordered cuts."""
    pages = [page for _, page in revisions]
    now = pages[-1]["at"] * 1000 + 100
    cuts = [dict(batch) for batch in changes]
    # publish already validated each full page. A replay for one displayed row
    # only needs that product's presence and terms, including an empty page.
    indexes = [{row[0]: row for row in page["items"]} for page in pages]
    outcomes = Counter()
    latest_misses = 0
    for active in pages[0]["items"]:
        decision = fold.apply_packet(
            STORE, revisions[0][0], revisions[-1][0], active, now, packet
        )
        ordered_end = min(batch.get(active[0], active[8]) for batch in cuts)
        fold.need(decision == fold.decision(active[8], ordered_end, now))
        single = [
            [seq, {**page, "items": [items[active[0]]] if active[0] in items else []}]
            for (seq, page), items in zip(revisions, indexes, strict=True)
        ]
        replay = fold.replay(active, single, now)
        fold.need(decision == replay)
        latest = fold.clear.check(
            fold.active_page(active, pages[0]["at"]), pages[-1], now
        )
        latest_misses += {"until_ms": 0, **latest} != replay
        outcomes[decision["decision"]] += 1
    return {"outcomes": dict(outcomes), "latest_disagrees": latest_misses}


def measure(case):
    revisions = history(case)
    packet = fold.publish(STORE, revisions)
    common = {key: packet[key] for key in ("store", "base", "head", "at")}
    pages = [page for _, page in revisions]
    changes = [fold.clear.compact(a, b) for a, b in pairwise(pages)]
    return {
        "steps": len(changes),
        "change_rows": sum(map(len, changes)),
        "folded_rows": len(packet["cuts"]),
        **verify(revisions, packet, changes),
        "bytes": {
            "folded": sizes(packet),
            "changes": sizes({**common, "changes": changes}),
            "latest": sizes({**common, "latest": pages[-1]}),
            "all": sizes({**common, "all": pages[1:]}),
        },
    }


def compare_input(count):
    revisions = history("shorten", count, 127)
    return wire(
        {
            "store": STORE,
            "revisions": revisions,
            "active": revisions[0][1]["items"][0],
            "now_ms": revisions[-1][1]["at"] * 1000 + 100,
        }
    )


def input_size(count):
    length = len(compare_input(count))
    return {"items": count, "compare_bytes": length, "fits": length <= fold.LIMIT}


def report():
    return {
        "items": 100,
        "gzip_level": 6,
        "cases": {case: measure(case) for case in CASES},
        "input_limit": fold.LIMIT,
        "revisions_for_limit": 128,
        "input_examples": [input_size(count) for count in (500, 1000)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = (json.dumps(report(), indent=2) + "\n").encode()
    if args.write:
        OUT.write_bytes(data)
    if not OUT.is_file() or OUT.read_bytes() != data:
        raise SystemExit("Missing or stale Fold scale results. Rebuild with --write.")
    print(OUT.name, len(CASES), "verified cases")


if __name__ == "__main__":
    main()
