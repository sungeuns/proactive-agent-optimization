"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_tap_plugin as plugin
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_tap_panel as panel
from . import lantern_tap_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Tap"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-tap-data.js"


def data(report):
    return {"trace": trial.verify(trial.load()), "panel": report}


def samples():
    rows = trial.load()["rows"]
    records = []
    for row in rows:
        event = row["event"]
        msg = event["notice"]
        if msg:
            body = {"event": msg, "clock": event["agent"][0] // 1000}
            if msg["seq"] > 1:
                cart = row["actions"]["every"]["cart"][1]["after"]
                body["receipt"] = {"cart": cart, "shop": "demo", "seq": msg["seq"]}
            records.append(body)
    return {"sample.json": trial.canonical(records)}


def build():
    report = panel.verify()
    groups = data(report)
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.tapRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-tap.js").decode()
    html = read("docs/lantern-tap.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-tap-data.js", "lantern-tap.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = samples()
    for name in (
        "lantern_tag_local",
        "lantern_bell",
        "lantern_peak",
        "lantern_tap",
        "lantern_tap_watch",
        "lantern_tap_demo",
    ):
        path = "tools/" + name + ".py"
        files[path] = read(path)
    files[plugin.ZIP.name] = plugin.package()
    files["CREDIT.txt"] = (json.dumps(report["credit"], indent=2) + "\n").encode()
    files["START.ko.md"] = read("pilot/lantern-tap.ko.md").replace(b"](../", b"](")
    files["docs/lantern-tap.ko.html"] = web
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
