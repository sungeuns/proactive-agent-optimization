"""Build a network-free merchant and agent trial from the same measured stream."""

import base64
import json
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_quietbell_kit import components as previous

KIT = ROOT / "artifacts/OfferWatch-UnitBell.zip"
PAGE = "docs/renew-unitbell.ko.html"


def engine():
    files = previous()
    del files["deadline.cjs"]
    files["prior.py"] = files.pop("gate.py")
    files["gate.py"] = source("tools/offerwatch_renew_unitbell.py")
    files["unit.cjs"] = source("tools/offerwatch_renew_unitbell.cjs")
    for name in ("bands", "local", "compare"):
        files[name + ".py"] = source("tools/offerwatch_renew_unitbell_" + name + ".py")
    for name in (
        "sample.csv",
        "stream.csv",
        "pipe_demo.py",
        "watch.cjs",
        "local.tsv",
    ):
        files[name] = source("examples/renew-unitbell/" + name)
    files["사용법.ko.md"] = source("pilot/renew-unitbell.ko.md")
    return files


def trace():
    from .catch_renew_unitbell import load

    observed = [
        next(p for p in r["packets"] if p["i"] == 3) for r in load("first")["rows"]
    ]
    zero = observed[0]["ready"]
    lines = ["ms,unit,shipping,available"]
    for p in observed[:-1]:
        _, unit, fee, n = p["body"]
        lines.append(f"{(p['ready'] - zero) // 1000},{unit},{fee},{n}")
    lines.append(f"{(observed[-1]['ready'] - zero) // 1000},,,end")
    return ("\n".join(lines) + "\n").encode("ascii")


def bundle(write=False):
    files = engine()
    need(trace() == files["stream.csv"])
    html = source(PAGE)
    match = re.search(rb'const SAMPLE =\s*("[^"]+");', html)
    need(match and json.loads(match[1]).encode() == files["sample.csv"])
    literal = json.dumps(files["stream.csv"].decode()).encode()
    data = b"const observed =\n        " + literal + b";"
    page, n = re.subn(rb'const observed =\s*"[^"]*";', lambda _: data, html)
    need(n == 1)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"[a-zA-Z0-9+/=]*";',
        b'const kit =\n        "' + blob + b'";',
        page,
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
