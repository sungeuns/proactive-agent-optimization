"""Reproducible merchant and watcher trial, offline on an unmodified local machine."""

import base64
import json
import sys

from . import catch_renew_relaycart as study
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-RelayCart.zip"
PAGE = ROOT / "docs/renew-relaycart.ko.html"
PREFIX = "examples/renew-relaycart/"


def page(kit=None):
    text = source(PREFIX + "template.html").decode()
    script = source(PREFIX + "ui.js").decode()
    if kit:
        script = f'const bundle = "{base64.b64encode(kit).decode()}";\n' + script
    need("</script" not in script.lower() and text.count("@@SCRIPTS@@") == 1)
    return text.replace("@@SCRIPTS@@", "<script>\n" + script + "\n</script>").encode()


def bundle():
    d = study.payload()
    need(json.loads(study.OUT.read_bytes()) == d)
    return _zip(
        {
            "실습.html": page(),
            "시작.ko.md": source("pilot/renew-relaycart.ko.md"),
            "수요 분석.ko.md": source("pilot/renew-relaycart-demand.ko.md")
            .replace(b"tools/offerwatch_", b"offerwatch_")
            .replace(b"examples/renew-relaycart/demand.csv", b"demand.csv"),
            "demand.csv": source(PREFIX + "demand.csv"),
            "ui.js": source(PREFIX + "ui.js"),
            "check.cjs": source("tests/renew-relaycart-agent.cjs"),
            "측정.json": compact(d).encode(),
            **{
                name: source("tools/" + name)
                for name in [
                    "offerwatch_renew_relaycart" + s + ".py"
                    for s in ("", "_demo", "_demand")
                ]
            },
        }
    )


def main():
    archive = bundle()
    html = page(archive)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(archive)
        PAGE.write_bytes(html)
    need(PAGE.read_bytes() == html)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == archive)
    print(KIT.name, len(archive), sha(html))


if __name__ == "__main__":
    main()
