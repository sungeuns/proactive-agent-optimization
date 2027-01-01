"""Bundle just the price receiver, local reviewer and timing comparison."""

import base64
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_readycast_kit import engine as previous

KIT = ROOT / "artifacts/OfferWatch-QuietBell.zip"
PAGE = "docs/renew-quietbell.ko.html"


def components():
    deps = previous()
    files = {
        k: deps[k]
        for k in (
            "channel.cjs",
            "readyqueue.cjs",
            "agent.py",
            "lease.py",
            "share.py",
            "group.py",
            "cast.py",
            "publish.py",
            "openclaw.cjs",
            "ready.py",
            "dispatch.py",
            "wait.py",
            "review.py",
        )
    }
    files.update(
        {
            "gate.py": source("tools/offerwatch_renew_quietbell_gate.py"),
            "bell.cjs": source("tools/offerwatch_renew_quietbell.cjs"),
            "deadline.cjs": source("tools/offerwatch_renew_quietbell_deadline.cjs"),
            "compare.py": source("tools/offerwatch_renew_quietbell_compare.py"),
            **{
                name: source("examples/renew-quietbell/" + name)
                for name in ("sample.csv", "stream.csv", "watch.cjs", "pipe_demo.py")
            },
        }
    )
    return files


def engine():
    return components() | {"사용법.ko.md": source("pilot/renew-quietbell.ko.md")}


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
