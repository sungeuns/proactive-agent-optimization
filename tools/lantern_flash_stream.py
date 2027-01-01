"""Run the private inbox over a dedicated local line protocol in one process."""

import argparse
import sqlite3
import sys
from pathlib import Path

if __package__:
    from . import lantern_flash as device
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_flash as device


def serve(path, shop, reader, writer):
    while raw := reader.readline(device.MAX + 1):
        device.need(raw.endswith(b"\n"))
        request = device.parse(raw)
        device.need(type(request) is list and len(request) == 2)
        op, body = request
        device.need(op in ("init", "accept", "pending", "ack", "withdraw"))
        result = device.handle(path, shop, op, body)
        writer.write(device.encode(result) + b"\n")
        writer.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("shop")
    args = parser.parse_args()
    try:
        serve(args.path, args.shop, sys.stdin.buffer, sys.stdout.buffer)
    except KeyboardInterrupt:
        pass
    except (ValueError, RecursionError, OSError, sqlite3.Error):
        parser.error(
            "Hold. A command did not complete. Recheck the current local inbox before retrying."
        )
