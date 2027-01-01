"""Replay the synthetic public updates with a single local postcode and KRW cap."""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import lantern_route as route
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_route as route


def replay(messages, code, cap):
    with tempfile.TemporaryDirectory() as tmp:
        device = Path(tmp) / "demo.db"
        route.register(device, "demo", "ShopTrial", 10, "LOC01")
        route.add(device, "demo", [{"slot": "example", "code": code, "cap": cap}])
        hits = []
        route.check(isinstance(messages, list) and len(messages) == 25)
        for index, message in enumerate(messages, 1):
            route.check(message["seq"] == index)
            with patch.object(route, "now", return_value=message["expires"] - 1):
                result = route.receive(device, "demo", message)
                retry = route.receive(device, "demo", message)
            route.check(retry["duplicate"] and not retry["ready"])
            for match in result["ready"]:
                hits.append([index, match["sample_krw"]])
        route.withdraw(device, "demo", "example")
    return {
        "offline": True,
        "changes_including_baseline": len(messages),
        "matches": hits,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("postcode")
    parser.add_argument("cap", type=int)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        data = json.loads((root / "sample.json").read_bytes())
        print(json.dumps(replay(data, args.postcode, args.cap)))
    except (*route.FAILURES, TypeError, KeyError, IndexError):
        parser.error(
            "Use the intact offline sample, a five-digit test code and a positive KRW budget."
        )
