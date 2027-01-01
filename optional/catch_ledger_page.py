"""Produce a merchant review worksheet with local inputs and a personal decision adapter."""

import base64
import io
import json
import subprocess
import sys
import zipfile

from . import catch_ledger_words as words

need = words.need
ROOT = words.h.ROOT
OUT = ROOT / "artifacts/OfferWatch-CampaignReview.zip"
PAGE = ROOT / "docs/catch-ledger.ko.html"
JS = ROOT / "tools/catch-ledger.js"
CLI = ROOT / "tools/offerwatch_catch_ledger.cjs"
GUIDE = ROOT / "pilot/catch-ledger.ko.md"


def sample():
    return subprocess.check_output(["node", str(CLI), "sample"], timeout=15)


def package():
    files = {
        "START.ko.md": GUIDE.read_bytes(),
        "catch-ledger-watch.ko.md": (
            GUIDE.parent / "catch-ledger-watch.ko.md"
        ).read_bytes(),
        "offerwatch_catch_ledger_watch.py": (
            JS.parent / "offerwatch_catch_ledger_watch.py"
        ).read_bytes(),
        JS.name: JS.read_bytes(),
        CLI.name: CLI.read_bytes(),
        "example.csv": sample(),
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, raw in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw)
    return stream.getvalue()


def render(kit):
    data = words.verify(json.loads(words.OUT.read_bytes()))
    payload = json.dumps(
        {"cells": data["cells"], "sample": sample().decode()},
        sort_keys=True,
        separators=(",", ":"),
    )
    template = (JS.parent / "catch-ledger.html").read_text()
    for k, v in (
        ("__INPUT__", payload),
        ("__BUNDLE__", base64.b64encode(kit).decode()),
        ("__CORE__", JS.read_text()),
        ("__CLIENT__", (JS.parent / "catch-ledger-page.js").read_text()),
    ):
        need(template.count(k) == 1 and "</script" not in v.lower())
        template = template.replace(k, v)
    return template.encode()


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    page = render(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        if OUT.exists():
            with zipfile.ZipFile(OUT) as old, zipfile.ZipFile(io.BytesIO(kit)) as new:
                need(old.namelist() == new.namelist())
        OUT.write_bytes(kit)
        PAGE.write_bytes(page)
    for path in (OUT, ROOT / OUT.name):
        if path.exists():
            need(path.read_bytes() == kit)
    need(PAGE.read_bytes() == page)
    print(len(page), len(kit), "Offline tool and watch verified")
