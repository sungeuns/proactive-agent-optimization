"""Start a new local process for each action. No message or order is sent."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require(ok):
    if not ok:
        raise ValueError("실습 파일과 현재 시각을 확인하세요.")


def run(root):
    def launch(script, *values, fail=False):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", HERE / script, *map(str, values)],
            cwd=root,
            capture_output=True,
            check=False,
            timeout=15,
        )
        require(
            (result.returncode == 2 and not result.stdout)
            if fail
            else result.returncode == 0
        )
        return result.stdout

    def publish(i):
        issued = time.time_ns() // 1000000
        more = ["--previous", f"p{i - 1}.json"] if i > 1 else []
        packet = launch(
            "resume.py",
            "publish",
            HERE / f"r{i}.csv",
            *more,
            "--issued-ms",
            issued,
            "--until-ms",
            issued + 60000,
        )
        name = f"p{i}.json"
        (root / name).write_bytes(packet)
        (root / f"h{i}.json").write_bytes(launch("resume.py", "head", name))

    def op(mode, action, i, *args, fail=False):
        rest = [] if action == "revoke" else [f"p{i}.json", f"h{i}.json"]
        raw = launch("device.py", mode + ".db", action, *rest, *args, fail=fail)
        if not fail:
            return json.loads(raw)

    def selected(mode, i):
        return [x["sku"] for x in op(mode, "check", i)["items"]]

    publish(1)
    for mode in ("continuous", "skip"):
        require(
            op(mode, "join", 1, HERE / (mode + ".json"), "--consent") == {"count": 3}
        )
        require(op(mode, "revoke", 1, "OW-G") == {"revoked": True})
    publish(2)
    publish(3)
    strict = selected("continuous", 3)
    inclusive = selected("skip", 3)
    require(strict == ["OW-A"] and inclusive == ["OW-A", "OW-C"])
    op("continuous", "check", 2, fail=True)
    accepted = op("continuous", "accept", 3, "OW-A", HERE / "quote3.csv")["accepted"]
    require(accepted == {"sku": "OW-A", "total": 100000, "revision": 3, "witness": 1})
    require(
        op("continuous", "accept", 3, "OW-A", HERE / "quote3.csv") == {"accepted": None}
    )
    require(selected("continuous", 3) == [])
    publish(4)
    require(selected("skip", 4) == [])
    return {
        "continuous": strict,
        "skip": inclusive,
        "revoked": "OW-G",
        "accepted": accepted,
        "rollbackRejected": True,
        "duplicateAccepted": False,
        "sent": 0,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as location:
        print(json.dumps(run(Path(location)), ensure_ascii=False))
