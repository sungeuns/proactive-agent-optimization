"""Follow-up on fanout overhead, using only decoded, frozen HTTP prices."""

import json
import sys
import zlib
from collections import Counter, defaultdict
from hashlib import sha256

from tools import offerwatch_renew_pool_frame as frame

from . import catch_renew_pool as pool
from . import catch_renew_pool_http as http

OUT = pool.OUT.with_name("catch-renew-pool-frames.json")
# Use actual Unix milliseconds for this follow-up so tiny test clocks don't
# give variable-length integers or text an artificial advantage.
MIDNIGHT = 1_798_588_800_000
require = http.require


def header(packet):
    # One server-to-client message, unmasked. No socket or TLS overhead.
    return 2 if len(packet) <= 125 else 4 if len(packet) <= 65535 else 10


def measure(stream, reset):
    counts = Counter()
    previous = None
    for n, public in enumerate(stream):
        if reset and n % reset == 0:
            previous = None
        if previous is None:
            compressor = zlib.compressobj(6, wbits=-15)
            check = zlib.decompressobj(wbits=-15)
            counts["full"] += 1
        base = previous["revision"] if previous else 0
        items = [
            p
            for i, p in enumerate(public["products"])
            if not base or previous["products"][i] != p
        ]
        raw = http.render(base, public["revision"], items, "json")
        compressed = compressor.compress(raw) + compressor.flush(zlib.Z_SYNC_FLUSH)
        require(
            compressed.endswith(b"\x00\x00\xff\xff")
            and check.decompress(compressed) == raw
        )
        compact = frame.encode(previous, public)
        previous = frame.decode(previous, compact)
        require(previous == public)
        counts["messages"] += 1
        for label, packet in (
            ("json", raw),
            ("deflate", compressed[:-4]),
            ("indexed", compact),
        ):
            counts[label + "Bytes"] += len(packet)
            counts[label + "Framed"] += len(packet) + header(packet)
    return counts


def experiment():
    all_counts = defaultdict(Counter)
    for raw in pool.audit():
        if raw["format"] != "json" or raw["route"] not in ("sku", "changes", "fast"):
            continue
        streams = defaultdict(list)

        def record(_at, key, x, streams=streams):
            items = [
                p | {"until": MIDNIGHT + p["until"] if p["until"] else 0}
                for p in x["products"]
            ]
            streams[key].append(x | {"products": items})

        events = pool.lab.events(pool.lab.offers(raw["mode"]))
        route = raw["route"]
        result = http.run(events, raw["scenario"], "json", route, account=record)
        require(result | {"mode": raw["mode"]} == raw)
        count = http.N if route == "sku" else http.N * len(http.SKU)
        for reset in (0, 5):
            for stream in streams.values():
                run = measure(stream, reset)
                key = (raw["scenario"], route, reset)
                all_counts[key].update({k: v * count for k, v in run.items()})
    return {
        "httpSha256": pool.PIN,
        "codecSha256": sha256(
            pool.lab.ROOT.joinpath("tools/offerwatch_renew_pool_frame.py").read_bytes()
        ).hexdigest(),
        "unixStart": MIDNIGHT,
        "rows": [
            {"scenario": s, "route": r, "restartEvery": n, **d}
            for (s, r, n), d in sorted(all_counts.items())
        ],
    }


def main():
    x = experiment()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(x, f, indent=2)
            f.write("\n")
    original = json.loads(OUT.read_bytes())
    # Tiny differences across linked deflate encoders are legitimate.
    for row, saved in zip(x["rows"], original["rows"], strict=True):
        for key in ("deflateBytes", "deflateFramed"):
            require(abs(row[key] - saved[key]) <= saved[key] * 0.02)
            row[key] = saved[key]
    require(x == original)
    print("Fanout", sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
