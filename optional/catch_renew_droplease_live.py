"""Stop the merchant listener, kill or preserve the subscriber, then open a new cart."""

import json
import random
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from . import catch_renew_dropgate_woo as woo

ROOT = woo.ROOT
HERE = ROOT / "artifacts/ow-droplease"
LAB = ROOT / "optional/catch_renew_droplease_lab.cjs"
PLAN = ROOT / "research/catch-renew-droplease-plan.ko.md"
MODES = ("quiet", "html", "t250", "t600", "t1000", "swap", "lease", "guard", "markup")
SPANS = (0, 320, 680, 1100)
BASE = (105000, 1, 0)
SCENES = {
    "same": BASE,
    "feeEdge": (105000, 1, 5000),
    "feeHigh": (105000, 1, 5001),
    "sold": (105000, 0, 0),
}


def design(shop):
    blocks = [
        {
            "scene": scene,
            "span": span,
            "swap": SPANS[(SPANS.index(span) + 2) % 4],
            "breach": k == 4,
            "restart": (i + k + shop) % 2 == 0,
        }
        for i, scene in enumerate(SCENES)
        for k, span in enumerate((*SPANS, 1100))
    ]
    random.Random(34953).shuffle(blocks)
    return blocks if shop == 1 else blocks[::-1]


def sources():
    return woo.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__).resolve(),
            LAB,
            LAB.with_name("catch_renew_droplease_client.js"),
            LAB.with_name("catch_renew_droplease_agent.cjs"),
            PLAN,
            ROOT / "tools/offerwatch_renew_droplease.cjs",
        )
    }


def now():
    return time.time_ns() // 1_000_000


def capture(shop, limit=None):
    with (
        woo.shop() as merchant,
        tempfile.TemporaryDirectory(dir=HERE) as td,
        subprocess.Popen(
            ["node", str(LAB), td],
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            cwd=ROOT,
            bufsize=1,
        ) as proc,
    ):

        def read(op):
            data = proc.stdout.readline()
            if not data:
                raise RuntimeError("no observer")
            row = json.loads(data)
            if row["op"] != op:
                raise RuntimeError("trial ordering")
            return row

        def send(row):
            proc.stdin.write(json.dumps(row) + "\n")
            proc.stdin.flush()

        try:
            r = read("browser") | {"shop": shop, "modes": MODES, "cases": []}
            for i, case in enumerate(design(shop)[:limit], 1):
                initial = merchant.edit(*BASE)
                send(case | {"version": initial["version"] - 1, "modes": MODES})
                read("ready")
                q = merchant.quote()
                send(q)
                due = q["end"] + max(130, 0 if case["breach"] else case["span"])
                while now() < due:
                    time.sleep(max(0, due - now()) / 1000)
                requested = now()
                change = merchant.edit(*SCENES[case["scene"]])
                send({"op": "changed"})
                read("resumed")
                fresh = merchant.quote()
                send(fresh)
                row = (
                    case
                    | read("observed")
                    | {
                        "initial": initial,
                        "quote": q,
                        "change": change,
                        "requested": requested,
                        "fresh": fresh,
                    }
                )
                r["cases"].append(row)
                print(
                    shop,
                    i,
                    case["scene"],
                    case["span"],
                    row["cut"] - q["end"],
                    change["begin"] - q["end"],
                    len(row["samples"]),
                    flush=True,
                )
            send({"op": "end"})
            proc.stdin.close()
            if proc.wait(timeout=10) != 0:
                raise RuntimeError("observer exit")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return r


def run():
    HERE.mkdir(parents=True, exist_ok=True)
    data = {"runs": [], "sources": sources()}
    for idx in [1, 2]:
        data["runs"].append(capture(idx))
        if data["sources"] != sources():
            raise ValueError("source drift")
        raw = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
        p = HERE / (sha256(raw).hexdigest() + ".json")
        with p.open("xb") as f:
            f.write(raw)
        print(p.name, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    run()
