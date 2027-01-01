"""Re-use the unchanged local Chromium receipt protocol."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstknock_capture as base
from . import catch_renew_firstknock_stream_live as flow

need = base.need
ROOT = base.ROOT
PLAN = ROOT / "research/catch-renew-firstknock-stream-plan.ko.md"


def sources():
    return base.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            Path(flow.__file__),
            Path(flow.network.__file__),
            Path(__file__).resolve(),
            Path(base.__file__),
        )
    }


def run():
    start = sources()
    runner = flow.lab.RUNNER
    script = runner.read_text().replace(
        "catch_renew_firstknock_live", "catch_renew_firstknock_stream_live"
    )
    data = {"sources": start, "shops": []}
    opts = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "text": True,
        "cwd": ROOT,
    }
    with (
        subprocess.Popen(["node", base.SCREEN], **opts) as screen,
        subprocess.Popen(["sh", "-c", script, runner, "sale"], **opts) as supplier,
    ):
        try:
            data.update(json.loads(screen.stdout.readline()))
            for line in supplier.stdout:
                r = json.loads(line)
                if "versions" in r:
                    shop = r | {"trials": []}
                    data["shops"].append(shop)
                elif "traffic" in r:
                    shop.update(r)
                elif "start" in r:
                    base.send(screen, '{"start":true}')
                    need(json.loads(screen.stdout.readline()) == {"ready": True})
                    base.send(supplier, "ok")
                elif "cards" in r:
                    for k in r["cards"]:
                        if flow.now() < r["stop"]:
                            base.send(
                                screen, json.dumps({"key": k, "amount": r["amount"]})
                            )
                else:
                    trial = r["finished"]
                    base.send(screen, '{"end":true}')
                    trial["screen"] = json.loads(screen.stdout.readline())
                    print(
                        shop["versions"]["timezone"],
                        trial["name"],
                        [x["key"] for x in trial["screen"]],
                        len(trial["checks"]),
                        file=sys.stderr,
                        flush=True,
                    )
                    shop["trials"].append(trial)
                    base.send(supplier, "ok")
            screen.stdin.close()
            need(supplier.wait(timeout=10) == 0 and screen.wait(timeout=10) == 0)
        finally:
            for p in (supplier, screen):
                if p.poll() is None:
                    p.terminate()
    need(start == sources())
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
