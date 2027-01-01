"""Keep the two shops offline. Only sanitized observations and local card requests leave."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstplan_live as live

lab = live.store.runtime
HERE = Path(__file__).resolve().parent
RUNNER = HERE / "catch_renew_firstplan_run.sh"
ROOT = lab.ROOT
SCREEN = HERE / "catch_renew_firstplan_screen.cjs"
need = live.need


def sources():
    files = [
        Path(__file__).resolve(),
        Path(live.__file__),
        Path(live.a.__file__),
        Path(live.a.calendar.__file__),
        Path(live.a.calendar.terms.__file__),
        Path(live.store.__file__),
        HERE / "catch_renew_firstinbox_store.php",
        RUNNER,
        SCREEN,
        ROOT / "optional/woo/bootstrap.php",
        ROOT / "optional/woo/runtime.py",
        ROOT / "research/catch-renew-firstplan-plan.ko.md",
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
        subprocess.Popen(["sh", RUNNER], **opts) as supplier,
    ):
        try:
            data.update(json.loads(screen.stdout.readline()))
            for line in supplier.stdout:
                row = json.loads(line)
                if "versions" in row:
                    shop = row | {"trials": []}
                    data["stores"].append(shop)
                elif "orders" in row:
                    shop["orders"] = row["orders"]
                elif "screen" in row:
                    send(screen, json.dumps(row["screen"]))
                    answer = json.loads(screen.stdout.readline())
                    send(supplier, json.dumps(answer))
                else:
                    record = row["finished"]
                    shop["trials"].append(record)
                    print(
                        shop["versions"]["timezone"],
                        record["case"],
                        record["end"] * 1000 - record["done"],
                        [len(r["screen"]) for r in record["runs"].values()],
                        file=sys.stderr,
                        flush=True,
                    )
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
