"""Render the paired WooCommerce trial and a standalone offline exercise."""

import argparse
import base64
import json

from optional import shift_check
from tools import shift_kit as kit

ROOT = kit.ROOT
PAGE = ROOT / "docs/shift.ko.html"


def render():
    source = (ROOT / "tools/shift.html").read_text()
    trials = shift_check.report()
    if trials != json.loads(shift_check.RESULT.read_bytes()):
        raise ValueError("Recheck Shift measurements")
    parts = {
        "SHIFT_JS": (ROOT / "tools/shift_ui.js").read_text(),
        "SHIFT_TRIALS": json.dumps(trials, separators=(",", ":")).replace("<", "\\u003c"),
        "SHIFT_ZIP": base64.b64encode(kit.package()).decode(),
    }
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
            cli.exit(1, "Rebuild the Shift page\n")
    else:
        if PAGE.resolve() != PAGE:
            cli.exit(1, "Expected a local page\n")
        PAGE.write_text(render())
    print(PAGE)
