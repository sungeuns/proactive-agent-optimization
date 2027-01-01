"""Build the closed-tab timeline and the matching local-only extension."""

import base64
import json
import re
import sys

from . import catch_renew_doorbell as web
from . import catch_renew_doorbell_close as close
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Doorbell.zip"
PAGE = ROOT / "docs/renew-doorbell.ko.html"
EX = "examples/renew-doorbell/"


def content():
    first = web.verified()
    other = close.verified()
    return {
        "samples": first["samples"],
        "extension": other["samples"][:12],
        "calibration": {"web": first["images"], "extension": other["images"]},
    }


def page(data, kit=None):
    text = source(EX + "template.html").decode()
    if not kit:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        web.need("href=" not in text)
    raw = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    blob = base64.b64encode(kit or b"").decode()
    for key, val in {
        "DATA": f'const data = {raw};\nconst bundle = "{blob}";',
        "CLIENT": source(EX + "ui.js").decode(),
    }.items():
        ref = "/* " + key + " */"
        web.need(text.count(ref) == 1 and "</script" not in val.lower())
        text = text.replace(ref, val)
    return text.encode()


def bundle(data):
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-doorbell.ko.md"),
            "실습.html": page(data),
            "check.cjs": source("tests/renew-doorbell-agent.cjs"),
            **{"extension/" + k: v for k, v in close.ext.files().items()},
            **{
                p: source(EX + p)
                for p in ("woo/region-04524.csv", "woo/region-63122.csv")
            },
        }
    )


def main():
    data = content()
    raw = bundle(data)
    html = page(data, raw)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
        PAGE.write_bytes(html)
    web.need(PAGE.read_bytes() == html)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            web.need(path.read_bytes() == raw)
    print(KIT.name, len(raw), web.sha(raw))


if __name__ == "__main__":
    main()
