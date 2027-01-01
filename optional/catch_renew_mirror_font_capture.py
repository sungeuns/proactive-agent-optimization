"""Font-cache follow-up, independent of the main study's frozen receipts."""

import json
import subprocess
from hashlib import sha256

from . import catch_renew_mirror_capture as main
from . import catch_renew_mirror_cold_capture as old

RAW = main.path("first").with_name("catch-renew-mirror-font-live.json")
FILES = [
    "research/catch-renew-mirror-font-plan.ko.md",
    "tools/offerwatch_renew_reprice_duration.py",
    "optional/catch_renew_mirror_font_live.py",
    "optional/catch_renew_mirror_font_capture.py",
]


def sources():
    return old.sources() | {
        f: sha256((main.ROOT / f).read_bytes()).hexdigest() for f in FILES
    }


def capture():
    if RAW.exists():
        raise FileExistsError(RAW)
    before = sources()
    script = (
        (main.ROOT / main.SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_mirror_live", "optional.catch_renew_mirror_font_live"
        )
    )
    raw = subprocess.check_output(
        ["sh", "-c", script, main.SCRIPT],
        cwd=main.ROOT,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        timeout=300,
    )
    if sources() != before:
        raise RuntimeError("Lab sources changed")
    with RAW.open("x") as handle:
        json.dump(
            {"sources": before, "shop": json.loads(raw)}, handle, separators=(",", ":")
        )
    print("font", sha256(RAW.read_bytes()).hexdigest())


if __name__ == "__main__":
    capture()
