"""Post-hoc queue comparison on recorded Woo offers with explicitly hypothetical display histories."""

import base64
import json
import sys
import zlib

from tools import offerwatch_catch_echo_priority as priority

from . import catch_echo_scan as source

w, need, exact = source.w, source.need, source.exact
FILE = source.FILE.with_name("catch-echo-priority.json")
MODES = ("closing", "unseen", "added", "cheap")
HISTORIES = ("none", "alternate", "all")
LIMITS = (1, 10, 100)


def run(row, seed, history, limit):
    log = row["regular"]["log"]
    now = row["regular"]["now"]
    old = source.old_names(seed["ids"], log)
    displayed = {"none": [], "alternate": old[::2], "all": old}[history]
    items = source.echo.fare.snapshot(seed["ids"], log[0]["raw"].encode())
    shown = {
        s: {"id": seed["ids"][s], "shown_ms": log[0]["start"]}
        | {k: items[s][k] for k in ("unit", "fee", "start_ms", "end_ms")}
        for s in displayed
    }
    opts = {
        "approved": seed["ids"],
        "products": json.loads(log[-2]["raw"]),
        "watches": source.SKUS,
        "previous": old,
        "cap": 100000,
        "consent": True,
        "kr_single": True,
        "now_ms": now,
        "limit": limit,
    }
    plain = source.scan.plan(**opts)
    queues = {"closing": plain["check"]}
    for mode in ("unseen", "added"):
        response = priority.choose(**opts, mode=mode, shown=shown)
        queues[mode] = response["check"]
        exact(
            sorted(response["check"] + response["deferred"]),
            sorted(plain["check"] + plain["deferred"]),
        )
    current = source.echo.fare.snapshot(seed["ids"], log[-1]["raw"].encode())
    eligible = {
        c["sku"] for c in row["bills"] if c["on_sale"] and c["total"] <= opts["cap"]
    }
    queues["cheap"] = sorted(
        (s for s, i in current.items() if i["status"] == "timed"),
        key=lambda s: (current[s]["unit"], s),
    )[:limit]
    new = eligible - set(old)
    unseen = eligible - set(displayed)
    scores = {}
    for mode, names in queues.items():
        chosen = set(names)
        need(chosen <= eligible and len(chosen) == min(limit, len(eligible)))
        # The second appointment happens immediately after the previous candidates'
        # last end time. For a fixed budget a first-time candidate can disappear.
        at = max(
            (current[s]["end_ms"] for s in eligible.intersection(old)), default=now
        )
        later = [s for s in unseen - chosen if current[s]["end_ms"] > at + 4000]
        scores[mode] = {
            "slots": len(names),
            "added": len(chosen & new),
            "first": len(chosen & unseen),
            "two_visit_ceiling": len(chosen & unseen) + min(limit, len(later)),
        }
    return {
        "old": len(old),
        "active": len(eligible),
        "history": history,
        "limit": limit,
        "scores": scores,
    }


def evaluate():
    saved = json.loads(source.FILE.read_bytes())
    data = json.loads(zlib.decompress(base64.b64decode(saved["data"], validate=True)))
    exact(source.verify(data), saved["report"])
    return {
        "inputs": [
            source.shop.batch.prev.trial.digest(k)
            for k in (__file__, priority.__file__, source.FILE)
        ],
        "rows": [
            run(case, data["seed"], history, limit)
            for case in data["cases"]
            for history in HISTORIES
            for limit in LIMITS
        ],
    }


def totals(rows):
    return {
        mode: {
            k: sum(row["scores"][mode][k] for row in rows)
            for k in ("slots", "added", "first", "two_visit_ceiling")
        }
        for mode in MODES
    }


def main(args):
    need(args in ([], ["--measure"]))
    data = evaluate()
    if args:
        with FILE.open("xb") as f:
            f.write((w.encode(data) + "\n").encode())
    exact(data, json.loads(FILE.read_bytes()))
    print(
        w.encode(
            {
                h: totals(
                    [r for r in data["rows"] if r["limit"] == 10 and r["history"] == h]
                )
                for h in HISTORIES
            }
        )
    )


if __name__ == "__main__":
    main(sys.argv[1:])
