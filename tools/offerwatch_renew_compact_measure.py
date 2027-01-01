"""Compare a single local series of authorized public Bulletin snapshots."""

import argparse
import io
import json
import sys
import zlib

from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_compact as app
from . import offerwatch_renew_compact_codec as codec
from . import offerwatch_renew_switchboard_server as hub
from .offerwatch_renew_watchlist import require

MAX_INPUT = 32 * 1024 * 1024
MAX_EVENTS = 10000


def samples(width):
    start = 1800000000
    rows = [
        [i, f"CL-{i:02}", 120000, 95000, 5000, True, 95000, start - 1, start + 300]
        for i in range(1, width + 1)
    ]
    for i in range(60):
        rows[i % width][3] = rows[i % width][6] = 95000 - i
        yield (
            codec.dump(
                {"v": 1, "at": start + i, "next": None, "items": rows, "more": False}
            )
            + b"\n"
        )


def pages(f):
    size = 0
    while raw := f.readline(api.MAX_BYTES + 2):
        size += len(raw)
        require(size <= MAX_INPUT)
        raw = raw.removesuffix(b"\n")
        require(0 < len(raw) <= api.MAX_BYTES)
        page = api.parse(raw, api.BULLETIN)
        require(not page.more)
        yield page


def compare(source, restart=0):
    require(type(restart) is int and 0 <= restart <= MAX_EVENTS)
    count = full = connections = 0
    previous = None
    all_bytes = {kind: 0 for kind in ("whole", "compact", "whole_gzip", "compact_gzip")}
    initial = all_bytes.copy()
    for count, page in enumerate(source, 1):
        require(count <= MAX_EVENTS and (previous is None or page.at >= previous.at))
        first = count == 1 or (restart and (count - 1) % restart == 0)
        packet = codec.full(count, page)
        if first:
            connections += 1
            decoder = codec.Decoder()
            compressors = {
                k: zlib.compressobj(6, zlib.DEFLATED, 31) for k in ("whole", "compact")
            }
        else:
            change = codec.delta(count, page, count - 1, previous)
            if len(change) < len(packet):
                packet = change
        full += int(packet.startswith(b"data: [1,"))
        require(decoder.packet(packet) == page)
        for kind, raw in (("whole", hub.encode(page)), ("compact", packet)):
            z = compressors[kind]
            gz = z.compress(raw) + z.flush(zlib.Z_SYNC_FLUSH)
            all_bytes[kind] += len(raw)
            all_bytes[kind + "_gzip"] += len(gz)
            if first:
                initial[kind] += len(raw)
                initial[kind + "_gzip"] += len(gz)
        previous = page
    require(count >= 2)
    return {
        "observations": count,
        "connections": connections,
        "whole_frames_in_compact": full,
        "initial_bytes": initial,
        "event_bytes": all_bytes,
        "smallest_event_body": min(all_bytes, key=all_bytes.get),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
    }


def measure(args):
    parser = argparse.ArgumentParser(
        description="Read public Bulletin JSONL from stdin. Output only totals. No network."
    )
    parser.add_argument("--sample", type=int, choices=(1, 10, 100, 1000))
    parser.add_argument(
        "--restart",
        type=int,
        default=0,
        help="start a fresh connection after N observations (default 0, uninterrupted)",
    )
    opt = parser.parse_args(args)
    try:
        data = (
            io.BytesIO(b"".join(samples(opt.sample)))
            if opt.sample
            else sys.stdin.buffer
        )
        result = compare(pages(data), opt.restart)
    except (ValueError, RecursionError, OSError, TypeError):
        print(
            "Check input. Need 2..10000 complete ordered public Bulletin JSON lines, 32 MiB maximum.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, separators=(",", ":")))
    return 0


def main():
    if sys.argv[1:2] == ["compare"]:
        return measure(sys.argv[2:])
    if sys.argv[1:2] in (["--help"], ["-h"]):
        print("Local cost comparison · compare [--sample 100] [--restart N]")
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
