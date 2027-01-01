"""Post-hoc 100-product sensitivity to missing signals and parallel reading."""

import json
import zlib
from collections import Counter
from copy import deepcopy
from functools import lru_cache

from tools import offerwatch_catch_notice_changes as changes

from . import catch_notice_shop as shop

w, need, exact = shop.w, shop.need, shop.exact
STEPS = 12
SIZES = (0, 1, 10, 100)


def capacity(doc):
    table = []
    for row in doc["rows"]:
        if row["size"] != 100 or row["mode"] != "A":
            continue
        caps = []
        for n in (1, 4, 8):
            clocks = [0] * n
            done = 0
            for call in row["calls"]:
                i = clocks.index(min(clocks))
                clocks[i] += call["host_us"]
                done += int(clocks[i] <= 1000000)
            caps.append(done)
        table.append(caps)
    for caps, row in zip(
        table,
        (r for r in doc["rows"] if r["size"] == 100 and r["mode"] == "C"),
        strict=True,
    ):
        caps.append(100 * int(row["calls"][0]["host_us"] <= 1000000))
    return table


def size(payload):
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return len(zlib.compress(raw, level=6, wbits=31))


def produce(doc, n, keep):
    records = w.read(shop.sample(100))
    approved = doc["seed"]["ids"]
    host = {"store": "shop", "series": "v1"}
    at = doc["seed"]["base"] * 1000
    state = None
    data = []
    for i in range(STEPS + 1):
        if i:
            for j in range((i - 1) * n, i * n):
                records[j % 100]["extensions"]["offerwatch_notice"]["end"] -= 1
        generated = changes.publish(
            **host,
            approved=approved,
            products=records,
            at_ms=at + i * 1000,
            prior=state,
            keep=keep,
        )
        state = generated["state"]
        data.append((generated["public"], deepcopy(records), state["items"]))
    args = host | {"watch": approved, "until_ms": at + 120000, "consent": True}
    return args, data


def score(doc, n, keep):
    args, data = produce(doc, n, keep)
    full = [size(records) for _, records, _ in data]
    messages = [size(message) for message, _, _ in data]
    cursors = [
        changes.plan(**args, now_ms=message["at_ms"], last=None, message=message)[
            "after_success"
        ]
        for message, _, _ in data
    ]

    @lru_cache
    def edge(i, j):
        msg, records, truth = data[j]
        step = changes.plan(**args, now_ms=msg["at_ms"], last=cursors[i], message=msg)
        names = step["skus"]
        previous = data[i][2]
        needed = {s for s in truth if truth[s] != previous[s]}
        need(needed <= set(names))
        request = [r for r in records if r["sku"] in names]
        need(len(request) == len(names))
        if names:
            validated = changes.notice.snapshot(
                {s: args["watch"][s] for s in names}, w.encode(request).encode()
            )
            exact(previous | validated, truth)
        else:
            exact(previous, truth)
        unrecovered = sum(
            sum(item != previous[s] for s, item in tick[2].items())
            for tick in data[i + 1 : j]
        )
        return Counter(
            items=len(names),
            lists=int(bool(names)),
            signals=1,
            all_lists=1,
            all_items=100,
            all_bytes=full[j],
            gaps=int(step["reason"] == "gap"),
            gzip_bytes=messages[j] + (size(request) if names else 0),
            during=unrecovered,
            after=0,
        )

    # In 12 s no periodic reset can fire. An edge depends only on its last
    # successfully applied revision. Check each edge, then enumerate the masks.
    totals = Counter()
    for mask in range(1 << (STEPS - 1)):
        prev = 0
        for j in range(1, STEPS + 1):
            if j == STEPS or mask & (1 << (j - 1)):
                totals.update(edge(prev, j))
                prev = j
    need(edge.cache_info().currsize == 78)
    msg, _, truth = data[-1]
    old = data[-2][2]
    fallback = changes.plan(
        **args, now_ms=msg["at_ms"] + 5000, last=cursors[-2], message=None
    )
    exact(fallback["skus"], sorted(truth))
    need(fallback["after_success"] is None)
    missed = sum(old[s] != truth[s] for s in truth)
    exact(missed, n)
    return {
        "all_arrive": {k: sum(edge(i, i + 1)[k] for i in range(STEPS)) for k in totals},
        "all_patterns": dict(totals),
        "last_missing": missed,
        "initial": {"items": 100, "full": full[0], "notice": messages[0]},
    }


def run():
    doc = json.loads(shop.FILE.read_bytes())
    shop.verify(doc)
    out = {
        "capacity": capacity(doc),
        "traces": {
            str(n): {str(k): score(doc, n, k) for k in (1, 3, 12)} for n in SIZES
        },
    }
    return out


if __name__ == "__main__":
    print(w.encode(run()))
