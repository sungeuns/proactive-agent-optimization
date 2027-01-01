"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_folio_local as local
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_folio_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Folio"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-folio-data.js"


def data():
    doc = trial.load()
    stats = trial.verify(doc)
    return {
        "scores": stats,
        "keys": trial.MODES,
        "pairs": trial.PAIRS,
        "movement": trial.transitions(doc),
    }


def build():
    groups = data()
    sample = read("examples/lantern/folio-sale.csv")
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.folioRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-folio.js").decode()
    html = read("docs/lantern-folio.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-folio-data.js", "lantern-folio.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        k: read(k)
        for k in (
            "examples/lantern/folio-sale.csv",
            "examples/lantern/folio-watched.csv",
            "tools/lantern_folio.py",
            "tools/lantern_folio_local.py",
        )
    }
    example = local.files(
        sample, shop="demo", stamp=1800000000, approved=True, total=180
    )
    files.update({"sample/" + k: v for k, v in example.items()})
    files["START.ko.md"] = read("pilot/lantern-folio.ko.md").replace(b"](../", b"](")
    files["docs/lantern-folio.ko.html"] = web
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
