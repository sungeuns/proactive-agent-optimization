"""Keep the two shops offline. Only sanitized observations and local card requests leave."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstcover_live as runbook

live = runbook.base

lab = live.runtime
HERE = Path(__file__).resolve().parent
RUNNER = HERE / "catch_renew_firstcover_run.sh"
ROOT = lab.ROOT
SCREEN = HERE / "catch_renew_firstcover_screen.cjs"
need = live.need


def sources():
    files = [
        Path(__file__).resolve(),
        Path(runbook.__file__),
        Path(runbook.cli.__file__),
        Path(runbook.cli.link.__file__),
        Path(runbook.cli.link.confirm.__file__),
        Path(runbook.seller.__file__),
        runbook.seller.HOOK,
        Path(live.__file__),
        Path(live.cli.__file__),
        Path(live.cli.watch.cart.__file__),
        Path(live.cli.watch.storage.__file__),
        Path(live.relay.feed.__file__),
        Path(live.seller.previous.__file__),
        Path(live.relay.__file__),
        Path(live.market.__file__),
        Path(live.tables.__file__),
        Path(live.cli.watch.__file__),
        Path(live.cli.desk.__file__),
        Path(live.cli.desk.source.__file__),
        Path(live.previous.__file__),
        Path(live.main.__file__),
        Path(live.main.agent.__file__),
        Path(live.main.cart.__file__),
        Path(live.main.public.catalog.__file__),
        Path(live.main.public.__file__),
        Path(live.main.public.catalog.single.__file__),
        Path(live.main.public.catalog.signal.__file__),
        Path(live.lab.__file__),
        Path(live.main.app.base.__file__),
        Path(live.main.app.adapter.__file__),
        Path(live.main.app.__file__),
        Path(live.seller.__file__),
        HERE / "catch_renew_firstinbox_store.php",
        RUNNER,
        SCREEN,
        ROOT / "optional/woo/bootstrap.php",
        ROOT / "optional/woo/runtime.py",
        ROOT / "research/catch-renew-firstcover-plan.ko.md",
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
                if "screen" in row:
                    send(screen, json.dumps(row["screen"]))
                    answer = json.loads(screen.stdout.readline())
                    send(supplier, json.dumps(answer))
                else:
                    data["stores"].append(row["finished"])
            screen.stdin.close()
            need(supplier.wait(timeout=20) == 0 and screen.wait(timeout=20) == 0)
        finally:
            for p in (screen, supplier):
                if p.poll() is None:
                    p.terminate()
    need(len(data["stores"]) == 2 and sources() == data["sources"])
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
