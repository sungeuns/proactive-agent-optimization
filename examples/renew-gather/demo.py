"""Run the bundled three-snapshot exercise locally. No orders or message delivery."""

import json
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
START = 1_800_000_000_000


def check(ok):
    if not ok:
        raise ValueError("예제 가격표와 실습 결과가 일치하지 않습니다.")


def exercise(db):
    updates = runpy.run_path(str(HERE / "updates.py"))
    watch = runpy.run_path(str(HERE / "watch.py"))["update"]
    current = updates["read"](HERE / "r1.csv")
    shop, zone, revision, items = updates["catalog"](current)
    check((shop, zone, revision, len(items)) == ("demo", "04524", 1, 64))
    check(all(v == [97000, 4000, 0, 1, 0] for v in items.values()))
    marker = updates["head"](current, START, START + 1000)
    prefs = [
        {"sku": sku, "goal": "save", "cap": 100000, "minimum": 1000}
        for sku in ("OW-A", "OW-C", "OW-F", "OW-G")
    ]
    enrolled = watch(
        db,
        "enroll",
        rows=json.loads(updates["project"](current, marker, START)),
        prefs=prefs,
        consent=True,
        now=START,
    )
    check(enrolled["count"] == 4)
    check(watch(db, "revoke", sku="OW-G", now=START + 1)["revoked"])
    result = {"enrolled": enrolled["count"], "revoked": "OW-G"}
    for i, expected in enumerate((["OW-A"], ["OW-A", "OW-C", "OW-F"]), 2):
        now = START + (i - 1) * 1000
        snapshot = updates["read"](HERE / f"r{i}.csv")
        marker = updates["head"](snapshot, now, now + 1000)
        delta = updates["changes"](current, snapshot)
        current = updates["merge"](current, delta, marker, now)
        check(updates["catalog"](current) == updates["catalog"](snapshot))
        try:
            updates["merge"](current, delta, marker, now)
        except ValueError:
            pass
        else:
            raise ValueError("이미 적용한 변경분이 다시 반영되었습니다.")

        rows = json.loads(updates["project"](current, marker, now))
        watch(db, "scan", rows=rows, now=now)
        pending = watch(db, "pending", now=now)["items"]
        skus = [p["sku"] for p in pending]
        check(skus == expected and all(p["price"] == 100000 for p in pending))
        result[f"r{i}"] = skus
    return {**result, "replayRejected": True, "delivered": 0, "orders": 0}


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(exercise(Path(folder) / "local.sqlite")))
