"""Offline consent simulation, seller projection and a single browser exercise."""

import base64
import hashlib
import json
import re
import sys

from . import catch_renew_encore_wake as wake
from . import catch_renew_encore_woo as woo
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

EX = "examples/renew-encore/"
KIT = ROOT / "artifacts/OfferWatch-Encore.zip"
WEB = ROOT / "docs/renew-encore.ko.html"
JS = "tools/offerwatch_renew_encore.js"
CLI = "tools/offerwatch_renew_encore_cli.cjs"


def page(kit=None):
    raw = source(EX + "template.html").decode()
    if kit is None:
        raw = re.sub(r"<footer>.*?</footer>", "", raw, flags=re.DOTALL)
        raw = raw.replace('id="kit"', 'id="kit" hidden disabled')
        woo.need("href=" not in raw)
    study = json.loads(wake.OUT.read_bytes())
    woo.need(wake.data.digest(wake.OUT) == wake.PIN)
    wake.verify(study)
    data = json.dumps(
        {"csv": source(EX + "woo/current.csv").decode(), "weekly": study["q2"]},
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    blob = base64.b64encode(kit or b"").decode()
    for name, text in {
        "DATA": f'const data = {data};\nconst bundle = "{blob}";',
        "ENGINE": source(JS).decode(),
        "CLIENT": source(EX + "ui.js").decode(),
    }.items():
        marker = "/* " + name + " */"
        woo.need(raw.count(marker) == 1 and "</script" not in text.lower())
        raw = raw.replace(marker, text)
    return raw.encode()


def bundle():
    woo.verify()
    obs = json.loads(woo.OUT.read_bytes())
    ids = obs["ids"]
    split = _zip(
        {
            "__main__.py": source(EX + "split.py"),
            "tools/__init__.py": b"",
            "optional/__init__.py": b"",
            **{
                p: source(p)
                for p in (
                    "optional/catch_renew_encore_woo_split.py",
                    "tools/offerwatch_renew_shelfstart_batch.py",
                )
            },
        }
    )
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-encore.ko.md"),
            "실습.html": page(),
            "split.pyz": split,
            "before.csv": woo.approval(ids),
            "after.csv": woo.approval([*ids[:-1], obs["new"]]),
            "current.csv": source(EX + "woo/current.csv"),
            "limits.csv": source(EX + "woo/limits.csv"),
            "agent.cjs": source(CLI),
            "offerwatch_renew_encore.js": source(JS),
            "check.cjs": source("tests/renew-encore-agent.cjs"),
        }
    )


def main():
    data = bundle()
    html = page(data)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(data)
        WEB.write_bytes(html)
    woo.need(WEB.read_bytes() == html)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            woo.need(path.read_bytes() == data)
    print(KIT.name, len(data), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
