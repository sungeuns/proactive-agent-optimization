"""Plan a local series of approved read-only checks. Does not execute them."""

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lantern_bridge import plan
from tools.lantern_bridge_agent import ordered_windows

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "source", type=Path, nargs="?", default=Path(__file__).with_suffix(".csv")
    )
    cli.add_argument("--delay", type=int, default=100)
    cli.add_argument("--reading", type=int, default=200)
    cli.add_argument("--display", type=int, default=500)
    args = cli.parse_args()
    try:
        with args.source.open("rb") as stream:
            text = stream.read(128001).decode("utf-8")
        ordered_windows(text)
        tasks = plan(
            text, delay=args.delay, reading=args.reading, display=args.display
        )
        print(json.dumps({"execute": False, "windows": tasks}, separators=(",", ":")))
    except (ValueError, OSError):
        cli.exit(2, "Check the column names, increasing times and delays.\n")
