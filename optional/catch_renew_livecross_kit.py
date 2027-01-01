"""Bundle an offline reviewer with both observed store sequences."""

import base64
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_livecross_build import adapters
from .catch_renew_readycast_kit import engine as previous

KIT = ROOT / "artifacts/OfferWatch-LiveCross.zip"
PAGE = "docs/renew-livecross.ko.html"


def engine():
    files = previous()
    files["ReadyCast.ko.md"] = files.pop("사용법.ko.md")
    files.update(adapters())
    files.update(
        {
            "사용법.ko.md": source("pilot/renew-livecross.ko.md"),
            "replay.py": source("tools/offerwatch_renew_livecross_replay.py"),
            "card.py": source("tools/offerwatch_renew_livecross_card.py"),
            **{
                name: source("examples/renew-livecross/" + name)
                for name in (
                    "walk.cjs",
                    "sample.csv",
                    "store-04524.csv",
                    "store-63122.csv",
                )
            },
        }
    )
    return files


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"(?:OW_KIT|[a-zA-Z0-9+/=]+)";',
        b'const kit =\n        "' + blob + b'";',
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
