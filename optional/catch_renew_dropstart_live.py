"""Observe the very first price on screen when a campaign opens between connections."""

import json
import random
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from . import catch_renew_dropstart_woo as woo

ROOT = woo.ROOT
HERE = ROOT / "artifacts/ow-dropstart"
PLAN = ROOT / "research/catch-renew-dropstart-plan.ko.md"
LAB = ROOT / "optional/catch_renew_dropstart_lab.cjs"
MODES = ("current", "basic", "dates", "sticker", "markup", "json", "firm")
BASE = (105000, 1, 0)
EDITS = {
    "clean": BASE,
    "edge": (105000, 1, 5000),
    "high": (105000, 1, 5001),
    "sold": (105000, 0, 0),
    "cancel": woo.BASE,
    "fee": (105000, 1, 5001),
    "change": (105000, 1, 5000),
    "out": (105000, 0, 0),
}
CHANGED = {"cancel", "fee", "change", "out"}


def design(n):
    cases = [
        {"scene": s, "fixed": i < 4, "gap": gap, "restart": (i + j + n) % 2 == 0}
        for i, s in enumerate([*EDITS, "clean", "edge"])
        for j, gap in enumerate((80, 450, 780))
    ]
    random.Random(35019).shuffle(cases)
    return cases if n == 1 else cases[::-1]


def sources():
    return woo.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__).resolve(),
            LAB,
            LAB.with_name("catch_renew_dropstart_agent.cjs"),
            LAB.with_name("catch_renew_dropstart_client.js"),
            ROOT / "tools/offerwatch_renew_dropstart.cjs",
            PLAN,
        )
    }


def wait(until):
    while (remaining := until - time.time_ns() // 1000000) > 0:
        time.sleep(remaining / 1000)


def capture(n, limit=None):
    with (
        woo.shop() as store,
        tempfile.TemporaryDirectory(dir=HERE) as td,
        subprocess.Popen(
            ["node", str(LAB), td],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            cwd=ROOT,
            bufsize=1,
        ) as proc,
    ):

        def send(row):
            proc.stdin.write(json.dumps(row) + "\n")
            proc.stdin.flush()

        def read(op):
            line = proc.stdout.readline()
            if not line:
                raise ValueError("observer stopped")
            r = json.loads(line)
            if r["op"] != op:
                raise ValueError("out of order")
            return r

        try:
            group = read("browser") | {"shop": n, "modes": MODES, "cases": []}
            for i, c in enumerate(design(n)[:limit], 1):
                k = c["scene"]
                start = BASE if k in CHANGED else EDITS[k]
                send({"restart": c["restart"], "fixed": c["fixed"], "gap": c["gap"]})
                read("ready")
                plan = store.arm(*start, 500, 620)
                send(plan)
                pre = store.quote()
                read("down")
                new = (
                    store.replace(*EDITS[k], plan["open"], plan["close"])
                    if k in CHANGED
                    else None
                )
                wait(plan["open"] + 5)
                check = store.quote()
                read("resumed")
                fresh = store.quote()
                send(fresh)
                wait(plan["close"] + 15)
                post = store.quote()
                r = (
                    read("observed")
                    | c
                    | {
                        "plan": plan,
                        "change": new,
                        "pre": pre,
                        "check": check,
                        "fresh": fresh,
                        "post": post,
                    }
                )
                group["cases"].append(r)
                elapsed = r["resume"] - plan["open"]
                print(n, i, k, c["gap"], elapsed, len(r["samples"]), flush=True)
            send({"op": "end"})
            proc.stdin.close()
            if proc.wait(timeout=10) != 0:
                raise ValueError("bad shutdown")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return group


def run():
    HERE.mkdir(parents=True, exist_ok=True)
    data = {"runs": [], "sources": sources()}
    for n in [1, 2]:
        data["runs"].append(capture(n))
        if sources() != data["sources"]:
            raise ValueError("source drift")
        raw = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
        path = HERE / (sha256(raw).hexdigest() + ".json")
        with path.open("xb") as f:
            f.write(raw)
        print(path.name, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    run()
