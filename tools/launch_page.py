"""Offline entry point with a local-only merchant file check and agent exercise."""

import argparse
import base64
import json

from optional import launch_check
from tools import launch_kit

ROOT = launch_kit.ROOT
PAGE = ROOT / "docs/launch.ko.html"


def render():
    src = (ROOT / "tools/launch.html").read_text()
    for key, name in (("LAUNCH_CORE", "launch.js"), ("LAUNCH_UI", "launch_ui.js")):
        text = (ROOT / "tools" / name).read_text()
        if "</script" in text.lower() or src.count(key) != 1:
            raise ValueError("Unexpected script markup")
        src = src.replace(key, text)
    trials = launch_check.report()
    if trials != json.loads(launch_check.REPORT.read_bytes()):
        raise ValueError("Compare the launch measurements")
    src = src.replace(
        "LAUNCH_MEASURED",
        json.dumps(
            {k: v["cases"] for k, v in trials.items() if k != "repeat"},
            separators=(",", ":"),
        ),
    )
    if src.count("LAUNCH_PAYLOAD") != 1:
        raise ValueError("Expected one archive")
    return src.replace(
        "LAUNCH_PAYLOAD", base64.b64encode(launch_kit.package()).decode()
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        if PAGE.read_text() != render():
            cli.exit(1, "Rebuild the launch page\n")
    else:
        if PAGE.resolve() != PAGE:
            cli.exit(1, "Expected local file\n")
        PAGE.write_text(render())
    print(PAGE)
