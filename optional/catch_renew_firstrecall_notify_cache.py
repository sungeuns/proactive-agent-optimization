"""Create synthetic, session-bound FirstGrant status replies for the cache loss test."""

import json
import tempfile
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_firstrecall as store


def sample():
    db = store.db
    t = 1000

    def clock():
        return t

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "campaign.db"
        db.create(path, 5000, 2, 2, 7000, 5000, clock)
        rows = [
            ["C0", 1, 0, 1000, 7000],
            ["C1", 0, 1, 1200, 7000],
            ["C2", 1, 0, 1100, 7000],
            ["C3", 0, 1, 1300, 7000],
        ]
        db.transact(path, "batch", {"entries": rows, "policy": "maximum"}, clock)
        orders = {
            f"R{i}": db.transact(path, "take", {"cart": r[0]}, clock)
            for i, r in enumerate(rows)
        }
        with closing(store.Reader(path, orders, clock)) as reader:
            before = reader.read()
            t = 1150
            db.transact(
                path,
                "revise",
                {"revision": 0, "budget": 5000, "stockA": 1, "stockB": 1},
                clock,
            )
            after = reader.read()
            if [v[-1] for v in before.values()] != ["taken"] * 4 or [
                v[-1] for v in after.values()
            ] != ["taken", "taken", "revoked", "revoked"]:
                raise ValueError("unexpected fixture")
            return {
                fmt: [
                    {
                        "ticket": k,
                        "start": before[k][1],
                        "end": before[k][2],
                        "before": store.encode(before[k], html),
                        "after": store.encode(after[k], html),
                    }
                    for k in orders
                ]
                for fmt, html in [("html", True), ("json", False)]
            }


if __name__ == "__main__":
    print(json.dumps(sample()))
