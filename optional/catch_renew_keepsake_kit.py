"""Standalone one-product walkthrough and seller-side SQLite snapshots."""

import base64
import re
import sys

from tools import offerwatch_renew_resume as feed

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Keepsake.zip"
PAGE = "docs/renew-keepsake.ko.html"


def engine():
    sample = source("examples/renew-keepsake/example.csv")
    extracts = feed.timeline(sample)
    need(len(extracts) == 8 and feed.compare(sample, 1, 100000)["witness"] == 7)
    return {
        "사용법.ko.md": source("pilot/renew-keepsake.ko.md"),
        "MCP.ko.md": source("pilot/renew-resume-mcp.ko.md"),
        "keep.py": source("tools/offerwatch_renew_keepsake.py"),
        "snapshot.py": source("tools/offerwatch_renew_keepsake_copy.py"),
        "portable.py": source("tools/offerwatch_renew_keepsake_portable.py"),
        "resume.py": source("tools/offerwatch_renew_resume.py"),
        "device.py": source("tools/offerwatch_renew_resume_device.py"),
        "updates.py": source("tools/offerwatch_renew_gather_updates.py"),
        "batch.py": source("tools/offerwatch_renew_resume_batch.py"),
        "mcp.py": source("tools/offerwatch_renew_resume_mcp.py"),
        "demo.py": source("examples/renew-keepsake/demo.py"),
        "example.csv": sample,
        **{f"r{i}.csv": row for i, row in enumerate(extracts, 1)},
    }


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
