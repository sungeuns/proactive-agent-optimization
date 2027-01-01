"""Build the offline comparison and a local, persistent one-command adapter."""

import base64
import json
import re
import sys

from .catch_renew_bank import digest, need
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Bank.zip"
PAGE = ROOT / "docs/renew-bank.ko.html"
PREFIX = "examples/renew-bank/"


def page(kit=None):
    text = source(PREFIX + "template.html").decode()
    data = {
        k: source(PREFIX + "woo/" + k + ".csv").decode() for k in ("early", "settled")
    }
    if not kit:
        text = re.sub(
            r'<section class="box" id="download">.*?</footer>',
            "",
            text,
            flags=re.DOTALL,
        )
        need("href=" not in text)
    bundle = base64.b64encode(kit or b"").decode()
    raw = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    for name, val in {
        "DATA": f'const data = {raw};\nconst bundle = "{bundle}";',
        "ENGINE": source("tools/offerwatch_renew_bank.js").decode(),
        "REPLAY": source(PREFIX + "replay.js").decode(),
        "UI": source(PREFIX + "ui.js").decode(),
    }.items():
        marker = "/* " + name + " */"
        need(text.count(marker) == 1 and "</script" not in val.lower())
        text = text.replace(marker, val)
    return text.encode()


def bundle():
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-bank.ko.md"),
            "실습.html": page(),
            "check.cjs": source("tests/renew-bank-agent.cjs"),
            **{
                f"offerwatch_renew_bank.{ext}": source(
                    f"tools/offerwatch_renew_bank.{ext}"
                )
                for ext in ("js", "cjs")
            },
            **{
                p: source(PREFIX + p)
                for p in ("woo/early.csv", "woo/settled.csv", "replay.js")
            },
        }
    )


def main():
    raw = bundle()
    html = page(raw)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
        PAGE.write_bytes(html)
    need(PAGE.read_bytes() == html)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == raw)
    print(KIT.name, len(raw), digest(PAGE))


if __name__ == "__main__":
    main()
