"""Build a no-network browser workbook and a self-contained merchant/agent replay."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read

from . import lantern_persist as study
from .lantern_porch_page import once

NAME = "OfferWatch-Persist"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")


def build():
    records = study.check(study.load())
    html = read("docs/lantern-persist.ko.html").decode()
    script = read("docs/lantern-persist.js").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, '<script defer src="lantern-persist.js"></script>', "")
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        name: read(name)
        for name in (
            "tools/lantern_persist.py",
            "tools/mqtt_watch.py",
            "optional/mqtt_lab.py",
            "optional/lantern_persist_lab.py",
            "optional/lantern_persist_rx.py",
            "optional/lantern_persist_seller.py",
            "results/lantern-persist-seller.json",
            "examples/lantern/persist.py",
            "research/lantern-persist-seller-plan.ko.md",
            "research/lantern-persist-adoption.ko.md",
            "research/lantern-persist-plan.ko.md",
        )
    }
    for key in ("history", "broker"):
        name = f"research/lantern-persist-{key}-plan.ko.md"
        files[name] = (
            read(name)
            .decode()
            .replace("[이전 실험](ledger-broker.ko.md)", "이전 실험")
            .replace("[Rescue](lantern-rescue-ack.ko.md)", "Rescue")
            .replace("[Flare](lantern-flare-history.ko.md)", "Flare")
            .encode()
        )
    files["START.ko.md"] = read("pilot/lantern-persist.ko.md").replace(b"](../", b"](")
    files["docs/lantern-persist.ko.html"] = web
    files["observations.json"] = (json.dumps(records, indent=2) + "\n").encode()
    return web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, data in zip((HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if options.check and target.read_bytes() != data:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(data), "bytes")
