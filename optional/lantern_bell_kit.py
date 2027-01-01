"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_bell_plugin as plugin
from tools import lantern_tag as tag
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_bell_panel as panel
from . import lantern_bell_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-TagList"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-bell-data.js"


def data(history):
    return {
        "trace": [
            trial.verify(trial.load(again=repeat), again=repeat)
            for repeat in (False, True)
        ],
        "keys": trial.MODES,
        "plan": trial.run.PLAN,
        "panel": [
            {
                k: history[key]["costs"]["1"][k]
                for k in ("1", "3", "5", "10", "20", "26", "50")
            }
            for key in ("1", "2")
        ],
    }


def samples():
    rows = trial.load()["cases"][0]["reads"]
    cart = rows[3]["truth"][1]["after"]
    examples = {
        "watch": {"LOC01": {"budget": 100000, "id": cart["id"]}},
        "cart": {"shop": "demo", "seq": 3, "cart": cart},
    }
    for phase, i in (("base", 0), ("free", 2), ("same", 3), ("back", 4), ("again", 6)):
        feed = rows[i]["snapshot"][1]["list"]
        examples[phase] = {
            "shop": "demo",
            **{k: feed[k] for k in ("tag", "code", "raw")},
        }
    return {
        "sample/" + phase + ".json": tag.terms.encode(value) + b"\n"
        for phase, value in examples.items()
    }


def build():
    report = panel.verify()
    groups = data(report["results"])
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.bellRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-bell.js").decode()
    html = read("docs/lantern-bell.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-bell-data.js", "lantern-bell.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = samples()
    for name in ("lantern_tag_local", "lantern_bell", "lantern_bell_local"):
        path = "tools/" + name + ".py"
        files[path] = read(path)
    files[plugin.ZIP.name] = plugin.package()
    for mode in ("card",):
        files["pricebuddy/" + mode + ".json"] = (
            tag.terms.encode(tag.profile("shop.example.com", mode)) + b"\n"
        )
    files["CREDIT.txt"] = (json.dumps(report["credit"], indent=2) + "\n").encode()
    files["START.ko.md"] = read("pilot/lantern-bell.ko.md").replace(b"](../", b"](")
    files["docs/lantern-bell.ko.html"] = web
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
