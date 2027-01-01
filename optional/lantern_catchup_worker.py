"""Fail a disposable local SQLite writer just before or after a real commit."""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import lantern_catchup as mirror


def apply(path, doc):
    def boundary(conn):
        if doc["fault"] == "before":
            os._exit(91)
        conn.commit()
        if doc["fault"] == "after":
            os._exit(92)

    with patch.object(mirror, "commit", boundary):
        jobs = mirror.accept(
            path,
            shop="demo",
            seq=doc["seq"],
            rows=doc["rows"],
            watches={int(k): v for k, v in doc["allowed"].items()},
            previous=doc["previous"],
        )
    print(json.dumps(jobs))


if __name__ == "__main__":
    db = Path(sys.argv[1])
    mirror.require(
        db.name == "mirror.sqlite"
        and db.parent.name.startswith("ow-catchup-")
        and db.resolve() == db
    )
    apply(db, json.load(sys.stdin))
