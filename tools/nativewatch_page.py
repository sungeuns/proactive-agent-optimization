"""Build an offline exercise from the audited webhook trial and the current ZIP."""

import argparse
import base64
import hashlib
import json

from optional import nativewatch_check as check
from tools import nativewatch_kit as kit

ROOT = kit.ROOT
PAGE = ROOT / "docs/nativewatch.ko.html"


def jobs(row):
    # Expose no store identifiers, job IDs, raw webhooks or future dates here.
    return [
        {
            "op": step["op"],
            "at": step["completed"] - row["epoch"],
            "merged": bool(step["before"]),
        }
        if step["op"] != "deliver"
        else None
        for step in row["ops"]
    ]


def render():
    trials = check.report()
    if trials != json.loads(check.RESULT.read_bytes()):
        raise ValueError("Recheck Native measurements")
    operations = {key: jobs(check.record(key)) for key in trials["cases"]}
    # Trial v1 stays pinned. Download the current validation-only revision v2.
    archive = kit.package()
    parts = {
        "NATIVEWATCH_UI": (ROOT / "tools/nativewatch_ui.js").read_text(),
        "NATIVEWATCH_DATA": json.dumps(trials, separators=(",", ":")).replace(
            "<", "\\u003c"
        ),
        "NATIVEWATCH_JOBS": json.dumps(operations, separators=(",", ":")).replace(
            "<", "\\u003c"
        ),
        "NATIVEWATCH_ZIP": base64.b64encode(archive).decode(),
        "NATIVEWATCH_SHA": hashlib.sha256(archive).hexdigest(),
    }
    source = (ROOT / "tools/nativewatch.html").read_text()
    for key, text in parts.items():
        if source.count(key) != 1 or "</script" in text.lower():
            raise ValueError("Unexpected embedded data")
        source = source.replace(key, text)
    return source


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        if PAGE.read_text() != render():
            cli.exit(1, "Rebuild the Native page\n")
    else:
        if PAGE.resolve() != PAGE:
            cli.exit(1, "Expected a local page\n")
        PAGE.write_text(render())
    print(PAGE)
