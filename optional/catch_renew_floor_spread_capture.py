"""Apply the documented timing change in a temporary read-only lab mount."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from . import catch_renew_floor_bands_capture as base
from .catch_renew_dispatch import ROOT, need, sha

OUT = ROOT / "results/measured/catch-renew-floor-spread-raw.json"
PLAN = "research/catch-renew-floor-spread-plan.ko.md"
MODULE = "optional/catch_renew_floor_bands_live.py"


def build():
    body = (ROOT / MODULE).read_text()
    for old, new in (
        (
            '[0, 1, 100, 500], ["spread", "later", "bands"]',
            '[0, 1, 100, 500, 951, 1000], ["bands", "stagger"]',
        ),
        ("(2, 3)", "(4, 5)"),
        ('if seed == 2 else "ld"', 'if seed == 5 else "ld"'),
        ("if seed == 2 else -1", "if seed == 4 else -1"),
        (
            'if arm == "bands":',
            'if arm == "stagger" and gap * 100 > unit:\n                slot = 392 + 391 * i // 1999\n            else:',
        ),
    ):
        need(body.count(old) == 1)
        body = body.replace(old, new)
    return body


def sources():
    return (
        base.sources()
        | {
            f: sha((ROOT / f).read_bytes())
            for f in (PLAN, "optional/catch_renew_floor_spread_capture.py")
        }
        | {"worker": sha(build().encode())}
    )


def run():
    before = sources()
    need(not OUT.exists())
    with tempfile.TemporaryDirectory() as temp:
        file = Path(temp) / "stagger.py"
        file.write_text(build())
        cmd = (ROOT / base.SCRIPT).read_text()
        anchor = "--chdir /lab"
        need(cmd.count(anchor) == 1)
        launcher = Path(temp) / "start.sh"
        launcher.write_text(
            cmd.replace('cd "$(dirname "$0")/.."', "").replace(
                anchor, '--ro-bind "$OW_LOCAL" /lab/' + MODULE + " " + anchor
            )
        )
        data = subprocess.check_output(
            ["sh", launcher, "bands"],
            stdin=subprocess.DEVNULL,
            env={"PATH": os.defpath, "OW_LOCAL": str(file)},
            cwd=ROOT,
            timeout=280,
        )
    need(sources() == before)
    with OUT.open("x") as file:
        json.dump(
            {"sources": before, "shop": json.loads(data)}, file, separators=(",", ":")
        )
    print(sha(OUT.read_bytes()))


if __name__ == "__main__":
    run()
