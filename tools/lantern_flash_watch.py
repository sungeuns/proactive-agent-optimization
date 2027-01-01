"""Consume compact local drops. Forward candidates to a trusted host, without sending alerts."""

import argparse
import sqlite3
import sys
from pathlib import Path

if __package__:
    from . import lantern_flash as device
    from . import lantern_flash_publish as seller
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_flash as device
    import lantern_flash_publish as seller


def consume(folder, path, shop, message):
    # The dedicated local pipe may repeat a notification. Compare it with the
    # publisher's current record before storing anything from the pipe.
    if message != seller.latest(folder, True):
        return None
    reply = device.handle(path, shop, "accept", message)
    if reply["status"] != "stored":
        return None
    return pending(folder, path, shop)


def pending(folder, path, shop):
    head = seller.latest(folder)
    result = device.handle(path, shop, "pending", head)
    if not result["ready"] or seller.latest(folder) != head:
        return None
    if device.now() >= result["ready"][0]["use_before_ms"]:
        return None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("path", type=Path)
    parser.add_argument("shop")
    parser.add_argument(
        "--pending",
        action="store_true",
        help="Check unacknowledged results once and exit.",
    )
    args = parser.parse_args()
    try:
        if args.pending:
            result = pending(args.folder, args.path, args.shop)
            if result:
                print(device.encode(result).decode(), flush=True)
            return
        while raw := sys.stdin.buffer.readline(device.MAX + 1):
            device.need(raw.endswith(b"\n"))
            result = consume(args.folder, args.path, args.shop, device.parse(raw))
            if result:
                print(device.encode(result).decode(), flush=True)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sqlite3.Error, RecursionError, KeyError, TypeError):
        parser.error(
            "Hold. Check seller sequence, private device, inbox status and freshness."
        )


if __name__ == "__main__":
    main()
