"""Keep the two shops offline. Only sanitized observations and local card requests leave."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstinbox_live as live

lab = live.lab
RUNNER = lab.HERE / "catch_renew_firstinbox_run.sh"
ROOT = lab.runtime.ROOT
SCREEN = lab.HERE / "catch_renew_firstinbox_screen.cjs"
need = live.need


def sources():
    files = [
        Path(__file__).resolve(),
        Path(live.__file__),
        Path(live.inbox.__file__),
        Path(live.pages.__file__),
        Path(lab.__file__),
        lab.HERE / "catch_renew_firstinbox_worker.py",
        Path(lab.arms.__file__),
        Path(lab.arms.reader.__file__),
        Path(lab.arms.sell.__file__),
        lab.PHP,
        RUNNER,
        SCREEN,
        ROOT / "optional/woo/bootstrap.php",
        ROOT / "optional/woo/runtime.py",
        ROOT / "research/catch-renew-firstinbox-plan.ko.md",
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
                elif "screen" in row:
                    send(screen, json.dumps(row["screen"]))
                    answer = json.loads(screen.stdout.readline())
                    send(supplier, json.dumps(answer))
                else:
                    record = row["finished"]
                    shop["trials"].append(record)
                    print(
                        shop["versions"]["timezone"],
                        record["kind"],
                        record["slot"],
                        record["stop"] - record["end"],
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
