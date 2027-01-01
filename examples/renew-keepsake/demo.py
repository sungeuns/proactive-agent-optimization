"""Restart each operation. A closed SQLite backup survives a missing source ledger."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def expect(ok):
    if not ok:
        raise ValueError("실습 입력 또는 유효 시각을 확인하세요.")


def run(root):
    def call(script, *args, reject=False):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", HERE / script, *map(str, args)],
            capture_output=True,
            check=False,
            cwd=root,
            timeout=10,
        )
        expect(
            (result.returncode == 2 and not result.stdout)
            if reject
            else result.returncode == 0
        )
        return result.stdout

    def record(name, data):
        with (root / name).open("xb") as f:
            f.write(data)

    prefs = [{"sku": "OW-A", "mode": "continuous", "cap": 100000}]
    record("prefs.json", json.dumps(prefs).encode())
    for i in range(1, 9):
        original = HERE / f"r{i}.csv"
        extra = ["--previous", f"m{i - 1}"] if i > 1 else []
        marker = call("keep.py", "save", "store.db", original, *extra)
        record(f"m{i}", marker)
        if i == 1:
            started = time.time_ns() // 1000000
            record(
                "initial",
                call(
                    "resume.py",
                    "publish",
                    original,
                    "--issued-ms",
                    started,
                    "--until-ms",
                    started + 60000,
                ),
            )
            record("h1", call("resume.py", "head", "initial"))
            joined = call(
                "device.py",
                "device.db",
                "join",
                "initial",
                "h1",
                "prefs.json",
                "--consent",
            )
            expect(json.loads(joined) == {"count": 1})
    # A fixture supplies the current quote. In the field get this marker independently.
    now = time.time_ns() // 1000000
    current = HERE / "r8.csv"
    record(
        "live",
        call(
            "updates.py", "head", current, "--issued-ms", now, "--until-ms", now + 60000
        ),
    )
    record(
        "h8", call("snapshot.py", "copy", "store.db", "m8", current, "live", "saved.db")
    )
    portable = call("portable.py", "export", "store.db", "m8", current, "live")
    record("summary.owk", portable)
    (root / "store.db").rename(root / "unavailable")
    call("snapshot.py", "read", "saved.db", "m7", current, "live", reject=True)
    call("snapshot.py", "read", "saved.db", "m8", HERE / "r7.csv", "live", reject=True)
    record("packet", call("snapshot.py", "read", "saved.db", "m8", current, "live"))
    expect(
        call("portable.py", "read", "summary.owk", "m8", current, "live")
        == (root / "packet").read_bytes()
    )

    def watch(action, *more):
        return json.loads(call("device.py", "device.db", action, "packet", "h8", *more))

    (candidate,) = watch("check")["items"]
    expect(candidate == {"sku": "OW-A", "witness": 7, "revision": 8, "total": 99000})
    # The fixture uses the same known last quote. Real final quotes are separate.
    expect(watch("accept", "OW-A", current)["accepted"] == candidate)
    expect(
        watch("accept", "OW-A", current) == {"accepted": None}
        and watch("check") == {"items": []}
    )
    return {
        "accepted": candidate,
        "staleRejected": True,
        "duplicate": False,
        "sent": 0,
        "snapshotBytes": (root / "saved.db").stat().st_size,
        "summaryBytes": len(portable),
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp))))
