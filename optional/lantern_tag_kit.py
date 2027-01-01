"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_tag as tag
from tools import lantern_tag_local as local
from tools import lantern_tag_plugin as plugin
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_tag_panel as panel
from . import lantern_tag_rates as rates
from . import lantern_tag_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Tag"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-tag-data.js"


def data():
    doc = trial.load()
    stats = trial.verify(doc)
    history = panel.verify()["results"]
    evidence = [
        {
            field: history[key]["thresholds"]["5"]["fixed"][field]
            for field in ("fee_only", "qualifying")
        }
        for key in ("1", "2")
    ]
    example = doc["cases"][0]["reads"][20]["pages"]["card"][1]["body"]
    return {
        "scores": stats,
        "keys": trial.MODES,
        "panel": evidence,
        "example": example,
        "traffic": rates.audit(rates.load()),
    }


def samples():
    data = trial.load()["cases"][0]
    groups = {}
    rows = rates.load()["rows"]
    for phase, i in (("before", 19), ("free", 20), ("over", 5), ("sale", 74)):
        batch = data["reads"][i]
        html = batch["pages"]["card"][1]["body"].encode()
        row = rows[i // 3]
        cart = (row if i % 3 == 2 else row["prior"][i % 3])["after"]
        local.assess(html, batch["sku"], 100000, local.receipt(cart))
        groups["sample/" + phase + ".html"] = html
        groups["sample/" + phase + ".json"] = tag.terms.encode(cart) + b"\n"
    groups["sample/no-method.json"] = tag.terms.encode(rows[29]["after"]) + b"\n"
    groups["sample/restored.html"] = rows[30]["card"].encode()
    groups["sample/restored.json"] = tag.terms.encode(rows[30]["after"]) + b"\n"
    return groups


def build():
    groups = data()
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.tagRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-tag.js").decode()
    html = read("docs/lantern-tag.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-tag-data.js", "lantern-tag.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = samples()
    files["tools/lantern_tag_local.py"] = read("tools/lantern_tag_local.py")
    files[plugin.ZIP.name] = plugin.package()
    for mode in ("card", "attr"):
        files["pricebuddy/" + mode + ".json"] = (
            tag.terms.encode(tag.profile("shop.example.com", mode)) + b"\n"
        )
    files["CREDIT.txt"] = (
        json.dumps(panel.verify()["credit"], indent=2) + "\n"
    ).encode()
    files["START.ko.md"] = read("pilot/lantern-tag.ko.md").replace(b"](../", b"](")
    files["docs/lantern-tag.ko.html"] = web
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
