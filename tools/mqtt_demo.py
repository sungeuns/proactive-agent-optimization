"""Run from a ZIP or the repository. All buyer grants stay inside the process."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.mqtt_outbox import flush, stage
from tools.mqtt_watch import Board, encode, notice
from tools.quote_scope import example

END = 2080000000
NOW = END - 600


def run():
    with TemporaryDirectory() as root:
        path = Path(root) / "seller.db"
        board = Board(["LAMP"])
        result = []

        def transmit(item):
            payload = encode(item)
            newer = board.accept(item["sku"], payload)
            matches = [
                i
                for i in range(128)
                if newer
                and i % 4 != 3
                and board.candidate("LAMP", 90000 if i % 4 == 2 else 100000, NOW)
            ]
            result.append(
                {
                    "rev": item["rev"],
                    "changed": newer,
                    "private_checks_needed": len(matches),
                }
            )
            return 0

        stage(path, notice(1, 110000, END))
        flush(path, "LAMP", transmit)
        stage(path, notice(2, 95000, END))
        # Simulated stop before the mark, followed by the same revision on retry.
        flush(path, "LAMP", transmit, skip_mark=True)
        flush(path, "LAMP", transmit)
        stage(path, notice(3, 0, END))
        stale = stage(path, notice(2, 95000, END))
        flush(path, "LAMP", transmit)
        return {
            "private_scope": example(),
            "sent": result,
            "stale_accepted": stale,
            "network": False,
            "orders": 0,
        }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
