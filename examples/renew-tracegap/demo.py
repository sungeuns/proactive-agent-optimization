"""Inspect a recovered timeline in a temporary ledger. No external effects."""

import json
import runpy
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent


def script(name):
    return SimpleNamespace(**runpy.run_path(str(HERE / (name + ".py"))))


def run(root):
    board = script("board")
    gaps = board.gaps
    batch = script("batch")
    feed = batch.feed
    need = gaps.need
    db = root / "ledger"
    rows = gaps.parse(gaps.read(HERE / "journal.csv"))
    backup = gaps.parse(gaps.read(HERE / "archive.csv"))
    recovered, asked = gaps.recover(rows, backup)
    keys = list(rows)
    need(keys == ["OW-A", "OW-C", "OW-F", "OW-G"])
    need(asked == [[("OW-A", 2), ("OW-C", 3), ("OW-F", 5)]])
    prefs = [{"sku": k, "cap": 100000, "mode": "continuous"} for k in keys]
    join = feed.publish(None, gaps.read(HERE / "first.csv"), 1000, 2000)
    device = batch.device
    need(
        device.apply(
            db,
            "join",
            packet=join,
            head=feed.marker(join),
            prefs=prefs,
            consent=True,
            now=1000,
        )
        == {"count": 4}
    )
    need(device.apply(db, "revoke", sku="OW-G", now=1001) == {"revoked": True})
    packet = board.project(
        gaps.render(recovered), gaps.read(HERE / "current.csv"), 6000, 7000
    )
    head = feed.marker(packet)
    check = device.apply(db, "check", packet=packet, head=head, now=6000)
    selected = [item["sku"] for item in check["items"]]
    need(selected == ["OW-A", "OW-F"])

    def accept(at):
        return batch.accept(
            db, packet, head, gaps.read(HERE / "quote.csv"), keys, now=at
        )["accepted"]

    approved = accept(6001)
    need([(a["sku"], a["witness"]) for a in approved] == [("OW-A", 2), ("OW-F", 5)])
    need(accept(6002) == [])
    return {
        "requested": asked,
        "revoked": "OW-G",
        "accepted": approved,
        "duplicates": 0,
        "sent": 0,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder))))
