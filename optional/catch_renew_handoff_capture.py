"""Opt-in lab run, creates new evidence only. Never targets a running shop."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_floor_capture as previous
from . import catch_renew_intraday_app as app

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "optional/catch_renew_handoff_run.sh"
FILES = (
    previous.FILES[2:]
    + list(app.FILES)
    + [
        "research/catch-renew-intraday-plan.ko.md",
        "optional/catch_renew_intraday_cases.py",
        "optional/catch_renew_intraday.php",
        "optional/catch_renew_daybook_live.py",
        "optional/catch_renew_daybook_cases.py",
        "optional/catch_renew_intraday_live.py",
        "optional/catch_renew_intraday_capture.py",
        "optional/catch_renew_usual_cases.py",
        "optional/catch_renew_intraday_app.py",
        SCRIPT,
        "research/catch-renew-handoff-plan.ko.md",
        "tools/offerwatch_renew_backstop_receipt.php",
        "tools/offerwatch_renew_handoff_relay.py",
        "optional/catch_renew_backstop_run.sh",
        "optional/catch_renew_handoff_capture.py",
        "optional/catch_renew_handoff_cases.py",
        "optional/catch_renew_handoff_live.py",
        "optional/catch_renew_handoff_scan.py",
        "optional/catch_renew_handoff.php",
        "research/catch-renew-backstop-plan.ko.md",
        "tools/offerwatch_renew_postmark_merge.py",
        "optional/catch_renew_postmark_run.sh",
        "optional/catch_renew_backstop_capture.py",
        "optional/catch_renew_backstop_live.py",
        "optional/catch_renew_backstop_cases.py",
        "optional/catch_renew_backstop.php",
        "optional/catch_renew_intraday_run.sh",
        "research/catch-renew-postmark-plan.ko.md",
        "optional/catch_renew_postmark_cases.py",
        "optional/catch_renew_postmark_live.py",
        "optional/catch_renew_postmark_capture.py",
        "optional/catch_renew_postmark.php",
        "optional/woo/hooks.php",
        "optional/woo/nativequeue.php",
        "research/catch-renew-reprice-plan.ko.md",
        "optional/catch_renew_reprice_capture.py",
        "optional/catch_renew_reprice_live.py",
        "optional/catch_renew_reprice.php",
        "tools/offerwatch_renew_reprice.py",
        "tools/offerwatch_renew_rateshift_hooks.php",
        "tools/offerwatch_renew_reprice_events.php",
        "optional/catch_renew_reprice_rate.php",
    ]
)


def sources():
    app = ROOT / "artifacts" / "OfferWatch-Intraday.pyz"
    if not app.exists():
        app = ROOT / app.name
    return {app.name: sha256(app.read_bytes()).hexdigest()} | {
        name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES
    }


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError("Use first or repeat")
    return ROOT / f"results/measured/catch-renew-handoff-{mode}.json"


def capture(mode):
    output = path(mode)
    if output.exists():
        raise FileExistsError(output)
    before = sources()
    data = json.loads(
        subprocess.check_output(
            ["sh", SCRIPT, mode],
            cwd=ROOT,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            timeout=510,
        )
    )
    if before != sources():
        raise RuntimeError("Lab sources changed")
    with output.open("x", encoding="utf-8") as handle:
        json.dump(
            {"sources": before, "mode": mode, "shop": data},
            handle,
            separators=(",", ":"),
        )
    print(mode, sha256(output.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    capture(*sys.argv[1:])
