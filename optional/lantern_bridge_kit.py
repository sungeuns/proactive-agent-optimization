"""Recompute matched opportunities and build a no-network workbook and starter kit."""

import argparse
import base64
import hashlib
import json

from tools import lantern_bridge_seller as seller
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_bridge_clock as clock
from . import lantern_bridge_trial as study
from .lantern_porch_page import once

NAME = "OfferWatch-Bridge"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-bridge-data.js"


def data():
    result = {
        "sample": read("examples/lantern/bridge.csv").decode(),
        "clock": clock.check(clock.load()),
        "phase": json.loads(read("results/lantern-bridge-phase.json")),
    }
    for name, again in (("first", False), ("repeat", True)):
        scores = study.check(study.load(again))
        result[name] = {"scores": scores, "totals": study.summary(scores)}
    return result


def build():
    obj = data()
    values = json.dumps(obj, separators=(",", ":"), sort_keys=True)
    intro = "window.bridgeRecords = " + values + ";\n"
    script = intro + read("docs/lantern-bridge.js").decode()
    html = read("docs/lantern-bridge.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-bridge-data.js", "lantern-bridge.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        p: read(p)
        for p in (
            "tools/lantern_bridge.py",
            "tools/lantern_bridge_agent.py",
            "tools/lantern_bridge_import.py",
            "tools/lantern_bridge_seller.py",
            "examples/lantern/bridge.py",
            "examples/lantern/bridge.csv",
            "examples/lantern/bridge-seller.csv",
            "examples/lantern/bridge-product.json",
            "pilot/lantern-bridge-seller.ko.md",
            "pilot/lantern-bridge-import.ko.md",
        )
    }
    files["START.ko.md"] = read("pilot/lantern-bridge.ko.md").replace(b"](../", b"](")
    files["docs/lantern-bridge.ko.html"] = web
    files["observations.json"] = (values + "\n").encode()
    files["store.html"] = seller.render(
        files["examples/lantern/bridge-seller.csv"]
    ).encode()
    return intro.encode(), web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, payload in zip((DATA, HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        if options.check and target.read_bytes() != payload:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(payload), "bytes")
