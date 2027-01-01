"""Offline comparison of a store update against a private notification sink."""

import base64
import json
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_quietbell_kit import components as previous

KIT = ROOT / "artifacts/OfferWatch-CartBell.zip"
PAGE = "docs/renew-cartbell.ko.html"


def readings():
    """Three pairs of real, bounded sample windows with the clock reset to zero."""
    from . import catch_renew_cartbell as check

    d = check.load(check.capture, "first")
    trace = d["trial"]["stream"]["capture"]["frames"]
    result = check.score.cases(d, 1)
    output = []
    for number, key in ((1, "price"), (5, "lostStart"), (7, "rename")):
        entry = result[number - 1]
        group = [row for row in d["rows"] if row["step"][0] == key]
        start = group[1]["store"]["after"]
        end = group[-1]["store"]
        until = next(
            row["store"]["after"]
            for row in d["rows"]
            if row["step"][1] == "queenLow" and row["store"]["after"] > end["after"]
        )
        record = {k: entry[k] for k in ("run", "id", "name", "cause")}
        record.update(
            start=0,
            stop=end["before"] - start,
            after=end["after"] - start,
            until=until - start,
            lanes=[
                [
                    [a - start, b - start, s]
                    for a, b, s in stream
                    if a >= start and b < until
                ]
                for stream in zip(*trace, strict=True)
            ],
        )
        output.append(check.old.lab.canonical(record))
    return b"".join(output)


def engine():
    files = previous()
    for name in ("compare.py", "sample.csv", "stream.csv", "deadline.cjs"):
        del files[name]
    for name in ("pipe_demo.py", "watch.cjs"):
        files[name] = source("examples/renew-cartbell/" + name)
    files["cartbell.py"] = source("tools/offerwatch_renew_cartbell.py")
    files["timing.py"] = source("tools/offerwatch_renew_cartbell_timing.py")
    files["score.py"] = source("optional/catch_renew_cartbell_score.py")
    files["observe.py"] = source("tools/offerwatch_renew_cartbell_observe.py")
    files["readings.jsonl"] = readings()
    files["사용법.ko.md"] = source("pilot/renew-cartbell.ko.md")
    return files


def attach(html):
    data = json.loads(source("results/measured/catch-renew-cartbell.json"))
    for name, key in (("observed", "baseline"), ("directed", "directed")):
        literal = json.dumps(
            data[key]["observed"], separators=(",", ":"), ensure_ascii=False
        ).replace("<", r"\u003c")
        label = b"const " + name.encode() + b" = "
        markup = b"      // prettier-ignore\n      " + label + literal.encode() + b";"
        pattern = rb"(?m)^(?:      // prettier-ignore\n)?      " + label + rb"\[.*\];$"
        html, n = re.subn(pattern, lambda _, m=markup: m, html)
        need(n == 1)
    return html


def bundle(write=False):
    files = engine()
    html = attach(source(PAGE))
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"(?:OW_KIT|[a-zA-Z0-9+/=]*)";',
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
