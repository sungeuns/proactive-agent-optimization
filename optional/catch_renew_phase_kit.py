"""Ship measured comparisons alongside a separate editable timing model."""

import base64
import json
import re
import sys

from . import catch_renew_phase as phase
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FirstCheck.zip"
PAGE = ROOT / "docs/renew-phase.ko.html"
PREFIX = "examples/renew-phase/"
SCRIPTS = [
    "offerwatch_renew_" + s + ".js"
    for s in ("dispatch", "phase", "phase_overlap", "phase_estimate")
]


def payload():
    results = json.loads(phase.OUT.read_bytes())
    data = {}
    for k, groups in phase.payload().items():
        need(phase.summary(k, groups) == results[k])
        data[k] = {"groups": groups, "result": results[k]}
    return data


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    if not kit:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = re.sub(r'<button id="kit".*?</button>', "", text)
        need("href=" not in text)
    bundle = base64.b64encode(kit or b"").decode()
    sample = compact(source(PREFIX + "timing.csv").decode())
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
            "시작.ko.md": source("pilot/renew-phase.ko.md"),
            "실습.html": page(data),
            "timing.csv": source(PREFIX + "timing.csv"),
            "measured.json": compact(data).encode(),
            "check.cjs": source("tests/renew-phase-agent.cjs"),
            **{
                n: source("tools/" + n)
                for n in SCRIPTS + ["offerwatch_renew_phase.cjs"]
            },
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
