"""Build the local public price stream and timing comparison kit."""

import base64
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_freshgroup_kit import engine as group
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-PriceCast.zip"
PAGE = "docs/renew-pricecast.ko.html"


def engine():
    files = group()
    files["group_demo.py"] = files.pop("demo.py")
    files["GroupAgent.ko.md"] = files.pop("Agent.ko.md")
    files["Group.ko.md"] = (
        files.pop("사용법.ko.md")
        .replace(b"`demo.py", b"`group_demo.py")
        .replace(b"-S demo.py", b"-S group_demo.py")
        .replace(b"`Agent.ko.md", b"`GroupAgent.ko.md")
    )
    files.update(
        {
            "사용법.ko.md": source("pilot/renew-pricecast.ko.md"),
            "Agent.ko.md": source("pilot/renew-pricecast-agent.ko.md"),
            "cast.py": source("tools/offerwatch_renew_pricecast.py"),
            "stream.py": source("tools/offerwatch_renew_pricecast_stream.py"),
            "resume.py": source("tools/offerwatch_renew_pricecast_resume.py"),
            "pricecast.cjs": source("tools/offerwatch_renew_pricecast_openclaw.cjs"),
            "demo.py": source("examples/renew-pricecast/demo.py"),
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
