"""Ship the paired timing worksheet, a local reader and one ledger worker per account."""

import base64
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_pricecast_kit import engine as previous
from .catch_renew_readycast_build import adapters

KIT = ROOT / "artifacts/OfferWatch-ReadyCast.zip"
PAGE = "docs/renew-readycast.ko.html"


def engine():
    files = previous()
    files["PriceCast.ko.md"] = files.pop("사용법.ko.md")
    files.update(adapters())
    files.update(
        {
            "사용법.ko.md": source("pilot/renew-readycast.ko.md"),
            "timing.py": source("tools/offerwatch_renew_readycast_audit.py"),
            "paired.csv": source("examples/renew-readycast/paired.csv"),
            "lab.csv": source("examples/renew-readycast/lab.csv"),
            "publish.py": source("tools/offerwatch_renew_readycast_publish.py"),
            "test.cjs": source("examples/renew-readycast/test.cjs"),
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
