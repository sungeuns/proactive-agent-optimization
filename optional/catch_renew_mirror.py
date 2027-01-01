"""Audit isolated price feeds, per-device packets, cart confirmations and sampled pixels."""

import base64
import json
import sys
import zlib
from collections import Counter, defaultdict
from itertools import product
from statistics import median

from tools import offerwatch_renew_pool as agent
from tools import offerwatch_renew_pool_frame as packet
from tools import offerwatch_renew_reprice as link

from . import catch_renew_mirror_capture as capture
from . import catch_renew_mirror_cases as plan
from . import catch_renew_mirror_http as http
from . import catch_renew_reprice as shop
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "81c253c23e5fbda135de31a37bee8b5f5ca0925449f595fce89bc31b830fcc2b",
    "repeat": "53b26a07baf143c61519ade4639b93971d5101d46c7464098f24d0eb7bdf005a",
}
OUT = capture.path("first").with_name("catch-renew-mirror.json")
MS = plan.MS


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    data = json.loads(raw)
    need(data["mode"] == mode and data["sources"] == capture.sources())
    return data["shop"]


def reconstruct(case, rep):
    seen = defaultdict(list)

    def publish(method, fmt, at, snapshots):
        seen[method, fmt].extend((at, x) for x in snapshots)

    scene = case["scene"]
    costs = http.audit(
        case["http"],
        case["sku"],
        plan.LOW if scene == "flat" else plan.HIGH,
        case["start"] + 4000,
        case["rise"],
        case["sale"],
        case["first"],
        6 if rep else 0,
        rep,
        plan.CUT.get(scene, 0),
        publish,
    )
    need(len(costs) == len(seen) == 10)
    need(len({x["gets"] for x in costs.values()}) == 1)
    return seen, costs


def device(case, r, stream, metrics):
    scene, sku = case["scene"], case["sku"]
    start = case["start"]
    expiry = start + 4000
    deadline = expiry - 1450
    watches = plan.watches(case["joined"], sku if scene == "withdraw" else None)
    state = {}
    snapshot = None
    history = {}
    messages = 0
    found = []
    for (ready, expected), (received, when, revision, size, digest) in zip(
        stream, r["received"], strict=True
    ):
        need(ready <= received and received // MS <= when and when > state.get("at", 0))
        raw = packet.encode(snapshot, expected)
        need(len(raw) == size and sha(raw) == digest)
        snapshot = packet.decode(snapshot, raw)
        same(snapshot, expected, "device packet")
        need(snapshot["revision"] == revision)
        history[revision] = (when, snapshot)
        messages += len(raw)
        state, hits = agent.consume(snapshot, watches, state, when)
        if hits:
            found.extend(hits)
            need(revision == 3 and r["candidate"][0] // MS >= when)
    expect = (
        2 in history
        and 3 in history
        and history[3][0] < expiry
        and scene not in ("flat", "withdraw")
    )
    need(1 in history and found == ([sku] if expect else []))
    need(type(r["woke"]) is bool)
    if found:
        at, match = r["candidate"]
        need(match == sku and at >= case["sale"][0])
    else:
        need(r["candidate"] is None)
    if r["file"]:
        need(found and r["candidate"][0] <= r["file"][0] <= r["at"])
        data = plan.evidence(sku, history)
        need(sha(link.csv(data)) == r["file"][1])
        need(
            r["items"]
            == [{"sku": sku, "total": 100000, "revision": 3, "until": expiry}]
        )
    else:
        need(not found or r["candidate"][0] // MS >= deadline - 2)
        need(not r["woke"] and r["at"] is r["items"] is None)
    if r["cart"]:
        need(r["file"] and r["woke"] and r["again"] == r["items"])
        finish = shop.cart(r["cart"], r["at"], int(scene == "fee"), metrics)
    else:
        need(r["again"] is None)
    if r["issued"]:
        sent, done, hint = r["issued"]
        need(
            r["cart"] and finish <= sent <= done and hint > 0 and sent // MS < deadline
        )
        need(scene != "fee" and link.proof(*data, 100000, 1, sent // MS, consent=True))
    return messages


def sample(case, previous, n, rep, metrics):
    sku, scene = case["sku"], case["scene"]
    start = case["start"] * MS
    need(list(case["base"]) == list(plan.SKU))
    for entry in case["base"].values():
        previous = shop.cart(entry, previous, 0, metrics)
    need(previous < case["joined"] < case["http"]["reads"][0][0] < case["first"])
    extra = 0 if scene == "flat" else 5000
    tick = shop.edited(case["up"], case["http"]["reads"][9][3], sku, True, extra)
    tick = shop.cart(case["high"], tick, extra, metrics)
    need(tick <= case["rise"][0])
    tick = shop.edited(case["clear"], case["rise"][1] + 1100 * MS, sku, False, extra)
    tick = shop.cart(case["low"], tick, 0, metrics)
    if scene == "fee":
        tick = shop.edited(case["surprise"], tick, sku, True, 1)
    else:
        need(case["surprise"] is case["reset"] is None)
    need(
        shop.cart(case["proof"], tick, int(scene == "fee"), metrics)
        < start
        <= case["sale"][0]
    )
    need(len(case["lanes"]) == 10)
    eligible = scene not in ("flat", "withdraw", "fee")
    lanes = []
    emitted, costs = reconstruct(case, rep)
    for i, r in enumerate(case["lanes"]):
        fmt, method = plan.order(i, n, rep)
        need((r["format"], r["method"], r["screen"]) == (fmt, method, i))
        device_bytes = device(case, r, emitted[method, fmt], metrics)
        state, first = shop.visible(r, case["frames"], start, sku, eligible)
        lanes.append(
            {
                "store": "repeat" if rep else "first",
                "sku": sku,
                "scene": scene,
                "format": fmt,
                "method": method,
                "eligible": eligible,
                "status": state,
                "latencyMs": first,
                **costs[method, fmt],
                "deviceBytes": device_bytes,
                "cart": bool(r["cart"]),
                "candidate": bool(r["candidate"]),
            }
        )
    end = case["http"]["stopped"]
    need(end >= max(x[0] for x in case["frames"][-1]) > start + 4000 * MS)
    if scene == "fee":
        end = shop.edited(case["reset"], end, sku, False, 1)
    return lanes, end


def audit(data, rep, tests=plan.TESTS):
    shop.wc.validate_install(data)
    need(
        list(data["catalog"]) == list(plan.SKU)
        and len(set(data["catalog"].values())) == 12
    )
    expected = {}
    for key, raw in data["images"].items():
        pixels = zlib.decompress(base64.b64decode(raw, validate=True))
        need(len(pixels) == 620 * 170 * 4)
        expected[sha(pixels)] = key
    need(
        expected == data["templates"]
        and set(expected.values()) == set(plan.SKU) | {"blank"}
    )
    metrics = iter(data["metrics"])
    previous = data["public"]["at"] * MS
    rows = []
    for i, (case, names) in enumerate(
        zip(data["runs"], tests[::-1] if rep else tests, strict=True)
    ):
        need((case["scene"], case["sku"]) == names)
        lanes, previous = sample(case, previous, i, rep, metrics)
        rows.extend(lanes)
    need(next(metrics, None) is None)
    return rows


def summarize(rows):
    cells = []
    bylane = {}
    for fmt, method in plan.LANES:
        x = [r for r in rows if (r["format"], r["method"]) == (fmt, method)]
        shown = [r["latencyMs"] for r in x if r["status"] == "shown"]
        bylane[fmt, method] = {
            (r["store"], r["sku"], r["scene"]): r["status"] == "shown"
            for r in x
            if r["eligible"]
        }
        cells.append(
            {
                "format": fmt,
                "method": method,
                "eligible": sum(r["eligible"] for r in x),
                "counts": dict(Counter(r["status"] for r in x)),
                "medianMs": median(shown) if shown else None,
                **{
                    k: sum(r[k] for r in x)
                    for k in (
                        "gets",
                        "wire",
                        "body",
                        "errors",
                        "deviceBytes",
                        "cart",
                        "candidate",
                    )
                },
            }
        )
    pairs = []
    for a, b in [
        *((("html", k), ("json", k)) for k in plan.METHODS),
        *(
            ((fmt, method), (fmt, "journal"))
            for fmt, method in product(plan.FORMATS, plan.METHODS[:-1])
        ),
    ]:
        old, new = bylane[a], bylane[b]
        need(old.keys() == new.keys())
        counts = Counter((old[k], new[k]) for k in old)
        pairs.append(
            {
                "from": a,
                "to": b,
                "gained": counts[False, True],
                "lost": counts[True, False],
                "both": counts[True, True],
                "neither": counts[False, False],
            }
        )
    return {"totals": cells, "pairs": pairs}


def compute():
    rows = [x for mode in PINS for x in audit(read(mode), mode == "repeat")]
    return json.loads(json.dumps({"pins": PINS, **summarize(rows), "rows": rows}))


def main():
    data = compute()
    raw = (json.dumps(data, indent=2) + "\n").encode()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as dest:
            dest.write(raw)
    need(OUT.read_bytes() == raw)
    print("Mirror", len(data["rows"]), sha(raw))


if __name__ == "__main__":
    main()
