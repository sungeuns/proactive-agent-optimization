"""Read public price frames and score private watches on one local device."""

import argparse
import base64
import json
import runpy
from pathlib import Path


def replay(data, watches, key, decode, consume):
    snapshot, state = None, {}
    total = 0
    events = []
    for at, payload in data[key]:
        raw = base64.b64decode(payload, validate=True)
        total += len(raw)
        snapshot = decode(snapshot, raw)
        state, hits = consume(snapshot, watches, state, at)
        if hits:
            events.append({"at": at, "candidates": len(hits)})
    return {
        "scenario": key,
        "watches": len(watches),
        "bytes": total,
        "candidates": sum(e["candidates"] for e in events),
        "events": events,
    }


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watches", type=Path, default=base / "watches.json")
    args = parser.parse_args()
    consume = runpy.run_path(str(base / "try.py"))["consume"]
    decode = runpy.run_path(str(base / "frame.py"))["decode"]
    data = json.loads((base / "frames.json").read_bytes())
    watches = json.loads(args.watches.read_bytes())
    for key in data:
        print(json.dumps(replay(data, watches, key, decode, consume)))
