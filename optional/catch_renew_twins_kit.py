"""Build the two-store offline reader and portable contract tests."""

import base64
import json
import sys

from . import catch_renew_twins as study
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Twins.zip"
PAGE = ROOT / "docs/renew-twins.ko.html"
PREFIX = "examples/renew-twins/"
READER = "offerwatch_renew_twins.js"


def page(kit=None):
    text = source(PREFIX + "template.html").decode()
    scripts = [source("tools/" + READER).decode()]
    if kit:
        scripts.append(f'const bundle = "{base64.b64encode(kit).decode()}";')
    scripts.append(source(PREFIX + "ui.js").decode())
    need(all("</script" not in s.lower() for s in scripts))
    need(text.count("@@SCRIPTS@@") == 1)
    return text.replace(
        "@@SCRIPTS@@", "<script>\n" + "\n".join(scripts) + "\n</script>"
    ).encode()


def bundle():
    d = study.payload()
    need(json.loads(study.OUT.read_bytes()) == d)
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-twins.ko.md"),
            "실습.html": page(),
            "측정.json": compact(d).encode(),
            "check.cjs": source("tests/renew-twins-agent.cjs"),
            READER: source("tools/" + READER),
            "두 번째 확인.ko.md": source("pilot/renew-twins-retry.ko.md"),
            "offerwatch_renew_twins_retry.js": source(
                "tools/offerwatch_renew_twins_retry.js"
            ),
            "retry.cjs": source("tests/renew-twins-retry.cjs"),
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
