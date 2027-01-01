"""Embed the immutable, public agent lab in the offline interactive exercise."""

import base64
import json
import re
import sys

from .catch_renew_choice_records import sessions
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Choices.zip"
PAGE = "docs/renew-choice.ko.html"


def engine():
    session = sessions()[0]
    files = {
        "사용법.ko.md": source("pilot/renew-choice.ko.md"),
        "판매자.ko.md": source("pilot/renew-choice-woo.ko.md"),
        "woo.py": source("tools/offerwatch_renew_choice_woo.py"),
        "watch.py": source("tools/offerwatch_renew_choice.py"),
        "demo.py": source("examples/renew-choice/demo.py"),
        "study.json": json.dumps(session, separators=(",", ":")).encode(),
        "prices.json": json.dumps(session["snapshots"], separators=(",", ":")).encode(),
    }
    for name in ("before.csv", "inside.csv", "current.csv"):
        files[name] = source("examples/renew-shelfstart/woo/" + name)
    return files


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"(?:OW_KIT|[a-zA-Z0-9+/=]+)";',
        b'const kit =\n          "' + blob + b'";',
        html,
    )
    need(n == 1)
    if write and html != page:
        (ROOT / PAGE).write_bytes(page)
    need(source(PAGE) == page)
    return _zip({**files, "실습.html": page})


def main():
    write = sys.argv[1:] == ["--write"]
    raw = bundle(write)
    if write:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if not KIT.exists():
            with KIT.open("xb") as f:
                f.write(raw)
        else:
            need(KIT.read_bytes() == raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()
