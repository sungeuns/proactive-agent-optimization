"""Keep the two shops offline. Only sanitized observations and local card requests leave."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstgrid_live as live

lab = live
ROOT = lab.runtime.ROOT
SCREEN = lab.HERE / "catch_renew_firstgrid_screen.cjs"
need = live.need


def sources():
    files = [
        Path(__file__).resolve(),
        Path(live.__file__),
        Path(live.arms.__file__),
        Path(live.arms.reader.__file__),
        Path(live.arms.sell.__file__),
        lab.PHP,
        lab.RUNNER,
        SCREEN,
        ROOT / "optional/woo/bootstrap.php",
        ROOT / "optional/woo/runtime.py",
        ROOT / "research/catch-renew-firstgrid-plan.ko.md",
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files}


def send(p, s):
    p.stdin.write(s + "\n")
    p.stdin.flush()


def run():
    data = {"sources": sources(), "stores": []}
    opts = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "text": True,
        "cwd": ROOT,
    }
    with (
        subprocess.Popen(["node", SCREEN], **opts) as screen,
        subprocess.Popen(["sh", lab.RUNNER], **opts) as supplier,
    ):
        try:
            data.update(json.loads(screen.stdout.readline()))
            for line in supplier.stdout:
                row = json.loads(line)
                if "versions" in row:
                    shop = row | {"trials": []}
                    data["stores"].append(shop)
                elif "start" in row:
                    send(screen, '{"start":true}')
                    need(json.loads(screen.stdout.readline()) == {"ready": True})
                    send(supplier, "ok")
                elif "cards" in row:
                    for k in row["cards"]:
                        if live.now() < row["stop"]:
                            send(
                                screen, json.dumps({"key": k, "amount": row["amount"]})
                            )
                else:
                    record = row["finished"]
                    send(screen, '{"end":true}')
                    record["screen"] = json.loads(screen.stdout.readline())
                    shop["trials"].append(record)
                    print(
                        shop["versions"]["timezone"],
                        record["kind"],
                        record["stop"] - record["start"],
                        [r["key"] for r in record["screen"]],
                        record["slot"],
                        file=sys.stderr,
                        flush=True,
                    )
                    send(supplier, "ok")
            screen.stdin.close()
            need(supplier.wait(timeout=20) == 0 and screen.wait(timeout=20) == 0)
        finally:
            for p in (screen, supplier):
                if p.poll() is None:
                    p.terminate()
    need(sources() == data["sources"])
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
