"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read
from tools.lantern_rollcall_seller import SAMPLE, publish

from . import lantern_rollcall_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Rollcall"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-rollcall-data.js"


def data():
    return {
        "order": trial.ORDER,
        "modes": trial.MODES,
        "panels": [trial.verify(trial.load(again=i), i) for i in (False, True)],
    }


def build():
    groups = data()
    sample = SAMPLE.read_bytes()
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = (
        "window.rollcallRecords = "
        + payload
        + ";\nwindow.rollcallSample = "
        + json.dumps(sample.decode())
        + ";\n"
    )
    script = intro + read("docs/lantern-rollcall.js").decode()
    html = read("docs/lantern-rollcall.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-rollcall-data.js", "lantern-rollcall.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        k: read(k)
        for k in (
            "tools/lantern_rollcall.py",
            "tools/lantern_rollcall_seller.py",
            "tools/lantern_rollcall_woo.py",
            "examples/lantern/rollcall-seller.csv",
            "examples/lantern/rollcall-sale.json",
            "examples/lantern/rollcall.py",
        )
    }
    files["receipt.json"] = publish(sample)
    files["receipt.html"] = publish(sample, "html")
    files["START.ko.md"] = read("pilot/lantern-rollcall.ko.md").replace(b"](../", b"](")
    files["docs/lantern-rollcall.ko.html"] = web
    files["observations.json"] = (payload + "\n").encode()
    return intro.encode(), web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, content in zip((DATA, HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        if options.check and target.read_bytes() != content:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(content), "bytes")
