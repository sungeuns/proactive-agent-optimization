"""Build the local offer traffic study and a shadow-only CSV worksheet."""

import base64
import json
import re
import sys

from . import catch_renew_floor as floor
from . import catch_renew_floor_bands as bands
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Queue.zip"
PAGE = ROOT / "docs/renew-floor.ko.html"
PREFIX = "examples/renew-floor/"
SCRIPTS = ["offerwatch_renew_floor.js"]


def payload():
    data = {}
    for name, module in [("base", floor), ("bands", bands)]:
        obj = module.payload()
        need(json.loads(module.OUT.read_bytes()) == obj)
        data[name] = [
            {k: v for k, v in r.items() if k != "cartNs"} for r in obj["results"]
        ]
    return data


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    if not kit:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = re.sub(r'<button id="kit".*?</button>', "", text)
        need("href=" not in text)
    bundle = base64.b64encode(kit or b"").decode()
    sample = compact(source(PREFIX + "shadow.csv").decode())
    for key, body in {
        "TOOLS": "\n".join(source("tools/" + n).decode() for n in SCRIPTS),
        "DATA": f'const data = {compact(data)};\nconst sample = {sample};\nconst bundle = "{bundle}";',
        "UI": source(PREFIX + "ui.js").decode(),
    }.items():
        marker = f"/* {key} */"
        need(text.count(marker) == 1 and "</script" not in body.lower())
        text = text.replace(marker, body)
    return text.encode()


def bundle(data):
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-floor.ko.md"),
            "실습.html": page(data),
            "shadow.csv": source(PREFIX + "shadow.csv"),
            "측정.json": compact(data).encode(),
            "check.cjs": source("tests/renew-floor-agent.cjs"),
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
