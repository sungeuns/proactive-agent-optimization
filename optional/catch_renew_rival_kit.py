"""Build the local comparison of overlapping store prices."""

import base64
import json
import sys
from html import escape

from . import catch_renew_rival as rival
from . import catch_renew_rival_anchor as anchor
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Rival.zip"
PAGE = ROOT / "docs/renew-rival.ko.html"
PREFIX = "examples/renew-rival/"
SCRIPTS = [
    "offerwatch_renew_rival" + suffix + ".js"
    for suffix in ("", "_anchor", "_audit", "_windows")
]


def payload():
    data = {}
    for name, module in [("base", rival), ("anchor", anchor)]:
        obj = module.payload()
        need(json.loads(module.OUT.read_bytes()) == obj)
        data[name] = obj["totals"]
    return data


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    scripts = [source("tools/" + n).decode() for n in SCRIPTS]
    scripts.append(f"const data = {compact(data)};")
    if kit:
        scripts.append(f'const bundle = "{base64.b64encode(kit).decode()}";')
    scripts.append(source(PREFIX + "ui.js").decode())
    need(all("</script" not in s.lower() for s in scripts))
    need(text.count("@@SCRIPTS@@") == text.count("@@CSV@@") == 1)
    return (
        text.replace("@@SCRIPTS@@", "<script>\n" + "\n".join(scripts) + "\n</script>")
        .replace("@@CSV@@", escape(source(PREFIX + "pair.csv").decode().strip()))
        .encode()
    )


def bundle(data):
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-rival.ko.md"),
            "실습.html": page(data),
            "pair.csv": source(PREFIX + "pair.csv"),
            "측정.json": compact(data).encode(),
            "check.cjs": source("tests/renew-rival-agent.cjs"),
            **{n: source("tools/" + n) for n in SCRIPTS},
        }
    )


def main():
    data = payload()
    archive = bundle(data)
    html = page(data, archive)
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
