"""Bundle the audited Gateway timing report and its matching offline Native demo."""

import argparse
import base64
import hashlib
import json
import math

from optional import wire_check
from tools import nativewatch_kit as kit
from tools import wire_kit

ROOT = kit.ROOT
RESULT = wire_check.RESULT
PAGE = ROOT / "docs/wire.ko.html"
MODES = ("html", "regular", "filtered", "active", "plan", "save")


def require(condition):
    if not condition:
        raise ValueError("Recheck the Gateway measurements and Native archive")


def validate(report, archive):
    """Check the displayed accounting without recreating the store or Gateway."""
    require(hashlib.sha256(archive).hexdigest() == report["kit"])
    cases = report["cases"]
    require(cases and set(report["totals"]) == set(MODES))
    require(report["eligible"] == sum(c["eligible"] for c in cases.values()))
    for row in cases.values():
        require(set(row["methods"]) == set(MODES))
        require(type(row["eligible"]) is bool)
        require(row["saved_ms"] is None or type(row["saved_ms"]) is int)
        for message in row["history"]:
            require(message["status"] in (200, 503) and type(message["at"]) is int)
        for result in row["methods"].values():
            require(type(result["hit"]) is bool)
            require(not result["hit"] or row["eligible"])
            for key in ("due_ms", "dispatch_ms", "second_ms"):
                require(type(result[key]) is int)
            for key in ("checked_ms", "sent_ms", "first_ms"):
                require(result[key] is None or type(result[key]) is int)
            require(result["hit"] == (result["first_ms"] is not None))
            require(result["hit"] == (result["visible_ms"] >= 3000))
            require(not result["hit"] or result["sent_ms"] is not None)
            require(result["http"] == 2 + 3 * result["carts"])
    for name, totals in report["totals"].items():
        for key in ("hit", "http", "carts", "bytes"):
            require(totals[key] == sum(c["methods"][name][key] for c in cases.values()))
        require(totals["left_median"] is None or math.isfinite(totals["left_median"]))


def render():
    data = json.loads(RESULT.read_bytes())
    require(data == wire_check.report())
    archive = kit.package()
    diagnostic = wire_kit.package()
    validate(data, archive)
    parts = {
        "@WIRE_STYLE@": (ROOT / "tools/wire.css").read_text(),
        "@WIRE_UI@": (ROOT / "tools/wire_ui.js").read_text(),
        "@WIRE_DATA@": json.dumps(data, allow_nan=False, separators=(",", ":")).replace(
            "<", "\\u003c"
        ),
        "@WIRE_ARCHIVE@": base64.b64encode(archive).decode(),
        "@WIRE_DIAGNOSTIC@": base64.b64encode(diagnostic).decode(),
        "@WIRE_DIAGNOSTIC_SHA@": hashlib.sha256(diagnostic).hexdigest(),
    }
    html = (ROOT / "tools/wire.html").read_text()
    for token, value in parts.items():
        require(html.count(token) == 1)
        require("</script" not in value.lower() and "</style" not in value.lower())
        html = html.replace(token, value)
    return html


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    page = render()
    if args.check:
        if not PAGE.is_file() or PAGE.read_text() != page:
            cli.exit(
                1, "Rebuild the Gateway exercise with python3 -B -m tools.wire_page\n"
            )
    else:
        require(PAGE.resolve() == PAGE)
        PAGE.write_text(page)
    print(PAGE)
