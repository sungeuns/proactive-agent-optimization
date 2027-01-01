"""Demonstrate the private review boundary on real pipe input. No network or OS access."""

import json
import runpy
import select
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
seller = runpy.run_path(str(ROOT / "publish.py"))
need = seller["fg"].require


def trial(mode):
    until = time.time_ns() // 1000000 + 60000
    public = {
        "shop": "seller",
        "zone": "north",
        "block": "fixed",
        "codes": ["OW-A", "OW-B"],
        "until": until,
    }
    child = subprocess.Popen(
        ["node", str(ROOT / "watch.cjs"), str(until), mode],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    )
    previous = None
    seen = []

    def message():
        need(select.select([child.stdout], [], [], 6)[0])
        return json.loads(child.stdout.readline())

    def publish(v, other=99000):
        nonlocal previous
        while previous and previous[1] >= time.time_ns() // 1000000:
            time.sleep(0.001)
        row = [
            previous[0] + 1 if previous else 1,
            time.time_ns() // 1000000,
            [v, other],
        ]
        blob = seller["encode"](
            json.dumps({**public, "previous": previous, "current": row}).encode()
        )
        previous = row
        child.stdin.write(blob[:5])
        child.stdin.write(blob[5:])
        return blob

    try:
        need(message() == ["ready"])
        publish(119000)
        publish(117000)
        publish(None)
        publish(99000)
        publish(105000)
        for i in range(40):
            publish(105000, 94000 + i)
        blob = publish(97000)
        result = message()
        if mode == "revoke":
            need(result == ["review", 46, "skipped", None, 3])
        else:
            need(result == ["review", 46, "returned", [46, 46, 97000], 3])
            seen.append(result[3])
        if mode == "broken":
            child.stdin.write(blob)
        if mode == "twice":
            publish(114000)
            need(message() == ["withdraw", 46])
            publish(99500)
            result = message()
            need(result == ["review", 48, "returned", [48, 48, 99500], 3])
            seen.append(result[3])
        child.stdin.close()
        need(message() == ["stop", 2 if mode == "twice" else 1])
        need(child.wait(timeout=8) == 0)
        return {"case": mode, "frames": previous[0], "shown": seen, "external": 0}
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdin.close()
        child.stdout.close()


if __name__ == "__main__":
    for mode in ("twice", "revoke", "broken"):
        print(json.dumps(trial(mode)))
